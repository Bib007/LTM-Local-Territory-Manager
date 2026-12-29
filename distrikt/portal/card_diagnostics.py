"""Private HAOS card diagnostics. No request IDs, tickets, hashes or card data."""
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from threading import Lock
from time import monotonic
import json

_CODES = {
    "LTM-CARD-101": "witness-verify",
    "LTM-CARD-102": "witness-prepare",
    "LTM-CARD-103": "witness-finish",
    "LTM-CARD-201": "database-commit-returned",
    "LTM-CARD-202": "local-journal-confirmed",
    "LTM-CARD-203": "local-journal-not-confirmed",
    "LTM-CARD-204": "local-commit-outcome-unknown",
    "LTM-CARD-205": "stopped-before-database-commit",
    "LTM-CARD-301": "desktop-plan",
    "LTM-CARD-302": "desktop-preview",
    "LTM-CARD-303": "desktop-submit",
    "LTM-CARD-311": "desktop-first-account",
    "LTM-CARD-312": "desktop-card-delivery",
    "LTM-CARD-313": "desktop-first-account-expired",
    "LTM-CARD-320": "desktop-common-version-settings",
    "LTM-CARD-321": "desktop-common-portal-pointer",
    "LTM-CARD-322": "desktop-common-live-publisher",
    "LTM-CARD-323": "desktop-common-pair-preflight",
    "LTM-CARD-324": "portal-common-capability",
    "LTM-CARD-325": "portal-common-journal",
    "LTM-CARD-326": "portal-common-history",
    "LTM-CARD-327": "portal-common-witness",
    "LTM-CARD-328": "portal-common-schema",
    "LTM-CARD-329": "portal-common-watermark",
    "LTM-CARD-330": "portal-common-previous-loan",
    "LTM-CARD-331": "portal-common-peer-authorization",
    "LTM-CARD-332": "desktop-common-card-eligibility",
    "LTM-CARD-333": "desktop-common-approved-accounts",
    "LTM-CARD-334": "desktop-common-readiness-handshake",
    "LTM-CARD-335": "desktop-common-card-content",
    "LTM-CARD-336": "desktop-card-route-access",
    "LTM-CARD-337": "desktop-card-private-address",
    "LTM-CARD-338": "desktop-card-relay",
    "LTM-CARD-339": "desktop-card-peer-connection",
    "LTM-CARD-340": "desktop-common-journal-history",
    "LTM-CARD-341": "desktop-common-journal-account",
    "LTM-CARD-342": "desktop-common-journal-verification",
    "LTM-CARD-343": "desktop-common-portal-reply",
}
_RESULTS = frozenset({
    "ok", "not-confirmed", "rejected", "journal-unconfirmed", "stage-failed",
    "first-account-expired", "witness-access-refused", "witness-route-missing",
    "witness-pair-conflict", "witness-rate-limit", "witness-http-unconfirmed",
    "witness-response-format", "witness-state-unconfirmed", "witness-tls-failed",
    "witness-timeout", "witness-connection-failed",
})


_report_lock = Lock()
_desktop_events = deque(maxlen=24)
_desktop_outcome = None


def _desktop_state_digest(state):
    import rfc8785

    return sha256(rfc8785.dumps(state)).digest()


def remember_desktop_finish(state, *, confirmed):
    """Call only after Desktop verified its committed DB and on-disk guard."""
    global _desktop_outcome
    try:
        evidence = (_desktop_state_digest(state), confirmed, monotonic())
        with _report_lock:
            _desktop_outcome = evidence
    except Exception:
        pass


def emit_card_event(role, code, result, *, revision=None, desktop=None, portal=None,
                    elapsed_ms=None, http_status=None):
    """Best-effort operator log; never participates in a card decision."""
    if role not in ("desktop", "portal") or code not in _CODES or result not in _RESULTS:
        return
    try:
        event = dict(at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                     role=role, phase=_CODES[code], result=result)
        for key, value in (("revision", revision), ("desktop_revision", desktop),
                           ("portal_revision", portal), ("elapsed_ms", elapsed_ms),
                           ("http_status", http_status)):
            if type(value) is int and 0 <= value <= 2**53 - 1:
                event[key] = value
        if role == "desktop":
            with _report_lock:
                _desktop_events.append({"code": code, **event})
        print(f"{code} {json.dumps(event, separators=(',', ':'))}", flush=True)
    except Exception:
        # A broken log sink must not change success, fail-closed or retry behavior.
        pass


@contextmanager
def observe_common_preflight(role, code):
    """Report a fixed failing step, without logging the exception or request."""
    try:
        yield
    except Exception as error:
        result = ("witness-timeout" if isinstance(error, TimeoutError) else
                  "witness-connection-failed" if isinstance(error, ConnectionError) else "not-confirmed")
        emit_card_event(role, code, result)
        raise


@contextmanager
def observe_desktop_card_failure(code, *, classify=None):
    """Report only a fixed phase and result; preserve the original exception."""
    try:
        yield
    except Exception as error:
        result = classify(error) if classify is not None else "stage-failed"
        emit_card_event("desktop", code, result)
        raise


def _read_local_snapshot(role, folder, *, evidence=None):
    """Report guard metadata only. This is not a DB validation or repair."""
    import os
    from pathlib import Path
    import stat

    folder = Path(folder)
    guard = folder / (".workspace.d20-guard.json" if role == "desktop" else ".d21-guard.json")
    result = {"role": role, "guard_status": "unavailable"}
    if role == "portal":
        result["pending_file"] = os.path.lexists(folder / ".d21-pending.json")
    try:
        fd = os.open(guard, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
                return result
            raw = stream.read(16385)
        if len(raw) > 16384:
            return result
        data = json.loads(raw)
        if not isinstance(data, dict):
            return result
        status = data.get("status")
        if status not in ("pending", "committed"):
            return result
        record = data if status == "committed" or role == "desktop" else data.get("previous")
        state = record.get("state") if isinstance(record, dict) else None
        revision = state.get("guard_revision" if role == "desktop" else "revision") if isinstance(state, dict) else None
        result["guard_status"] = status
        if type(revision) is int and 1 <= revision <= 2**53 - 1:
            result["guard_revision" if status == "committed" else "previous_guard_revision"] = revision
            if evidence is not None and role == "desktop" and status == "committed":
                evidence.append(_desktop_state_digest(state))
    except (OSError, ValueError, RecursionError):
        pass
    return result


def desktop_card_report(folder="/data/ltm-deployment/card-journal"):
    """Read-only, no network probe; no data from another request escapes the allowlist."""
    with _report_lock:
        events = [event.copy() for event in _desktop_events]
        outcome = _desktop_outcome
    evidence = []
    local = _read_local_snapshot("desktop", folder, evidence=evidence)
    status = "unknown"
    if outcome is not None and evidence and 0 <= monotonic() - outcome[2] <= 1800:
        if evidence[0] == outcome[0]:
            status = "confirmed" if outcome[1] else "local-only"
    return {"status": status, "local": local, "events": events}


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Read only the local HAOS card-journal status")
    parser.add_argument("role", choices=("desktop", "portal"))
    role = parser.parse_args().role
    folder = ("/data" if role == "desktop" else "/config") + "/ltm-deployment/card-journal"
    result = _read_local_snapshot(role, folder)
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["guard_status"] != "unavailable" else 1


if __name__ == "__main__":
    raise SystemExit(main())
