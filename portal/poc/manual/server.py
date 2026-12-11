"""A61 manual synthetic experiment. Never import portal runtime or Desktop.
Run from portal/poc: python -m manual.server. All application state is RAM-only.
"""
import argparse
import datetime as dt
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import re
import secrets
import socket
import ssl
import tempfile
from threading import RLock, Thread
import time
from contextlib import contextmanager

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from webauthn import verify_registration_response, verify_authentication_response
from webauthn.helpers import parse_registration_credential_json, parse_authentication_credential_json
from profile import ECKey, Receiver, context, digest, key, message, public, seal

import base64

HERE = Path(__file__).resolve().parent
JOSE = HERE.parent / "node_modules" / "jose" / "dist" / "webapi"
CANARY_PATTERN = re.compile(r"LTM_A61_SYNTHETIC_[0-9a-f]{32}")
LIMIT = 65536
PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
POSTS = {"/keys", "/register/options", "/register/complete", "/login/options",
         "/login/complete", "/exchange", "/logout", "/reset", "/inspect"}


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def now():
    return int(time.time())


def jwk(k):
    obj = k.as_dict(private=False)
    return {f: obj[f] for f in ("kty", "crv", "x", "y")}


def import_public(obj):
    if not isinstance(obj, dict) or set(obj) != {"kty", "crv", "x", "y"}:
        raise ValueError()
    if obj["kty"] != "EC" or obj["crv"] != "P-256":
        raise ValueError()
    return ECKey.import_key(obj)


class State:
    def __init__(self):
        self.lock = RLock()
        self.proxy_lock = RLock()
        self.gate = secrets.token_urlsafe(24)
        self.sign, self.enc = key(), key()
        self.keys = {"sig": jwk(self.sign), "enc": jwk(self.enc)}
        self.pin = digest(self.keys)
        self.credentials = {}
        self.pending = {}
        self.sessions = {}
        self.captures = []

    def reset(self):
        # Keep the printed transport gate and trust fingerprint usable; wipe test identities,
        # challenges, sessions and observation journal. Process exit also destroys JOSE keys.
        self.credentials.clear()
        self.pending.clear()
        self.sessions.clear()
        self.captures.clear()

    def prune(self):
        for table in (self.pending, self.sessions):
            for handle, entry in list(table.items()):
                if entry["expires"] <= now():
                    del table[handle]

    def options(self, mode, data, rp):
        self.prune()
        if len(self.pending) >= 32 or len(self.credentials) >= 16 and mode == "register":
            raise ValueError()
        ticket = secrets.token_urlsafe(24)
        challenge = secrets.token_bytes(32)
        entry = {"mode": mode, "challenge": challenge, "expires": now()+120}
        if mode == "register":
            entry["account"] = secrets.token_bytes(32)
            self.pending[ticket] = entry
            return {"ticket": ticket, "challenge": b64(challenge), "account": b64(entry["account"]), "rp": rp}
        if not self.credentials:
            raise ValueError()
        browser_keys = data["keys"]
        if not isinstance(browser_keys, list) or len(browser_keys) != 2 or browser_keys[0] == browser_keys[1]:
            raise ValueError()
        entry["sign"], entry["enc"] = map(import_public, browser_keys)
        self.pending[ticket] = entry
        signed = message(context("portal_to_browser", session=ticket), now=now(),
                         payload={"challenge": b64(challenge), "browser_keys": browser_keys})
        return {"ticket": ticket, "envelope": seal(signed, self.sign, entry["enc"])}

    def complete(self, mode, data, rp, origin):
        self.prune()
        entry = self.pending.pop(data["ticket"], None)
        if not entry or entry["mode"] != mode:
            raise ValueError()
        raw = data["credential"]
        if mode == "register":
            if len(self.credentials) >= 16:
                raise ValueError()
            verified = verify_registration_response(
                credential=parse_registration_credential_json(json.dumps(raw)),
                expected_challenge=entry["challenge"], expected_rp_id=rp,
                expected_origin=origin, require_user_verification=True)
            ident = b64(verified.credential_id)
            if ident in self.credentials:
                raise ValueError()
            self.credentials[ident] = {"account": entry["account"],
                                       "public": verified.credential_public_key,
                                       "count": verified.sign_count}
            return {"registered": True}
        cred = self.credentials[raw["rawId"]]
        if raw["response"].get("userHandle") != b64(cred["account"]) or len(self.sessions) >= 32:
            raise ValueError()
        verified = verify_authentication_response(
            credential=parse_authentication_credential_json(json.dumps(raw)),
            expected_challenge=entry["challenge"], expected_rp_id=rp,
            expected_origin=origin, credential_public_key=cred["public"],
            credential_current_sign_count=cred["count"], require_user_verification=True)
        if b64(verified.credential_id) != raw["rawId"]:
            raise ValueError()
        cred["count"] = verified.new_sign_count
        handle = secrets.token_urlsafe(24)
        self.sessions[handle] = {"receiver": Receiver(self.enc, entry["sign"], context(session=handle)),
                                 "enc": entry["enc"], "expires": now()+900, "exchanges": 0}
        return {"session": handle}

    def exchange(self, handle, raw):
        self.prune()
        session = self.sessions[handle]
        if session["exchanges"] >= 100:
            raise ValueError()
        obj = session["receiver"].open(raw.decode("ascii"), now=now())
        session["exchanges"] += 1
        payload = obj["payload"]
        if not isinstance(payload, dict) or set(payload) != {"message"} or not isinstance(payload["message"], str) or not CANARY_PATTERN.fullmatch(payload["message"]):
            raise ValueError()
        reply = message(context("portal_to_browser", session=handle), now=now(),
                        payload={"echo": payload["message"], "request_id": obj["request_id"]})
        return seal(reply, self.sign, session["enc"]).encode("ascii")


