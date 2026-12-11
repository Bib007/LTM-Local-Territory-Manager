"""Chromium virtual authenticator + actual browser Web Crypto/JOSE interoperability.
No network listener, no real accounts. Playwright intercepts a synthetic localhost origin.
"""
import base64
import json
import secrets
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright, Error as BrowserError
from webauthn.helpers.exceptions import InvalidAuthenticationResponse, InvalidRegistrationResponse
from webauthn import verify_registration_response, verify_authentication_response
from webauthn.helpers import parse_registration_credential_json, parse_authentication_credential_json
from profile import key, public, context, message, seal, Receiver, ECKey

ORIGIN = "http://localhost:8799"
ACCOUNT = b"synthetic-account"
ROOT = Path(__file__).parent / "node_modules" / "jose" / "dist" / "webapi"


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class BrowserTests(unittest.TestCase):
    def test_passkey_and_browser_jose(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context()
            page = ctx.new_page()
            def route(r):
                from urllib.parse import urlparse
                p = urlparse(r.request.url)
                if p.netloc != "localhost:8799":
                    return r.abort()
                if p.path == "/":
                    return r.fulfill(status=200,content_type="text/html",body="<html><title>Synthetic</title></html>")
                if p.path.startswith("/jose/"):
                    path=(ROOT / p.path.removeprefix("/jose/")).resolve()
                    if path.is_relative_to(ROOT.resolve()) and path.is_file() and path.suffix==".js":
                        return r.fulfill(status=200,content_type="text/javascript",body=path.read_text())
                r.abort()
            page.route("**/*",route)
            page.goto(ORIGIN)
            cdp=ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            authenticator=cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
                "protocol":"ctap2","transport":"internal","hasResidentKey":True,
                "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True}})["authenticatorId"]
            # Browser keys remain in browser. Test harness independently pins portal public keys.
            browser_keys=page.evaluate("""async () => {
                const j=await import('/jose/index.js'); window.j=j;
                window.bs=await j.generateKeyPair('ES256');
                window.be=await j.generateKeyPair('ECDH-ES');
                return [await j.exportJWK(bs.publicKey),await j.exportJWK(be.publicKey)];
            }""")
            self.assertTrue(page.evaluate('!bs.privateKey.extractable && !be.privateKey.extractable'))
            ps,pe=key(),key()
            # Server-side challenge record binds the exact pending public keys and account.
            reg_challenge=secrets.token_bytes(32)
            reg=page.evaluate("""async ([c,u]) => {
                const dec=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/').padEnd(Math.ceil(s.length/4)*4,'=')),x=>x.charCodeAt(0));
                const cred=await navigator.credentials.create({publicKey:{
                    challenge:dec(c),rp:{name:'Synthetic LTM',id:'localhost'},
                    user:{id:dec(u),name:'synthetic',displayName:'Synthetic'},
                    pubKeyCredParams:[{type:'public-key',alg:-7}],
                    authenticatorSelection:{residentKey:'required',userVerification:'required'},
                    attestation:'none',timeout:10000}});
                return cred.toJSON();
            }""",[b64(reg_challenge),b64(ACCOUNT)])
            registration=verify_registration_response(
                credential=parse_registration_credential_json(json.dumps(reg)),
                expected_challenge=reg_challenge,expected_rp_id="localhost",
                expected_origin=ORIGIN,require_user_verification=True)
            challenge=secrets.token_bytes(32)
            pending={challenge:(ACCOUNT,browser_keys)}
            bsign,benc=map(ECKey.import_key,browser_keys)
            # Sign and encrypt the challenge to the specific pending browser keys.
            # Portal trust is injected by the independent test harness, not fetched from origin.
            bootstrap=message(context("portal_to_browser",session=b64(challenge)),
                              payload={"challenge":b64(challenge),"browser_keys":browser_keys})
            bootstrap_token=seal(bootstrap,ps,benc)
            open_in_browser="""async ([token,pub])=>{
                const j=window.j;
                const d=await j.compactDecrypt(token,be.privateKey,{keyManagementAlgorithms:['ECDH-ES'],contentEncryptionAlgorithms:['A256GCM']});
                const v=await j.compactVerify(d.plaintext,await j.importJWK(pub,'ES256'),{algorithms:['ES256']});
                return JSON.parse(new TextDecoder().decode(v.payload));
            }"""
            with self.assertRaises(BrowserError):
                page.evaluate(open_in_browser,[bootstrap_token,key().as_dict(private=False)])
            checked=page.evaluate(open_in_browser,[bootstrap_token,ps.as_dict(private=False)])
            self.assertEqual(checked,bootstrap)
            assertion_js="""async ([c,id,uv]) => {
                const dec=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/').padEnd(Math.ceil(s.length/4)*4,'=')),x=>x.charCodeAt(0));
                const cred=await navigator.credentials.get({publicKey:{
                    challenge:dec(c),rpId:'localhost',allowCredentials:[{type:'public-key',id:dec(id)}],
                    userVerification:uv,timeout:10000}});
                return cred.toJSON();
            }"""
            assertion=page.evaluate(assertion_js,[checked["payload"]["challenge"],reg["rawId"],"required"])
            def verify(raw, expected=challenge, origin=ORIGIN, rp="localhost", account=ACCOUNT):
                if expected not in pending or pending[expected][0]!=account:
                    raise ValueError("challenge/account")
                if raw["rawId"]!=reg["rawId"] or raw["response"].get("userHandle") not in (None,b64(account)):
                    raise ValueError("credential/account")
                result=verify_authentication_response(
                    credential=parse_authentication_credential_json(json.dumps(raw)),
                    expected_challenge=expected,expected_rp_id=rp,expected_origin=origin,
                    credential_public_key=registration.credential_public_key,
                    credential_current_sign_count=registration.sign_count,require_user_verification=True)
                return result,pending.pop(expected)[1]
            wrong_challenge=secrets.token_bytes(32)
            pending[wrong_challenge]=(ACCOUNT,browser_keys)
            for kwargs in ({"origin":"https://wrong.invalid"},{"rp":"wrong.invalid"},
                           {"expected":wrong_challenge}):
                with self.assertRaises(InvalidAuthenticationResponse):
                    verify(assertion,**kwargs)
            with self.assertRaises(ValueError):
                verify(assertion,account=b"wrong")
            invalid=dict(assertion,response=dict(assertion["response"],signature=b64(b"wrong")))
            with self.assertRaises(InvalidAuthenticationResponse):
                verify(invalid)
            verified,bound_keys=verify(assertion)
            self.assertEqual(verified.credential_id,registration.credential_id)
            with self.assertRaises(ValueError):
                verify(assertion)
            bsign,benc=map(ECKey.import_key,bound_keys)
            bctx=context(session=b64(secrets.token_bytes(32)))
            pctx=context("portal_to_browser",session=bctx["session_id"])
            receiver=Receiver(pe,bsign,bctx)
            obj=message(bctx)
            token=page.evaluate("""async ([obj,pub])=>{
                const j=window.j; const e=new TextEncoder();
                const signed=await new j.CompactSign(e.encode(JSON.stringify(obj)))
                  .setProtectedHeader({alg:'ES256',kid:obj.key_id}).sign(bs.privateKey);
                return new j.CompactEncrypt(e.encode(signed))
                  .setProtectedHeader({alg:'ECDH-ES',enc:'A256GCM',kid:'enc-1'})
                  .encrypt(await j.importJWK(pub,'ECDH-ES'));
            }""",[obj,pe.as_dict(private=False)])
            self.assertEqual(receiver.open(token),obj)
            reply=message(pctx)
            result=page.evaluate(open_in_browser,[seal(reply,ps,benc),ps.as_dict(private=False)])
            self.assertEqual(result,reply)
            # Separate non-UV authenticator and credential used solely as a negative fixture.
            # The discoverable passkey above can require UV at credential level.
            cdp.send("WebAuthn.removeVirtualAuthenticator",{"authenticatorId":authenticator})
            cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
                "protocol":"ctap2","transport":"usb","hasResidentKey":False,
                "hasUserVerification":False,"isUserVerified":False,"automaticPresenceSimulation":True}})
            reg2_challenge=secrets.token_bytes(32)
            reg2=page.evaluate("""async ([c,u]) => {
                const dec=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/').padEnd(Math.ceil(s.length/4)*4,'=')),x=>x.charCodeAt(0));
                const cred=await navigator.credentials.create({publicKey:{
                    challenge:dec(c),rp:{name:'Synthetic LTM',id:'localhost'},
                    user:{id:dec(u),name:'synthetic-negative',displayName:'Synthetic negative'},
                    pubKeyCredParams:[{type:'public-key',alg:-7}],
                    authenticatorSelection:{authenticatorAttachment:'cross-platform',residentKey:'discouraged',userVerification:'discouraged'},
                    attestation:'none',timeout:10000}});
                return cred.toJSON();
            }""",[b64(reg2_challenge),b64(b"synthetic-negative")])
            # This relaxed verification is only for generating a known valid negative fixture.
            reg2_verified=verify_registration_response(
                credential=parse_registration_credential_json(json.dumps(reg2)),
                expected_challenge=reg2_challenge,expected_rp_id="localhost",
                expected_origin=ORIGIN,require_user_verification=False)
            with self.assertRaises(InvalidRegistrationResponse):
                verify_registration_response(
                    credential=parse_registration_credential_json(json.dumps(reg2)),
                    expected_challenge=reg2_challenge,expected_rp_id="localhost",
                    expected_origin=ORIGIN,require_user_verification=True)
            challenge2=secrets.token_bytes(32)
            unverified=page.evaluate(assertion_js,[b64(challenge2),reg2["rawId"],"discouraged"])
            data=base64.urlsafe_b64decode(unverified["response"]["authenticatorData"]+"===")
            self.assertFalse(data[32]&4)
            kwargs=dict(credential=parse_authentication_credential_json(json.dumps(unverified)),
                        expected_challenge=challenge2,expected_rp_id="localhost",expected_origin=ORIGIN,
                        credential_public_key=reg2_verified.credential_public_key,
                        credential_current_sign_count=reg2_verified.sign_count)
            verify_authentication_response(**kwargs,require_user_verification=False)
            with self.assertRaises(InvalidAuthenticationResponse):
                verify_authentication_response(**kwargs,require_user_verification=True)
            browser.close()


if __name__ == "__main__":
    unittest.main()
