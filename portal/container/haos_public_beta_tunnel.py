"""Opt-in connector for the fictional public Beta, never the ordinary Portal."""
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from portal.public_beta_login import BETA_HOST
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_public_beta_login import SOCKET_NAME

CONFIG = Path("/config/public-beta")
CLOUDFLARED = "/usr/local/bin/cloudflared"


def tunnel_config(credentials, runtime, ca_bundle, *, tunnel):
    if type(tunnel) is not str or str(UUID(tunnel)) != tunnel:
        raise ValueError("A canonical Beta-only tunnel ID is required")
    return {
        "tunnel": tunnel, "credentials-file": str(credentials), "metrics": "127.0.0.1:0",
        "ingress": [
            {"hostname": BETA_HOST, "service": f"unix+tls:{runtime / SOCKET_NAME}",
             "originRequest": {"originServerName": BETA_HOST, "caPool": str(ca_bundle),
                               "noTLSVerify": False}},
            {"service": "http_status:404"},
        ],
    }


def _ephemeral_origin_identity(runtime):
    """Use a fresh private CA for this app run only; never install browser trust."""
    now = datetime.now(timezone.utc)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LTM fictional beta origin CA")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, BETA_HOST)])
    ca_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())

    def build(subject, public_key, expires):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(ca_name)
                .public_key(public_key).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + expires))

    ca = (build(ca_name, ca_key.public_key(), timedelta(days=8))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, key_cert_sign=True, crl_sign=True,
                                       encipher_only=False, decipher_only=False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    leaf = (build(leaf_name, leaf_key.public_key(), timedelta(days=7))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(BETA_HOST)]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                           critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))

    def write(name, raw):
        path = runtime / name
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(raw)
        return path

    return (write("origin.pem", leaf.public_bytes(serialization.Encoding.PEM)),
            write("origin.key", leaf_key.private_bytes(serialization.Encoding.PEM,
                  serialization.PrivateFormat.PKCS8, serialization.NoEncryption())),
            write("origin-ca.pem", ca.public_bytes(serialization.Encoding.PEM)))


def _stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _wait_for_origin(runtime, origin):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and origin.poll() is None:
        try:
            sock, handoff = runtime / SOCKET_NAME, runtime / "portal-device-login.json"
            if stat.S_ISSOCK(sock.lstat().st_mode):
                _private(handoff)
                return
        except FileNotFoundError:
            pass
        time.sleep(.05)
    raise RuntimeError("The fictional login origin did not start")


def _tunnel_inputs(config, *, reviewed=False):
    _safe_ancestors(config)
    _private(config, directory=True)
    credentials = config / "tunnel.json"
    _private(credentials)
    with credentials.open("rb") as file:
        raw = file.read(4097)
    if len(raw) > 4096:
        raise ValueError("Invalid tunnel credential size")
    info = json.loads(raw)
    if type(info) is not dict:
        raise ValueError("Invalid tunnel credential")
    if reviewed:
        tunnel = info.get("TunnelID")
        if (type(tunnel) is not str or str(UUID(tunnel)) != tunnel
                or not all(type(info.get(k)) is str and info[k].strip() for k in ("AccountTag", "TunnelSecret"))):
            raise ValueError("Incomplete operator tunnel")
    return credentials, info.get("TunnelID")


def provisioned_beta_tunnel():
    """Inspect only the fixed operator-owned slot. Never start a connector here."""
    if (os.environ.get("LTM_PUBLIC_BETA_PREVIEW") != "1"
            or os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1"
            or not os.access(CLOUDFLARED, os.X_OK)):
        return None
    try:
        return _tunnel_inputs(CONFIG, reviewed=True)[1]
    except (ValueError, OSError, TypeError):
        return None

@contextmanager
def serve_local_congregation_origin(runtime, *, manage=False):
    """Normal guarded login on a private Unix TLS socket, with no public connector."""
    from portal.haos_deployment import isolated_owned_login_image
    from portal.storage import _private_directory
    from scripts.ltm2_private_device_login import BUNDLE, MAX_BUNDLE
    from scripts.ltm2_public_beta_login import serve_guarded_origin

    if isolated_owned_login_image():
        raise ValueError("An isolated fixture login cannot use the normal local origin")
    slot = Path("/config/ltm-deployment/paired-origin")
    _private_directory(slot)
    with BUNDLE.open("rb") as source:
        bundle = source.read(MAX_BUNDLE+1)
    if not 1 <= len(bundle) <= MAX_BUNDLE:
        raise ValueError("Invalid staged login bundle")
    with tempfile.TemporaryDirectory(dir=slot,prefix="paired-run-") as home:
        work = Path(home)
        certificate,key,ca = _ephemeral_origin_identity(work)
        with serve_guarded_origin(runtime,bundle=bundle,certificate=certificate,key=key,
                                  ca_bundle=ca,runtime_directory=work) as endpoint:
            yield (lambda: endpoint.is_socket()) if manage else endpoint


