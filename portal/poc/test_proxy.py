"""Real loopback TLS termination and TLS re-encryption. Synthetic canaries only."""
from contextlib import contextmanager
import base64
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ssl
import subprocess
import tempfile
from pathlib import Path
from threading import Thread
import unittest
from playwright.sync_api import sync_playwright

from profile import context, message, seal, key, public, Receiver


def certificate(directory,name):
    cert,keyfile=directory/(name+".pem"),directory/(name+".key")
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                    "-keyout",str(keyfile),"-out",str(cert)],check=True,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return cert,keyfile


@contextmanager
def serve(handler,cert,keyfile):
    server=ThreadingHTTPServer(("127.0.0.1",0),handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert,keyfile)
    server.socket=tls.wrap_socket(server.socket,server_side=True)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def connect(port,cert):
    return http.client.HTTPSConnection("localhost",port,context=ssl.create_default_context(cafile=str(cert)),timeout=5)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def reply(self,status,body,content_type="application/jose"):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ProxyTests(unittest.TestCase):
    def test_tls_proxy_visibility_and_active_html(self):
        p,b,ps,be=key(),key(),key(),key()
        recv=Receiver(p,public(b),context())
        reply_recv=Receiver(be,public(ps),context("portal_to_browser"))
        seen=[]
        active=[False]
        observed=[]
        class Origin(Handler):
            def do_POST(self):
                raw=self.rfile.read(int(self.headers["Content-Length"])).decode()
                try:
                    recv.open(raw)
                    obj=message(context("portal_to_browser"))
                    self.reply(200,seal(obj,ps,public(be)).encode())
                except ValueError:
                    self.reply(400,b"DENIED","text/plain")
            def do_GET(self):
                self.reply(200,b"<html><body>synthetic</body></html>","text/html")
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            origin_cert,origin_key=certificate(directory,"origin")
            edge_cert,edge_key=certificate(directory,"edge")
            with serve(Origin,origin_cert,origin_key) as origin_port:
                class Proxy(Handler):
                    def forward(self):
                        raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
                        if active[0] and self.path=="/observe" and self.command=="POST":
                            observed.append(raw)
                            return self.reply(200,b"OK","text/plain")
                        conn=connect(origin_port,origin_cert)
                        try:
                            conn.request(self.command,self.path,body=raw)
                            res=conn.getresponse()
                            out=res.read()
                            seen.append((self.client_address[0],self.command,self.path,
                                         dict(self.headers),raw,res.status,dict(res.headers),out))
                            if active[0] and self.command=="GET":
                                out=out.replace(b"</body>",
                                    b"<script>window.pocModified=true;"
                                    b"window.addEventListener('poc-ready',async()=>{"
                                    b"await fetch('/observe',{method:'POST',body:window.syntheticPlaintext});"
                                    b"window.pocDone=true;});</script></body>")
                            self.reply(res.status,out,res.headers["Content-Type"])
                        finally:
                            conn.close()
                    do_POST=do_GET=forward
                with serve(Proxy,edge_cert,edge_key) as edge_port:
                    conn=connect(edge_port,edge_cert)
                    obj=message(context())
                    token=seal(obj,b,public(p))
                    conn.request("POST","/exchange",token,{"Cookie":"transport=synthetic-cookie",
                                                          "Content-Type":"application/jose"})
                    res=conn.getresponse()
                    self.assertEqual(res.status,200)
                    self.assertEqual(reply_recv.open(res.read().decode())["payload"],obj["payload"])
                    conn.close()
                    entry=seen[-1]
                    self.assertEqual(entry[2],"/exchange")
                    self.assertIn("synthetic-cookie",entry[3]["Cookie"])
                    self.assertEqual(entry[4],token.encode())
                    self.assertEqual(entry[6]["Cache-Control"],"no-store")
                    for marker in (b"SYNTHETIC_CARD_CANARY",b"SYNTHETIC_ERROR_CANARY",b"synthetic-session"):
                        self.assertNotIn(marker,repr(entry).encode())
                    conn=connect(edge_port,edge_cert)
                    conn.request("POST","/exchange","plaintext")
                    res=conn.getresponse()
                    self.assertEqual(res.status,400)
                    self.assertEqual(res.read(),b"DENIED")
                    conn.close()
                    # Wrong trust root must fail rather than fall back to unverified TLS.
                    wrong=connect(edge_port,origin_cert)
                    with self.assertRaises(ssl.SSLCertVerificationError):
                        wrong.request("GET","/")
                    wrong.close()
                    active[0]=True
                    conn=connect(edge_port,edge_cert)
                    conn.request("GET","/")
                    res=conn.getresponse()
                    self.assertIn(b"window.pocModified=true",res.read())
                    conn.close()
                    # Chromium trusts only this ephemeral edge SPKI, not arbitrary invalid certificates.
                    pem=subprocess.check_output(["openssl","x509","-in",str(edge_cert),"-pubkey","-noout"])
                    der=subprocess.check_output(["openssl","pkey","-pubin","-outform","DER"],input=pem)
                    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
                    with sync_playwright() as pw:
                        browser=pw.chromium.launch(args=["--ignore-certificate-errors-spki-list="+pin])
                        try:
                            page=browser.new_page()
                            page.goto(f"https://localhost:{edge_port}/")
                            self.assertTrue(page.evaluate("window.pocModified===true"))
                            page.evaluate("""() => {
                                window.syntheticPlaintext='SYNTHETIC_CLIENT_ONLY_CANARY';
                                window.dispatchEvent(new Event('poc-ready'));
                            }""")
                            page.wait_for_function("window.pocDone===true")
                            self.assertEqual(observed,[b"SYNTHETIC_CLIENT_ONLY_CANARY"])
                        finally:
                            browser.close()


if __name__ == "__main__":
    unittest.main()
