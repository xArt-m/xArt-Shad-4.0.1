"""Offline single-attempt transport tests.

The fake HTTP tests run with the system Python.  The additional real-darkob
crypto/envelope test runs when darkob's declared dependencies are installed;
it still uses a fake HTTP session and never contacts Shad.
"""
import asyncio
import os
import sys
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

from xart.engine.transport import AttemptError, post_single, request_once
from xart.engine.verdict import classify_send_attempt
from xart.engine.constants import DELIVERY_CONFIRMED_FAILED, DELIVERY_CONFIRMED_SENT, DELIVERY_RATE_LIMITED, DELIVERY_UNKNOWN
from xart.util import public_data, to_plain


class Breaker:
    def allows_request(self):
        return True


class Response:
    def __init__(self, status=200, payload=None, headers=None, error=None):
        self.status = status
        self.payload = payload
        self.headers = headers or {}
        self.error = error

    async def json(self):
        if isinstance(self.payload, BaseException):
            raise self.payload
        return self.payload

    async def __aenter__(self):
        if self.error is not None:
            raise self.error
        return self

    async def __aexit__(self, *args):
        return False


class Session:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, json, proxy=None):
        self.calls.append({"url": url, "json": json, "proxy": proxy})
        return self.response


class API:
    def __init__(self, response):
        self.api_url = "https://api-one.invalid/"
        self.session = Session(response)
        self.client = SimpleNamespace(rate_limiter=None)
        self.breakers = {}

    def _endpoint_candidates(self):
        return [self.api_url, "https://api-two.invalid/"]

    def breaker_for(self, _url):
        return self.breakers.setdefault(_url, Breaker())


