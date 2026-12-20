from unittest import TestCase
from scripts.ltm2_fictional_exporter_hello import run


class ExporterHelloTests(TestCase):
    def test_exact_fictional_hello_uses_same_exported_a05_connection(self):
        self.assertEqual(run(), {"peer_processes": True, "binding_match": True,
                                "status": 503, "authorization": False})

    def test_a05_exchange_never_routes_to_an_app_writer(self):
        self.assertEqual(run(mode="write"), {"peer_processes": True, "binding_match": True,
                                            "status": 404, "authorization": False})
