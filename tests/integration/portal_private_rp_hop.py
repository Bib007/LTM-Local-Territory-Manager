"""One fixed synthetic test hop. Not shipped in any Supervisor app."""
import argparse
import asyncio
from hashlib import sha256
from http.client import HTTPResponse
import json
from pathlib import Path
import socket
import ssl

HOST = "ltm-portal-fixture.test"
BACKEND = "127.0.0.1"
PORTAL = "172.30.33.20"
PHONE_MODEL = "172.30.33.21"
OTHER = "172.30.33.22"
PORT = 9444
CA = Path("/proof/ca_bundle.pem")


async def _pump(source, sink):
    while chunk := await source.read(16384):
        sink.write(chunk)
        await sink.drain()
    if sink.can_write_eof():
        sink.write_eof()


async def _relay(front_reader, front_writer, *, expected_client, backend_port, slots):
    upstream = None
    tasks = []
    try:
        if front_writer.get_extra_info("peername")[0] != expected_client or slots.locked():
            return
        async with slots, asyncio.timeout(8):
            back_reader, upstream = await asyncio.open_connection(BACKEND, backend_port)
            tasks = [asyncio.create_task(_pump(front_reader, upstream)),
                     asyncio.create_task(_pump(back_reader, front_writer))]
            await asyncio.gather(*tasks)
    except (OSError, TimeoutError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        if upstream is not None:
            upstream.close()
        front_writer.close()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


async def relay():
    # The CLI has no input for addresses or destination. The fixed Portal
    # address can exist only on the dedicated bridge created by this test.
    slots = asyncio.Semaphore(8)
    async def accept(reader, writer):
        await _relay(reader, writer, expected_client=PHONE_MODEL, backend_port=PORT, slots=slots)
    async with await asyncio.start_server(accept, PORTAL, PORT, family=socket.AF_INET) as server:
        await asyncio.sleep(40)
        server.close()


def request_from_device(*, address=PORTAL, source=PHONE_MODEL, port=PORT, ca=CA,
                        sni=HOST, authority=None, path="/fixture-v2-sign-in"):
    if authority is None:
        authority = f"{HOST}:{port}"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.hostname_checks_common_name = False
    context.verify_flags |= ssl.VERIFY_X509_STRICT
    if ca is not None:
        context.load_verify_locations(cafile=str(ca))
    with socket.create_connection((address, port), timeout=3, source_address=(source, 0)) as raw:
        with context.wrap_socket(raw, server_hostname=sni) as tls:
            pin = sha256(tls.getpeercert(binary_form=True)).hexdigest()
            tls.sendall((f"GET {path} HTTP/1.1\r\nHost: {authority}\r\n"
                         "Connection: close\r\n\r\n").encode("ascii"))
            with HTTPResponse(tls) as response:
                response.begin()
                data = response.read(4097)
                if len(data) > 4096:
                    raise RuntimeError("Proof reply too large")
                return response.status, data, pin


def inspect(*, direct=False):
    route = dict(address=BACKEND, source=BACKEND) if direct else {}
    status, data, leaf = request_from_device(**route)
    metadata = json.loads(data)
    if (status != 200 or metadata["descriptor"]["origin"] != f"https://{HOST}:{PORT}"
            or metadata["auth_only"] is not True or metadata["synthetic_ib_display"] is not False):
        raise RuntimeError("Incorrect dedicated origin")
    if not direct:
        for kwargs in ({"ca": None}, {"sni": "not-portal-fixture.test"}):
            try:
                request_from_device(**kwargs)
            except ssl.SSLCertVerificationError:
                pass
            else:
                raise RuntimeError("The fictional client accepted incorrect TLS trust")
        if request_from_device(authority=f"ha-control.test:{PORT}")[0] == 200:
            raise RuntimeError("The browser-control alias was incorrectly accepted as Portal")
        if request_from_device(path="/v1/sync/exchange")[0] != 404:
            raise RuntimeError("A browser request unexpectedly reached peer sync")
    return {"leaf": leaf, "metadata_sha256": sha256(data).hexdigest(),
            "device_route": not direct, "authority": f"{HOST}:{PORT}"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("role", choices=("relay", "device", "direct", "other"))
    args = parser.parse_args()
    if args.role == "relay":
        asyncio.run(relay())
    elif args.role in ("device", "direct"):
        print(json.dumps(inspect(direct=args.role == "direct"), sort_keys=True))
    else:
        try:
            request_from_device(source=OTHER)
        except (ssl.SSLEOFError, ConnectionResetError, BrokenPipeError):
            print("non-approved fixture client denied")
        else:
            raise RuntimeError("An unapproved fixture client reached Portal")
