"""H43 private health probe for the synthetic shell, without proxy or Desktop access."""
import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

ORIGIN = "http://127.0.0.1:8790"
EXPECTED = {"status": "ok", "synthetic_only": True, "ib_enabled": False}


def check(*, isolated=False):
    opener = build_opener(ProxyHandler({}))
    with opener.open(ORIGIN + "/health", timeout=1) as response:
        payload = json.load(response)
        if response.status != 200 or payload != EXPECTED:
            raise RuntimeError("Unexpected synthetic Portal health")
    if not isolated:
        return
    with opener.open(ORIGIN + "/", timeout=2) as response:
        if b"portal-login" not in response.read(64 * 1024):
            raise RuntimeError("Missing Portal shell")
    try:
        with opener.open(ORIGIN + "/fixture-sign-in", timeout=2):
            raise RuntimeError("The CI image must not offer fixture login")
    except HTTPError as exc:
        if exc.code != 404:
            raise
    root = Path(__file__).resolve().parents[2]
    if os.getuid() != 10001 or any((root / name).exists() for name in (
            "distrikt", "scripts", "ltm_portal", ".git", "portal/node_modules", "portal/poc")):
        raise RuntimeError("Unexpected user or payload in synthetic image")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--isolated", action="store_true")
    check(isolated=parser.parse_args().isolated)
