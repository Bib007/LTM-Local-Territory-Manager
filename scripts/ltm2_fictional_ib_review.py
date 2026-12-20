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


def review_fictional_ib_note(store, accounts, token, *, stdin=None, stdout=None):
    """Review one of the visible fictional notes using existing admin rights.

    Returns whether a Desktop decision was recorded, not whether Portal has
    received the result. Date changes and deletions still need a separate
    review view that can show the exact affected entry.
    """
    if stdin is None or stdout is None:
        stdin, stdout = sys.stdin, sys.stdout
        if not (stdin.isatty() and stdout.isatty()):
            raise RuntimeError("Brug en privat, lokal terminal til fiktive IB-noter.")

    pending = pending_ib_reviews(store, accounts, token)
    notes = [case for case in pending if case["kind"] == "ib.note.request"]
    print("IB-gennemgang på Desktop (kun fiktiv prøve)", file=stdout)
    if len(notes) != len(pending):
        print("Datoændringer og sletninger bliver stående til særskilt gennemgang.", file=stdout)
    if not notes:
        print("Ingen notater i det viste udsnit af køen.", file=stdout, flush=True)
        return False

    for number, case in enumerate(notes, 1):
        print(f'{number}. Distrikt {_display(case["territory_number"])}'
              f' · {_display(case["proposed_date"])} · {_display(case["note"])}',
              file=stdout)
    print("Vælg et nummer, eller tryk Enter for at afslutte:", file=stdout, flush=True)
    choice = stdin.readline(32).strip()
    if choice not in {str(number) for number in range(1, len(notes) + 1)}:
        return False
    case = notes[int(choice) - 1]
    print(f'Valgt: Distrikt {_display(case["territory_number"])}'
          f' · {_display(case["proposed_date"])} · {_display(case["note"])}',
          file=stdout)
    print("Skriv GODKEND eller AFVIS. Enter afslutter uden at ændre sagen:",
          file=stdout, flush=True)
    confirmation = stdin.readline(32).strip()
    if confirmation not in ("GODKEND", "AFVIS"):
        return False

    # Re-check the current account and the exact original request at commit.
    decide_ib_case(store, accounts, token,
                   case_id=case["case_id"], request_event_id=case["request_event_id"],
                   request_payload_sha256=case["request_payload_sha256"],
                   approve=confirmation == "GODKEND")
    print("Behandlet i Desktop. Portal er ikke bekræftet endnu.", file=stdout, flush=True)
    return True
