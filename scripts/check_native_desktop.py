#!/usr/bin/env python3
"""Isolated native-bundle smoke test. Never reads the user's LTM data."""
import argparse
import base64
import struct
import zlib
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


OVERTURE_ERROR_KEY = 'Overture-hentningen mislykkedes ({code}). Ingen lokale data er ændret.'
OVERTURE_CODES = frozenset({
    'OV-TLS', 'OV-PACKAGE', 'OV-NET', 'OV-TIMEOUT', 'OV-SOURCE', 'OV-SOURCE-TEMP',
    'OV-WORKER-SIGNAL', 'OV-WORKER', 'OV-START', 'OV-NO-RESULT',
})
OVERTURE_LOCAL_ERRORS = {
    'Angiv vest,syd,øst,nord i WGS84.': 'invalid-bbox',
    'Vælg et lille gyldigt WGS84-udsnit (maks. 25 km²).': 'invalid-bbox',
    'Overture-klienten er ikke installeret i denne version.': 'client-unavailable',
    'En Overture-hentning kører allerede.': 'worker-busy',
}


def overture_failure_reason(raw):
    # CI must never print arbitrary response bodies, local paths or tokens.
    try:
        if len(raw) > 8192:
            return 'unclassified'
        data = json.loads(raw)
        ui = data.get('ui_error')
        if isinstance(ui, dict) and ui.get('key') == OVERTURE_ERROR_KEY:
            params = ui.get('params')
            code = params.get('code') if isinstance(params, dict) else None
            if isinstance(code, str) and code in OVERTURE_CODES:
                return code
        error = data.get('error')
        if isinstance(error, str):
            return OVERTURE_LOCAL_ERRORS.get(error, 'unclassified')
    except (ValueError, AttributeError, RecursionError):
        pass
    return 'unclassified'


def request(base, url, token=None, body=None, timeout=8):
    headers = {}
    if token:
        headers["X-Distrikt-Token"] = token
    if body is not None:
        headers["Content-Type"] = "application/json"
    payload = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + url, data=payload, headers=headers)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if url != '/api/address-source/overture-preview':
            raise
        with error:
            reason = overture_failure_reason(error.read(8193))
        raise RuntimeError(f'Native Overture preview failed: HTTP {error.code} ({reason})') from None


