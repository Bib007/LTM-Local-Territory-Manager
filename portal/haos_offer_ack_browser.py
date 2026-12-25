"""Existing private browser branch for exact acknowledged ACK8 cards."""
from .access_policy import require
from .haos_reviewed_browser_read import _ReviewedBrowserRead

CATALOG_ACK_BROWSER = b'{"catalog_readonly_ack":2}'


class _ReviewedAckCatalogRead(_ReviewedBrowserRead):
    """Composite read and optional ordinary scoped member writes."""
    def __init__(self, readers, *, writable=False):
        require(type(writable) is bool and type(readers) is tuple and len(readers)==2
                and all(type(reader) is _ReviewedBrowserRead for reader in readers))
        self.readers,self.writable = readers,writable
        self.progress_account = None

    def browser_read(self,session,evidence):
        from scripts.ltm2_fictional_next_group import read_fictional_catalog_list

        return read_fictional_catalog_list(self.readers,session,evidence)

    def _publication_check(self):
        for reader in self.readers:
            reader._publication_check()

    def _apply_committed_browser_action(self,session,evidence,*,reauthorize):
        from .haos_offer_action_trial import apply_verified_catalog_action

        require(self.writable and self.progress_account is None)
        result = apply_verified_catalog_action(self.readers,session,evidence,reauthorize=reauthorize)
        self.progress_account = session.account_id
        return result
