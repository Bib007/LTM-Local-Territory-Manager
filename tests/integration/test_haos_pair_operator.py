import io
import time
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.peer_pairing import Binding
from scripts import haos_pair_operator as operator


class HAOSPairOperatorTests(TestCase):
    def setUp(self):
        self.pins = ("a" * 64, "b" * 64)
        self.binding = Binding(*(str(uuid4()) for _ in range(3)), *self.pins)
        self.challenge = dict(binding=vars(self.binding), challenge=str(uuid4()),
                              code="FICTIONAL", deadline=int(time.time())+60)
        self.receipt = dict(binding=vars(self.binding), credential=str(uuid4()))
        child = MagicMock()
        child.__enter__.return_value = child
        child.stdin = io.BytesIO()
        child.wait.return_value = child.poll.return_value = 0
        self.child = child
        self.spawn = self.enterContext(patch.object(operator.subprocess, "Popen", return_value=child))
        self.transfer = self.enterContext(patch.object(operator, "_complete", return_value=b'{"proof":"aa"}\n'))
        self.read = self.enterContext(patch.object(operator, "line_input"))

    def pair(self):
        return operator.pair_operator(desktop_pin=self.pins[0], portal_pin=self.pins[1],
                    admin_key="/private/operator.pem", desktop_certificate="/private/desktop.pem")

    def test_existing_two_console_roles_finish_without_printing_the_packets(self):
        self.read.side_effect = [self.challenge, self.receipt]
        self.pair()
        self.assertIn(operator.PORTAL, self.spawn.call_args.args[0])
        self.assertEqual(self.spawn.call_args.kwargs["stderr"], operator.subprocess.DEVNULL)
        prove, finish = self.transfer.call_args_list
        self.assertEqual(prove.args[0][5:10], [operator.DESKTOP,"python3","-m","portal.haos_setup","prove-desktop"])
        self.assertEqual(prove.args[1], self.challenge)
        self.assertEqual(finish.args[0][9], "finish-desktop")
        self.assertEqual(finish.args[1], self.receipt)

    def test_mismatched_receipt_is_not_persisted_by_desktop(self):
        changed = dict(self.receipt, binding={**self.receipt["binding"], "epoch_id": str(uuid4())})
        self.read.side_effect = [self.challenge, changed]
        with self.assertRaises(AccessDenied):
            self.pair()
        self.transfer.assert_called_once()

    def test_stale_challenge_writes_no_desktop_proof(self):
        self.read.return_value = dict(self.challenge, deadline=int(time.time()) - 1)
        with self.assertRaises(AccessDenied):
            self.pair()
        self.transfer.assert_not_called()