def check(executable):
    executable = Path(executable).resolve()
    assert executable.is_file(), str(executable)
    with tempfile.TemporaryDirectory(prefix="ltm-native-fake-") as folder:
        data = Path(folder) / "fictional"
        def execute(*args):
            env=os.environ.copy()
            if env.get('LTM_OVERTURE_PREVIEW')=='1':
                # Model a Finder launch rather than relying on runner CA env vars.
                for key in ('SSL_CERT_FILE','SSL_CERT_DIR','AWS_CA_BUNDLE','REQUESTS_CA_BUNDLE','CURL_CA_BUNDLE','PYTHONPATH'):
                    env.pop(key,None)
            return subprocess.run([str(executable), *args], capture_output=True, timeout=50,env=env)
        def launch():
            result = execute("--data-dir", str(data), "--no-browser")
            assert result.returncode == 0, result.stderr[:1000]
            path = data / "run.json"
            for _ in range(100):
                if path.is_file():
                    try:
                        return json.loads(path.read_text())
                    except (ValueError, OSError):
                        pass
                time.sleep(.1)
            raise AssertionError("Native LTM never started")
        info = None
        try:
            resources=execute('--ltm-check-network-resources')
            assert resources.returncode==0,resources.stderr[:1000]
            verified=json.loads(resources.stdout)
            assert verified['ok'] is True
            info = launch()
            assert info["url"].startswith("http://127.0.0.1:")
            ping=request(info["url"], "/api/ping")
            assert ping['app']=='Distrikt'
            assert ping.get('import_build')==verified['build'], 'Running server has a different build identity'
            saved = request(info["url"], "/api/mutate", info["token"], {
                "action": "card.save", "data": {"number": "990", "temporary": True}
            })
            assert saved.get("result", {}).get("id"), saved
            # Render a public date preview in the actual frozen executable,
            # without OAuth credentials, network calls or any real district data.
            manual=request(info["url"],"/api/mutate",info["token"],{
                "action":"card.save","data":{"number":"991","addresses":[{"road":"Fiktivvej","numbers":"1","count":1,"type":"Hus"}]}
            })["result"]["id"]
            recipe=request(info["url"],"/api/share/prepare",info["token"],{"card_id":manual})
            def chunk(kind,payload):
                return struct.pack(">I",len(payload))+kind+payload+struct.pack(">I",zlib.crc32(kind+payload)&0xffffffff)
            pixels=(b"\x00"+b"\xff"*(2200*3))*1560
            png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",2200,1560,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(pixels))+chunk(b"IEND",b"")
            result=request(info["url"],"/api/share/date-preview",info["token"],{
                "card_id":manual,"fingerprint":recipe["fingerprint"],"date_fingerprint":recipe["date_fingerprint"],
                "png":"data:image/png;base64,"+base64.b64encode(png).decode()
            },timeout=30)
            assert result["png"].startswith("data:image/png;base64,"), "Native public date preview failed"
            if os.environ.get('LTM_OVERTURE_PREVIEW')=='1':
                before=request(info['url'],'/api/state',info['token'])
                result=request(info['url'],'/api/address-source/overture-preview',info['token'],
                               {'bbox':'4.885,52.365,4.895,52.375'},timeout=150)
                assert result['accepted']>0 and result['database_writes']==0
                assert result['geojson']['features']
                after=request(info['url'],'/api/state',info['token'])
                assert before['cards']==after['cards'] and before['revision']==after['revision']
                print('PASS: real local-server Overture route, licensed records: '+str(result['accepted']))
                request(info['url'],'/api/mutate',info['token'],{'action':'settings.save','data':{'address_provider':'overture'}})
                boundary=[[4.885,52.365],[4.895,52.365],[4.895,52.375],[4.885,52.375]]
                request(info['url'],'/api/mutate',info['token'],{'action':'geo.main.save','data':{'points':boundary}})
                job=request(info['url'],'/api/geo/download',info['token'],{'kind':'boundary','data':{}})['job_id']
                for _ in range(240):
                    result=request(info['url'],'/api/geo/job?id='+job,info['token'])
                    if result.get('status')!='running':break
                    time.sleep(1)
                assert result['status']=='done',result
                assert result['result']['count']>0,result
                print('PASS: Overture boundary download through the local server')
                boundary=[[13.625,52.762],[13.645,52.762],[13.645,52.778],[13.625,52.778]]
                request(info['url'],'/api/mutate',info['token'],{'action':'geo.main.save','data':{'points':boundary}})
                job=request(info['url'],'/api/geo/download',info['token'],{'kind':'boundary','data':{}})['job_id']
                for _ in range(240):
                    result=request(info['url'],'/api/geo/job?id='+job,info['token'])
                    if result.get('status')!='running':break
                    time.sleep(1)
                assert result['status']=='done' and result['result']['count']>0,result
                geo=request(info['url'],'/api/geo',info['token'])
                assert any(a.get('country_code')=='DE' and a.get('source_notices') for a in geo['addresses'])
                assert geo['info']['source_notices']
                print('PASS: Biesenthal addresses saved with explicit attribution: '+str(result['result']['count']))
            # The same executable must also support the isolated PDF worker.
            worker = execute("--ltm-read-s13")
            assert worker.returncode == 0, worker.stderr[:1000]
            assert "error" in json.loads(worker.stdout), worker.stdout[:500]
            execute("--data-dir", str(data), "--stop")
            for _ in range(100):
                if not (data / "run.json").exists():
                    break
                time.sleep(.1)
            assert not (data / "run.json").exists(), "Server did not stop"
            info = launch()
            state = request(info["url"], "/api/state", info["token"])
            assert any(card["number"] == "990" for card in state["cards"]), "Existing card lost on restart"
            print("PASS: native offline launch, loopback, isolated PDF worker, stop and preserved fictional data")
        finally:
            if info is not None:
                execute("--data-dir", str(data), "--stop")
            # On Windows run.json is removed just before the server releases its
            # app.lock file. Allow the child to exit before deleting test data.
            lock = data / "app.lock"
            log = data / "start.log"
            for _ in range(100):
                try:
                    lock.unlink(missing_ok=True)
                    log.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(.1)
            else:
                raise AssertionError("Native child did not release test files after shutdown")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--executable", required=True)
    check(p.parse_args().executable)
