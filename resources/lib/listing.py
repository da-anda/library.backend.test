"""Answers Kodi's listing requests from a dataset, as a media server would."""
import kodilibrary
import xbmc

from dataset import slug
from query import Query, Unsupported, arrange

# The entries of each media type a request can be "of"
ITEM_TYPES = ('movie', 'tvshow', 'season', 'episode', 'musicvideo', 'artist', 'album', 'song')

# The field of an entry a value kind reads; a person's role picks its field
VALUE_FIELDS = {'genre': 'genres', 'studio': 'studios', 'country': 'countries', 'tag': 'tags'}
ROLE_FIELDS = {'actor': 'cast', 'director': 'directors', 'writer': 'writers',
               'artist': 'artists'}
# Fields of an entry only its type has, and the setters of its type metadata they go to
TYPE_DETAILS = {
    'movie': ('getMovie', {'tagline': 'setTagline',
                           'outline': 'setOutline', 'trailer': 'setTrailer'}),
    'tvshow': ('getTvShow', {'tagline': 'setTagline', 'status': 'setStatus'}),
    'musicvideo': ('getMusicVideo', {'album': 'setAlbum'}),
    'song': ('getSong', {'comment': 'setComment', 'lyrics': 'setLyrics'}),
}
# The music info dialog's properties of a preset ("properties"), and where they go now: a setter
# of the item, of a person, or a category type
ARTIST_PROPERTIES = {'Artist_Description': 'setDescription', 'Artist_Sortname': 'setSortTitle',
                     'Artist_Formed': 'setBegan', 'Artist_Born': 'setBegan',
                     'Artist_Disbanded': 'setEnded', 'Artist_Died': 'setEnded'}
PERSON_PROPERTIES = {'Artist_Type': 'setKind', 'Artist_Gender': 'setGender',
                     'Artist_Disambiguation': 'setDisambiguation'}
PROPERTY_CATEGORIES = {'Album_Mood': 'mood', 'Album_Style': 'style', 'Album_Theme': 'theme',
                       'Album_Label': 'recordlabel',
                       'Artist_Mood': 'mood', 'Artist_Style': 'style'}

# Kodi's media type of a value item; people and years have none
VALUE_TYPES = {'tag': 'tag'}
# The category types the entries carry, given as categories
CATEGORY_TYPES = ('genre', 'studio', 'country')
# TMDB's ids of genres, as external ids of the genre categories
TMDB_GENRES = {'Drama': '18', 'Comedy': '35', 'Action': '28', 'Documentary': '99',
               'Thriller': '53', 'Animation': '16'}


def _kind_of(reference):
    """The kind of a parent: a category type for a category value, else its type."""
    kind = reference.getType()
    return reference.getCategoryType() if kind == 'category' else kind


def _value_id_of(parent):
    """The id of a parent value: its own, or for a value merged from several backends the one its
    TMDB id or its text names."""
    if parent.getId() or parent.getType() != 'category':
        return parent.getId()
    tmdb = parent.getExternalIds().get('tmdb')
    if parent.getCategoryType() == 'genre' and tmdb:
        known = next((name for name, i in TMDB_GENRES.items() if i == tmdb), None)
        if known:
            return slug(known)
    return slug(parent.getValue())


def _category(category_type, label, value_id):
    category = kodilibrary.Category(category_type, label)
    category.setId(value_id)
    if category_type == 'genre' and label in TMDB_GENRES:
        category.setExternalIds({'tmdb': TMDB_GENRES[label]})
    return category


def _add_categories(item, entry, category_types=CATEGORY_TYPES):
    for category_type in category_types:
        for value in entry.get(VALUE_FIELDS[category_type], []):
            item.addCategory(_category(category_type, value, slug(value)))


