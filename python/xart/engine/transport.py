"""Single-attempt darkob transport with an auditable network timeline.

The high-level darkob 1.20 request path is deliberately not used for sending:
its Api._send_request catches transport/protocol errors and returns None, and
its retry policy can issue more than one POST for one logical operation.  This
module keeps the darkob envelope/encryption format but performs exactly one
HTTP POST and preserves the raw response for verdict classification.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import time
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Dict, Optional


class AttemptError(Exception):
    """An error with safe, response-shaped evidence attached.

    ``response`` never includes the request envelope (which contains auth and
    signatures).  The verdict classifier can therefore distinguish an accepted
    response carrying a receipt from a transport failure without logging secrets.
    """

    def __init__(self, message: str, *, status_det: Optional[str] = None,
                 response: Any = None, http_status: Optional[int] = None,
                 retry_after: Any = None, cause: Optional[BaseException] = None,
                 before_send: bool = False):
        self.status_det = status_det or "UNKNOWN"
        self.status = self.status_det
        self.dev_message = message
        self.response = response
        self.http_status = http_status
        self.retry_after = retry_after
        self.cause = cause
        self.before_send = before_send
        # RateLimitManager honors an explicit scope only when the server (or
        # a controlled test double) supplied one.  Otherwise it uses account
        # scope conservatively; it never guesses operation scope from sendMessage.
        self.rate_limit_scope = _response_rate_scope(response)
        super().__init__(message)

    def __str__(self) -> str:
        return "%s: %s" % (self.status_det, self.dev_message)


def _response_rate_scope(response: Any) -> Optional[str]:
    if not isinstance(response, dict):
        return None
    for key in ("rate_limit_scope", "scope"):
        value = response.get(key)
        if isinstance(value, str) and value.lower() in ("account", "operation", "service"):
            return value.lower()
    data = response.get("data")
    if isinstance(data, dict):
        return _response_rate_scope(data)
    return None


def _retry_after_seconds(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
        return max(0.0, number)
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(value))
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return None


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def post_single(api: Any, payload: Dict[str, Any], proxy: Optional[str] = None,
                      on_request_sent: Optional[Callable[[], Any]] = None) -> Dict[str, Any]:
    """Perform one POST, never iterate over endpoints or retry after an error.

    The callback is invoked immediately before entering aiohttp's request
    context.  It is used only for the durable ``request_sent_at`` timestamp.
    """
    candidates = []
    if hasattr(api, "_endpoint_candidates"):
        candidates = list(api._endpoint_candidates())
    elif getattr(api, "api_url", None):
        candidates = [api.api_url]
    healthy = []
    for candidate in candidates:
        if not candidate:
            continue
        breaker = api.breaker_for(candidate) if hasattr(api, "breaker_for") else None
        if breaker is None or breaker.allows_request():
            healthy.append(candidate)
    if not healthy:
        raise AttemptError("no healthy API endpoint; no request was sent",
                           status_det="NO_CONNECTION", before_send=True)
    # Deliberately select one endpoint.  Darkob's normal retry loop rotates
    # through all of them; this path must not do that for sendMessage.
    endpoint = healthy[0]
    limiter = getattr(getattr(api, "client", None), "rate_limiter", None)
    if limiter is not None:
        await limiter.acquire()
    if on_request_sent is not None:
        await _maybe_await(on_request_sent())
    try:
        # Keep this as the only session.post call in the send path.
        async with api.session.post(endpoint, json=payload, proxy=proxy) as response:
            http_status = int(response.status)
            retry_after = getattr(response, "headers", {}).get("Retry-After")
            try:
                raw = await response.json()
            except Exception as exc:
                if http_status == 429:
                    raw = None
                else:
                    raise AttemptError("invalid JSON response", status_det="INVALID_RESPONSE",
                                       http_status=http_status, cause=exc)
            if http_status == 429:
                raise AttemptError("HTTP 429 rate limit", status_det="TOO_REQUESTS",
                                   response=raw, http_status=http_status,
                                   retry_after=_retry_after_seconds(retry_after))
            if http_status >= 400:
                status_det = None
                if isinstance(raw, dict):
                    status_det = raw.get("status_det") or raw.get("status")
                raise AttemptError("HTTP %d" % http_status,
                                   status_det=status_det or ("HTTP_%d" % http_status),
                                   response=raw, http_status=http_status,
                                   retry_after=_retry_after_seconds(retry_after))
            if not isinstance(raw, dict):
                raise AttemptError("response envelope is not an object",
                                   status_det="INVALID_RESPONSE", response=raw,
                                   http_status=http_status)
            return raw
    except AttemptError:
        raise
    except asyncio.CancelledError:
        # Cancellation is ambiguous: the server may already have accepted the
        # request.  The runner persists UNKNOWN and never retries it.
        raise
    except Exception as exc:
        raise AttemptError("network/transport error: %s" % type(exc).__name__,
                           status_det="NETWORK_ERROR", cause=exc)


def _decode_envelope(client: Any, raw: Any, cipher: Any) -> Any:
    """Decode only a response envelope; never decode or log our request."""
    if not isinstance(raw, dict) or raw.get("data_enc") is None:
        return raw
    if int(client.API_VERSION) == 5:
        return cipher.decrypt_v5(raw["data_enc"], key=client.key)
    return cipher.decrypt(raw["data_enc"], key=client.key)


def _safe_response(raw: Any) -> Any:
    """Remove encrypted/auth fields before attaching an error to a verdict."""
    if not isinstance(raw, dict):
        return raw
    return {k: v for k, v in raw.items() if k not in ("data_enc", "auth", "tmp_session", "sign")}


async def request_once(client: Any, method: str, input: Dict[str, Any],
                       on_request_sent: Optional[Callable[[], Any]] = None) -> Any:
    """Build darkob's API-v6 envelope and execute exactly one send attempt.

    This mirrors darkob 1.20's Request.request envelope, but replaces its
    error-swallowing/retrying _http_request with post_single.  A missing
    connection or failed discovery is a pre-send failure, not an ambiguous
    network failure after a POST.
    """
    from darkob.client.core.cipher import Cipher

    connection = getattr(client, "connection", None)
    if connection is None:
        raise AttemptError("client is not connected; no send request dispatched",
                           status_det="NO_CONNECTION", before_send=True)
    if not getattr(connection, "api_url", None):
        # Discovery is a separate GET with a one-attempt budget.  It is not a
        # send retry and no sendMessage POST occurs before this succeeds.
        try:
            await connection.get_dcs(max_retries=1)
        except Exception as exc:
            raise AttemptError("API discovery failed before send: %s" % type(exc).__name__,
                               status_det="NO_CONNECTION", cause=exc, before_send=True)
        if not getattr(connection, "api_url", None):
            raise AttemptError("API discovery returned no endpoint; no send request dispatched",
                               status_det="NO_CONNECTION", before_send=True)
    if not getattr(client, "auth", None):
        raise AttemptError("session auth is not ready; no send request dispatched",
                           status_det="AUTH_NOT_READY", before_send=True)
    try:
        if client.key is None:
            if int(client.API_VERSION) == 5:
                client.key = Cipher.secret_v5(client.auth)
            else:
                client.key = Cipher.passphrase(client.auth)
        if int(client.API_VERSION) != 5 and getattr(client, "decode_auth", None) is None:
            client.decode_auth = Cipher.decode_auth(client.auth)
        if int(client.API_VERSION) != 5 and getattr(client, "import_key", None) is None:
            private_key = getattr(client, "private_key", None)
            if private_key:
                from Crypto.PublicKey import RSA
                from Crypto.Signature import pkcs1_15
                client.import_key = pkcs1_15.new(RSA.import_key(private_key.encode()))
    except Exception as exc:
        raise AttemptError("could not prepare client keys: %s" % type(exc).__name__,
                           status_det="AUTH_NOT_READY", cause=exc, before_send=True)

    envelope = {"api_version": str(client.API_VERSION)}
    if int(client.API_VERSION) == 5:
        envelope["auth"] = client.auth
    else:
        envelope["auth"] = client.decode_auth
    plain = {"method": method, "input": input or {}, "client": client.DEFAULT_PLATFORM.copy()}
    try:
        if int(client.API_VERSION) == 5:
            envelope["data_enc"] = Cipher.encrypt_v5(plain, key=client.key)
        else:
            if client.import_key is None:
                raise AttemptError("client signing key is not ready", status_det="AUTH_NOT_READY",
                                   before_send=True)
            envelope["data_enc"] = Cipher.encrypt(plain, key=client.key)
            envelope["sign"] = Cipher.sign(client.import_key, envelope["data_enc"])
    except AttemptError:
        raise
    except Exception as exc:
        raise AttemptError("could not encode request: %s" % type(exc).__name__,
                           status_det="ENCRYPTION_ERROR", cause=exc, before_send=True)

    try:
        raw = await post_single(connection, envelope, proxy=getattr(client, "proxy", None),
                                on_request_sent=on_request_sent)
    except AttemptError as exc:
        # HTTP error responses can also carry an encrypted protocol receipt.
        # Decode that evidence before classification, while retaining only a
        # safe response shape if decoding fails.
        if isinstance(exc.response, dict) and exc.response.get("data_enc") is not None:
            try:
                decoded = _decode_envelope(client, exc.response, Cipher)
                exc.response = decoded
                exc.rate_limit_scope = _response_rate_scope(decoded)
                if decoded.get("status_det"):
                    exc.status_det = exc.status = str(decoded["status_det"])
                elif decoded.get("status"):
                    exc.status_det = exc.status = str(decoded["status"])
            except Exception as decode_exc:
                exc.response = _safe_response(exc.response)
                exc.cause = decode_exc
        elif isinstance(exc.response, dict):
            exc.response = _safe_response(exc.response)
        raise

    try:
        result = _decode_envelope(client, raw, Cipher)
    except Exception as exc:
        raise AttemptError("could not decode response", status_det="DECRYPT_ERROR",
                           response=_safe_response(raw), cause=exc)
    if not isinstance(result, dict):
        raise AttemptError("decoded response is not an object", status_det="INVALID_RESPONSE",
                           response=result)
    status = result.get("status")
    status_det = result.get("status_det")
    if status == "OK" and status_det == "OK":
        data = result.get("data")
        if data is None:
            return {}
        return data
    # Keep the complete safe response shape on the exception so a message id
    # accompanying TOO_REQUESTS/SERVER_ERROR is not lost.
    raise AttemptError("server returned %s" % (status_det or status or "UNKNOWN"),
                       status_det=status_det or status or "UNKNOWN", response=_safe_response(result))


class SingleAttemptClient:
    """Delegate the normal darkob API while exposing the audited send method."""

    def __init__(self, client: Any):
        self._client = client
        # This marker lets the runner distinguish the real wrapper from a
        # controlled fake and prevents an accidental high-level fallback.
        self.xart_single_attempt = True

    @property
    def connection(self) -> Any:
        return getattr(self._client, "connection", None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    async def xart_request_once(self, method: str, input: Dict[str, Any],
                                on_request_sent: Optional[Callable[[], Any]] = None) -> Any:
        # A fake may provide its own deterministic single-attempt implementation;
        # production darkob uses the real envelope/transport above.
        custom = getattr(self._client, "xart_request_once", None)
        if callable(custom):
            return await custom(method=method, input=input, on_request_sent=on_request_sent)
        return await request_once(self._client, method, input, on_request_sent=on_request_sent)
