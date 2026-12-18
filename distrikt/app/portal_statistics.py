"""A05 E69 Desktop-local summary. Building it does not publish or authorize it."""
from datetime import date

if __package__:
    from .profile_features import summaries
else:
    from profile_features import summaries

_TOTAL_FIELDS = ('visit_points', 'unknown_visit_cards', 'complete_visit_points', 'temporary_cards')


def congregation_projection(store, *, statistics_revision, as_of, projection_version):
    """Build the closed A05 payload from one local Store snapshot.

    The trusted writer must allocate the durable revision and authoritative
    service day. This pure read neither allocates a revision nor creates events,
    and callers must perform disclosure authorization before any delivery.
    """
    if type(statistics_revision) is not int or statistics_revision < 1:
        raise ValueError('Invalid statistics revision')
    if type(as_of) is not date:
        raise ValueError('Invalid statistics date')
    if projection_version not in ('1.0.0', '2.0.0'):
        raise ValueError('Unsupported statistics projection version')
    with store.lock:
        cards = store.all('cards')
        result = summaries({
            'cards': [card for card in cards if not card.get('archived')],
            'archived_cards': [card for card in cards if card.get('archived')],
            'loans': store.all('loans'),
            'completions': store.all('completions'),
            'today': as_of.isoformat(),
            'revision': statistics_revision,
        }, exclude_planned=True)
    return {
        'projection_version': projection_version,
        'statistics_revision': statistics_revision,
        'as_of': result['as_of'],
        'periods': result['periods'],
        'territory_totals': {key: result['territory_totals'][key] for key in _TOTAL_FIELDS},
    }