def _entries(data, media_type):
    return {
        'movie': data.movies, 'tvshow': data.tvshows, 'season': data.seasons,
        'episode': data.episodes, 'musicvideo': data.musicvideos, 'artist': data.artists,
        'album': data.albums, 'song': data.songs,
    }.get(media_type, [])


def _people(entry, role):
    if role:
        return entry.get(ROLE_FIELDS.get(role, ''), [])
    return [p for field in ROLE_FIELDS.values() for p in entry.get(field, [])]


MUSIC_TYPES = ('artist', 'album', 'song')


def _credits(data, entry, media_type):
    """The artists credited on an album or a song, by id, with their roles as Kodi names them:
    "albumartist" for the artist of an album, "artist" for the artists of a song, and the roles
    of its contributors, lowercase."""
    credits = {}

    def add(artist, role):
        credits.setdefault(artist, set()).add(role.lower())

    songs = [entry] if media_type == 'song' else \
        [s for s in data.songs if s['albumid'] == entry['id']]
    album = entry.get('artistid') if media_type == 'song' else entry.get('artist')
    if album:
        add(album, 'albumartist')
    for song in songs:
        for artist in song.get('artistids', []):
            add(artist, 'artist')
        for role, artists in song.get('contributors', {}).items():
            for artist in artists:
                add(artist, role)
    return credits


def _video_credits(entry, role):
    """The people credited on a video, in a role or in any, once per role: by id, with their name,
    role, the character an actor plays, and their order in the role."""
    roles = entry.get('roles', {}) if isinstance(entry.get('roles'), dict) else {}
    return [(slug(name), name, each, roles.get(name, '') if each == 'actor' else '', order)
            for each, field in ROLE_FIELDS.items() if not role or each == role
            for order, name in enumerate(entry.get(field, []))]


def _music_credits(data, entry, media_type, role):
    """The artists credited on an album or a song, in a role or in any, once per role, by id. The
    artist of a song's album is credited on the song only if the song credits them otherwise not."""
    credited = []
    for artist, roles in _credits(data, entry, media_type).items():
        if media_type == 'song' and len(roles) > 1:
            roles = roles - {'albumartist'}
        credited.extend((artist, each) for each in sorted(roles) if not role or each == role)
    return credited


def _credited(data, entries, media_type, person, role):
    """The albums or songs a person is credited on, in a role or in any."""
    return [e for e in entries
            if person in _credits(data, e, media_type) and
            (not role or role in _credits(data, e, media_type)[person])]


def _person_item(artist, state):
    """An artist as the person it is to Kodi: credited on music in roles, with what Kodi stored
    of it, such as the art chosen for it."""
    item = kodilibrary.Item(artist['id'], 'person')
    item.setTitle(artist['name'])
    _add_artist_details(item, artist)
    _apply_state(item, 'person', artist, state)
    return item


def _add_artist_details(item, artist):
    """What the music info dialog shows of an artist, from the preset's "properties"."""
    for name, value in artist.get('properties', {}).items():
        if name in ARTIST_PROPERTIES:
            getattr(item, ARTIST_PROPERTIES[name])(value)
        elif name in PERSON_PROPERTIES:
            getattr(item.getPerson(), PERSON_PROPERTIES[name])(value.lower())
        elif name == 'Artist_Instrument':
            item.getPerson().setInstruments([i.strip() for i in value.split('/')])
        elif name in PROPERTY_CATEGORIES:
            for each in value.split('/'):
                item.addCategory(kodilibrary.Category(PROPERTY_CATEGORIES[name], each.strip()))


def _labelled(entry, label_type, label):
    """The variants of an entry with a label of a type, such as the edition "Director's Cut"."""
    return [v for v in entry.get('variants', []) if v.get('labels', {}).get(label_type) == label]


