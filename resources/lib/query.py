"""Kodi's library query (CLibraryQuery JSON) applied to the test backend's entries.

A real server translates the rules into its own API or refuses what it can't express. This one
applies the fields below; a query with any other field or operator is refused, as the contract
asks.
"""
import datetime
import json
import random


class Unsupported(Exception):
    """The query has a rule this backend can't apply."""


def _list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _resumed(entry):
    resume = entry.get('resume')
    return bool(resume) and resume[0] > 0


# Per field: how to read it from an entry. Lists are matched if any element matches.
FIELDS = {
    'title': lambda e: e.get('title'),
    'sorttitle': lambda e: e.get('sorttitle') or e.get('title'),
    'originaltitle': lambda e: e.get('title'),
    'genre': lambda e: e.get('genres', []),
    'year': lambda e: e.get('year'),
    'director': lambda e: e.get('directors', []),
    'writers': lambda e: e.get('writers', []),
    'actor': lambda e: e.get('cast', []),
    'studio': lambda e: e.get('studios', []),
    'country': lambda e: e.get('countries', []),
    'tag': lambda e: e.get('tags', []),
    'set': lambda e: e.get('setname'),
    'playcount': lambda e: e.get('playcount', 0),
    'lastplayed': lambda e: e.get('lastplayed', ''),
    'dateadded': lambda e: e.get('dateadded', ''),
    'inprogress': lambda e: e.get('inprogress', _resumed(e)),
    'rating': lambda e: e.get('rating', 0),
    'userrating': lambda e: e.get('userrating', 0),
    'time': lambda e: e.get('duration', 0),
    'tvshow': lambda e: e.get('tvshow'),
    'season': lambda e: e.get('season'),
    'episode': lambda e: e.get('episode'),
    'numepisodes': lambda e: e.get('numepisodes', 0),
    'numwatched': lambda e: e.get('numwatched', 0),
    'artist': lambda e: e.get('artists', []) or ([e['name']] if 'name' in e else []),
    'albumartist': lambda e: e.get('artists', []),
    'album': lambda e: e.get('album') or (e.get('title') if 'songs' in e else None),
    'role': lambda e: e.get('roles', []),
}

NUMERIC = {'year', 'playcount', 'rating', 'userrating', 'time', 'season', 'episode',
           'numepisodes', 'numwatched'}
DATES = {'lastplayed', 'dateadded'}


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _days_ago(value):
    """'7', '7 days', '2 weeks', '3 months', '1 years' -> a date string to compare with."""
    parts = str(value).split()
    count = int(parts[0]) if parts and parts[0].isdigit() else 0
    unit = parts[1] if len(parts) > 1 else 'days'
    days = count * {'weeks': 7, 'months': 30, 'years': 365}.get(unit, 1)
    return (datetime.datetime.now() - datetime.timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')


def _matches_one(field, actual, operator, wanted):
    if operator in ('true', 'false'):
        return bool(actual) == (operator == 'true')
    values = [str(v) for v in actual] if isinstance(actual, list) else \
        ([] if actual is None or actual == '' else [str(actual)])
    texts = [v.lower() for v in values]
    targets = [str(w).lower() for w in wanted]

    if operator == 'is':
        if field in NUMERIC:
            return any(_number(v) == _number(w) for v in values or ['0'] for w in targets)
        return any(t in texts for t in targets)
    if operator == 'isnot':
        return not _matches_one(field, actual, 'is', wanted)
    if operator == 'contains':
        return any(t in v for v in texts for t in targets)
    if operator == 'doesnotcontain':
        return not _matches_one(field, actual, 'contains', wanted)
    if operator == 'startswith':
        return any(v.startswith(t) for v in texts for t in targets)
    if operator == 'endswith':
        return any(v.endswith(t) for v in texts for t in targets)
    if operator in ('greaterthan', 'lessthan', 'between'):
        numbers = [_number(v) for v in values or ['0']]
        if operator == 'greaterthan':
            return any(n > _number(targets[0]) for n in numbers)
        if operator == 'lessthan':
            return any(n < _number(targets[0]) for n in numbers)
        return any(_number(targets[0]) <= n <= _number(targets[1]) for n in numbers)
    if operator in ('after', 'before'):
        return bool(values) and any((v > t) if operator == 'after' else (v < t)
                                    for v in values for t in targets)
    if operator in ('inthelast', 'notinthelast'):
        since = _days_ago(targets[0] if targets else 0)
        recent = bool(values) and values[0] >= since
        return recent if operator == 'inthelast' else not recent
    raise Unsupported(operator)


def _check(node):
    """Raises Unsupported for a rule this backend can't apply."""
    for combination in ('and', 'or'):
        for rule in node.get(combination, []):
            if 'and' in rule or 'or' in rule:
                _check(rule)
            elif rule.get('field') not in FIELDS:
                raise Unsupported(rule.get('field'))


def _matches(entry, node):
    if 'and' in node:
        return all(_matches(entry, r) for r in node['and'])
    if 'or' in node:
        return any(_matches(entry, r) for r in node['or'])
    field = node['field']
    return _matches_one(field, FIELDS[field](entry), node.get('operator', 'is'),
                        _list(node.get('value')))


SORT_KEYS = {
    'title': lambda e: (e.get('title') or e.get('name') or '').lower(),
    'sorttitle': lambda e: (e.get('sorttitle') or e.get('title') or e.get('name') or '').lower(),
    'label': lambda e: (e.get('title') or e.get('name') or '').lower(),
    'year': lambda e: e.get('year') or 0,
    'dateadded': lambda e: e.get('dateadded') or '',
    'lastplayed': lambda e: e.get('lastplayed') or '',
    'playcount': lambda e: e.get('playcount', 0),
    'rating': lambda e: e.get('rating', 0),
    'userrating': lambda e: e.get('userrating', 0),
    'episode': lambda e: (e.get('season', 0), e.get('episode', 0)),
    'season': lambda e: e.get('season', 0),
    'track': lambda e: e.get('track', 0),
    'album': lambda e: (e.get('album') or '').lower(),
    'artist': lambda e: ' '.join(e.get('artists', [])).lower(),
    'tvshowtitle': lambda e: (e.get('tvshow') or e.get('title') or '').lower(),
}


class Query:
    """A parsed query: its rules, and the order and limit it may ask for."""

    def __init__(self, text):
        spec = json.loads(text) if text else {}
        self.rules = spec.get('rules', {})
        _check(self.rules)
        order = spec.get('order', {})
        self.order = order.get('method', '')
        self.descending = order.get('direction') == 'descending'
        self.limit = spec.get('limit', 0)

    def filter(self, entries):
        if not self.rules:
            return list(entries)
        return [e for e in entries if _matches(e, self.rules)]


def arrange(entries, method, descending, start=0, end=-1, limit=0):
    """Orders entries by a sort method, then cuts the page [start, end) and the limit."""
    entries = list(entries)
    if method == 'random':
        random.shuffle(entries)
    elif method in SORT_KEYS:
        entries.sort(key=SORT_KEYS[method], reverse=descending)
    if limit:
        entries = entries[:limit]
    return entries[start:end if end >= 0 else None]
