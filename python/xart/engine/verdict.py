"""Evidence-based send-result detection (Section 2).

No exception is silently converted into "not sent".  A verdict is based on a
server receipt/message id, an explicit protocol rejection, or an explicit
rate-limit signal.  Everything else remains UNKNOWN.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Optional

from ..util import redact
from .constants import (
    DELIVERY_CONFIRMED_FAILED,
    DELIVERY_CONFIRMED_SENT,
    DELIVERY_RATE_LIMITED,
    DELIVERY_UNKNOWN,
)

_SENSITIVE_KEYS = {
    "client", "auth", "private_key", "privatekey", "session", "string_session",
    "password", "passcode", "code", "token", "access_token", "refresh_token",
    "secret", "key", "data_enc", "sign", "signature", "request_headers",
    "session_key", "decode_auth", "import_key", "api_key", "encryption_key",
    "signing_key", "credentials", "cookie", "request", "request_envelope",
}


def _norm_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


_SENSITIVE_KEY_NORMS = {_norm_key(key) for key in _SENSITIVE_KEYS}


def _is_sensitive_key(key: Any) -> bool:
    return _norm_key(key) in _SENSITIVE_KEY_NORMS
_MESSAGE_ID_KEYS = {
    "message_id", "msg_id", "messageid", "server_message_id", "sent_message_id",
    "message_guid",
}
_CONVERSATION_ID_KEYS = {
    "conversation_id", "conv_id", "chat_id", "chat_guid", "conversationid",
}
_REQUEST_ID_KEYS = {"rnd", "request_id", "idempotency_key", "operation_id"}
_RATE_STATUSES = {"TOO_REQUESTS", "TOO_MANY_REQUESTS", "RATE_LIMIT", "RATE_LIMITED", "FLOOD_WAIT", "429"}
_AUTH_STATUSES = {"INVALID_AUTH", "INVALID_ACCESS", "AUTH_ERROR", "UNAUTHORIZED", "SESSION_EXPIRED"}
_NETWORK_STATUSES = {
    "NO_CONNECTION", "NETWORK_ERROR", "SERVER_ERROR", "INTERNAL_PROBLEM",
    "CONNECTION_ERROR", "TIMEOUT", "INVALID_TIMEOUT", "DISCONNECTED",
}
# These are explicit protocol rejections, not generic HTTP/transport errors.
# Authentication and server/transport errors intentionally are not in this set.
_REJECTION_STATUSES = {
    "INVALID_INPUT", "INVALID_CHAT_INPUT", "INVALID_USERNAME", "NOT_REGISTERED",
    "MESSAGE_TOO_LONG", "VALIDATION_ERROR", "INVALID_ARGUMENT", "BAD_REQUEST",
    "CODE_IS_EXPIRED", "CODE_IS_USED", "USERNAME_EXIST",
}


def _status_text(error: Optional[BaseException]) -> str:
    if error is None:
        return ""
    values = []
    for name in ("status_det", "status", "custom_status", "dev_message"):
        try:
            value = getattr(error, name, None)
        except Exception:
            value = None
        if value is not None:
            values.append(str(value))
    values.append(type(error).__name__)
    try:
        values.append(str(error))
    except Exception:
        pass
    return " ".join(values)


def classify_error(error: BaseException) -> str:
    """Return rate_limit/auth/network/invalid_input/server/unknown.

    This is only a classifier for the next step; it never directly turns a
    transport exception into a definitive send failure.
    """
    text = _status_text(error).lower()
    name = type(error).__name__.lower()
    if any(x in text for x in ("toorequests", "too_requests", "too many requests", "rate limit", "rate_limit", "floodwait", "flood_wait", "429")):
        return "rate_limit"
    if any(x in text for x in ("invalid_auth", "invalidaccess", "invalid_access", "autherror", "unauthorized", "session_expired")):
        return "auth"
    if name in {"networkerror", "connectionerror", "timeouterror", "asyncio.timeouterror"} or any(
        x in text for x in ("no_connection", "network_error", "server_error", "internal_problem", "connection reset", "broken pipe", "timed out", "timeout")
    ):
        return "network"
    if any(x in text for x in tuple(s.lower() for s in _REJECTION_STATUSES)) or name in {
        "invalidinput", "invalidchatinput", "invalidusername", "notregistered", "messagetoolong", "validationerror"
    }:
        return "invalid_input"
    if any(x in text for x in ("server_error", "internal_problem")):
        return "server"
    return "unknown"


def _clean_mapping(value: Any) -> Any:
    """Return only response-shaped data, never client/session objects."""
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            key = str(k)
            if _is_sensitive_key(key):
                continue
            out[key] = _clean_mapping(v)
        return out
    if isinstance(value, (list, tuple, set)):
        return [_clean_mapping(v) for v in value]
    # darkob Data/Event objects expose their payload without requiring us to
    # serialize the client object stored on Event.
    for method in ("to_clean_dict", "to_dict", "original_data"):
        try:
            attr = getattr(value, method)
            candidate = attr() if callable(attr) else attr
        except Exception:
            continue
        if candidate is not value and isinstance(candidate, (dict, list, tuple)):
            return _clean_mapping(candidate)
    return None


def _response_shaped(value: Any) -> bool:
    """Distinguish a server result from a request/envelope object.

    darkob exceptions may carry the original request in ``request``.  That
    object contains the very text/rnd we are classifying and is not evidence
    that the server returned a receipt or rejection.
    """
    if not isinstance(value, dict):
        return isinstance(value, (list, tuple))
    keys = {_norm_key(key) for key in value}
    if "method" in keys and "input" in keys:
        return False
    markers = {"status", "statusdet", "messageid", "msgid", "messages",
               "data", "success", "accepted", "ok", "requestid",
               "rnd", "idempotencykey", "operationid"}
    return bool(keys & markers)


def _error_payload(error: BaseException) -> Any:
    """Extract response data attached to an exception, not its credentials."""
    for name in ("response", "result", "data"):
        try:
            value = getattr(error, name, None)
        except Exception:
            value = None
        cleaned = _clean_mapping(value)
        if cleaned is not None and _response_shaped(cleaned):
            return cleaned
    # Some exceptions retain the original server result in ``request``.  Do
    # not accept a request envelope here: it would invent correlation evidence.
    try:
        value = getattr(error, "request", None)
        cleaned = _clean_mapping(value)
        if cleaned is not None and _response_shaped(cleaned):
            return cleaned
    except Exception:
        pass
    # Some RequestError implementations put the server result in args[0].
    try:
        args = getattr(error, "args", ())
        if args:
            cleaned = _clean_mapping(args[0])
            if cleaned is not None and _response_shaped(cleaned):
                return cleaned
    except Exception:
        pass
    return None


def _error_rejection(error: BaseException, error_data: Any) -> Optional[str]:
    """Read explicit protocol rejection fields retained by darkob errors."""
    rejection = _explicit_rejection(error_data)
    if rejection:
        return rejection
    for name in ("status_det", "status", "custom_status"):
        try:
            value = getattr(error, name, None)
        except Exception:
            value = None
        if value is not None:
            normalized = str(value).replace("-", "_").upper()
            if normalized in _REJECTION_STATUSES:
                return normalized
    class_rejections = {
        "InvalidInput": "INVALID_INPUT", "InvalidChatInput": "INVALID_CHAT_INPUT",
        "InvalidUsername": "INVALID_USERNAME", "NotRegistered": "NOT_REGISTERED",
        "MessageTooLong": "MESSAGE_TOO_LONG", "ValidationError": "VALIDATION_ERROR",
    }
    return class_rejections.get(type(error).__name__)


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for k, v in value.items():
            if _is_sensitive_key(k):
                continue
            yield from _walk(v)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _walk(item)


def _id_text(value: Any) -> Optional[str]:
    """Accept only scalar, non-empty server identifiers.

    Nested objects and booleans are not identifiers; stringifying them could
    otherwise turn a malicious payload into apparently correlated evidence.
    """
    if value is None or isinstance(value, (bool, dict, list, tuple, set)):
        return None
    if not isinstance(value, (str, int)):
        return None
    text = str(value)
    if not text.strip() or text == "0":
        return None
    return text


def _values(data: Any, keys: set[str]) -> list[Any]:
    found = []
    if data is None:
        return found
    normalized_keys = {_norm_key(key) for key in keys}
    for obj in _walk(data):
        for key, value in obj.items():
            if _is_sensitive_key(key):
                continue
            if _norm_key(key) in normalized_keys:
                identifier = _id_text(value)
                if identifier is not None:
                    found.append(identifier)
    return found


def _message_from_object(obj: dict) -> Optional[Any]:
    message_keys = {_norm_key(key) for key in _MESSAGE_ID_KEYS}
    for key, value in obj.items():
        if _norm_key(key) in message_keys:
            identifier = _id_text(value)
            if identifier is not None:
                return identifier
    return None


def _extract_receipt(data: Any) -> dict:
    """Extract strong, internally consistent receipt evidence.

    ``recipient_guid`` and ``conversation_id`` are deliberately separate:
    Shad can return a chat id that is not the contact's user guid.  Conflicting
    message ids or recipient ids make the payload ambiguous instead of letting
    the first value win.
    """
    result = {"message_id": None, "conversation_id": None, "recipient_guid": None,
              "request_id": None, "request_ids": [], "ambiguous": False}
    if data is None:
        return result
    objects = list(_walk(data))
    message_ids = [str(v) for v in _values(data, _MESSAGE_ID_KEYS)]
    recipient_ids = []
    for obj in objects:
        obj_keys = {_norm_key(key) for key in obj}
        looks_message = bool(obj_keys & {
            "text", "message", "messageid", "rnd", "requestid",
            "idempotencykey", "operationid", "objectguid", "peerguid"})
        if not looks_message:
            continue
        for key, value in obj.items():
            if _is_sensitive_key(key):
                continue
            if _norm_key(key) in {"objectguid", "peerguid"}:
                identifier = _id_text(value)
                if identifier is not None:
                    recipient_ids.append(identifier)
        # A generic user/chat `guid` or `id` is not a message receipt.  Only
        # explicit message-id fields above are accepted; otherwise a response
        # containing just a user guid and text could be falsely confirmed.
    if message_ids:
        if len(set(message_ids)) > 1:
            result["ambiguous"] = True
        else:
            result["message_id"] = message_ids[0]
    if recipient_ids:
        if len(set(recipient_ids)) > 1:
            result["ambiguous"] = True
        else:
            result["recipient_guid"] = recipient_ids[0]
    conv = [str(v) for v in _values(data, _CONVERSATION_ID_KEYS)]
    if conv:
        if len(set(conv)) > 1:
            result["ambiguous"] = True
        else:
            result["conversation_id"] = conv[0]
    # Do not store a recipient guid in conversation_id: they are different
    # identifiers in Shad.  The recipient is matched above and the contact guid
    # remains available in the operation identity.
    req = [str(v) for v in _values(data, _REQUEST_ID_KEYS)]
    if req:
        result["request_ids"] = req
        result["request_id"] = req[0]
    return result


def _receipt_correlation(receipt: dict, request_id: Optional[str],
                         expected_rnd: Optional[str], expected_contact_guid: Optional[str]) -> Optional[bool]:
    """Return True for a positive match, False for conflict, None if absent.

    A response with no usable identifiers is not positive correlation.  This
    distinction matters: copying the expected request id into an empty receipt
    would otherwise make an unrelated/truncated response look verified.
    """
    if receipt.get("ambiguous"):
        return False
    returned_requests = list(receipt.get("request_ids") or [])
    if not returned_requests and receipt.get("request_id") not in (None, ""):
        returned_requests = [receipt["request_id"]]
    allowed = {str(v) for v in (request_id, expected_rnd) if v not in (None, "")}
    matched = False
    if returned_requests:
        # If expected ids are unavailable, a returned request id cannot be
        # validated.  If several are returned, every one must belong here.
        if not allowed or any(str(value) not in allowed for value in returned_requests):
            return False
        matched = True
    recipient = receipt.get("recipient_guid")
    conversation = receipt.get("conversation_id")
    if expected_contact_guid:
        if recipient not in (None, ""):
            if str(recipient) != str(expected_contact_guid):
                return False
            matched = True
        elif conversation not in (None, ""):
            # A lone conversation id is only accepted for legacy responses where
            # it was known to be the recipient guid.  A different chat id is
            # ambiguous and must be resolved through durable history evidence.
            if str(conversation) != str(expected_contact_guid):
                return False
            matched = True
    return True if matched else None


def _receipt_matches_operation(receipt: dict, request_id: Optional[str],
                               expected_rnd: Optional[str], expected_contact_guid: Optional[str]) -> bool:
    """Compatibility wrapper: only a positive correlation is a match."""
    return _receipt_correlation(receipt, request_id, expected_rnd, expected_contact_guid) is True


def _status_values(data: Any) -> list[str]:
    values = []
    for obj in _walk(data):
        for key, value in obj.items():
            if _is_sensitive_key(key):
                continue
            if _norm_key(key) in {"status", "statusdet", "accepted", "success", "ok"} and value is not None:
                values.append(str(value).upper())
    return values


def _explicit_rejection(data: Any) -> Optional[str]:
    for value in _status_values(data):
        normalized = value.replace("-", "_").upper()
        if normalized in _REJECTION_STATUSES:
            return normalized
    return None


def _rate_lift_from_data(data: Any, text: str, now: int) -> Optional[int]:
    if data is not None:
        for obj in _walk(data):
            for key, value in obj.items():
                if _is_sensitive_key(key):
                    continue
                normalized = _norm_key(key)
                if normalized not in {"liftat", "retryafter", "retryafterseconds", "waitseconds", "floodwait"}:
                    continue
                if isinstance(value, (int, float)) and value >= 0:
                    if normalized == "liftat":
                        return int(value)
                    return now + int(value)
    return parse_lift_at(text, now)


def parse_lift_at(text: str, now: Optional[int] = None) -> Optional[int]:
    """Parse only an explicitly stated lift time; never invent a duration."""
    now = now or int(time.time())
    low = (text or "").lower()
    m = re.search(r"floodwait\((\d+)\)", low)
    if m:
        return now + int(m.group(1))
    m = re.search(r"(?:retry|try again|wait|wait for)\s*(?:in\s*)?(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|min|h|hours?)\b", low)
    if m:
        value = float(m.group(1))
        unit = m.group(2)
        multiplier = 1 if unit.startswith(("s", "sec")) else 60 if unit.startswith(("m", "min")) else 3600
        return now + int(value * multiplier)
    # A bare epoch value explicitly labelled as such is also safe.
    m = re.search(r"(?:lift_at|until|reset at)\s*[:=]\s*(\d{10,13})", low)
    if m:
        value = int(m.group(1))
        return value // 1000 if value > 10_000_000_000 else value
    return None


@dataclass
class DeliveryVerdict:
    state: str
    message_id: Optional[str] = None
    conversation_id: Optional[str] = None
    request_id: Optional[str] = None
    error_code: Optional[str] = None
    error_text: str = ""
    evidence: str = ""
    lift_at: Optional[int] = None
    is_final: bool = False
    retry_recommended: bool = False
    rate_limited: bool = False

    @property
    def is_sent(self) -> bool:
        return self.state == DELIVERY_CONFIRMED_SENT

    @property
    def is_failed(self) -> bool:
        return self.state == DELIVERY_CONFIRMED_FAILED

    @property
    def is_unknown(self) -> bool:
        return self.state == DELIVERY_UNKNOWN

    @property
    def is_rate_limited(self) -> bool:
        return self.state == DELIVERY_RATE_LIMITED

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "message_id": self.message_id,
            "conversation_id": self.conversation_id,
            "request_id": self.request_id,
            "error_code": self.error_code,
            "error_text": self.error_text,
            "evidence": self.evidence,
            "lift_at": self.lift_at,
            "is_final": self.is_final,
            "retry_recommended": self.retry_recommended,
            "rate_limited": self.rate_limited,
        }


def _error_text(error: BaseException) -> str:
    # dev_message is usually the useful server/client text.  Never return a
    # whole exception repr that could contain session/auth material.
    value = getattr(error, "dev_message", None)
    if not value:
        value = str(error)
    return redact(value, 240)


def classify_send_attempt(returned: Any = None, error: Optional[BaseException] = None,
                          now: Optional[int] = None, request_id: Optional[str] = None,
                          expected_rnd: Optional[str] = None,
                          expected_contact_guid: Optional[str] = None) -> DeliveryVerdict:
    """Classify one actual darkob call without assuming acceptance or failure."""
    now = now or int(time.time())
    returned_data = _clean_mapping(returned)
    returned_receipt = _extract_receipt(returned_data)
    returned_correlation = _receipt_correlation(
        returned_receipt, request_id, expected_rnd, expected_contact_guid)
    returned_matches = returned_correlation is True
    receipt_mismatch = bool(returned_receipt["message_id"] and not returned_matches)

    if returned_receipt["ambiguous"]:
        return DeliveryVerdict(
            state=DELIVERY_UNKNOWN,
            request_id=request_id,
            error_code="RECEIPT_AMBIGUOUS",
            evidence="response contains conflicting receipt identifiers",
            is_final=False,
            retry_recommended=False,
        )

    # A valid, correlated message id is positive evidence even if a later
    # response/transport error occurred.  This covers accepted-then-disconnected.
    if returned_receipt["message_id"] and returned_matches:
        return DeliveryVerdict(
            state=DELIVERY_CONFIRMED_SENT,
            message_id=returned_receipt["message_id"],
            conversation_id=returned_receipt["conversation_id"],
            request_id=returned_receipt["request_id"] or request_id,
            evidence="correlated server response contains a message id",
            is_final=True,
        )

    if returned_receipt["message_id"] and not returned_matches:
        return DeliveryVerdict(
            state=DELIVERY_UNKNOWN,
            request_id=request_id,
            error_code="RECEIPT_MISMATCH" if returned_correlation is False else "RECEIPT_UNCORRELATED",
            evidence="response receipt does not correlate with this operation",
            is_final=False,
            retry_recommended=False,
        )

    # A rejection for a different request is not a rejection of this attempt.
    # Contradictory identifiers always win over a protocol label.  If the
    # identifiers are merely absent, however, an explicit protocol rejection
    # remains useful and distinguishable from a transport/acceptance ambiguity.
    if returned_correlation is False:
        rejection = _explicit_rejection(returned_data)
        return DeliveryVerdict(
            state=DELIVERY_UNKNOWN,
            request_id=request_id,
            error_code="REJECTION_UNCORRELATED" if rejection else "RECEIPT_MISMATCH",
            evidence="response rejection or receipt does not correlate with this operation",
            is_final=False,
            retry_recommended=False,
        )

    rejection = _explicit_rejection(returned_data)
    if rejection:
        return DeliveryVerdict(
            state=DELIVERY_CONFIRMED_FAILED,
            request_id=request_id,
            error_code=rejection,
            evidence="explicit server protocol rejection: " + rejection,
            is_final=True,
        )

    if error is None:
        # An OK status without a correlated message id is not a receipt.  Keep
        # it unknown, because the response may be truncated or for another call.
        return DeliveryVerdict(
            state=DELIVERY_UNKNOWN,
            request_id=request_id,
            evidence=("receipt does not match this operation" if receipt_mismatch
                      else "response has no verifiable correlated message id/receipt"),
            is_final=False,
            retry_recommended=False,
        )

    error_data = _error_payload(error)
    error_receipt = _extract_receipt(error_data)
    error_correlation = _receipt_correlation(
        error_receipt, request_id, expected_rnd, expected_contact_guid)
    error_matches = error_correlation is True
    if error_receipt["message_id"] and error_matches:
        kind = classify_error(error)
        return DeliveryVerdict(
            state=DELIVERY_CONFIRMED_SENT,
            message_id=error_receipt["message_id"],
            conversation_id=error_receipt["conversation_id"],
            request_id=error_receipt["request_id"] or request_id,
            error_code=type(error).__name__,
            error_text=_error_text(error),
            evidence="correlated message id found in error response; acceptance is proven",
            rate_limited=(kind == "rate_limit"),
            is_final=True,
        )

    if (error_receipt["ambiguous"] or error_correlation is False
            or (error_receipt["message_id"] and not error_matches)):
        # An error payload can contain a receipt for another operation.  It is
        # never safe to discard that ambiguity and turn the same payload into
        # a definitive rejection or a retryable rate-limit verdict.
        return DeliveryVerdict(
            state=DELIVERY_UNKNOWN,
            request_id=request_id,
            error_code=("RECEIPT_AMBIGUOUS" if error_receipt["ambiguous"] or error_correlation is False
                        else "RECEIPT_UNCORRELATED"),
            error_text=_error_text(error),
            evidence="response contains ambiguous or uncorrelated receipt evidence",
            is_final=False,
            retry_recommended=False,
        )

    if getattr(error, "before_send", False):
        # This flag is set only by the transport after it can prove that no
        # HTTP POST was dispatched (validation, encoding, discovery or no
        # connection).  It is not inferred from an arbitrary exception.
        error_code = getattr(error, "status_det", None) or type(error).__name__
        return DeliveryVerdict(
            state=DELIVERY_CONFIRMED_FAILED,
            request_id=request_id,
            error_code=str(error_code),
            error_text=_error_text(error),
            evidence="transport proved that no HTTP send request was dispatched",
            is_final=True,
        )

    kind = classify_error(error)
    error_code = getattr(error, "status_det", None) or getattr(error, "status", None) or type(error).__name__
    text = _status_text(error)
    if kind == "rate_limit":
        lift_at = _rate_lift_from_data(error_data, text, now)
        retry_after = getattr(error, "retry_after", None)
        if lift_at is None and retry_after is not None:
            try:
                lift_at = now + max(0, int(float(retry_after)))
            except (TypeError, ValueError, OverflowError):
                pass
        return DeliveryVerdict(
            state=DELIVERY_RATE_LIMITED,
            request_id=request_id,
            error_code=str(error_code),
            error_text=_error_text(error),
            evidence="explicit rate-limit signal; explicit recovery evidence is required before retry",
            lift_at=lift_at,
            is_final=False,
            retry_recommended=False,
            rate_limited=True,
        )
    rejection = _error_rejection(error, error_data)
    if rejection is None and str(error_code).replace("-", "_").upper() in _REJECTION_STATUSES:
        rejection = str(error_code).replace("-", "_").upper()
    if rejection:
        return DeliveryVerdict(
            state=DELIVERY_CONFIRMED_FAILED,
            request_id=request_id,
            error_code=str(rejection),
            error_text=_error_text(error),
            evidence="explicit protocol rejection: " + str(rejection),
            is_final=True,
        )
    # Auth, network, server and unknown exceptions all remain UNKNOWN unless a
    # strong receipt or an explicit non-auth protocol rejection was present.
    return DeliveryVerdict(
        state=DELIVERY_UNKNOWN,
        request_id=request_id,
        error_code=str(error_code),
        error_text=_error_text(error),
        evidence="transport/auth/server error does not prove non-acceptance",
        is_final=False,
        retry_recommended=False,
    )