def _with_value(entries, kind, value_id, role='', label_type=''):
    """The entries having a value: a genre, a year, a person, a variant label, ..."""
    if kind == 'variant':
        return [e for e in entries if _labelled(e, label_type, value_id)]
    if kind == 'year':
        return [e for e in entries if str(e.get('year')) == value_id]
    if kind == 'person':
        return [e for e in entries if any(slug(p) == value_id for p in _people(e, role))]
    if kind == 'role':
        return [e for e in entries if value_id in e.get('roles', [])]
    if kind == 'set':
        return [e for e in entries if e.get('set') == value_id]
    # A value merged from several backends comes by its text
    field = VALUE_FIELDS.get(kind)
    return [e for e in entries
            if field and any(slug(v) == slug(value_id) for v in e.get(field, []))]


def _children(data, parent_type, parent_id):
    """A node's children: a show's seasons, a season's episodes, a set's movies, ..."""
    if parent_type == 'tvshow':
        return 'season', [s for s in data.seasons if s['show'] == parent_id]
    if parent_type == 'season':
        return 'episode', [e for e in data.episodes if e['seasonid'] == parent_id]
    if parent_type == 'set':
        return 'movie', [m for m in data.movies if m.get('set') == parent_id]
    if parent_type == 'artist':
        return 'album', [a for a in data.albums if a.get('artist') == parent_id]
    if parent_type == 'album':
        return 'song', [s for s in data.songs if s['albumid'] == parent_id]
    return None, []


def _values(entries, kind, role, sets, label_type=''):
    """The values of a kind the entries have, as (id, label, media type, total), by label: the total
    is the number of entries having it, None for roles, which lead to people. Values differing in
    case only are one, spelled as first seen."""
    found = {}
    totals = {}
    for entry in entries:
        seen = set()

        def add(value_id, label, media_type=''):
            found.setdefault(value_id, (label, media_type))
            seen.add(value_id)

        if kind == 'year':
            if entry.get('year'):
                add(str(entry['year']), str(entry['year']))
        elif kind == 'person':
            for person in _people(entry, role):
                add(slug(person), person, 'person')
        elif kind == 'role':
            # Songs name their artists' roles; videos have a field per role (their "roles" are the
            # characters of the cast)
            roles = entry.get('roles')
            names = roles if isinstance(roles, list) else \
                [r for r, field in ROLE_FIELDS.items() if entry.get(field)]
            for value in names:
                add(value, value)
        elif kind == 'variant':
            for variant in entry.get('variants', []):
                label = variant.get('labels', {}).get(label_type)
                if label:
                    add(label, label)
        elif kind == 'set':
            if entry.get('set') in sets:
                add(entry['set'], sets[entry['set']], 'set')
        elif kind in VALUE_FIELDS:
            for value in entry.get(VALUE_FIELDS[kind], []):
                add(slug(value), value, VALUE_TYPES.get(kind, ''))
        for value_id in seen:
            totals[value_id] = totals.get(value_id, 0) + 1
    return sorted(((i, label, t, None if kind == 'role' else totals[i])
                   for i, (label, t) in found.items()), key=lambda v: v[1].lower())


