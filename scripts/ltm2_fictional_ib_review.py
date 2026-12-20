"""Private Desktop operator step for the guarded fictional IB rehearsal.

The launcher must supply its live, already-provisioned Desktop store and
existing local profile session. There is deliberately no filesystem argument,
profile bootstrap, HTTP route, or environment flag that can enable this in a
normal LTM installation.
"""

import sys
import unicodedata

from desktop_inbox import decide_ib_case, pending_ib_reviews


def _display(value):
    """Render a note as text, never as terminal control sequences."""
    return "".join(
        " " if char.isspace() else
        "�" if unicodedata.category(char).startswith("C") else char
        for char in value
    )


def _describe(case):
    territory = f'Distrikt {_display(case["territory_number"])}'
    kind = case["kind"]
    if kind == "ib.note.request":
        return f'{territory} · {_display(case["proposed_date"])} · {_display(case["note"])}'
    title = "Ret dato" if kind == "ib.date.request" else "Slet IB-post"
    entry = case["affected_entry"]
    if entry is None:
        return f"{territory} · {title} · Posten er ændret eller findes ikke længere"
    text = f'{territory} · {title} · {_display(entry["description"])} · {_display(entry["date"])}'
    return text + (f' → {_display(case["proposed_date"])}' if kind == "ib.date.request" else "")


def _review(store, accounts, token, *, notes_only, stdin, stdout):
    if (stdin is None) != (stdout is None):
        raise ValueError("Angiv begge teststrømme eller ingen.")
    if stdin is None:
        stdin, stdout = sys.stdin, sys.stdout
        if not (stdin.isatty() and stdout.isatty()):
            raise RuntimeError("Brug en privat, lokal terminal til fiktive IB-sager.")

    pending = pending_ib_reviews(store, accounts, token)
    cases = [case for case in pending if not notes_only or case["kind"] == "ib.note.request"]
    print("IB-gennemgang på Desktop (kun fiktiv prøve)", file=stdout)
    if len(cases) != len(pending):
        print("Datoændringer og sletninger bliver stående til særskilt gennemgang.", file=stdout)
    if not cases:
        print("Ingen notater i det viste udsnit af køen." if notes_only else
              "Ingen sager i det viste udsnit af køen.", file=stdout, flush=True)
        return False

    for number, case in enumerate(cases, 1):
        print(f'{number}. {_describe(case)}', file=stdout)
    print("Vælg et nummer, eller tryk Enter for at afslutte:", file=stdout, flush=True)
    choice = stdin.readline(32).strip()
    if choice not in {str(number) for number in range(1, len(cases) + 1)}:
        return False
    case = cases[int(choice) - 1]
    print(f"Valgt: {_describe(case)}", file=stdout)
    can_approve = case["kind"] == "ib.note.request" or case.get("affected_entry") is not None
    if can_approve:
        print("Skriv GODKEND eller AFVIS. Enter afslutter uden at ændre sagen:",
              file=stdout, flush=True)
    else:
        print("Posten kan ikke godkendes. Skriv AFVIS, eller tryk Enter for at afslutte:",
              file=stdout, flush=True)
    confirmation = stdin.readline(32).strip()
    if confirmation not in ("GODKEND", "AFVIS") or (confirmation == "GODKEND" and not can_approve):
        return False

    # Authority and revision are checked again by the existing guarded write;
    # neither text printed here nor the displayed position carries authority.
    outcome = decide_ib_case(store, accounts, token,
                             case_id=case["case_id"], request_event_id=case["request_event_id"],
                             request_payload_sha256=case["request_payload_sha256"],
                             approve=confirmation == "GODKEND", local_outcome=True)
    label = {"approved": "Godkendt i Desktop.", "rejected": "Afvist i Desktop.",
             "conflict": "Konflikt i Desktop. IB-posten blev ikke ændret."}[outcome]
    print(f"{label} Portal er ikke bekræftet endnu.", file=stdout, flush=True)
    return True


def review_fictional_ib_note(store, accounts, token, *, stdin=None, stdout=None):
    """Review a note without picking up date or deletion cases."""
    return _review(store, accounts, token, notes_only=True, stdin=stdin, stdout=stdout)


def review_fictional_ib_case(store, accounts, token, *, stdin=None, stdout=None):
    """Review the exact fictional case locally, not from a network or Portal route."""
    return _review(store, accounts, token, notes_only=False, stdin=stdin, stdout=stdout)
