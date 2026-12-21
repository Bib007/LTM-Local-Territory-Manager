"""B62 actual Chromium/Web Crypto over real TLS-terminating loopback proxy.

Only synthetic fixtures; the proxy records request and response bytes in RAM.
Requires the isolated browser CI bundle and Playwright; no public network.
"""
import base64
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
from threading import Thread
import time
import unittest

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
import uvicorn

from portal import content_profile as p
from portal.content_http import install_content_route
from test_portal_content_encryption import Fixture

BUNDLE = os.environ.get("B62_BROWSER_BUNDLE")


def cert(directory,name):
    certfile,keyfile=directory/(name+".pem"),directory/(name+".key")
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                    "-keyout",str(keyfile),"-out",str(certfile)],check=True,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return certfile,keyfile


@unittest.skipUnless(BUNDLE,"B62 isolated browser workflow supplies bundle")
class BrowserInterop(unittest.TestCase):
    def test_browser_tls_proxy_and_pre_auth_canaries(self):
        from playwright.sync_api import sync_playwright, Error
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            origin_cert,origin_key=cert(directory,"origin")
            edge_cert,edge_key=cert(directory,"edge")
            seen=[]
            tamper=[False]
            listener=socket.socket()
            listener.bind(("127.0.0.1",0))
            listener.listen(128)
            origin_port=listener.getsockname()[1]

            class Proxy(BaseHTTPRequestHandler):
                def log_message(self,*args):
                    pass
                def forward(self):
                    raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
                    headers={k:v for k,v in self.headers.items()
                             if k.lower() not in ("host","connection","content-length","accept-encoding")}
                    conn=http.client.HTTPSConnection("localhost",origin_port,
                        context=ssl.create_default_context(cafile=str(origin_cert)),timeout=10)
                    try:
                        conn.request(self.command,self.path,body=raw,headers=headers)
                        res=conn.getresponse();out=res.read()
                        if tamper[0] and self.command=="POST" and res.status==200:
                            tamper[0]=False
                            parts=out.split(b".")
                            parts[4]=(b"A" if parts[4][:1]!=b"A" else b"B")+parts[4][1:]
                            out=b".".join(parts)
                        seen.append((self.command,self.path,dict(self.headers),raw,res.status,dict(res.headers),out))
                        self.send_response(res.status)
                        for k,v in res.getheaders():
                            if k.lower() not in ("server","date","connection","transfer-encoding","content-length"):
                                self.send_header(k,v)
                        self.send_header("Content-Length",str(len(out)))
                        self.end_headers();self.wfile.write(out)
                    finally:
                        conn.close()
                do_GET=do_POST=forward

            proxy=ThreadingHTTPServer(("127.0.0.1",0),Proxy)
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(edge_cert,edge_key)
            proxy.socket=tls.wrap_socket(proxy.socket,server_side=True)
            origin=f"https://localhost:{proxy.server_port}"
            f=Fixture(origin,live=True)
            self.addCleanup(f.close)
            app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,debug=False)
            install_content_route(app,f.transport)
            @app.get("/")
            def index():
                return HTMLResponse("<html><body>synthetic</body></html>",headers={"Cache-Control":"no-store"})
            @app.get("/content.js")
            def bundle():
                return FileResponse(BUNDLE,media_type="text/javascript",headers={"Cache-Control":"no-store"})
            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=origin_port,
                ssl_certfile=str(origin_cert),ssl_keyfile=str(origin_key),access_log=False,
                log_level="critical",proxy_headers=False,server_header=False,ws="none"))
            origin_thread=Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
            proxy_thread=Thread(target=proxy.serve_forever,daemon=True)
            origin_thread.start();proxy_thread.start()
            try:
                deadline=time.monotonic()+10
                while not server.started and time.monotonic()<deadline: time.sleep(.02)
                self.assertTrue(server.started)
                descriptor=f.transport.descriptor();fingerprint=p.digest(descriptor)
                pem=subprocess.check_output(["openssl","x509","-in",str(edge_cert),"-pubkey","-noout"])
                der=subprocess.check_output(["openssl","pkey","-pubin","-outform","DER"],input=pem)
                pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(args=["--ignore-certificate-errors-spki-list="+pin])
                    try:
                        page=browser.new_page();page.goto(origin)
                        page.evaluate("async()=>{window.mod=await import('/content.js')}")
                        with self.assertRaises(Error):
                            page.evaluate("async ([d,p])=>mod.createContentClient(d,p)",[descriptor,"0"*64])
                        page.evaluate("async ([d,p])=>{window.client=await mod.createContentClient(d,p);await client.bootstrap()}",[descriptor,fingerprint])
                        # OTP/recovery, options and assertion all cross the same neutral route.
                        self.assertEqual(page.evaluate("()=>client.send('auth.recover',{otp:'SYNTHETIC_OTP_CANARY'})")["kind"],"recovery_only")
                        self.assertEqual(page.evaluate("()=>client.send('auth.options',{account:'SYNTHETIC_AUTH_CANARY'})")["challenge"],"SYNTHETIC_OPTIONS_CANARY")
                        self.assertEqual(page.evaluate("()=>client.send('auth.complete',{assertion:'SYNTHETIC_ASSERTION_CANARY'})")["kind"],"authenticated")
                        page.evaluate("""()=>{
                            window.ids=mod.newIds();window.data={idempotency_key:crypto.randomUUID(),value:'SYNTHETIC_REQUEST_CANARY'};
                        }""")
                        # Commit occurs at origin but edge corrupts the authentication tag.
                        # Browser must reject without rendering; exact logical retry uses a
                        # fresh nonce and returns the original durable receipt.
                        tamper[0]=True
                        with self.assertRaises(Error):
                            page.evaluate("()=>client.send('cards.claim',data,ids)")
                        self.assertFalse(tamper[0])
                        self.assertEqual(f.count("test_receipts"),1)
                        result=page.evaluate("()=>client.send('cards.claim',data,ids)")
                        self.assertEqual(result["result"]["card"],"SYNTHETIC_CARD_CANARY")
                        self.assertEqual(result["result"]["ib"],"SYNTHETIC_IB_CANARY")
                        self.assertEqual(result["result"]["error"],"SYNTHETIC_ERROR_CANARY")
                        self.assertEqual(page.evaluate("()=>client.send('cards.claim',data,ids)"),result)
                        # Advance only the browser clock during the asynchronous
                        # response-payload digest (not the request hash or JOSE KDF).
                        late=page.evaluate("""async()=>{
                            const original=crypto.subtle.digest.bind(crypto.subtle),clock=Date.now;
                            let crossed=false,returned=false;
                            crypto.subtle.digest=async (algorithm,input)=>{
                                const digest=await original(algorithm,input);
                                if(new TextDecoder().decode(input).includes('SYNTHETIC_CARD_CANARY')){
                                    crossed=true;Date.now=()=>clock()+31000;
                                }
                                return digest;
                            };
                            try{await client.send('cards.claim',data,ids);returned=true;}
                            catch(e){if(e.message!=='UNKNOWN_OUTCOME')throw e;}
                            finally{crypto.subtle.digest=original;Date.now=clock;}
                            return {crossed,returned};
                        }""")
                        self.assertEqual(late,{"crossed":True,"returned":False})
                        self.assertEqual(page.evaluate("()=>client.send('cards.claim',data,ids)"),result)
                        rejected=page.evaluate("()=>client.send('cards.claim',{...data,value:'conflicting'},ids)")
                        self.assertEqual(rejected["status"],"rejected")
                        self.assertEqual(page.evaluate("()=>client.send('session.rotate',{})")["kind"],"authenticated")
                        # Switch the isolated synthetic server to the actual
                        # C17/C64 routes on the same connection and B11 binding.
                        # No browser code or production adapter is added.
                        from test_portal_card_delivery import Setup, ADDRESS, STREET, CANARY, REQUEST_KEYS
                        delivery = Setup(f.db, clock=f.clock)
                        f.transport._b11._authority = delivery.api
                        f.transport._routes = delivery.api.routes()
                        card, _, _ = delivery.digital(claimed=False)
                        loan = page.evaluate("body=>client.send('cards.claim',body)",delivery.body(card))
                        body = delivery.request(card,loan["loan_id"])
                        detail = page.evaluate("body=>client.send('cards.detail',body)",body)
                        self.assertEqual(detail["addresses"][0]["label"],ADDRESS)
                        self.assertEqual(detail["street_lines"],[STREET])
                        pdf = page.evaluate("body=>client.send('cards.s12',body)",body)
                        self.assertEqual(pdf["s12_front"],card["card"]["s12_front"])
                        self.assertIn(CANARY.encode(),base64.b64decode(pdf["s12_front"]["content_b64"]))
                        physical = delivery.projection(physical=True,index=2)
                        delivery.ingest("physical.loan.project",physical)
                        physical_body = delivery.request(physical,physical["loan_id"])
                        self.assertEqual(page.evaluate("body=>client.send('cards.detail',body)",physical_body)["loan_type"],"physical")
                        self.assertEqual(page.evaluate("body=>client.send('cards.s12',body)",physical_body)["s12_front"],
                                         physical["card"]["s12_front"])
                        self.assertEqual(page.evaluate("body=>client.send('cards.s12',body)",dict(body,card_id=physical["card_id"]))["status"],"rejected")
                        # Fresh browser login must rediscover both bindings
                        # without access to the prior claim response.
                        self.assertEqual(page.evaluate("()=>client.send('session.logout',{})"),{"closed":True})
                        page.evaluate("()=>{window.client=null;window.data=null;window.ids=null;}")
                        page.evaluate("async ([d,p])=>{window.client=await mod.createContentClient(d,p);await client.bootstrap()}",[descriptor,fingerprint])
                        self.assertEqual(page.evaluate("()=>client.send('auth.complete',{assertion:'SYNTHETIC_ASSERTION_CANARY'})")["kind"],"authenticated")
                        summaries=page.evaluate("()=>client.send('cards.mine',{})")["assignments"]
                        self.assertEqual({s["loan_type"] for s in summaries},{"digital","physical"})
                        for summary in summaries:
                            binding={k:summary[k] for k in REQUEST_KEYS}
                            self.assertEqual(page.evaluate("b=>client.send('cards.detail',b)",binding)["loan_type"],summary["loan_type"])
                            self.assertIn("s12_front",page.evaluate("b=>client.send('cards.s12',b)",binding))
                        body={k:next(s for s in summaries if s["loan_type"]=="digital")[k] for k in REQUEST_KEYS}
                        with delivery.tx():
                            delivery.api.ingest_desktop(delivery.revoke(card,body["loan_id"]))
                        self.assertEqual(page.evaluate("body=>client.send('cards.s12',body)",body)["status"],"rejected")
                        self.assertEqual(page.evaluate("()=>client.send('session.logout',{})"),{"closed":True})
                    finally:
                        browser.close()
                # Plaintext and query-param attempts never become an API fallback.
                conn=http.client.HTTPSConnection("localhost",proxy.server_port,
                    context=ssl.create_default_context(cafile=str(edge_cert)),timeout=10)
                try:
                    conn.request("POST","/v1/content",body=b"plaintext",headers={"Origin":origin,"Content-Type":"application/json"})
                    r=conn.getresponse();self.assertEqual((r.status,r.read()),(400,b"DENIED"))
                    self.assertEqual(r.getheader("Cache-Control"), "no-store")
                    self.assertEqual(r.getheader("Referrer-Policy"), "no-referrer")
                    self.assertIsNone(r.getheader("Set-Cookie"))
                    conn.request("POST","/v1/content?operation=cards.claim",body=b"plaintext",headers={"Origin":origin,"Content-Type":"application/jose"})
                    r=conn.getresponse();self.assertEqual((r.status,r.read()),(400,b"DENIED"))
                    self.assertEqual(r.getheader("Cache-Control"), "no-store")
                    self.assertEqual(r.getheader("Referrer-Policy"), "no-referrer")
                    self.assertIsNone(r.getheader("Set-Cookie"))
                finally:
                    conn.close()
                exchanges=[entry for entry in seen if entry[0]=="POST" and entry[4]==200]
                self.assertGreaterEqual(len(exchanges),10)
                for method,path,headers,raw,status,response_headers,out in exchanges:
                    self.assertEqual(path,"/v1/content")
                    self.assertEqual(status,200)
                    safe_headers = {k.lower(): v for k, v in response_headers.items()}
                    self.assertEqual(safe_headers["cache-control"], "no-store")
                    self.assertEqual(safe_headers["referrer-policy"], "no-referrer")
                    self.assertEqual(safe_headers["x-content-type-options"], "nosniff")
                    self.assertEqual(safe_headers["content-type"], "application/jose")
                    self.assertEqual(len(raw.split(b".")),5)
                    self.assertEqual(len(out.split(b".")),5)
                    for marker in (b"SYNTHETIC_OTP_CANARY",b"SYNTHETIC_AUTH_CANARY",b"SYNTHETIC_ASSERTION_CANARY",
                                   b"SYNTHETIC_OPTIONS_CANARY",b"SYNTHETIC_REQUEST_CANARY",b"SYNTHETIC_CARD_CANARY",
                                   b"SYNTHETIC_IB_CANARY",b"SYNTHETIC_ERROR_CANARY",b"cards.claim",b"auth.recover",
                                   b"cards.detail",b"cards.s12",ADDRESS.encode(),STREET.encode(),CANARY.encode(),
                                   body["card_id"].encode(),body["loan_id"].encode(),
                                   card["card"]["s12_front"]["content_b64"].encode()):
                        self.assertNotIn(marker,repr((headers,raw,response_headers,out)).encode())
                self.assertEqual(f.count("test_receipts"),1)
            finally:
                proxy.shutdown();proxy.server_close();proxy_thread.join()
                server.should_exit=True;origin_thread.join(timeout=10)
                listener.close()


if __name__=="__main__":
    unittest.main()
