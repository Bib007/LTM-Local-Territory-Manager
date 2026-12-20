import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import socket
import ssl
import tempfile
import threading
import time
from unittest import TestCase

from scripts.ltm2_haos_portal_app import PROFILE, serve
from scripts.ltm2_haos_private_browser_login import _credentials, provision

# Import the runner-only helper without adding it to the shipped app tree.
import portal_private_rp_hop as hop


class PrivateRpHopTests(TestCase):
    def test_exact_tls_leaf_and_origin_survive_separate_network_hop(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        trust = work / "trust"
        trust.mkdir(mode=0o700)
        provision(trust)
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        options = work / "options.json"
        options.write_text(json.dumps({"profile": PROFILE, "origin": f"https://{hop.HOST}:{port}"}))
        bundle = work / "content.mjs"
        bundle.write_text("export {};")
        ca = _credentials(trust)["ca_bundle"]
        app_ready = threading.Event()
        app = []
        def ready(server, *_):
            app.append(server)
            app_ready.set()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(serve, options_path=options, trust_dir=trust, bundle_path=bundle,
                                 handoff=work / "handoff", on_ready=ready)
            try:
                self.assertTrue(app_ready.wait(8))
                deadline = time.monotonic() + 5
                while not app[0].started and time.monotonic() < deadline:
                    time.sleep(.025)
                self.assertTrue(app[0].started)
                asyncio.run(self._ports(port, ca))
            finally:
                if app:
                    app[0].stop()
            self.assertEqual(future.result(5), "finished")

    async def _ports(self, port, ca):
        slots = asyncio.Semaphore(2)
        async def accept(reader, writer):
            await hop._relay(reader, writer, expected_client="127.0.0.3", backend_port=port, slots=slots)
        async with await asyncio.start_server(accept, "127.0.0.2", port):
            direct = await asyncio.to_thread(hop.request_from_device, address="127.0.0.1",
                                             source="127.0.0.1", port=port, ca=ca)
            indirect = await asyncio.to_thread(hop.request_from_device, address="127.0.0.2",
                                               source="127.0.0.3", port=port, ca=ca)
            self.assertEqual(direct, indirect)
            self.assertEqual(json.loads(indirect[1])["descriptor"]["origin"], f"https://{hop.HOST}:{port}")
            indirect_args = dict(address="127.0.0.2", source="127.0.0.3", port=port)
            for identity in ({"ca":None}, {"sni":"wrong.test", "ca":ca}):
                with self.assertRaises(ssl.SSLCertVerificationError):
                    await asyncio.to_thread(hop.request_from_device, **indirect_args, **identity)
            with self.assertRaises((ssl.SSLEOFError, ConnectionResetError, BrokenPipeError)):
                await asyncio.to_thread(hop.request_from_device, address="127.0.0.2",
                                        source="127.0.0.4", port=port, ca=ca)
            foreign = await asyncio.to_thread(hop.request_from_device, **indirect_args, ca=ca,
                                              authority=f"ha-control.test:{port}")
            self.assertNotEqual(foreign[0], 200)
