"""Explicit A05 contract selection for fresh synthetic fixtures only.

No version negotiation, journal upgrade, or live v2 browser transport.
"""
from datetime import datetime
from zoneinfo import ZoneInfo
from .access_policy import require

V1 = "1.0.0"
V2 = "2.0.0"
PILOT_ZONE = "Europe/Copenhagen"
DIRECTORIES = {V1: "v1", V2: "v2"}


def directory(version):
    require(type(version) is str and version in DIRECTORIES)
    return DIRECTORIES[version]


def fixture_contract(db):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='a05_v2_fixture'").fetchone():
        return V1
    require(db.execute("SELECT contract_version,service_timezone FROM a05_v2_fixture").fetchall()
            == [(V2,PILOT_ZONE)])
    return V2


def service_day(db, instant):
    if fixture_contract(db) == V1:
        return instant.date()
    require(isinstance(instant,datetime) and instant.tzinfo is not None and instant.utcoffset() is not None)
    return instant.astimezone(ZoneInfo(PILOT_ZONE)).date()
