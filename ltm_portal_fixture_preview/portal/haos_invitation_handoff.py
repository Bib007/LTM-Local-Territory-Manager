"""Private, expiring operator handoff for a committed HAOS Beta invitation."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from time import time
from urllib.parse import parse_qs, urlsplit

from .access_policy import AccessDenied, require, uuid
from .haos_deployment import BETA_ORIGIN, isolated_owned_login_image
from .haos_publisher_invitation import PublisherInvitation
from .storage import _private, _private_directory, _slot_lock

_CODE = re.compile(r"[0-9a-f]{64}")
_FILE = re.compile(r"[0-9a-f-]{36}\.json")


class InvitationHandoff:
    def __init__(self, folder, *, clock=time):
        _private_directory(folder)
        self.folder, self.clock = folder, clock

    def put(self, invite, link):
        require(type(invite) is PublisherInvitation and invite.origin == BETA_ORIGIN
                and type(invite.expires_at) is int and self.clock() < invite.expires_at
                and type(invite.code) is str and _CODE.fullmatch(invite.code) is not None
                and type(link) is str and len(link) <= 300)
        account = uuid(invite.account_id)
        url = urlsplit(link)
        fields = parse_qs(url.fragment, strict_parsing=True)
        require(f"{url.scheme}://{url.netloc}" == BETA_ORIGIN and url.path == "/" and not url.query
                and fields.keys() == {"account", "device-key"} and fields["account"] == [account]
                and len(fields["device-key"]) == 1 and _CODE.fullmatch(fields["device-key"][0]) is not None)
        raw = json.dumps({"link": link, "code": invite.code, "expires_at": invite.expires_at},
                         separators=(",", ":"), ensure_ascii=True).encode("ascii")
        path = self.folder / (account + ".json")
        require(type(invite.reissued) is bool and type(invite.reset) is bool
                and (not invite.reset or invite.reissued))
        with _slot_lock(self.folder):
            # An ordinary reissue only replaces an expired copy. The reset
            # receiver already revoked its older code in the guarded commit.
            require(self.clock() < invite.expires_at)
            with NamedTemporaryFile(dir=self.folder, prefix=".invite-", delete=False) as staging:
                staged_path = Path(staging.name)
                try:
                    staging.write(raw)
                    staging.flush()
                    os.fsync(staging.fileno())
                    try:
                        os.link(staged_path, path, follow_symlinks=False)
                    except FileExistsError:
                        if not invite.reissued:
                            raise
                        expires = self._read(path)["expires_at"]
                        require((invite.reset or expires <= self.clock()) and self.clock() < invite.expires_at)
                        os.replace(staged_path, path)
                finally:
                    staged_path.unlink(missing_ok=True)
            self._sync()

    def _sync(self):
        fd = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _read(self, path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            st = os.fstat(file.fileno())
            require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()
                    and st.st_nlink == 1 and not st.st_mode & 0o077)
            raw = file.read(1025)
        require(0 < len(raw) <= 1024)
        value = json.loads(raw)
        require(type(value) is dict and value.keys() == {"link", "code", "expires_at"}
                and type(value["expires_at"]) is int and type(value["code"]) is str
                and _CODE.fullmatch(value["code"]) is not None)
        return value

    def pending(self):
        """Return account IDs only; delete expired copies under the same lock."""
        live = []
        with _slot_lock(self.folder):
            for path in self.folder.iterdir():
                if not _FILE.fullmatch(path.name):
                    continue
                account = uuid(path.stem)
                if self.clock() >= self._read(path)["expires_at"]:
                    path.unlink()
                else:
                    live.append(account)
            self._sync()
        return sorted(live)

    def read_for_new_enrollment(self, account):
        """Only the just-committed private peer enrollment may call this reader."""
        with _slot_lock(self.folder):
            value = self._read(self.folder / (uuid(account) + ".json"))
            require(self.clock() < value["expires_at"])
        return value

    def take(self, account):
        path = self.folder / (uuid(account) + ".json")
        with _slot_lock(self.folder):
            value = self._read(path)
            path.unlink()
            self._sync()
            require(self.clock() < value["expires_at"])
        return value


def _app_handoff():
    from .haos_pair_setup import PORTAL

    require(not isolated_owned_login_image())
    _private(PORTAL, directory=True)
    return InvitationHandoff(PORTAL / "publisher-invitations")


@contextmanager
def open_congregation_login(*,_reviewed_transfer_sink=None,_transfer_mail_handoff=False,
                            _normal_device_invitations=False):
    """Supply normal paired startup and the private post-commit handoff."""
    from .haos_account_runtime import open_existing_haos_beta_login
    from .haos_browser_login import publisher_start_link

    require(type(_transfer_mail_handoff) is bool
            and (_reviewed_transfer_sink is None or (not _transfer_mail_handoff and callable(_reviewed_transfer_sink))))
    handoff = _app_handoff()
    handoff.pending()  # Fail on unsafe files, remove expired copies after restart.
    runtime = None

    def publish(invite):
        require(runtime is not None)
        handoff.put(invite, publisher_start_link(runtime, invite))

    transfer_options = {}
    if _transfer_mail_handoff:
        transfer_options.update(_reviewed_transfer_browser=True,_transfer_mail_handoff=True)
    elif _reviewed_transfer_sink is not None:
        transfer_options.update(_reviewed_transfer_browser=True,_transfer_handoff_sink=_reviewed_transfer_sink)
    with open_existing_haos_beta_login(_normal_sink=publish,
            _normal_device_invitations=_normal_device_invitations,**transfer_options) as runtime:
        runtime._invitation_handoff = handoff.read_for_new_enrollment
        yield runtime


def open_paired_group_mail_login():
    """Only the normal paired launcher opts in to the stock peer handoff."""
    return open_congregation_login(_transfer_mail_handoff=True,_normal_device_invitations=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--pending", action="store_true")
    operation.add_argument("--take", metavar="ACCOUNT_ID")
    args = parser.parse_args()
    try:
        box = _app_handoff()
        # Output is only the explicit local operator's command response.
        print(json.dumps(box.pending() if args.pending else box.take(args.take)))
    except (OSError, ValueError, AccessDenied):
        raise SystemExit("Invitation handoff unavailable") from None


if __name__ == "__main__":
    main()
