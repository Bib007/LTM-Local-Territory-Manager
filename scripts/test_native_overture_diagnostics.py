import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from check_native_desktop import OVERTURE_ERROR_KEY, request


class NativeOvertureDiagnosticsTest(unittest.TestCase):
    def failure(self, route, payload):
        error = urllib.error.HTTPError(
            'http://127.0.0.1:8123' + route, 400, 'Bad Request', {}, io.BytesIO(payload))
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = error
            return request('http://127.0.0.1:8123', route, 'FICTIONAL_TOKEN', {'bbox': 'fictional'})

    def test_preview_http_failure_keeps_code_without_printing_body(self):
        for payload, reason in [
            ({'error': 'hidden payload', 'ui_error': {
                'key': OVERTURE_ERROR_KEY, 'params': {'code': 'OV-NET', 'text': 'FICTIONAL_TOKEN'}}}, 'OV-NET'),
            ({'error': 'En Overture-hentning kører allerede.'}, 'worker-busy'),
            ({'error': 'FICTIONAL_TOKEN', 'ui_error': {
                'key': OVERTURE_ERROR_KEY, 'params': {'code': ['unexpected']}}}, 'unclassified'),
        ]:
            with self.subTest(reason=reason), self.assertRaises(RuntimeError) as failure:
                self.failure('/api/address-source/overture-preview', json.dumps(payload).encode())
            self.assertEqual(str(failure.exception), f'Native Overture preview failed: HTTP 400 ({reason})')
            self.assertTrue(failure.exception.__suppress_context__)

    def test_invalid_or_overlong_body_stays_unclassified(self):
        for raw in (b'{', b'[' * 8193, b'["FICTIONAL_TOKEN"]'):
            with self.subTest(length=len(raw)), self.assertRaisesRegex(RuntimeError, r'HTTP 400 \(unclassified\)'):
                self.failure('/api/address-source/overture-preview', raw)

    def test_regular_routes_keep_http_error(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.failure('/api/mutate', b'{"error":"Fictional"}')


if __name__ == '__main__':
    unittest.main()
