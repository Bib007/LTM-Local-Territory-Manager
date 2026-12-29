"""A05 E69 Desktop-local summary. Building it does not publish or authorize it."""
from calendar import monthrange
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
    if projection_version not in ('1.0.0', '1.1.0'):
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
        detail = congregation_detail_for_review(store, as_of=as_of) if projection_version == '1.1.0' else None
    projection = {
        'projection_version': projection_version,
        'statistics_revision': statistics_revision,
        'as_of': result['as_of'],
        'periods': result['periods'],
        'territory_totals': {key: result['territory_totals'][key] for key in _TOTAL_FIELDS},
    }
    if detail is not None:
        from portal.congregation_stats_contract import validate_statistics_envelope

        duration = detail['completed_return_days']
        mean = duration['rounded_mean']
        reviewed_mean = None
        if duration['sample_size'] >= 5 and mean is not None and mean <= 3650:
            reviewed_mean = ((mean + 2) // 5) * 5
        projection['reviewed_detail'] = {
            'monthly_completions': [
                {'month': row['month'], 'recorded': None if 0 < row['recorded'] < 5
                 or row['recorded'] > 100_000 else row['recorded']}
                for row in detail['monthly_completions']
            ],
            'rounded_completed_return_days': reviewed_mean,
        }
        validate_statistics_envelope(projection)
    return projection


def select_reviewed_congregation_projection(store, *, statistics_revision, as_of, verify_disclosure):
    """Select the more detailed version only for its own exact approval.

    The journal rechecks the chosen projection. A base approval never
    authorizes additional fields and a missing approval never publishes.
    """
    kwargs = {"statistics_revision": statistics_revision, "as_of": as_of}
    extended = congregation_projection(store, projection_version="1.1.0", **kwargs)
    if verify_disclosure(extended) is True:
        return extended
    base = congregation_projection(store, projection_version="1.0.0", **kwargs)
    if verify_disclosure(base) is not True:
        raise PermissionError("The exact congregation statistics have not been approved")
    return base


def congregation_detail_for_review(store, *, as_of):
    """Build an aggregate candidate locally; never return it via a Portal route.

    The known, non-planned cards (including archived records) define the
    population. Trend counts recorded completions in the service year so far.
    Duration follows Desktop's completed-return metric over the last year.
    The existing 1.0 projection and its exact disclosure approval are unchanged.
    """
    if type(as_of) is not date or as_of.year < 2:
        raise ValueError('Invalid statistics date')

    def day(value):
        if type(value) is not str:
            return None
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed <= as_of and parsed.isoformat() == value else None

    month = as_of.year * 12 + as_of.month - 1
    september = (as_of.year - int(as_of.month < 9)) * 12 + 8
    counts = {n: 0 for n in range(september, month + 1)}
    year_ago = as_of.year - 1
    cutoff = date(year_ago, as_of.month, min(as_of.day, monthrange(year_ago, as_of.month)[1]))
    completed_on_return = set()
    durations = []

    with store.lock:
        known = {card['id'] for card in store.all('cards') if not card.get('planned')}
        for row in store.all('completions'):
            when = day(row.get('date'))
            card_id = row.get('card_id')
            if when is None or card_id not in known:
                continue
            index = when.year * 12 + when.month - 1
            if index in counts:
                counts[index] += 1
            loan_id = row.get('loan_id')
            if type(loan_id) is str and loan_id and when >= cutoff:
                completed_on_return.add((loan_id, card_id, when))
        for loan in store.all('loans'):
            card_id = loan.get('card_id')
            if card_id not in known:
                continue
            issued, returned = day(loan.get('assigned')), day(loan.get('returned'))
            if issued is None or returned is None or returned < cutoff or returned < issued:
                continue
            explicit = loan.get('return_completed')
            if explicit is True or (type(explicit) is not bool
                    and (loan.get('id'), card_id, returned) in completed_on_return):
                durations.append((returned - issued).days)

    n = len(durations)
    return {
        'monthly_completions': [{'month': f'{index // 12:04d}-{index % 12 + 1:02d}', 'recorded': count}
                                for index, count in counts.items()],
        'completed_return_days': {'sample_size': n,
                                  'rounded_mean': (2 * sum(durations) + n) // (2 * n) if n else None},
    }
