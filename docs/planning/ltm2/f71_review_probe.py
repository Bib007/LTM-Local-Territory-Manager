"""Non-runtime F71 review rehearsal. No accounts, writes, receipts or trust."""
from publisher_data import PublisherIndex


class NeedsReview(ValueError):
    """No mutation may proceed using this review snapshot."""


def proposed_action(proposal, *, people, current_revision, reviewed_revision,
                    selected_existing_id=None, new_name=None):
    """Return a local intent only; authorization and commit are separate gates."""
    if type(current_revision) is not int or type(reviewed_revision) is not int or (
        current_revision < 1 or current_revision != reviewed_revision
    ):
        raise NeedsReview("Refresh the roster before deciding")
    if (selected_existing_id is None) == (new_name is None):
        raise NeedsReview("Select one existing publisher or choose a unique new name")

    group = proposal["group_id"]  # Expected from the already-verified receipt, not from UI.
    name = proposal["name"]
    index = PublisherIndex(people)
    if selected_existing_id is not None:
        candidates = [p for p in people if p["id"] == selected_existing_id]
        hits = index.names.get(name.strip().casefold(), set())
        if (len(candidates) != 1 or candidates[0]["group_id"] != group
                or selected_existing_id not in hits):
            # Do not distinguish presence in a different group from no match.
            raise NeedsReview("Selected publisher is not an eligible match in this group")
        return {"action": "link", "publisher_id": selected_existing_id, "group_id": group}

    if type(new_name) is not str or len(new_name) > 100 or not new_name.strip() or (
        any(not char.isprintable() for char in new_name)
    ):
        raise NeedsReview("Enter a valid unique name")
    name = new_name.strip()
    if name.casefold() in index.names:
        raise NeedsReview("Name is not unique")
    return {"action": "propose_create", "name": name, "group_id": group}
