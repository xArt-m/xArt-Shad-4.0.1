"""Stable contact/conversation matching and evidence-based Smart History."""
from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, Iterable, Optional

from ..util import fmt_phone, g, last_ts, norm_digits
from .constants import (
    CONSENT_DENIED,
    CONSENT_GRANTED,
    CONSENT_OPTED_OUT,
    CONSENT_UNKNOWN,
    DELIVERY_CONFIRMED_SENT,
    DELIVERY_UNKNOWN,
)
from .repository import DeliveryRepository
from .schema import now_iso


def _mapping(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    for name in ("to_clean_dict", "to_dict", "original_data"):
        try:
            attr = getattr(value, name)
            result = attr() if callable(attr) else attr
            if isinstance(result, dict):
                return result
        except Exception:
            pass
    return {}


def _nested(value: Any, *path: str) -> Any:
    cur = value
    for part in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _message_id(message: Dict[str, Any]) -> str:
    for key in ("message_id", "msg_id", "id"):
        value = message.get(key)
        if value not in (None, "", 0, "0"):
            return str(value)
    return ""


def _sender_guid(message: Dict[str, Any]) -> str:
    # object_guid/user_guid at the message root can identify the peer/chat;
    # they are not proof of the author.  Only explicit author/sender fields are
    # accepted as outgoing identity evidence.
    for key in ("author_object_guid", "sender_guid", "from_guid", "sender_id",
                "from_id", "author_id", "author_guid"):
        value = message.get(key)
        if value:
            return str(value)
    for path in (("sender", "user_guid"), ("sender", "sender_guid"), ("sender", "sender_id"),
                 ("from", "user_guid"), ("from", "from_guid"), ("from", "sender_id"),
                 ("author", "user_guid"), ("author", "object_guid"), ("author", "author_guid")):
        value = _nested(message, *path)
        if value:
            return str(value)
    return ""


def slim_user(user: Any) -> Dict[str, Any]:
    avatar = g(user, "avatar_thumbnail", None)
    return {
        "guid": str(g(user, "user_guid", "") or g(user, "guid", "") or ""),
        "first_name": str(g(user, "first_name", "") or ""),
        "last_name": str(g(user, "last_name", "") or ""),
        "username": str(g(user, "username", "") or ""),
        "phone": fmt_phone(g(user, "phone", "")),
        "verified": bool(g(user, "is_verified", False) or g(user, "verified", False)),
        "deleted": bool(g(user, "is_deleted", False) or g(user, "deleted", False)),
        "last_online": last_ts(user),
        "avatar": avatar if isinstance(avatar, str) and 0 < len(avatar) < 8000 else "",
    }


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class ContactIntelligence:
    def __init__(self, repository: DeliveryRepository):
        self.repo = repository
        self.db = repository.db

    def sync_users(self, account: str, users: Iterable[Any], my_guid: str = "") -> list[Dict[str, Any]]:
        result = []
        for raw in users:
            user = slim_user(raw)
            if not user["guid"] or user["guid"] == my_guid:
                continue
            self.repo.ensure_contact(account, user)
            result.append(user)
        return result

    def ingest_chats(self, account: str, chats: Iterable[Any]) -> list[Dict[str, Any]]:
        reviewed = []
        for raw in chats:
            chat = _mapping(raw)
            if not chat:
                continue
            conversation_id = str(chat.get("conversation_id") or chat.get("chat_id") or chat.get("id") or "")
            peer_guid = str(chat.get("peer_guid") or chat.get("object_guid") or chat.get("user_guid") or "")
            if not peer_guid:
                peer = chat.get("peer") if isinstance(chat.get("peer"), dict) else {}
                peer_guid = str(peer.get("object_guid") or peer.get("user_guid") or "")
            if not conversation_id or not peer_guid:
                # A username/phone-only match is not enough to create a stable
                # conversation link; leave it UNKNOWN for explicit review.
                reviewed.append({"match_status": "UNKNOWN", "peer_guid": peer_guid,
                                 "conversation_id": conversation_id, "evidence": "stable ids missing"})
                continue
            existing = self.db.get("conversations", {"account": account, "conversation_id": conversation_id})
            if existing and existing["peer_guid"] != peer_guid:
                reviewed.append({"match_status": "UNKNOWN", "peer_guid": peer_guid,
                                 "conversation_id": conversation_id,
                                 "evidence": "conversation peer changed; original mapping preserved"})
                continue
            self.repo.ensure_conversation(account, peer_guid, conversation_id,
                                          str(chat.get("type") or chat.get("kind") or ""),
                                          str(chat.get("last_message_id") or ""))
            contact = self.db.get("contacts", {"account": account, "guid": peer_guid})
            if contact:
                self.db.execute("UPDATE contacts SET reviewed_at=?,updated_at=? WHERE account=? AND guid=?",
                                (now_iso(), now_iso(), account, peer_guid))
                reviewed.append({"match_status": "CONFIRMED", "peer_guid": peer_guid,
                                 "conversation_id": conversation_id,
                                 "evidence": "stable user_guid and conversation_id"})
            else:
                reviewed.append({"match_status": "UNKNOWN", "peer_guid": peer_guid,
                                 "conversation_id": conversation_id,
                                 "evidence": "conversation has no matching contact guid"})
        return reviewed

    def ingest_messages(self, account: str, conversation_id: str, peer_guid: str,
                        messages: Iterable[Any]) -> int:
        count = 0
        ts = now_iso()
        with self.db.transaction():
            conversation = self.db.get("conversations", {"account": account, "conversation_id": conversation_id})
            if conversation and conversation["peer_guid"] != peer_guid:
                # Never attach another peer's history to this contact.
                return 0
            for raw in messages:
                message = _mapping(raw)
                if not message:
                    continue
                message_id = _message_id(message)
                if not message_id:
                    continue
                # object_guid/chat_guid identifies the conversation peer in
                # message history.  It is not an author identifier, but an
                # explicitly different value must not be attached here.
                message_peer = str(message.get("peer_guid") or message.get("object_guid")
                                   or message.get("chat_guid") or "")
                message_conversation = str(message.get("conversation_id") or message.get("chat_id") or "")
                if message_peer and message_peer not in {peer_guid, conversation_id}:
                    continue
                if message_conversation and message_conversation not in {peer_guid, conversation_id}:
                    continue
                body = str(message.get("text") or message.get("caption") or "")
                request_id = str(message.get("rnd") or message.get("request_id") or "")
                sender_guid = _sender_guid(message)
                body_hash = text_hash(body)
                existing = self.db.get("conversation_messages", {
                    "account": account, "conversation_id": conversation_id, "message_id": message_id})
                if existing is not None:
                    conflict = existing["status"] not in ("", "ACTIVE")
                    conflict = conflict or bool(existing["text_hash"] and existing["text_hash"] != body_hash)
                    for field, incoming in (("sender_guid", sender_guid), ("request_id", request_id)):
                        previous = existing[field] or ""
                        if previous and incoming and previous != incoming:
                            conflict = True
                    if conflict:
                        # Preserve the original evidence and make the conflict
                        # visible; never let a later partial fetch erase it.
                        self.db.execute(
                            """UPDATE conversation_messages
                            SET status='CONFLICT',message_status='CONFLICT',updated_at=?
                            WHERE account=? AND conversation_id=? AND message_id=?""",
                            (ts, account, conversation_id, message_id))
                        count += 1
                        continue
                    self.db.execute(
                        """UPDATE conversation_messages
                        SET sender_guid=?,request_id=?,text_hash=?,message_status=?,status='ACTIVE',updated_at=?
                        WHERE account=? AND conversation_id=? AND message_id=?""",
                        (sender_guid or existing["sender_guid"] or "",
                         request_id or existing["request_id"] or "", body_hash,
                         str(message.get("status") or ""), ts, account, conversation_id, message_id))
                else:
                    self.db.execute(
                        """INSERT INTO conversation_messages
                        (account,conversation_id,peer_guid,message_id,sender_guid,request_id,text_hash,message_status,status,created_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,?,'ACTIVE',?,?)""",
                        (account, conversation_id, peer_guid, message_id, sender_guid, request_id,
                         body_hash, str(message.get("status") or ""), ts, ts))
                count += 1
            if conversation_id:
                self.repo.ensure_conversation(account, peer_guid, conversation_id)
        return count

    def preference_state(self, account: str, guid: str) -> Dict[str, Any]:
        pref = self.repo.preference(account, guid)
        if pref is None:
            return {"consent": CONSENT_UNKNOWN, "opted_out": False, "scope": "",
                    "eligible": False, "reason": "consent_unknown"}
        consent = pref["consent"]
        opted_out = bool(pref["opted_out"])
        scope = pref["scope"] or ""
        if opted_out or consent in (CONSENT_DENIED, CONSENT_OPTED_OUT):
            return {"consent": consent, "opted_out": True, "scope": scope,
                    "eligible": False, "reason": "opted_out"}
        if consent != CONSENT_GRANTED:
            return {"consent": consent, "opted_out": False, "scope": scope,
                    "eligible": False, "reason": "consent_not_granted"}
        if scope and scope not in ("own_contacts", "students", "announcements"):
            return {"consent": consent, "opted_out": False, "scope": scope,
                    "eligible": False, "reason": "out_of_scope"}
        return {"consent": consent, "opted_out": False, "scope": scope,
                "eligible": True, "reason": "eligible"}

    def review_row(self, account: str, user: Dict[str, Any]) -> Dict[str, Any]:
        row = dict(user)
        guid = row["guid"]
        pref = self.preference_state(account, guid)
        row.update(pref)
        conv = self.db.query_one(
            "SELECT * FROM conversations WHERE account=? AND peer_guid=? ORDER BY updated_at DESC LIMIT 1",
            (account, guid))
        row["conversation_id"] = conv["conversation_id"] if conv else ""
        row["match_status"] = "CONFIRMED" if conv else "UNKNOWN"
        row["last_checked"] = now_iso() if conv else ""
        if row["deleted"]:
            row["eligible"] = False
            row["reason"] = "deleted"
        return row

    def review_rows(self, account: str, users: Iterable[Dict[str, Any]]) -> list[Dict[str, Any]]:
        return [self.review_row(account, user) for user in users]

    async def fetch_history(self, client: Any, account: str, guid: str,
                            limit: int = 50) -> Dict[str, Any]:
        """Fetch real user/chat/message evidence for one explicitly reviewed contact."""
        evidence = {"user": False, "chats": False, "messages": 0, "conversation_id": ""}
        if callable(getattr(client, "get_user_info", None)):
            try:
                info = _mapping(await client.get_user_info(guid))
                user = info.get("user") if isinstance(info.get("user"), dict) else info
                if isinstance(user, dict) and (user.get("user_guid") or user.get("guid")):
                    returned_guid = str(user.get("user_guid") or user.get("guid") or "")
                    if returned_guid != guid:
                        # Never mark the requested contact reviewed using a
                        # different user's response.
                        evidence["user_error"] = "identity_mismatch"
                    else:
                        slim = slim_user(user)
                        slim["guid"] = guid
                        self.repo.ensure_contact(account, slim)
                        self.db.execute("UPDATE contacts SET reviewed_at=?,updated_at=? WHERE account=? AND guid=?",
                                        (now_iso(), now_iso(), account, guid))
                        evidence["user"] = True
                else:
                    evidence["user_error"] = "identity_missing"
            except Exception as exc:
                evidence["user_error"] = type(exc).__name__
        if callable(getattr(client, "get_chats", None)):
            try:
                result = _mapping(await client.get_chats(show_chat_guids=True))
                self.ingest_chats(account, result.get("chats", []))
                evidence["chats"] = True
            except Exception as exc:
                evidence["chats_error"] = type(exc).__name__
        conv = self.db.query_one(
            "SELECT * FROM conversations WHERE account=? AND peer_guid=? ORDER BY updated_at DESC LIMIT 1",
            (account, guid))
        if conv and callable(getattr(client, "get_chat_messages", None)):
            try:
                result = _mapping(await client.get_chat_messages(
                    conv["conversation_id"] or guid, sort="FromMax", limit=max(1, min(limit, 100))))
                count = self.ingest_messages(account, conv["conversation_id"], guid,
                                             result.get("messages", []))
                evidence["messages"] = count
                evidence["conversation_id"] = conv["conversation_id"]
            except Exception as exc:
                evidence["messages_error"] = type(exc).__name__
        return evidence

    def verify_operation(self, account: str, operation: Dict[str, Any],
                         client: Any = None) -> Dict[str, Any]:
        """Resolve UNKNOWN only with correlated, durable outgoing evidence.

        A text match, a recipient guid, or a message from another account is
        never enough.  If several different messages match, the result remains
        UNKNOWN instead of choosing the first one arbitrarily.
        """
        guid = operation["contact_guid"]
        request_id = str(operation.get("request_id") or "")
        rnd = str(operation.get("rnd") or "")
        operation_text = operation.get("text")
        if not isinstance(operation_text, str) or not operation_text:
            return {"state": DELIVERY_UNKNOWN,
                    "evidence": "operation text is missing; exact message verification is impossible"}
        expected_hash = text_hash(operation_text)
        account_row = self.db.get("accounts", {"account": account})
        own_guid = str(account_row["guid"] or "") if account_row else ""
        if not own_guid:
            return {"state": DELIVERY_UNKNOWN,
                    "evidence": "account GUID is missing; outgoing sender cannot be proven"}
        old = self.db.get("delivery_states", {
            "account": account, "contact_guid": guid,
            "campaign_hash": operation["campaign_hash"], "kind": operation["kind"]})
        attempt = None
        attempt_id = operation.get("attempt_id")
        if attempt_id is not None:
            if not isinstance(attempt_id, int) or isinstance(attempt_id, bool):
                raise ValueError("attempt_id must be an integer")
            attempt = self.db.get("message_attempts", {"attempt_id": attempt_id})
            if (attempt is None or attempt["account"] != account
                    or attempt["contact_guid"] != guid
                    or attempt["campaign_hash"] != operation["campaign_hash"]
                    or attempt["kind"] != operation["kind"]):
                raise RuntimeError("verification attempt identity does not match the operation")
            if operation.get("job_id") is not None and attempt["job_id"] != int(operation["job_id"]):
                return {"state": DELIVERY_UNKNOWN,
                        "evidence": "verification attempt job does not match the operation"}
            if (operation.get("request_id") and attempt["request_id"]
                    and str(operation["request_id"]) != str(attempt["request_id"])):
                return {"state": DELIVERY_UNKNOWN,
                        "evidence": "verification request id does not match the attempt"}
            request_id = attempt["request_id"] or request_id
        operation_message_id = (attempt["server_msg_id"] or "") if attempt is not None else str(operation.get("message_id") or "")
        if attempt is not None:
            # Do not inherit a conversation/message from a newer operation.
            conversation_id = attempt["server_conv_id"] or ""
        else:
            conversation_id = str(operation.get("conversation_id") or
                                  (old["conversation_id"] if old else "") or "")
        clauses = ["account=?", "peer_guid=?", "status='ACTIVE'"]
        params: list[Any] = [account, guid]
        if conversation_id:
            clauses.append("conversation_id=?")
            params.append(conversation_id)
        candidates = []
        if request_id or rnd or operation_message_id:
            if request_id or rnd:
                clauses_with_ids = clauses + ["(request_id=? OR request_id=?)"]
                candidates = self.db.query(
                    "SELECT * FROM conversation_messages WHERE " + " AND ".join(clauses_with_ids) +
                    " ORDER BY created_at DESC LIMIT 50", tuple(params + [request_id, rnd]))
            if operation_message_id:
                candidates += list(self.db.query(
                    "SELECT * FROM conversation_messages WHERE " + " AND ".join(clauses + ["message_id=?"]),
                    tuple(params + [str(operation_message_id)])))
        # De-duplicate rows selected by both rnd and message-id queries.
        unique = {(r["conversation_id"], r["message_id"]): r for r in candidates}
        matches = []
        for row in unique.values():
            if row["text_hash"] != expected_hash or not row["message_id"]:
                continue
            if row["sender_guid"] != own_guid:
                continue
            request_match = ((request_id and row["request_id"] == request_id) or
                             (rnd and row["request_id"] == rnd))
            message_match = bool(operation_message_id and
                                 row["message_id"] == str(operation_message_id))
            if request_match or message_match:
                matches.append(row)
        if matches:
            conversations = {r["conversation_id"] for r in matches}
            message_ids = {r["message_id"] for r in matches}
            if len(conversations) == 1 and len(message_ids) == 1:
                row = matches[0]
                return {"state": DELIVERY_CONFIRMED_SENT, "message_id": row["message_id"],
                        "conversation_id": row["conversation_id"], "request_id": request_id or rnd,
                        "evidence": "stable conversation + outgoing sender + request/message id + exact text hash"}
            return {"state": DELIVERY_UNKNOWN,
                    "evidence": "multiple conversations/message ids match; manual verification required"}
        return {"state": DELIVERY_UNKNOWN,
                "evidence": "no correlated outgoing request/receipt evidence found; manual verification required"}