def _video_item(entry, media_type, state, details=(), labelled=None):
    item = kodilibrary.Item(entry['id'], media_type)
    item.setTitle(entry.get('title') or f'Season {entry.get("season")}')
    if entry.get('sorttitle'):
        item.setSortTitle(entry['sorttitle'])
    if entry.get('originaltitle'):
        item.setOriginalTitle(entry['originaltitle'])
    if entry.get('plot'):
        item.setDescription(entry['plot'])
    began = entry.get('premiered') or entry.get('firstaired') or \
        (str(entry['year']) if entry.get('year') else '')
    if began:
        item.setBegan(began)
    _add_categories(item, entry)
    item.setTags(entry.get('tags', []))
    _add_people(item, entry)
    _add_holders(item, entry, media_type)
    _add_type_details(item, entry, media_type)
    if entry.get('duration'):
        item.setDuration(entry['duration'])
    if entry.get('rating'):
        item.setRating('default', entry['rating'], entry.get('votes', 0), True)
    if entry.get('uniqueids'):
        item.setExternalIds(entry['uniqueids'])
    if 'streamdetails' in details:
        _add_streams(item, entry)
    if entry.get('dateadded'):
        item.setAdded(entry['dateadded'])
    _set_progress(item, entry)
    if entry.get('userrating'):
        item.setUserRating(entry['userrating'])
    if media_type in PLAYABLE:
        _add_source(item, entry)
    if entry.get('variants'):
        item.setHasLinks('variant')
        if 'variants' in details:
            # Below a variant label (type, label), only the variants labelled so
            variants = _labelled(entry, *labelled) if labelled else entry['variants']
            for variant in variants:
                item.addVariant(_variant_item(entry, variant, media_type, state, details))
    if media_type == 'season':
        # Seasons are watched through their episodes, but not rated
        item.setCapabilities(['progress', 'chooseart', 'refresh'])
    if media_type == 'tvshow':
        item.setHasLinks('item', entry['numepisodes'], entry['numwatched'])
    _apply_state(item, media_type, entry, state)
    return item


def _add_people(item, entry):
    """The people credited on a video, by the role of the field naming them."""
    roles = entry.get('roles', {})
    for role, field in ROLE_FIELDS.items():
        for order, name in enumerate(entry.get(field, [])):
            person = kodilibrary.PersonLink(slug(name), name, role)
            if role == 'actor':
                person.setCharacter(roles.get(name, ''))
                person.setOrder(order)
            item.addPerson(person)


def _add_holders(item, entry, media_type):
    """The items holding an entry, with its position below them."""
    if media_type == 'episode':
        item.addHolder('season', entry['seasonid'], '', entry.get('episode', -1),
                       entry.get('season', -1))
        item.addHolder('tvshow', entry['show'], entry.get('tvshow', ''))
    elif media_type == 'season':
        item.addHolder('tvshow', entry['show'], entry.get('tvshow', ''), entry.get('season', -1))
    elif media_type == 'movie' and entry.get('set'):
        item.addHolder('set', entry['set'], entry.get('setname', ''))
    elif media_type == 'song':
        item.addHolder('album', entry['albumid'], entry.get('album', ''), entry.get('track', -1),
                       entry.get('disc', -1))


def _add_type_details(item, entry, media_type):
    if entry.get('mpaa'):
        item.addContentRating(entry['mpaa'])
    getter, fields = TYPE_DETAILS.get(media_type, ('', {}))
    if not any(entry.get(field) for field in fields):
        return
    details = getattr(item, getter)()
    for field, setter in fields.items():
        if entry.get(field):
            getattr(details, setter)(entry[field])


def _set_progress(item, entry):
    position, length = entry.get('resume') or (0, 0)
    item.setProgress(entry.get('playcount', 0), entry.get('lastplayed', ''), position, length)


# The types Kodi plays; the others are browsed
PLAYABLE = {'movie', 'episode', 'musicvideo', 'song'}

# What a variant has of its own; the rest it takes from its item, in Kodi
PLAY_STATE = ('playcount', 'lastplayed', 'resume')


def _variant_item(entry, variant, media_type, state, details=()):
    """A variant of an entry ("variants": [{"id", "labels", "default", "duration", "streams"}]),
    with only what differs from its item, as a server sends it. The default variant has the id of
    its item, as a server's main version does, so the two share their play state."""
    item = kodilibrary.Item(variant['id'], media_type)
    item.setLabels(variant.get('labels', {}))
    item.setDefaultVariant(bool(variant.get('default')))
    own = entry if variant['id'] == entry['id'] else variant
    if variant.get('duration'):
        item.setDuration(variant['duration'])
    if 'streamdetails' in details and variant.get('streams'):
        _add_streams(item, variant)
    _set_progress(item, own)
    _add_source(item, variant)
    _apply_state(item, media_type, variant, state)
    return item


