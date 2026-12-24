"""Small tests of the rehearsal driver, not of Docker or Supervisor."""
import unittest
from unittest.mock import patch

from haos_supervisor_owned_startup import DESK, PORT, PINS, SETUP_READY, VERSION_READY, DESKTOP_HTTP_READY, InstalledOwnedPair


class InstalledOwnedStartupTests(unittest.TestCase):
    def test_operator_settings_are_applied_in_order_and_setup_key_removed(self):
        pair = object.__new__(InstalledOwnedPair)
        pins = {PORT:"a"*64, DESK:"b"*64}
        tokens = {PORT:"p"*43, DESK:"d"*43, "provisioner":"s"*43}
        events = []

        def observe(role, program, *_args, **_kwargs):
            if program == PINS:
                return pins[role]
            events.append(("observed",role,program))
            return ""

        def options(role, body):
            events.append(("options",role,body))
            self.assertEqual(body["peer_fingerprint"],pins[PORT if role == DESK else DESK])
            self.assertEqual(body["version_origin"],"https://ltm-beta-version.test")
            self.assertEqual(body["version_token"],tokens[role])

        with (patch.object(pair,"await_result",side_effect=observe),
              patch.object(pair,"options",side_effect=options),
              patch.object(pair,"restart",side_effect=lambda role:events.append(("restart",role))),
              patch.object(pair,"paired_credential",return_value="test-credential")):
            self.assertEqual(pair.pair(tokens),"test-credential")
        self.assertEqual([entry[:2] for entry in events],
            [("options",PORT),("restart",PORT),("observed",PORT),("options",DESK),
             ("restart",DESK),("observed",DESK),("options",DESK),("observed",DESK)])
        self.assertEqual(events[2][2],SETUP_READY)
        self.assertEqual(events[5][2],VERSION_READY)
        self.assertEqual(events[3][2]["version_setup_key"],tokens["provisioner"])
        self.assertNotIn("version_setup_key",events[6][2])
        self.assertEqual(events[7][2],DESKTOP_HTTP_READY)

    def test_shared_witness_keys_rejected_before_touching_apps(self):
        pair = object.__new__(InstalledOwnedPair)
        self.assertRaises(ValueError,pair.pair,{k:"p"*43 for k in (PORT,DESK,"provisioner")})

    def test_driver_only_uses_scope_matching_the_one_approved_invitation(self):
        from dataclasses import asdict,replace
        import json
        from types import SimpleNamespace
        from uuid import uuid4

        from haos_supervisor_owned_startup import INVITATION,approved_card_scope
        from portal.haos_peer_transport import VerifiedDesktopScope
        from portal.haos_version_gate import VersionPointer
        from portal.peer_pairing import Binding

        desk,portal,epoch,account,publisher,group = (str(uuid4()) for _ in range(6))
        pins = ("a"*64,"b"*64)
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
            VersionPointer("desktop",1,"c"*64),binding=Binding(desk,portal,epoch,*pins))
        packet = lambda value:json.dumps(asdict(value)).encode()
        self.assertEqual(approved_card_scope(packet(scope),account=account,pins=pins),scope)
        with self.assertRaises(ValueError):
            approved_card_scope(packet(scope),account=str(uuid4()),pins=pins)
        with self.assertRaises(ValueError):
            approved_card_scope(packet(scope),account=account,pins=pins[::-1])
        with self.assertRaises(ValueError):
            approved_card_scope(packet(replace(scope,enabled=False)),account=account,pins=pins)

        pair = object.__new__(InstalledOwnedPair)
        invitation = {"account":account,"code":"e"*64}
        def observe(role, program, *_args, **_kwargs):
            if program == INVITATION:
                self.assertEqual(role,PORT)
                return json.dumps(invitation)
            self.assertEqual(program,PINS)
            return pins[0 if role == DESK else 1]
        with (patch.object(pair,"await_result",side_effect=observe),
              patch.object(pair,"command",side_effect=[
                  SimpleNamespace(stdout=json.dumps(dict(scope=asdict(scope),publisher="fictional-id")).encode()),
                  SimpleNamespace(stdout=packet(scope)),
              ]) as command):
            issued,current,refresh = pair.approved_invitation_and_card_scope()
            self.assertEqual((issued,current),(invitation,scope))
            self.assertEqual(command.call_args.args[-1],"card-scope")
            self.assertEqual(refresh(),scope)
            self.assertEqual(command.call_args.args[-1],"read-scope")
            self.assertEqual(json.loads(command.call_args.kwargs["data"])["publisher"],"fictional-id")
            self.assertEqual(json.loads(command.call_args.kwargs["data"])["password"],
                             json.loads(command.call_args_list[0].kwargs["data"])["password"])

    def test_driver_moves_only_certificates_challenges_and_signatures(self):
        from base64 import b64encode
        from dataclasses import replace
        from hashlib import sha256
        import json
        from types import SimpleNamespace
        from uuid import uuid4

        from haos_supervisor_owned_startup import CARD_CHALLENGE_SIGN,CARD_PEER_CERTIFICATE
        from portal.peer_pairing import Binding

        pair = object.__new__(InstalledOwnedPair)
        certs = {DESK:b"test-desktop-public-der",PORT:b"test-portal-public-der"}
        pins = tuple(sha256(certs[role]).hexdigest() for role in (DESK,PORT))
        desk,portal,epoch,challenge = (str(uuid4()) for _ in range(4))
        binding = Binding(desk,portal,epoch,*pins)
        def command(role,_python,_flag,source,selected,**kwargs):
            self.assertEqual(role,selected)
            if source == CARD_PEER_CERTIFICATE:
                self.assertEqual(kwargs,{})
                return SimpleNamespace(stdout=b64encode(certs[role]))
            self.assertEqual(source,CARD_CHALLENGE_SIGN)
            request = json.loads(kwargs["data"])
            self.assertEqual(set(request),{"challenge","code","binding"})
            self.assertEqual((request["challenge"],request["binding"]["contract_version"]),(challenge,"2.0.0"))
            return SimpleNamespace(stdout=b64encode(b"fictional-signature"))
        with patch.object(pair,"command",side_effect=command):
            self.assertEqual(pair.card_pair_public_inputs(SimpleNamespace(binding=binding)),certs)
            self.assertEqual(pair.sign_card_challenge(DESK,challenge,"x"*43,
                replace(binding,contract_version="2.0.0")),b"fictional-signature")
            with self.assertRaises(ValueError):
                pair.card_pair_public_inputs(SimpleNamespace(binding=replace(binding,desktop_pin="c"*64)))

    def test_driver_can_provision_only_the_initial_pair_in_the_second_service(self):
        import json
        from types import SimpleNamespace
        pair = object.__new__(InstalledOwnedPair)
        pointers = dict(desktop={"revision":1,"digest":"a"*64},portal={"revision":1,"digest":"b"*64})
        params = dict(**pointers,token="r"*43,ca="-----BEGIN CERTIFICATE-----\ntest")
        with patch.object(pair,"run",return_value=SimpleNamespace(
                stdout=b"The isolated card witness accepted the initial pair.\n")) as run:
            pair.provision_cards_witness(**params)
            self.assertEqual(run.call_args.args[5],"ltm-paired-cards-witness")
            self.assertEqual(json.loads(run.call_args.kwargs["data"])["pair"],pointers)
            run.reset_mock()
            with self.assertRaises(ValueError):
                pair.provision_cards_witness(**{**params,"portal":{"revision":2,"digest":"b"*64}})
            run.assert_not_called()

    def test_driver_prepares_portal_and_desktop_and_witness_before_enabling(self):
        from hashlib import sha256
        import json
        from types import SimpleNamespace
        from uuid import uuid4

        from haos_supervisor_owned_startup import CARD_INSTALL
        from portal.haos_peer_transport import VerifiedDesktopScope
        from portal.haos_version_gate import VersionPointer
        from portal.peer_pairing import Binding

        certs = {DESK:b"test-desktop-cert",PORT:b"test-portal-cert"}
        pins = tuple(sha256(certs[role]).hexdigest() for role in (DESK,PORT))
        desk,portal,epoch,account,publisher,group,credential = (str(uuid4()) for _ in range(7))
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                VersionPointer("desktop",1,"c"*64),binding=Binding(desk,portal,epoch,*pins))
        pair = object.__new__(InstalledOwnedPair)
        pointers = dict(desktop={"revision":1,"digest":"a"*64},portal={"revision":1,"digest":"b"*64})
        order = []

        def portal_install(payload, chosen, refresh):
            self.assertEqual(refresh(),chosen)
            self.assertEqual(chosen,scope)
            self.assertEqual(payload["token"],"p"*43)
            self.assertNotIn("credential",payload)
            order.append(("install",PORT))
            return pointers[PORT],credential

        def command(role,_python,_flag,script,action,end_role,**kwargs):
            self.assertEqual(script,CARD_INSTALL)
            self.assertEqual(end_role,role)
            order.append((action,role))
            data = json.loads(kwargs["data"])
            if action == "install":
                self.assertEqual(data["token"],"d"*43)
                self.assertEqual(data["credential"],credential)
                self.assertNotIn("certificates",data)
                return SimpleNamespace(stdout=json.dumps(dict(pointer=pointers[role],card="c",person="p")).encode())
            self.assertEqual(data,pointers)
            return SimpleNamespace(stdout=b'{"ready":true}')

        params = dict(scope=scope,read_scope=lambda:scope,card_tokens={PORT:"p"*43,DESK:"d"*43,"provisioner":"x"*43},
                      ca="certificate")
        with (patch.object(pair,"card_pair_public_inputs",return_value=certs),
              patch.object(pair,"_portal_card_install",side_effect=portal_install),
              patch.object(pair,"command",side_effect=command),
              patch.object(pair,"provision_cards_witness",side_effect=lambda **v:order.append(("pair",v)))):
            self.assertEqual(pair.install_card_stores(**params),{"card":"c","person":"p"})
        self.assertEqual(order,[("install",PORT),("install",DESK),
                                ("pair",dict(**pointers,token="x"*43,ca="certificate")),
                                ("activate",PORT),("activate",DESK)])

        order.clear()
        with (patch.object(pair,"card_pair_public_inputs",return_value=certs),
              patch.object(pair,"_portal_card_install",side_effect=portal_install),
              patch.object(pair,"command",side_effect=command),
              patch.object(pair,"provision_cards_witness",side_effect=ValueError("not witnessed"))):
            with self.assertRaises(ValueError):
                pair.install_card_stores(**params)
        self.assertEqual(order,[("install",PORT),("install",DESK)])

    def test_browser_probe_uses_one_desktop_read_for_the_expected_request(self):
        from threading import Event
        from haos_supervisor_owned_startup import OwnedCardBrowserProbe

        offered, requested = Event(), Event()

        def desktop_reader():
            offered.set()
            return requested.wait(2)

        def browser_reader():
            self.assertTrue(offered.wait(2))
            requested.set()
            return "fictional result"

        probe = OwnedCardBrowserProbe(desktop_reader)
        probe.arm(phase="mine-after-login",post_number=2)
        probe.request("GET","/haos-sign-in",lambda: "descriptor")
        with self.assertRaises(ValueError):
            probe.check_used()
        self.assertEqual(probe.request("POST","/v1/content",lambda: "login"),"login")
        self.assertFalse(offered.is_set())
        self.assertEqual(probe.request("POST","/v1/content",browser_reader),"fictional result")
        self.assertEqual(probe.request("POST","/v1/content",lambda: "logout"),"logout")
        probe.check_used()

        missing = OwnedCardBrowserProbe(lambda:False)
        missing.arm(phase="claim",post_number=1,reads=2)
        with self.assertRaisesRegex(ValueError,r"No Desktop lease for claim, 2 reads left, Portal HTTP 503"):
            missing.request("POST","/v1/content",lambda: (503,{},"never log the response"))

    def test_only_fixed_desktop_diagnostics_leave_the_runner(self):
        from haos_supervisor_owned_startup import safe_desktop_ci_report

        known = "LTM-DESKTOP-CI /api/portal/fixture-owned-card-scope http-403"
        self.assertEqual(safe_desktop_ci_report(known.encode()+b"\nother traceback fixture-code"),known)
        self.assertIsNone(safe_desktop_ci_report(b"LTM-DESKTOP-CI /api/token/fixture-value http-400"))
        self.assertIsNone(safe_desktop_ci_report(known.encode()+b" raw-marker-here"))
