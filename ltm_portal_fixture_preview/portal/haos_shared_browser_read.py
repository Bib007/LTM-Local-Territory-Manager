"""One witnessed group reservation for the authenticated normal HAOS browser."""
from time import monotonic
from types import SimpleNamespace

from .access_policy import require
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_reviewed_browser_read import _ReviewedBrowserRead
from .haos_shared_card_intake import SharedCardIntake
from .haos_shared_card_source import SharedCardSource


def open_shared_browser_read(snapshot, offer, *, registry, binding, credential_id, tls, connection,
                             witness_key, read_live_scope, deadline, allow_return=False):
    require(callable(read_live_scope) and monotonic() < deadline)
    initial = read_live_scope()
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    source = SharedCardSource.from_shared_offer(snapshot,offer,registry=registry,binding=binding,
                credential_id=credential_id,slot=slot,scope=initial,acknowledged=True)
    marker,_ = _negotiate_portal_card_journal(connection,registry=registry,binding=binding,
                                               credential_id=credential_id,tls=tls,deadline=deadline)
    inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,slot=slot,
                              tls=tls,witness_key=witness_key,marker=marker,allow_browser_return=allow_return)
    inbox.bind_shared_history(source,connection=connection,read_live_scope=read_live_scope,deadline=deadline)
    details = source.snapshot["events"][2]["payload"]["card"]
    target = SimpleNamespace(card_id=source.group.card_id,generation=source.group.generation,
        card_revision=source.group.card_revision,projection_revision=source.group.projection_revision,
        authorization_revision=source.actor_event["payload"]["auth_revision"])
    return _ReviewedBrowserRead(inbox=inbox,source=source,target=target,connection=connection,
        read_scope=read_live_scope,deadline=deadline,initial=initial,front=details)
