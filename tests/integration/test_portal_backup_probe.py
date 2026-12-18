"""Private G40 probe; no installer, operational backup or live restore."""
from secrets import token_bytes
import unittest

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from portal.container.backup_probe import HEADER, NONCE_SIZE, _open, _seal, run


class SyntheticBackupProbeTests(unittest.TestCase):
    def test_roundtrip_uses_full_fixture_without_exporting_data(self):
        actual = run()
        self.assertEqual(set(actual), {"synthetic_only", "counts", "envelope_sha256"})
        self.assertIs(actual["synthetic_only"], True)
        self.assertEqual(actual["counts"], {"groups": 6, "publishers": 126, "cards": 180})
        self.assertRegex(actual["envelope_sha256"], r"^[0-9a-f]{64}$")

    def test_envelope_separates_key_and_rejects_bad_inputs(self):
        key = AESGCM.generate_key(bit_length=256)
        data = b"fictional snapshot canary"
        envelope = _seal(data, key=key, nonce=token_bytes(NONCE_SIZE))
        self.assertNotIn(data, envelope)
        self.assertNotIn(key, envelope)
        self.assertEqual(_open(envelope, key=key), data)
        with self.assertRaises(InvalidTag):
            _open(envelope, key=AESGCM.generate_key(bit_length=256))
        with self.assertRaises(InvalidTag):
            _open(envelope[:-1] + bytes([envelope[-1] ^ 1]), key=key)
        for malformed in (b"other" + envelope, HEADER, envelope[:len(HEADER) + NONCE_SIZE]):
            with self.subTest(length=len(malformed)), self.assertRaises(ValueError):
                _open(malformed, key=key)
