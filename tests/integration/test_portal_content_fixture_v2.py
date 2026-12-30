"""Private V2 browser codec: no HTTP endpoint, account or deployment."""
import json
from pathlib import Path
import selectors
import shutil
import subprocess
import time
import unittest
from uuid import uuid4

from portal import content_profile as p
from portal import fixture_content_v2 as v2

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://ltm-portal-fixture.test:18443"


def uid():
    return str(uuid4())


def key():
    return p.ECKey.generate_key("P-256")


def descriptor(sign, enc, profile=v2.PROFILE, version=v2.VERSION):
    signing, encryption = p.public_jwk(sign), p.public_jwk(enc)
    return dict(profile=profile, contract_version=version, origin=ORIGIN, installation_id=uid(),
                security_epoch_id=uid(), signing_jwk=signing, encryption_jwk=encryption,
                signing_kid=p.kid(signing), encryption_kid=p.kid(encryption))


def response(request, payload, now):
    return dict(request, direction=p.P2B, sender_id=request["installation_id"],
                recipient_id=request["client_id"], key_id=request["server_signing_kid"],
                reply_to=p.digest(request), csrf=None, nonce_id=uid(), issued_at=now,
                expires_at=now+p.TTL, payload=payload, payload_sha256=p.digest(payload))


class FixtureV2Codec(unittest.TestCase):
    def test_explicit_profile_binding_and_original_expiry(self):
        client_sign, client_enc, server_sign, server_enc = key(), key(), key(), key()
        c_sign, c_enc, s_sign, s_enc = map(p.public_jwk, (client_sign, client_enc, server_sign, server_enc))
        d = descriptor(server_sign, server_enc)
        self.assertEqual(v2.pinned_descriptor(d, p.digest(d), origin=ORIGIN), d)
        with self.assertRaises(p.Denied):
            p.validate_descriptor(d)
        with self.assertRaises(p.Denied):
            v2.pinned_descriptor(d, "0"*64, origin=ORIGIN)
        for origin in ("https://localhost:18443", "https://ltm-portal-fixture.test:8787",
                       "https://ltm-portal-fixture.test:018443", "https://ltm-portal-fixture.test:65536"):
            with self.subTest(origin=origin), self.assertRaises(p.Denied):
                v2.require_origin(origin)
        c_id, now = uid(), 1900000000
        payload = {"signing_jwk":c_sign, "encryption_jwk":c_enc, "client_challenge":p.b64(bytes(32))}
        request = dict(profile=v2.PROFILE, contract_version=v2.VERSION, endpoint=v2.ENDPOINT,
            origin=ORIGIN, installation_id=d["installation_id"], security_epoch_id=d["security_epoch_id"],
            operation="bootstrap.begin", direction=p.B2P, client_id=c_id, sender_id=c_id,
            recipient_id=d["installation_id"], session_id=None, auth_revision=None,
            client_signing_kid=p.kid(c_sign), client_encryption_kid=p.kid(c_enc),
            server_signing_kid=d["signing_kid"], server_encryption_kid=d["encryption_kid"],
            key_id=p.kid(c_sign), operation_id=uid(), request_id=uid(), nonce_id=uid(),
            reply_to=None, issued_at=now, expires_at=now+p.TTL, csrf=None,
            payload=payload, payload_sha256=p.digest(payload))
        token = v2.seal(request, client_sign, s_enc, now, origin=ORIGIN, direction=p.B2P)
        self.assertEqual(v2.open_message(token, server_enc, c_sign, now, origin=ORIGIN, direction=p.B2P), request)
        with self.assertRaises(p.Denied):
            p.decrypt(token, server_enc).verify(c_sign, now)
        for at, origin, direction in ((now+p.TTL, ORIGIN, p.B2P),
                                      (now, ORIGIN.replace("18443","18444"), p.B2P),
                                      (now, ORIGIN, p.P2B)):
            with self.subTest(at=at, origin=origin, direction=direction), self.assertRaises(p.Denied):
                v2.open_message(token, server_enc, c_sign, at, origin=origin, direction=direction)
        with self.assertRaises(p.Denied):
            v2.open_message(token, server_enc, p.public_jwk(key()), now, origin=ORIGIN, direction=p.B2P)
        # Separate, authentic V1 bytes are not eligible for V2 authorization.
        one = dict(request, profile=p.PROFILE, contract_version=p.VERSION, endpoint=p.ENDPOINT)
        one_token = p.seal(one, client_sign, s_enc, now)
        with self.assertRaises(p.Denied):
            v2.open_message(one_token, server_enc, c_sign, now, origin=ORIGIN, direction=p.B2P)
        reply = response(request, {"confirmed": True}, now)
        wrapped = v2.seal(reply, server_sign, c_enc, now, origin=ORIGIN, direction=p.P2B)
        self.assertEqual(v2.open_message(wrapped, client_enc, s_sign, now, origin=ORIGIN, direction=p.P2B), reply)

    @unittest.skipUnless(shutil.which("node") and (ROOT/"portal/node_modules/jose").is_dir(),
                         "B62 Node toolchain required")
    def test_node_webcrypto_interoperates_without_a_network_route(self):
        sign, enc = key(), key()
        d = descriptor(sign, enc)
        source = """
          import assert from 'node:assert/strict';
          import {createInterface} from 'node:readline';
          import {createContentClient, createFixtureV2ContentClient} from './portal/frontend/content_crypto.mjs';
          const lines = createInterface({input:process.stdin, crlfDelay:Infinity})[Symbol.asyncIterator]();
          const read = async () => JSON.parse((await lines.next()).value);
          const {descriptor:d, fingerprint:pin}=await read();
          globalThis.location = {origin:d.origin};
          let calls=0;
          globalThis.fetch = async (endpoint, request) => {
            calls++;
            assert.equal(endpoint, '/fixture/v2/content');
            assert.equal(request.method, 'POST');
            assert.equal(request.headers['Content-Type'], 'application/jose');
            assert.equal(request.redirect, 'error');
            process.stdout.write(JSON.stringify(request.body)+'\\n');
            return new Response(await read(), {headers:{'content-type':'application/jose','cache-control':'no-store'}});
          };
          await assert.rejects(createContentClient(d, pin), /DENIED/);
          await assert.rejects(createFixtureV2ContentClient(d, '0'.repeat(64)), /DENIED/);
          globalThis.location = {origin:'https://localhost:18443'};
          await assert.rejects(createFixtureV2ContentClient(d, pin), /DENIED/);
          globalThis.location = {origin:d.origin};
          assert.equal(calls,0);
          const c=await createFixtureV2ContentClient(d,pin);
          await c.bootstrap();
          assert.equal(calls,2);
          c.discard();
        """
        process = subprocess.Popen(["node","--input-type=module","-e",source], cwd=ROOT, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            def write(value):
                process.stdin.write(json.dumps(value)+"\n")
                process.stdin.flush()

            def read():
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(10), "No test message received")
                    line = process.stdout.readline()
                    self.assertTrue(line, process.stderr.read() if process.poll() is not None else "EOF")
                    return json.loads(line)

            write({"descriptor":d,"fingerprint":p.digest(d)})
            token = read()
            first = p.decrypt(token, enc).peek()
            client_sign = first["payload"]["signing_jwk"]
            client_enc = first["payload"]["encryption_jwk"]
            session, csrf, challenge = uid(), p.b64(bytes(32)), p.b64(bytes([1])*32)
            for phase in ("bootstrap.begin","bootstrap.confirm"):
                at = int(time.time())
                m = v2.open_message(token, enc, client_sign, at, origin=ORIGIN, direction=p.B2P)
                self.assertEqual(m["operation"], phase)
                self.assertEqual(m["installation_id"], d["installation_id"])
                self.assertEqual(m["security_epoch_id"], d["security_epoch_id"])
                self.assertEqual((m["server_signing_kid"], m["server_encryption_kid"]),
                                 (d["signing_kid"], d["encryption_kid"]))
                self.assertEqual(m["client_encryption_kid"], p.kid(client_enc))
                if phase == "bootstrap.begin":
                    self.assertIsNone(m["session_id"])
                    result = {"session_id":session,"auth_revision":None,"kind":"pre_auth","csrf":csrf,
                              "client_challenge":m["payload"]["client_challenge"],"server_challenge":challenge}
                else:
                    self.assertEqual((m["session_id"], m["csrf"], m["payload"]), (session, csrf, {"server_challenge":challenge}))
                    result = {"confirmed":True}
                write(v2.seal(response(m, result, at), sign, client_enc, at, origin=ORIGIN, direction=p.P2B))
                if phase == "bootstrap.begin":
                    token = read()
            process.stdin.close()
            self.assertEqual(process.wait(timeout=10), 0, process.stderr.read())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            for fd in (process.stdin, process.stdout, process.stderr):
                fd.close()