def certificates(directory, host):
    """Ephemeral local CA and separate edge/origin leaf certificates."""
    current = dt.datetime.now(dt.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LTM A61 TEST ONLY "+secrets.token_hex(4))])
    def builder(subject, issuer, pub):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(pub)
                .serial_number(x509.random_serial_number()).not_valid_before(current-dt.timedelta(minutes=5))
                .not_valid_after(current+dt.timedelta(days=2)))
    ca = (builder(name, name, ca_key.public_key())
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    capath = directory / "A61-TEST-CA.cer"
    capath.write_bytes(ca.public_bytes(serialization.Encoding.DER))
    pem = directory / "ca.pem"
    pem.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    def leaf(label, hostname):
        private = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
        cert = (builder(subject, name, private.public_key())
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, None, None), critical=True)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256()))
        certpath, keypath = directory/(label+".pem"), directory/(label+".key")
        certpath.write_bytes(cert.public_bytes(serialization.Encoding.PEM)+pem.read_bytes())
        keypath.touch(mode=0o600)
        keypath.write_bytes(private.private_bytes(serialization.Encoding.PEM,
                          serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return certpath, keypath
    return capath, pem, ca.fingerprint(hashes.SHA256()).hex(), leaf("edge", host), leaf("origin", "localhost")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(8)
        return sock, address


@contextmanager
def serve(handler, bind, port, cert):
    srv = Server((bind, port), handler)
    try:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(*cert)
        srv.socket = tls.wrap_socket(srv.socket, server_side=True)
        thread = Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield srv
        finally:
            srv.shutdown()
            thread.join()
    finally:
        srv.server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json_reply(self, data):
        self.reply(200, json.dumps(data).encode())

    def denied(self):
        self.reply(400, b"DENIED", "text/plain")

    def body(self):
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            raise ValueError()
        size = int(self.headers["Content-Length"])
        if not 0 <= size <= LIMIT:
            raise ValueError()
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise ValueError()
        return raw


def handlers(state, host, address, upstream=None, ca=None):
    """Origin and controlled edge use an exact host/origin; no arbitrary forwarding."""
    origin = "https://"+address
    class Base(Handler):
        def check(self, post=False):
            if self.headers.get_all("Host") != [address]:
                raise ValueError()
            if post:
                if self.headers.get_all("Origin") != [origin] or self.path not in POSTS:
                    raise ValueError()
                if not hmac.compare_digest(self.headers.get("X-A61-Gate", "").encode(), state.gate.encode()):
                    raise ValueError()

    class Origin(Base):
        def do_GET(self):
            try:
                self.check()
                static = {"/": ("index.html", "text/html; charset=utf-8"),
                          "/app.js": ("app.js", "text/javascript"),
                          "/style.css": ("style.css", "text/css")}
                if self.path in static:
                    file, mime = static[self.path]
                    return self.reply(200, (HERE/file).read_bytes(), mime)
                if self.path.startswith("/jose/"):
                    path = (JOSE/self.path.removeprefix("/jose/")).resolve()
                    if path.is_relative_to(JOSE.resolve()) and path.suffix == ".js" and path.is_file():
                        return self.reply(200, path.read_bytes(), "text/javascript")
                self.reply(404, b"NOT FOUND", "text/plain")
            except Exception:
                self.denied()

        def do_POST(self):
            try:
                self.check(True)
                raw = self.body()
                with state.lock:
                    if self.path == "/exchange":
                        if self.headers.get("Content-Type") != "application/jose":
                            raise ValueError()
                        return self.reply(200, state.exchange(self.headers.get("X-A61-Session"), raw), "application/jose")
                    if self.headers.get("Content-Type") != "application/json":
                        raise ValueError()
                    data = json.loads(raw)
                    if self.path == "/keys":
                        out = state.keys
                    elif self.path.endswith("/options"):
                        out = state.options(self.path.split("/")[1], data, host)
                    elif self.path.endswith("/complete"):
                        out = state.complete(self.path.split("/")[1], data, host, origin)
                    elif self.path == "/logout":
                        state.sessions.pop(self.headers.get("X-A61-Session"), None)
                        out = {"logged_out": True}
                    elif self.path == "/reset" and data == {"confirm": "RESET SYNTHETIC"}:
                        state.reset()
                        out = {"reset": True}
                    else:
                        raise ValueError()
                    self.json_reply(out)
            except Exception:
                self.denied()

    class Proxy(Base):
        def forward(self):
            try:
                post = self.command == "POST"
                self.check(post)
                raw = self.body() if post else None
                if self.path == "/inspect" and post:
                    with state.proxy_lock, state.lock:
                        return self.json_reply({"captures": state.captures[-8:]})
                # Serialize reset and exchange observations so reset cannot race an old capture.
                with state.proxy_lock if post else _no_lock():
                    conn = http.client.HTTPSConnection("localhost", upstream,
                        context=ssl.create_default_context(cafile=str(ca)), timeout=8)
                    try:
                        headers = {n: self.headers[n] for n in ("Host", "Origin", "Content-Type",
                                   "X-A61-Gate", "X-A61-Session") if n in self.headers}
                        conn.request(self.command, self.path, body=raw, headers=headers)
                        res = conn.getresponse()
                        out = res.read(LIMIT+1)
                        if len(out) > LIMIT:
                            raise ValueError()
                        if post and self.path == "/exchange":
                            with state.lock:
                                state.captures.append({"request": raw.decode("ascii", "replace"),
                                                       "response": out.decode("ascii", "replace"),
                                                       "status": res.status})
                                del state.captures[:-8]
                        self.reply(res.status, out, res.getheader("Content-Type"))
                    finally:
                        conn.close()
            except Exception:
                self.denied()
        do_GET = do_POST = forward

    return Origin, Proxy


@contextmanager
def _no_lock():
    yield


def validate_bind(host, bind, lan):
    ip = ipaddress.IPv4Address(bind)
    if not lan:
        if host != "localhost" or ip != ipaddress.IPv4Address("127.0.0.1"):
            raise ValueError("Default is localhost only; LAN requires --lan.")
        return
    if not any(ip in net for net in PRIVATE_NETS):
        raise ValueError("LAN requires an explicit RFC1918 IPv4 interface, not a wildcard.")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:local|test)", host):
        raise ValueError("Use a dedicated DNS hostname ending .local or .test, never an IP or production domain.")
    resolved = {x[4][0] for x in socket.getaddrinfo(host, None, socket.AF_INET)}
    if resolved != {bind}:
        raise ValueError("Test hostname must resolve to exactly the selected LAN IPv4 address on the Mac.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan", action="store_true")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()
    validate_bind(args.host, args.bind, args.lan)
    if not (JOSE/"index.js").is_file():
        parser.error("Install the existing portal/poc npm dependencies first.")
    state = State()
    with tempfile.TemporaryDirectory(prefix="ltm-a61-manual-") as tmp:
        ca_der, ca_pem, cert_pin, edge, backend = certificates(Path(tmp), args.host)
        # Bind the external port before constructing the exact origin (port 0 is for tests).
        with socket.socket() as sock:
            sock.bind((args.bind, args.port))
            port = sock.getsockname()[1]
        address = f"{args.host}:{port}"
        origin_handler, _ = handlers(state, args.host, address)
        with serve(origin_handler, "127.0.0.1", 0, backend) as origin:
            _, proxy_handler = handlers(state, args.host, address, origin.server_port, ca_pem)
            with serve(proxy_handler, args.bind, port, edge) as proxy:
                print("READY "+json.dumps({"url": "https://"+address, "rp_id": args.host,
                      "gate": state.gate, "jose_fingerprint": state.pin,
                      "ca_sha256": cert_pin, "ca_file": str(ca_der), "edge_cert": str(edge[0]),
                      "ca_pem": str(ca_pem), "lan": args.lan}), flush=True)
                print("TEST ONLY. Trust the CA only on test devices; Ctrl-C stops and removes temporary files.", flush=True)
                try:
                    while True:
                        time.sleep(1)
                except KeyboardInterrupt:
                    pass


if __name__ == "__main__":
    main()
