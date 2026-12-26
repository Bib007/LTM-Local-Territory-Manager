"""Role-owned D19 registry for the congregation HAOS Desktop beta only."""
import os
from pathlib import Path
import secrets

from portal.haos_deployment import HAOSDeployment
if __package__:
    from .peer_binding import _DesktopPeerRegistry, LocalBinding, PeerDenied, require
else:
    from peer_binding import _DesktopPeerRegistry, LocalBinding, PeerDenied, require

DEPLOYMENT_ROOT = Path("/data/ltm-deployment")


class HAOSDesktopPeerRegistry(_DesktopPeerRegistry):
    # A fixture registry copied into this directory is not a valid installation.
    application_id = 0x4C544D48
    peer_directory = "desktop-peer"

    def __init__(self):
        self.deployment = self._settings()
        root = DEPLOYMENT_ROOT / self.peer_directory
        super().__init__(root, admin_key_file=root / "admin.key")

    @classmethod
    def initialize_local_admin(cls):
        """One-time prepare; leave any occupied or partially written slot alone."""
        cls._settings()
        root = DEPLOYMENT_ROOT / cls.peer_directory
        root.mkdir(mode=0o700)
        key = root / "admin.key"
        fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as target:
            target.write(secrets.token_bytes(32))
            target.flush()
            os.fsync(target.fileno())
        for folder in (root, root.parent):
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    @staticmethod
    def _settings():
        try:
            settings = HAOSDeployment.load(DEPLOYMENT_ROOT, role="desktop")
        except (OSError, ValueError, TypeError):
            raise PeerDenied() from None
        require(settings is not None)
        return settings

    def _private_root(self):
        super()._private_root()
        require(self._settings() == self.deployment)

    def provision(self, binding, *, nonce, deadline, signature):
        require(type(binding) is LocalBinding
                and binding.desktop_id == self.deployment.installation)
        super().provision(binding, nonce=nonce, deadline=deadline, signature=signature)

    def transport_credential(self):
        with self._transaction() as db:
            self._identity(db)
            current = [row[0] for row in self._active(db, self._time(db)) if row[3] is None]
            require(len(current) == 1)
            return current[0]

    def _identity(self, db):
        identity = super()._identity(db)
        require(identity[0] == self.deployment.installation)
        return identity

def desktop_pairing_status(outcome):
    """Report the local saved pairing, independently of peer connectivity."""
    if outcome == "setup":
        return "setup"
    if outcome in ("existing", "paired"):
        try:
            HAOSDesktopPeerRegistry().transport_credential()
        except (OSError, ValueError, TypeError):
            return "unconfirmed"
        return "paired"
    return "unconfirmed"


class HAOSDesktopCardPeerRegistry(HAOSDesktopPeerRegistry):
    """Separate live V2 transport authority; the account pair is never adopted."""
    application_id = 0x4C544D43
    peer_directory = "desktop-card-peer"

    @staticmethod
    def _settings():
        from portal.haos_deployment import isolated_owned_login_image

        require(not isolated_owned_login_image())
        return HAOSDesktopPeerRegistry._settings()

    def provision(self, binding, *, nonce, deadline, signature):
        require(type(binding) is LocalBinding and binding.contract_version == "2.0.0")
        return super().provision(binding,nonce=nonce,deadline=deadline,signature=signature)

    def _identity(self, db):
        identity = super()._identity(db)
        require(identity[3] == "2.0.0")
        return identity