@contextmanager
def serve_congregation_beta(runtime, *, config=CONFIG, manage=False, reviewed_tunnel=None):
    """Use the existing Beta connector, serving the already paired account worker."""
    from portal.haos_deployment import isolated_owned_login_image
    from scripts.ltm2_private_device_login import BUNDLE, MAX_BUNDLE
    from scripts.ltm2_public_beta_login import serve_guarded_origin

    if config != CONFIG or isolated_owned_login_image():
        raise ValueError("The normal paired Beta uses its existing operator-owned connector")
    credentials, tunnel = _tunnel_inputs(config, reviewed=reviewed_tunnel is not None)
    if reviewed_tunnel is not None and tunnel != reviewed_tunnel:
        raise ValueError("The reviewed Beta connector changed")
    with BUNDLE.open("rb") as source:
        bundle = source.read(MAX_BUNDLE+1)
    if not 1 <= len(bundle) <= MAX_BUNDLE:
        raise ValueError("Invalid staged login bundle")
    with ExitStack() as cleanup:
        work = Path(cleanup.enter_context(tempfile.TemporaryDirectory(dir=config, prefix="paired-run-")))
        certificate, key, ca = _ephemeral_origin_identity(work)
        route = work / "tunnel-config.yml"
        route.write_text(json.dumps(tunnel_config(credentials, work, ca, tunnel=tunnel)), encoding="utf-8")
        route.chmod(0o600)
        cmd = [CLOUDFLARED, "tunnel", "--no-autoupdate", "--config", str(route)]
        subprocess.run([*cmd, "ingress", "validate"], check=True, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        endpoint = cleanup.enter_context(serve_guarded_origin(runtime, bundle=bundle,
            certificate=certificate, key=key, ca_bundle=ca, runtime_directory=work))
        connector = subprocess.Popen([*cmd, "run", tunnel], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cleanup.callback(_stop, connector)
        if connector.poll() is not None:
            raise OSError("The Beta connector exited during paired startup")
        yield (lambda: connector.poll() is None and endpoint.is_socket()) if manage else endpoint


def run(config=CONFIG):
    credentials, tunnel = _tunnel_inputs(config)
    with ExitStack() as cleanup:
        runtime = Path(cleanup.enter_context(tempfile.TemporaryDirectory(
            dir=config, prefix="run-")))
        certificate, key, ca = _ephemeral_origin_identity(runtime)
        route = runtime / "tunnel-config.yml"  # JSON is a YAML subset.
        route.write_text(json.dumps(tunnel_config(credentials, runtime, ca, tunnel=tunnel)),
                         encoding="utf-8")
        route.chmod(0o600)
        cmd = [CLOUDFLARED, "tunnel", "--no-autoupdate", "--config", str(route)]
        subprocess.run([*cmd, "ingress", "validate"], check=True, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        origin = subprocess.Popen([sys.executable, "-m", "scripts.ltm2_public_beta_login",
            "--public-beta-fictional", "--runtime-directory", str(runtime), "--beta-config", str(config),
            "--certificate", str(certificate), "--key", str(key),
            "--ca-bundle", str(ca)], stdin=subprocess.DEVNULL)
        cleanup.callback(_stop, origin)
        _wait_for_origin(runtime, origin)
        connector = subprocess.Popen([*cmd, "run", tunnel], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cleanup.callback(_stop, connector)
        # One connector per start. If either process exits, close its peer.
        while origin.poll() is None and connector.poll() is None:
            time.sleep(.25)
        raise RuntimeError("A Beta tunnel process exited; no alternate route was started")


def main():
    import signal

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        run()
    except (ValueError, OSError, subprocess.SubprocessError, RuntimeError):
        print("Public fictional Portal beta unavailable: check the private Beta tunnel inputs.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