def _variant_entry(entry, variant):
    """A variant as an entry of its own, for asking it by its id: its item's fields and its own."""
    merged = {k: v for k, v in entry.items() if k != 'variants' and
              (k not in PLAY_STATE or variant['id'] == entry['id'])}
    merged.update({k: v for k, v in variant.items() if k not in ('labels', 'default')})
    return merged


def _add_source(item, entry):
    """Where the entry is played from: its id, resolved to the file the settings name when
    playback starts. An entry may name the kind and MIME type ("source": {"kind": ...,
    "mimetype": ...})."""
    source = entry.get('source', {})
    item.setSource(kodilibrary.Source(entry['id'], source.get('kind', 'file'),
                                      source.get('mimetype', '')))


def _add_streams(item, entry):
    """The entry's streams, as a server sends them when asked for stream details."""
    streams = entry.get('streams', {})
    if streams.get('video'):
        video = streams['video']
        item.addVideoStream(xbmc.VideoStreamDetail(
            video.get('width', 0), video.get('height', 0), video.get('aspect', 0.0),
            entry.get('duration', 0), video.get('codec', ''), '', '', video.get('hdrtype', '')))
    for audio in streams.get('audio', []):
        item.addAudioStream(xbmc.AudioStreamDetail(audio.get('channels', -1), audio.get('codec', ''),
                                                  audio.get('language', '')))
    for language in streams.get('subtitles', []):
        item.addSubtitleStream(xbmc.SubtitleStreamDetail(language))


def _music_item(entry, media_type, state, details=()):
    item = kodilibrary.Item(entry['id'], media_type)
    item.setTitle(entry.get('title') or entry.get('name', ''))
    if media_type == 'artist':
        _add_artist_details(item, entry)
    elif media_type == 'album':
        if entry.get('artist'):
            item.addPerson(kodilibrary.PersonLink(entry['artist'], entry['artists'][0],
                                                  'albumartist'))
        properties = entry.get('properties', {})
        for name, value in properties.items():
            if name in PROPERTY_CATEGORIES:
                for each in value.split('/'):
                    item.addCategory(kodilibrary.Category(PROPERTY_CATEGORIES[name], each.strip()))
            elif name == 'Album_Rating' and not entry.get('rating'):
                item.setRating('default', float(value), int(properties.get('Album_Votes', 0)),
                               True)
            elif name == 'Album_ReleaseType':
                item.getAlbum().setAlbumType(value)
    else:
        for artist_id, name in zip(entry.get('artistids', []), entry.get('artists', [])):
            item.addPerson(kodilibrary.PersonLink(artist_id, name, 'artist'))
        if entry.get('artistid'):
            item.addPerson(kodilibrary.PersonLink(entry['artistid'], entry['albumartists'][0],
                                                  'albumartist'))
    _add_categories(item, entry, ('genre',))
    began = entry.get('releasedate') or (str(entry['year']) if entry.get('year') else '')
    if began:
        item.setBegan(began)
    _add_holders(item, entry, media_type)
    _add_type_details(item, entry, media_type)
    if entry.get('duration'):
        item.setDuration(entry['duration'])
    if entry.get('rating'):
        item.setRating('default', entry['rating'], entry.get('votes', 0), True)
    if entry.get('dateadded'):
        item.setAdded(entry['dateadded'])
    _set_progress(item, entry)
    if entry.get('userrating'):
        item.setUserRating(entry['userrating'])
    if entry.get('review'):
        item.setDescription(entry['review'])
    if media_type in PLAYABLE:
        _add_source(item, entry)
    _apply_state(item, media_type, entry, state)
    return item


def _holders(entry, media_type):
    """The ids of the items holding an entry, by their type."""
    return {'episode': {'season': entry.get('seasonid'), 'tvshow': entry.get('show')},
            'season': {'tvshow': entry.get('show')},
            'movie': {'set': entry.get('set')},
            'song': {'album': entry.get('albumid'), 'artist': entry.get('artistid')},
            'album': {'artist': entry.get('artist')}}.get(media_type, {})


