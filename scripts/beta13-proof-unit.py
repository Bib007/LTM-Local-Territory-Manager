from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
import json
import os
import sys
from access import Access
from operator_legacy_import import OPERATOR_ARCHIVE, OPERATOR_PROOF, operator_workspace
from portable import snapshot
from store import Store

phase, directory = sys.argv[1:]
volume = Path(directory) / "volume"
legacy = volume / "distrikt-beta"
archive = volume / OPERATOR_ARCHIVE
summary = Path(directory) / "expected.json"
password = "Fictional-test-password-beta12"
baseline = "8fe2157002799452d608603c3bc0ea5ce72d30cb"
candidate = "f"*40
if phase=="seed":
    volume.mkdir(mode=0o700)
    with closing(Store(legacy)) as store:
        card = store.mutate("card.save",{"number":"FICTION-12","temporary":True})["id"]
        publisher = store.mutate("publisher.save",{"name":"Fictional Publisher","group":"Fixture"})["id"]
        store.mutate("loan.issue",{"card_id":card,"publisher_id":publisher,
                                  "date":date.today().isoformat(),"initial":True})
        archive.write_bytes(snapshot(store,"1.16.0-beta.10"))
    archive.chmod(0o600)
    (legacy/"app.lock").touch(mode=0o600)
    Access(legacy,password)
    backup_digest=sha256(archive.read_bytes()).hexdigest()
    prepared=operator_workspace(volume,backup_digest,revision=baseline,version="2.0.0-beta.12",uid=os.geteuid())
    proof=prepared.parent/OPERATOR_PROOF
    assert json.loads(proof.read_bytes())["revision"]==baseline
    summary.write_text(json.dumps(dict(card=card,publisher=publisher,backup=backup_digest,
        proof=sha256(proof.read_bytes()).hexdigest(),source={p.name:sha256(p.read_bytes()).hexdigest()
        for p in legacy.iterdir() if p.is_file()})))
else:
    record=json.loads(summary.read_bytes())
    for attempt in range(2):
        upgraded=operator_workspace(volume,record["backup"],revision=candidate,version="2.0.0-beta.13",uid=os.geteuid())
        assert Access(upgraded).verify(password)
        assert sha256((upgraded.parent/OPERATOR_PROOF).read_bytes()).hexdigest()==record["proof"]
        with closing(Store(upgraded)) as store:
            assert store.require("cards",record["card"])["number"]=="FICTION-12"
            loans=[row for row in store.all("loans") if not row.get("returned")]
            assert len(loans)==1 and (loans[0]["card_id"],loans[0]["publisher_id"])==(record["card"],record["publisher"])
    assert record["source"]=={p.name:sha256(p.read_bytes()).hexdigest() for p in legacy.iterdir() if p.is_file()}
    try:
        operator_workspace(volume,"0"*64,revision=candidate,version="2.0.0-beta.13",uid=os.geteuid())
    except ValueError:
        pass
    else:
        raise AssertionError("Wrong backup proof was accepted")
    print("Existing beta 12 proof and access reopen in beta 13; original records and one active loan are unchanged.")
