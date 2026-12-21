"""Read-only preflight for a proposed private device Portal origin. No sockets."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

from cryptography import x509
from cryptography.x509.verification import PolicyBuilder, Store, VerificationError

from portal.device_access import PROFILE, PlanError, _require, approved_device_scope

PEM = re.compile(rb"-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----")


def _small_file(path, limit):
    with Path(path).open("rb") as file:
        data = file.read(limit + 1)
    _require(0 < len(data) <= limit, "Unexpected input file size")
    return data


def _unique_pairs(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "Duplicate plan field")
    return result


def _certificates(raw):
    blocks = PEM.findall(raw)
    _require(1 <= len(blocks) <= 5 and all(not part.strip() for part in PEM.split(raw)),
             "Supply only a bounded leaf-first public PEM chain, never a private key")
    return x509.load_pem_x509_certificates(b"\n".join(blocks))


def _reference_roots():
    # Optional operator-side dependency, not in the Portal app image.
    import certifi
    return Store(x509.load_pem_x509_certificates(Path(certifi.where()).read_bytes())), certifi.__version__


def _verify_chain(raw, hostname, store, now):
    chain = _certificates(raw)
    leaf, intermediates = chain[0], chain[1:]
    names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    _require(list(names) == [x509.DNSName(hostname)],
             "The dedicated Portal leaf must have only the exact Beta host SAN")
    _require(leaf.issuer != leaf.subject and all(c.issuer != c.subject for c in intermediates),
             "Supply the dedicated server leaf and any intermediates, not a trust root")
    _require(leaf.not_valid_before_utc <= now, "The Portal leaf is not yet valid")
    _require(leaf.not_valid_after_utc > now + timedelta(days=7), "The Portal leaf expires within seven days")
    builder = PolicyBuilder().store(store).max_chain_depth(4)
    for when in (now, now + timedelta(days=7)):
        builder.time(when).build_server_verifier(x509.DNSName(hostname)).verify(leaf, intermediates)
    return leaf


def inspect(plan_path, chain_path):
    plan = json.loads(_small_file(plan_path, 8192), object_pairs_hook=_unique_pairs)
    host = approved_device_scope(plan).rp_id
    roots, root_version = _reference_roots()
    leaf = _verify_chain(_small_file(chain_path, 65536), host, roots, datetime.now(timezone.utc))
    # No DNS, sockets, probing, keys, or trust changes. Do not treat this
    # report as approval or as an input capable of enabling the runtime.
    return {"profile": PROFILE, "origin": plan["origin"], "rp_id": host,
            "private_intent_checked": True, "reference_tls_chain_checked": True,
            "reference_roots": "mozilla-certifi", "reference_roots_version": root_version,
            "leaf_expires_utc": leaf.not_valid_after_utc.isoformat(),
            "network_checked": False, "device_trust_checked": False, "key_match_checked": False,
            "origin_ownership_checked": False, "revocation_checked": False, "passkeys_checked": False,
            "ready_to_enable": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--server-chain", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = inspect(args.plan, args.server_chain)
    except ImportError:
        print("Offline device preflight requires the operator-side reference trust dependency.", file=sys.stderr)
        return 2
    except (VerificationError, x509.ExtensionNotFound):
        print("Offline device preflight failed: chain could not verify against reference browser roots.", file=sys.stderr)
        return 1
    except PlanError as error:
        print(f"Offline device preflight failed: {error}.", file=sys.stderr)
        return 1
    except (ValueError, OSError, RecursionError):
        # Never echo unrelated config or PEM data from an invalid input.
        print("Offline device preflight failed: invalid dedicated RP, private plan, or server chain.", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