class TransportScenarios(unittest.IsolatedAsyncioTestCase):
    async def test_one_post_and_dispatch_timestamp(self):
        api = API(Response(payload={"status": "OK"}))
        sent = []
        result = await post_single(api, {"method": "sendMessage"}, on_request_sent=lambda: sent.append(1))
        self.assertEqual(result, {"status": "OK"})
        self.assertEqual(len(api.session.calls), 1)
        self.assertEqual(sent, [1])
        self.assertEqual(api.session.calls[0]["url"], api.api_url)

    async def test_network_error_is_not_retried(self):
        api = API(Response(error=OSError("offline")))
        with self.assertRaises(AttemptError) as caught:
            await post_single(api, {"method": "sendMessage"})
        self.assertEqual(caught.exception.status_det, "NETWORK_ERROR")
        self.assertEqual(len(api.session.calls), 1)
        verdict = classify_send_attempt(error=caught.exception, request_id="op")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_http_429_preserves_retry_after(self):
        api = API(Response(status=429, payload={"status": "TOO_REQUESTS"}, headers={"Retry-After": "12"}))
        with self.assertRaises(AttemptError) as caught:
            await post_single(api, {"method": "sendMessage"})
        self.assertEqual(caught.exception.status_det, "TOO_REQUESTS")
        self.assertEqual(caught.exception.retry_after, 12)
        verdict = classify_send_attempt(error=caught.exception, request_id="op", now=1000)
        self.assertEqual(verdict.state, DELIVERY_RATE_LIMITED)
        self.assertEqual(verdict.lift_at, 1012)
        self.assertEqual(len(api.session.calls), 1)

    async def test_accepted_then_http_error_keeps_receipt(self):
        payload = {"status_det": "SERVER_ERROR", "message_id": "accepted-1",
                   "object_guid": "u1", "rnd": "123456"}
        api = API(Response(status=500, payload=payload))
        with self.assertRaises(AttemptError) as caught:
            await post_single(api, {"method": "sendMessage"})
        verdict = classify_send_attempt(error=caught.exception, request_id="op",
                                        expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_SENT)
        self.assertEqual(verdict.message_id, "accepted-1")

    async def test_mismatched_receipt_is_unknown(self):
        api = API(Response(payload={"message_id": "other", "object_guid": "u2", "rnd": "999999"}))
        # post_single returns the envelope; request_once would normally decode
        # it.  Classification itself must not trust a mismatched receipt.
        raw = await post_single(api, {"method": "sendMessage"})
        verdict = classify_send_attempt(returned=raw, request_id="op",
                                        expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_conflicting_message_ids_are_unknown(self):
        raw = {"message_id": "m1", "messages": [{"message_id": "m2", "object_guid": "u1"}]}
        verdict = classify_send_attempt(returned=raw, request_id="op",
                                        expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_chat_id_does_not_override_matching_recipient(self):
        raw = {"message_id": "m1", "object_guid": "u1", "conversation_id": "g0chat", "rnd": "123456"}
        verdict = classify_send_attempt(returned=raw, request_id="op",
                                        expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_SENT)
        lone_chat = dict(raw)
        del lone_chat["object_guid"]
        verdict = classify_send_attempt(returned=lone_chat, request_id="op",
                                        expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_user_guid_is_not_a_message_receipt(self):
        verdict = classify_send_attempt(returned={"guid": "u1", "text": "hello", "rnd": "123456"},
                                        request_id="op", expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_uncorrelated_explicit_rejection_is_distinguishable(self):
        verdict = classify_send_attempt(returned={"status": "INVALID_INPUT"},
                                        request_id="op", expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_FAILED)
        self.assertEqual(verdict.error_code, "INVALID_INPUT")

    async def test_conflicting_rejection_identifiers_are_unknown(self):
        verdict = classify_send_attempt(
            returned={"status": "INVALID_INPUT", "rnd": "other-request", "object_guid": "u1"},
            request_id="op", expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)
        self.assertEqual(verdict.error_code, "REJECTION_UNCORRELATED")

    async def test_structured_receipt_ids_are_not_evidence(self):
        verdict = classify_send_attempt(
            returned={"message_id": {"nested": "fake"}, "object_guid": "u1", "rnd": "123456"},
            request_id="op", expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)
        self.assertIsNone(verdict.message_id)

    async def test_case_variant_receipt_fields_are_consistent(self):
        verdict = classify_send_attempt(
            returned={"Message_ID": "m1", "Object_GUID": "u1", "RND": "123456"},
            request_id="op", expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_SENT)

    async def test_case_variant_credentials_cannot_inject_receipt(self):
        error = AttemptError("server", status_det="SERVER_ERROR", response={
            "status_det": "SERVER_ERROR",
            "AccessToken": {"message_id": "fake", "rnd": "op", "object_guid": "u1"},
        })
        verdict = classify_send_attempt(error=error, request_id="op",
                                        expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_request_envelope_is_not_error_receipt_evidence(self):
        class RequestErrorLike(Exception):
            status_det = "INVALID_INPUT"
            request = {"method": "sendMessage", "input": {"rnd": "op", "object_guid": "u1"}}
        verdict = classify_send_attempt(error=RequestErrorLike("invalid"),
                                        request_id="op", expected_rnd="123456", expected_contact_guid="u1")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_FAILED)
        self.assertEqual(verdict.error_code, "INVALID_INPUT")

    async def test_pre_send_failure_with_metadata_is_not_ambiguous(self):
        error = AttemptError("not connected", status_det="NO_CONNECTION", before_send=True,
                             response={"status": "OK"})
        verdict = classify_send_attempt(error=error, request_id="op")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_FAILED)

    async def test_uncorrelated_error_receipt_stays_unknown(self):
        error = AttemptError("limited", status_det="TOO_REQUESTS", response={
            "message_id": "some-other-message",
        })
        verdict = classify_send_attempt(error=error, request_id="op", now=1000)
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)
        self.assertEqual(verdict.error_code, "RECEIPT_UNCORRELATED")
        self.assertFalse(verdict.rate_limited)

    async def test_rate_limit_with_ambiguous_receipt_stays_unknown(self):
        error = AttemptError("limited", status_det="TOO_REQUESTS",
                             response={"message_id": "m1", "messages": [{"message_id": "m2"}]})
        verdict = classify_send_attempt(error=error, request_id="op")
        self.assertEqual(verdict.state, DELIVERY_UNKNOWN)

    async def test_no_healthy_endpoint_is_proven_pre_send_failure(self):
        class Closed(Breaker):
            def allows_request(self):
                return False
        api = API(Response(payload={}))
        api.breaker_for = lambda _url: Closed()
        with self.assertRaises(AttemptError) as caught:
            await post_single(api, {"method": "sendMessage"})
        self.assertTrue(caught.exception.before_send)
        self.assertEqual(len(api.session.calls), 0)
        verdict = classify_send_attempt(error=caught.exception, request_id="op")
        self.assertEqual(verdict.state, DELIVERY_CONFIRMED_FAILED)

    async def test_real_darkob_envelope_and_crypto_offline(self):
        try:
            from darkob.TheShad import Shad
            from darkob.client.core.cipher import Cipher
            from Crypto.PublicKey import RSA
            from Crypto.Signature import pkcs1_15
        except Exception as exc:
            self.skipTest("real darkob dependencies are not installed: %s" % type(exc).__name__)
        auth = "a" * 32
        rsa = RSA.generate(2048)
        private_key = rsa.export_key().decode()
        client = Shad(auth=auth, private_key=private_key, platform="shad_android",
                      api_version=6, show_welcome=False)
        client.key = Cipher.passphrase(auth)
        client.decode_auth = Cipher.decode_auth(auth)
        client.import_key = pkcs1_15.new(rsa)
        server_result = {"status": "OK", "status_det": "OK", "data": {
            "message_id": "real-1", "object_guid": "u1", "rnd": "123456"}}
        api = API(Response(payload={"data_enc": Cipher.encrypt(server_result, key=client.key)}))
        api.client = client
        client.connection = api
        sent = []
        result = await request_once(client, "sendMessage", {
            "object_guid": "u1", "text": "offline", "rnd": "123456"},
            on_request_sent=lambda: sent.append(1))
        self.assertEqual(result["message_id"], "real-1")
        self.assertEqual(sent, [1])
        self.assertEqual(len(api.session.calls), 1)
        envelope = api.session.calls[0]["json"]
        self.assertIn("data_enc", envelope)
        self.assertIn("sign", envelope)
        plain = Cipher.decrypt(envelope["data_enc"], key=client.key)
        self.assertEqual(plain["method"], "sendMessage")
        self.assertEqual(plain["input"]["object_guid"], "u1")
        self.assertEqual(plain["input"]["rnd"], "123456")


class SerializerScenarios(unittest.TestCase):
    def test_nested_credentials_are_removed_but_receipt_ids_survive(self):
        long_text = "hello " + ("x" * 300)
        safe = public_data({
            "outer": {
                "auth": "do-not-return",
                "nested": {"password": "do-not-return", "token": "do-not-return"},
                "message_id": "m-" + ("a" * 40),
                "request_id": "op-" + ("b" * 40),
                "text": long_text,
            }
        })
        self.assertNotIn("auth", safe["outer"])
        self.assertNotIn("password", safe["outer"]["nested"])
        self.assertNotIn("token", safe["outer"]["nested"])
        self.assertEqual(safe["outer"]["message_id"], "m-" + ("a" * 40))
        self.assertEqual(safe["outer"]["request_id"], "op-" + ("b" * 40))
        self.assertEqual(safe["outer"]["text"], long_text)

    def test_diagnostic_text_is_redacted_without_truncating_content(self):
        safe = public_data({"error": "token=secret-value phone=+989121234567",
                            "message": "ordinary message"})
        self.assertNotIn("secret-value", safe["error"])
        self.assertNotIn("989121234567", safe["error"])
        self.assertEqual(safe["message"], "ordinary message")

    def test_cycles_and_internal_objects_are_not_dumped(self):
        cyclic = {}
        cyclic["self"] = cyclic
        self.assertEqual(public_data(cyclic), {"self": None})
        self.assertIsNone(to_plain(SimpleNamespace(auth="do-not-return")))

    def test_preview_token_is_explicitly_scoped(self):
        token = "p" + ("0" * 32)
        self.assertNotIn("token", public_data({"token": token}))
        self.assertEqual(public_data({"token": token}, allow_preview_token=True)["token"], token)
        nested = public_data({"outer": {"token": token}}, allow_preview_token=True)
        self.assertNotIn("token", nested["outer"])
        self.assertNotIn("code", public_data({"code": "A1B2C3"}))
        self.assertEqual(public_data({"code": "INVALID_INPUT"})["code"], "INVALID_INPUT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