def _apply_state(item, media_type, entry, state):
    """What Kodi stored (state.json) besides what Dataset.with_state() applies: the chosen art, and
    that of the items holding the entry as "<holder type>.<art type>", as servers send it."""
    art = {}
    for holder_type, holder_id in _holders(entry, media_type).items():
        for art_type, url in state.get(holder_id, {}).get('art', {}).items() if holder_id else []:
            art[f'{holder_type}.{art_type}'] = url
    art.update(state.get(entry['id'], {}).get('art', {}))
    if art:
        item.setArt(art)


def _add_hints(item, data, entry, media_type):
    """Whether an item has extras and related items, as a server tells with every listing."""
    if entry.get('extras'):
        item.setHasLinks('extra')
    if data.related_of(media_type, entry['id']):
        item.setHasLinks('related')


def _extra_item(extra, state):
    """An extra, or a folder of extras if it has extras of its own; whatever its media, which its
    source's MIME type tells."""
    folder = bool(extra.get('extras'))
    item = kodilibrary.Item(extra['id'], 'extrafolder' if folder else 'extra')
    item.setTitle(extra['title'])
    if extra.get('plot'):
        item.setDescription(extra['plot'])
    if extra.get('duration'):
        item.setDuration(extra['duration'])
    _set_progress(item, extra)
    if not folder:
        _add_source(item, extra)
    _apply_state(item, 'extra', extra, state)
    return item


def _entry_item(data, media_type, entry, state, details=()):
    """An item of the library, of a media type, with its hints."""
    music = media_type in MUSIC_TYPES
    item = (_music_item if music else _video_item)(entry, media_type, state, details)
    _add_hints(item, data, entry, media_type)
    return item


def _answer_relation(data, request, parent, relation, state):
    """An item's extras or related items, each with its related type named from the item."""
    if not parent or parent.getType() not in ITEM_TYPES:
        request.refuse()
        return f'refused: {relation} of {parent.getType() if parent else "nothing"}'
    wanted = request.getRelatedType()
    if relation == 'extra':
        entry = next((e for e in _entries(data, parent.getType()) if e['id'] == parent.getId()),
                     None)
        extras = [data.extras[x['id']] for x in (entry or {}).get('extras', [])]
        count = 0
        for position, extra in enumerate(extras):
            related_type = extra.get('type', 'extra')
            if wanted and related_type != wanted:
                continue
            request.addRelated(_extra_item(extra, state), related_type, position)
            count += 1
        return f'{count} extras'
    count = 0
    for related_type, media_type, item_id in data.related_of(parent.getType(), parent.getId()):
        if wanted and related_type != wanted:
            continue
        entry = next((e for e in _entries(data, media_type) if e['id'] == item_id), None)
        if not entry:
            continue
        request.addRelated(_entry_item(data, media_type, entry, state), related_type)
        count += 1
    return f'{count} related items'


def _add_set_counts(item, data, set_id):
    """How many movies a set has and how many of them are watched, as a server tells."""
    movies = [m for m in data.movies if m.get('set') == set_id]
    item.setHasLinks('item', len(movies), sum(1 for m in movies if m.get('playcount', 0) > 0))


def _value_item(value_id, label, media_type, details=None):
    item = kodilibrary.Item(value_id, media_type)
    item.setTitle(label)
    # Sets and people are entries it keeps state for; genres, years, roles and the like aren't
    if media_type not in ('set', 'person'):
        item.setCapabilities([])
    if details and details.get('plot'):
        item.setDescription(details['plot'])
    return item