@unittest.skipUnless(shutil.which("node") and (ROOT/"portal/node_modules/jose").is_dir(),
                     "B62 Node toolchain required")
class ReviewedTransferClient(unittest.TestCase):
    def test_only_explicit_v1_client_sends_reviewed_transfer_operations(self):
        sign, enc = key(), key()
        d = descriptor(sign, enc, profile=p.PROFILE, version=p.VERSION)
        d["origin"] = "https://betaportal.localterritorymanager.com"
        source = """
          import assert from 'node:assert/strict';
          import {createInterface} from 'node:readline';
          import {createContentClient} from './portal/frontend/content_crypto.mjs';
          const lines = createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]();
          const read = async () => JSON.parse((await lines.next()).value);
          const {descriptor:d,fingerprint}=await read();
          globalThis.location={origin:d.origin};
          let calls=0;
          globalThis.fetch=async (endpoint,request)=>{
            assert.equal(endpoint,'/v1/content');
            calls++;
            process.stdout.write(JSON.stringify(request.body)+'\\n');
            return new Response(await read(),{headers:{'content-type':'application/jose','cache-control':'no-store'}});
          };
          const normal=await createContentClient(d,fingerprint);
          await normal.bootstrap();
          await assert.rejects(normal.send('auth.transfer.redeem',{}),/DENIED/);
          await assert.rejects(normal.send('auth.transfer.register',{}),/DENIED/);
          assert.equal(calls,2);
          normal.discard();
          const transfer=await createContentClient(d,fingerprint,{reviewedTransfer:true});
          await transfer.bootstrap();
          assert.deepEqual(await transfer.send('auth.transfer.redeem',{}),{wireTest:'redeem'});
          assert.deepEqual(await transfer.send('auth.transfer.register',{}),{wireTest:'register'});
          assert.equal(calls,6);
          transfer.discard();
        """
        with subprocess.Popen(["node","--input-type=module","-e",source],cwd=ROOT,text=True,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as process:
            try:
                def write(value):
                    process.stdin.write(json.dumps(value)+"\n")
                    process.stdin.flush()
                write({"descriptor":d,"fingerprint":p.digest(d)})
                for operation in ("bootstrap.begin","bootstrap.confirm","bootstrap.begin",
                                  "bootstrap.confirm","auth.transfer.redeem","auth.transfer.register"):
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout,selectors.EVENT_READ)
                        self.assertTrue(selector.select(10),"Expected a request")
                        line=process.stdout.readline()
                    self.assertTrue(line,process.stderr.read() if process.poll() is not None else "EOF")
                    parsed=p.decrypt(json.loads(line),enc)
                    at=int(time.time())
                    if operation=="bootstrap.begin":
                        offered=parsed.peek()["payload"]
                        client_sign,client_enc=offered["signing_jwk"],offered["encryption_jwk"]
                        session,csrf,challenge=uid(),p.b64(bytes(32)),p.b64(bytes([1])*32)
                        result=dict(session_id=session,auth_revision=None,kind="pre_auth",csrf=csrf,
                                    client_challenge=offered["client_challenge"],server_challenge=challenge)
                    else:
                        result={"confirmed":True} if operation=="bootstrap.confirm" else {"wireTest":operation.rsplit(".",1)[-1]}
                    request=parsed.verify(client_sign,at)
                    self.assertEqual(request["operation"],operation)
                    self.assertEqual(request["session_id"],None if operation=="bootstrap.begin" else session)
                    write(p.seal(response(request,result,at),sign,client_enc,at))
                process.stdin.close()
                self.assertEqual(process.wait(timeout=10),0,process.stderr.read())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
