"""Decision inputs, operator previews, and the service-specific policy."""
import unicodedata
from .editions import identifier, identifiers, integer, switch


def text(value, label, limit=120):
    if not isinstance(value, str):
        raise ValueError(f'{label} must be text')
    clean = ' '.join(unicodedata.normalize('NFKC', value).strip().casefold().split())
    if not 1 <= len(clean) <= limit:
        raise ValueError(f'{label} must contain 1–{limit} characters')
    return clean


def integer_field(record, key, maximum, minimum=0):
    return integer(record[key], key, minimum, maximum)


def window(data):
    start = integer_field(data, 'from', 86400)
    end = integer_field(data, 'until', 86400)
    if start >= end:
        raise ValueError('until must follow from')
    return start, end


def settings(data):
    return {'holdout_bp': integer(data.get('holdout_bp', 0), 'holdout_bp', 0, 10000),
            'min_sample': integer(data.get('min_sample', 3), 'min_sample', 1, 500),
            'budget': integer(data.get('budget', 180), 'budget', 1, 3600),
            'scope_floor': integer(data.get('scope_floor', 2), 'scope_floor', 1, 30)}


def assignment_key(request):
    ctx = request['input']
    return request['scope'] + ':' + ctx.get('subject', request['receipt'])


def segment(request):
    return request['segment']


def lease(request, assignment, current):
    return None


def choice(key, score, reason, **details):
    return {'key': key, 'score': round(score, 5), 'reason': reason, **details}


def score_order(options):
    return sorted(options, key=lambda row: (-row['score'], row['key']))


def key_and_label(data):
    return {'key': identifier(data['key'], 'key'), 'label': text(data['label'], 'label')}


def preview(data):
    """Compare inputs without recording real exposures or traffic leases."""
    context_values = context(data['context'])
    options = data['entries']
    if not isinstance(options, list) or not 1 <= len(options) <= 40:
        raise ValueError('entries must contain 1–40 candidate objects')
    candidates, observation_states = {}, {}
    for item in options:
        if not isinstance(item, dict):
            raise ValueError('Each entry must be an object')
        normalized = option(item)
        key = normalized['key']
        if key in candidates:
            raise ValueError('Candidate key is duplicated')
        candidates[key] = normalized
        proposed = item.get('frame')
        if proposed is None:
            observation_states[key] = {'state': 'missing', 'values': {}}
            continue
        if not isinstance(proposed, dict) or not isinstance(proposed.get('payload'), dict):
            raise ValueError('A frame needs a schema version and payload')
        schema = integer(proposed['schema'], 'schema', 1, 99)
        try:
            values = observation(schema, proposed['payload'])
        except (KeyError, TypeError, ValueError):
            observation_states[key] = {'state': 'invalid', 'values': {}}
        else:
            observation_states[key] = {'state': 'fresh', 'values': values, 'schema': schema}
    baseline = identifier(data['baseline'], 'baseline')
    if baseline not in candidates:
        raise ValueError('baseline must identify a candidate')
    config = {'settings': settings(data), 'baseline': baseline, 'entries': candidates}
    order = select(config, context_values, observation_states, {}, integer(data.get('bucket', 0), 'bucket', 0, 9999))
    return {'results': order, 'missing': sorted(set(candidates) - {item['key'] for item in order}),
            'states': {key: frame['state'] for key, frame in observation_states.items()}}


LABELS = ('section_reached', 'closure_reported')
WINDOW = 300
SHADOW = True
ACTIONS = dict(stage='stage-boardwalk-index', publish='publish-boardwalk-index', bind='bind-segment-counter',
               observe='ingest-trail-state', decide='search-boardwalk-sections', feedback='record-boardwalk-finding')


def option(data):
    tags = identifiers(data['descriptors'], 'descriptors')
    return {**key_and_label(data), 'zone': identifier(data['zone'], 'zone'), 'tags': tags,
            'length_m': integer_field(data, 'length_m', 5000, 10), 'max_grade': integer_field(data, 'max_grade', 60),
            'direction': identifier(data['direction'], 'direction'), 'entrance': identifier(data['entrance'], 'entrance'),
            'exit': identifier(data['exit'], 'exit'), 'covered': switch(data['covered'], 'covered')}


def observation(schema, data):
    if schema == 1:
        return {'closed': not switch(data['open'], 'open'), 'crowd': None, 'blocked_exits': []}
    if schema != 2:
        raise ValueError('Unsupported counter board version')
    blocked = data.get('blocked_exits', [])
    return {'closed': switch(data['closed'], 'closed'), 'crowd': integer_field(data, 'crowd_per_minute', 200),
            'blocked_exits': identifiers(blocked, 'blocked_exits') if blocked else []}


def context(data):
    return {'segment': identifier(data['entrance'], 'entrance'), 'zone': identifier(data['zone'], 'zone'),
            'terms': identifiers(data['descriptors'], 'descriptors'), 'length_limit': integer_field(data, 'length_limit', 5000),
            'grade_limit': integer_field(data, 'grade_limit', 60), 'direction': identifier(data['direction'], 'direction'),
            'crowd_limit': integer_field(data, 'crowd_limit', 200), 'all_weather': switch(data['all_weather'], 'all_weather')}


def usable(row, feed, ask):
    if row['zone'] != ask['zone'] or row['entrance'] != ask['segment'] or row['direction'] != ask['direction']:
        return False
    if row['length_m'] > ask['length_limit'] or row['max_grade'] > ask['grade_limit'] or ask['all_weather'] and not row['covered']:
        return False
    if feed['state'] != 'fresh' or feed['values']['closed'] or row['exit'] in feed['values']['blocked_exits']:
        return False
    people = feed['values']['crowd']
    return people <= ask['crowd_limit'] if people is not None else ask['crowd_limit'] >= 150


def select(active, ask, sources, evidence, bucket):
    results = []
    for key, row in active['entries'].items():
        if not usable(row, sources[key], ask):
            continue
        shared = set(row['tags']).intersection(ask['terms'])
        if not shared:
            continue
        synonyms = len(shared) / len(set(row['tags']).union(ask['terms']))
        cost = row['max_grade'] / max(1, ask['grade_limit'])
        results.append(choice(key, 80 * synonyms - 10 * cost - row['length_m'] / 1000, 'verified_segment',
                              labels=sorted(shared), entrance=row['entrance'], exit=row['exit'], slope=row['max_grade']))
    return score_order(results)


def compare(reference, candidate, request):
    before = {row['exit'] for row in reference}
    after = {row['exit'] for row in candidate}
    lost = sorted(before - after)
    worst = max((row['slope'] for row in candidate[:1]), default=0)
    former = max((row['slope'] for row in reference[:1]), default=0)
    delta = worst - former
    return {'coverage_key': request['zone'] + ':' + request['segment'], 'lost_exits': lost,
            'slope_delta': delta, 'unsafe': bool(lost or delta > 4 or not before)}