def answer(data, request, state):
    """Adds the request's items to it, or refuses it. Returns a short description for the log."""
    kind = request.getKind()
    categories = kind == 'category'
    if categories:
        kind = request.getCategoryType()
        if kind not in CATEGORY_TYPES:
            request.refuse()
            return f'refused: category type "{kind}"'
    of = request.getMediaType()
    role = request.getRole()
    parent = request.getParent()
    relation = request.getRelation()
    if relation:
        return _answer_relation(data, request, parent, relation, state)
    if parent and parent.getType() == 'extrafolder':
        # A folder's extras and folders, in their order
        folder = data.extras.get(parent.getId(), {})
        children = [data.extras[x['id']] for x in folder.get('extras', [])]
        for child in children:
            request.addItem(_extra_item(child, state))
        return f'{len(children)} extras of a folder'
    try:
        query = Query(request.getQuery())
    except Unsupported as e:
        request.refuse()
        return f'refused: query uses "{e}"'

    music_of = of in MUSIC_TYPES
    if music_of and kind in ('person', 'role'):
        # The people of music are its artists, credited in roles
        role = request.getRole()
        artists = [a for a in data.artists if a.get('roles')]
        if kind == 'role':
            names = sorted({r for a in artists for r in a['roles']}, key=str.lower)
            for name in names:
                request.addItem(_value_item(name, name, ''))
            return f'{len(names)} roles'
        if parent and parent.getType() in ('album', 'song'):
            # The people credited on an album or a song
            entry = next((e for e in _entries(data, parent.getType())
                          if e['id'] == parent.getId()), None)
            by_id = {a['id']: a for a in data.artists}
            credited = [(by_id[i], each) for i, each in
                        (_music_credits(data, entry, parent.getType(), role) if entry else [])
                        if i in by_id]
            orders = {}
            for artist, each in credited:
                orders[each] = orders.get(each, -1) + 1
                request.addCredited(_person_item(artist, state), each, '', orders[each])
            return f'{len(credited)} credits'
        elif role:
            artists = [a for a in artists if role in (r.lower() for r in a['roles'])]
        artists = query.filter(artists)
        artists = sorted(artists, key=lambda a: a['name'].lower())
        request.setTotal(len(artists))
        artists = arrange(artists, '', False, request.getStart(), request.getEnd(), query.limit)
        for artist in artists:
            request.addItem(_person_item(artist, state))
        return f'{len(artists)} people'
    if music_of and parent and parent.getType() == 'person' and kind in ('album', 'song'):
        entries = _credited(data, _entries(data, kind), kind, parent.getId(), parent.getRole())
    elif parent and parent.getType() in ('tvshow', 'season', 'set', 'artist', 'album') and \
            kind in ITEM_TYPES:
        children, entries = _children(data, parent.getType(), parent.getId())
        if children != kind:
            # Also for a recursive request: Kodi then lists the levels below the parent itself
            request.refuse()
            return f'refused: {kind} of a {parent.getType()}'
    else:
        entries = _entries(data, of if of in ITEM_TYPES else kind)
        if parent and parent.getType() in ITEM_TYPES and kind == 'person':
            # The people credited on an item, once per role
            entry = next((e for e in _entries(data, parent.getType())
                          if e['id'] == parent.getId()), None)
            credits = _video_credits(entry, request.getRole()) if entry else []
            for person_id, name, each, character, order in credits:
                request.addCredited(_value_item(person_id, name, 'person'), each, character, order)
            return f'{len(credits)} credits'
        elif parent:
            entries = _with_value(entries, _kind_of(parent), _value_id_of(parent),
                                  role=parent.getRole(), label_type=parent.getLabelType())
    entries = query.filter(entries)
    entries = [e for e in entries if not state.get(e['id'], {}).get('deleted')]
    ids = request.getIds()
    if ids:
        entries = [e for e in entries if e['id'] in ids]

    sort = request.getSort()
    method, descending = sort.getField(), sort.isDescending()
    if not method:
        method, descending = query.order, query.descending

    if kind in ITEM_TYPES:
        request.setTotal(len(entries))
        entries = arrange(entries, method, descending, request.getStart(), request.getEnd(),
                          query.limit)
        music = kind in ('artist', 'album', 'song')
        details = request.getDetails()
        if music:
            items = [_music_item(e, kind, state, details) for e in entries]
        else:
            labelled = (parent.getLabelType(), parent.getId()) \
                if parent and parent.getType() == 'variant' else None
            items = [_video_item(e, kind, state, details, labelled) for e in entries]
        for item, entry in zip(items, entries):
            _add_hints(item, data, entry, kind)
    elif kind in ('genre', 'studio', 'country', 'tag', 'year', 'person', 'set', 'role', 'variant'):
        values = _values(entries, kind, role, data.sets, request.getLabelType())
        request.setTotal(len(values))
        if method == 'random':
            values = arrange(values, 'random', False)
        end = request.getEnd()
        values = values[request.getStart():end if end >= 0 else None]
        totals = 'total' in request.getDetails()
        if categories:
            for value_id, label, _, total in values:
                category = _category(kind, label, value_id)
                if totals:
                    category.setTotal(total)
                request.addCategory(category)
            return f'{len(values)} {kind} categories'
        items = []
        for value_id, label, media_type, total in values:
            item = _value_item(value_id, label, media_type,
                               data.set_details.get(value_id) if kind == 'set' else None)
            if totals and total is not None:
                item.setTotal(total)
            if kind == 'set':
                _add_set_counts(item, data, value_id)
            items.append(item)
    else:
        request.refuse()
        return f'refused: unknown kind "{kind}"'

    if parent and parent.getType() == 'person' and kind in ITEM_TYPES:
        # A person's items, once per role the person has on each
        person, role = parent.getId(), parent.getRole()
        credited = 0
        for item, entry in zip(items, entries):
            credits = [(each, '', -1) for artist, each in
                       _music_credits(data, entry, kind, role) if artist == person] \
                if kind in MUSIC_TYPES else \
                [(each, character, order) for person_id, _, each, character, order in
                 _video_credits(entry, role) if person_id == person]
            for each, character, order in credits:
                request.addCredited(item, each, character, order)
                credited += 1
        return f'{credited} credits'
    for item in items:
        request.addItem(item)
    return f'{len(items)} items'


