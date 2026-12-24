"""Deterministic invented data; never import a Desktop database."""
from uuid import NAMESPACE_URL, uuid5

SIZES = {"small": (6, 2, 8), "load": (126, 6, 180)}


def fixture_id(kind, number):
    return str(uuid5(NAMESPACE_URL, f"urn:ltm:a06:synthetic:{kind}:{number}"))


def generate(profile):
    people_count, group_count, card_count = SIZES[profile]
    groups = [{"group_id": fixture_id("group", i), "label": f"TEST-GROUP-{i:02}"}
              for i in range(1, group_count + 1)]
    people = [{"publisher_id": fixture_id("publisher", i),
               "group_id": groups[(i - 1) % group_count]["group_id"],
               "label": f"TEST-PUBLISHER-{i:03}"} for i in range(1, people_count + 1)]
    cards = [{"card_id": fixture_id("card", i), "number": f"TEST-{i:03}",
              "label": f"TEST-CARD-{i:03}", "card_revision": 1}
             for i in range(1, card_count + 1)]
    return {"synthetic_only": True, "ib_enabled": False,
            "groups": groups, "publishers": people, "cards": cards}
