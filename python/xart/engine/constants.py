"""
Engine-wide constants and the canonical status enums.

These values are the single source of truth for every state machine in the
delivery engine.  They are persisted as plain strings inside the SQLite
database so that the stored data is self-describing and debuggable.
"""
from __future__ import annotations

# ---- Delivery result states (Section 2) -----------------------------------
# A send attempt can only ever resolve into exactly one of these four.
DELIVERY_CONFIRMED_SENT = "CONFIRMED_SENT"      # proven accepted by server
DELIVERY_CONFIRMED_FAILED = "CONFIRMED_FAILED"  # proven rejected / never accepted
DELIVERY_UNKNOWN = "UNKNOWN"                    # ambiguous: evidence insufficient
DELIVERY_RATE_LIMITED = "RATE_LIMITED"          # rate-limit hit, NOT equivalent to FAILED

DELIVERY_STATES = (
    DELIVERY_CONFIRMED_SENT,
    DELIVERY_CONFIRMED_FAILED,
    DELIVERY_UNKNOWN,
    DELIVERY_RATE_LIMITED,
)

# ---- Queue item status ----------------------------------------------------
QUEUED = "QUEUED"            # ready to be processed
INFLIGHT = "INFLIGHT"        # a worker is actively attempting it
DONE = "DONE"                # resolved; see delivery_state for the verdict
SKIPPED = "SKIPPED"          # excluded / not eligible (never enters sending)

# ---- Job (campaign run) status -------------------------------------------
JOB_PENDING = "PENDING"
JOB_RUNNING = "RUNNING"
JOB_STOPPING = "STOPPING"
JOB_FINISHED = "FINISHED"
JOB_STOPPED = "STOPPED"
JOB_INTERRUPTED = "INTERRUPTED"   # process died mid-run; recovered on boot

# ---- Account connection status -------------------------------------------
ACC_OK = "ok"
ACC_SAVED = "saved"          # valid session file, not currently connected
ACC_LIMITED = "limited"      # under a rate limit
ACC_ERROR = "error"          # last connection attempt failed

# ---- Message kind ---------------------------------------------------------
KIND_ANNOUNCE = "announce"   # main broadcast message
KIND_VERIFY = "verify"       # phone-confirmation message

# ---- Rate-limit scope ------------------------------------------------------
SCOPE_ACCOUNT = "account"
SCOPE_OPERATION = "operation"
SCOPE_SERVICE = "service"

# ---- Recipient consent / preference --------------------------------------
CONSENT_UNKNOWN = "unknown"
CONSENT_GRANTED = "granted"
CONSENT_DENIED = "denied"
CONSENT_OPTED_OUT = "opted_out"

# ---- Activity log levels ---------------------------------------------------
LOG_DEBUG = "DEBUG"
LOG_INFO = "INFO"
LOG_WARN = "WARN"
LOG_ERROR = "ERROR"

# ---- Schema version (Section 9 migration) ---------------------------------
SCHEMA_VERSION = 5