def item_of(data, media_type, item_id, state, details=()):
    """The item of a type with an id, as a listing gives it; None if there is none."""
    if media_type == 'person':
        for artist in data.artists:
            if artist['id'] == item_id:
                return _person_item(artist, state)
        for media in ('movie', 'tvshow', 'episode', 'musicvideo'):
            for entry in _entries(data, media):
                for name in _people(entry, ''):
                    if slug(name) == item_id:
                        item = kodilibrary.Item(item_id, 'person')
                        item.setTitle(name)
                        return item
        return None
    if media_type == 'set' and item_id in data.sets:
        item = _value_item(item_id, data.sets[item_id], 'set', data.set_details.get(item_id))
        _add_set_counts(item, data, item_id)
        _apply_state(item, 'set', {'id': item_id}, state)
        return item
    if media_type in ('extra', 'extrafolder'):
        extra = data.extras.get(item_id)
        return _extra_item(extra, state) if extra else None
    if media_type not in ITEM_TYPES or state.get(item_id, {}).get('deleted'):
        return None
    for entry in _entries(data, media_type):
        if entry['id'] == item_id:
            return _entry_item(data, media_type, entry, state, details)
        # A variant, asked by its own id (a favourite, or to resolve it)
        for variant in entry.get('variants', []):
            if variant['id'] == item_id:
                item = _video_item(_variant_entry(entry, variant), media_type, state, details)
                item.setLabels(variant.get('labels', {}))
                item.setDefaultVariant(bool(variant.get('default')))
                item.setVariantOf(entry['id'])
                return item
    return None
