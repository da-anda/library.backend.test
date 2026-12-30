"""The content the test backend serves: a preset (JSON) with the media types switched off removed.

Format of a preset, every key optional:

{
  "movies": [{"id", "title", "year", "genres", "directors", "writers", "cast", "studios",
              "countries", "tags", "set", "dateadded", "playcount", "lastplayed",
              "resume": [seconds, total], "rating", "votes", "userrating", "duration"}],
  "sets": {"<set id>": "<name>"},
  "setdetails": {"<set id>": {"plot"}},
  "tvshows": [{"id", "title", "year", "genres", "studios", "cast", "tags", "dateadded",
               "seasons": [{"id", "season", "title", "plot",
                            "episodes": [{"id", "episode", "title", "firstaired", "dateadded",
                                          "playcount", "lastplayed", "resume", "directors",
                                          "writers"}]}]}],
  "musicvideos": [{"id", "title", "artists", "album", "year", "genres", "directors", "studios",
                   "tags", "dateadded", "playcount", "lastplayed"}],
  "music": {"artists": [{"id", "name", "genres", "properties"}],
            "albums": [{"id", "title", "artist" (artist id), "year", "genres", "dateadded",
                        "playcount", "lastplayed", "review", "releasedate", "comment",
                        "properties",
                        "songs": [{"id", "title", "track", "duration", "playcount",
                                   "lastplayed", "comment", "lyrics", "rating", "disc",
                                   "releasedate", "artists" (artist ids; the album's artist if
                                   none), "contributors" ({"<role>": [artist ids]})}]}]},
  "generate": {"movies": n, "tvshows": n, "seasons": n, "episodes": n, "musicvideos": n,
               "artists": n, "albums": n, "songs": n}
}

"generate" adds that many generated entries (per show / artist / album for the nested counts).

An artist's roles follow from the music: "AlbumArtist" for the artist of an album, "Artist" for an
artist of a song, and the role of every contribution, such as "Composer" or "Conductor".

Video entries may also have "plot", "outline", "tagline", "mpaa", "premiered", "originaltitle",
"status" (TV shows), "trailer", "uniqueids" ({"imdb": ...}, the first is the default) and "roles"
({"<cast name>": "<role>"}) and "streams" ({"video": {"width", "height", "aspect", "codec",
"hdrtype"}, "audio": [{"channels", "codec", "language"}], "subtitles": ["<language>"]}), sent
only when a request asks for stream details. "properties" are item properties as the music info dialog reads them
("Album_Label", "Artist_Born", ...).

Movies, TV shows, music videos and albums may have "extras": [{"id", "title", "type" (the related
type, "extra" if none), "plot", "duration", "source", "extras" (an extras folder's own)}], in the
order they are shown, and "related": [{"type", "to": "<media type>/<id>"}]. A link is given once;
the other item has it as the inverse type (INVERSE), as a server derives it.
"""
import copy
import json
import os
import random

MEDIA_TYPES = ('movies', 'tvshows', 'musicvideos', 'music')

# The type of a link seen from its other item; a type not named here is the same from both
INVERSE = {'sequel': 'prequel', 'prequel': 'sequel', 'soundtrack': 'soundtrackof',
           'soundtrackof': 'soundtrack', 'spinoff': 'spunofffrom', 'spunofffrom': 'spinoff'}


def slug(name):
    """A stable id for a value known by its name (genre, person, ...)."""
    return ''.join(c if c.isalnum() else '-' for c in name.lower()).strip('-') or 'none'


def _generated(counts):
    rnd = random.Random(42)
    genres = ['Drama', 'Comedy', 'Action', 'Documentary', 'Thriller', 'Animation']
    people = [f'Person {i}' for i in range(1, 41)]

    def date(i):
        return f'20{10 + i % 16:02d}-{1 + i % 12:02d}-{1 + i % 28:02d} 12:00:00'

    data = {'movies': [], 'sets': {}, 'tvshows': [], 'musicvideos': [],
            'music': {'artists': [], 'albums': []}}
    for i in range(counts.get('movies', 0)):
        movie = {'id': f'gm{i}', 'title': f'Generated Movie {i:04d}', 'year': 1970 + i % 55,
                 'genres': rnd.sample(genres, 2), 'directors': [rnd.choice(people)],
                 'cast': rnd.sample(people, 3), 'studios': [f'Studio {i % 7}'],
                 'dateadded': date(i), 'playcount': 1 if i % 3 == 0 else 0}
        if i % 10 == 0:
            data['sets'][f'gc{i // 10}'] = f'Generated Collection {i // 10}'
            movie['set'] = f'gc{i // 10}'
        data['movies'].append(movie)
    for i in range(counts.get('tvshows', 0)):
        show = {'id': f'gs{i}', 'title': f'Generated Show {i:03d}', 'year': 1990 + i % 35,
                'genres': [rnd.choice(genres)], 'studios': [f'Network {i % 5}'], 'seasons': []}
        for s in range(1, counts.get('seasons', 1) + 1):
            season = {'id': f'gs{i}-{s}', 'season': s, 'episodes': []}
            for e in range(1, counts.get('episodes', 1) + 1):
                season['episodes'].append(
                    {'id': f'gs{i}-{s}-{e}', 'episode': e, 'title': f'Episode {e}',
                     'dateadded': date(i * 100 + s * 10 + e),
                     'playcount': 1 if (i + e) % 4 == 0 else 0})
            show['seasons'].append(season)
        data['tvshows'].append(show)
    for i in range(counts.get('musicvideos', 0)):
        data['musicvideos'].append(
            {'id': f'gv{i}', 'title': f'Generated Video {i:04d}',
             'artists': [f'Generated Artist {i % 20}'], 'year': 1980 + i % 45,
             'genres': [rnd.choice(['Pop', 'Rock', 'Jazz'])], 'dateadded': date(i)})
    for a in range(counts.get('artists', 0)):
        data['music']['artists'].append({'id': f'ga{a}', 'name': f'Generated Artist {a}',
                                         'genres': [rnd.choice(['Pop', 'Rock', 'Jazz'])]})
        for b in range(counts.get('albums', 0)):
            data['music']['albums'].append(
                {'id': f'ga{a}-{b}', 'title': f'Album {b} of Artist {a}', 'artist': f'ga{a}',
                 'year': 1980 + (a + b) % 45, 'genres': [rnd.choice(['Pop', 'Rock', 'Jazz'])],
                 'dateadded': date(a * 10 + b),
                 'songs': [{'id': f'ga{a}-{b}-{t}', 'title': f'Track {t}', 'track': t,
                            'duration': 180 + t,
                            'contributors': {'Composer': [f'ga{(a + 1) % counts["artists"]}']}}
                           for t in range(1, counts.get('songs', 0) + 1)]})
    return data


def _merge(data, extra):
    for key in ('movies', 'tvshows', 'musicvideos'):
        data.setdefault(key, []).extend(extra.get(key, []))
    data.setdefault('sets', {}).update(extra.get('sets', {}))
    music = data.setdefault('music', {})
    for key in ('artists', 'albums'):
        music.setdefault(key, []).extend(extra.get('music', {}).get(key, []))


class Dataset:
    """The served content, with derived links (episodes to their show, songs to their album)."""

    def __init__(self, data, enabled):
        data = dict(data)
        if 'generate' in data:
            _merge(data, _generated(data['generate']))
        self.movies = data.get('movies', []) if 'movies' in enabled else []
        self.sets = data.get('sets', {}) if 'movies' in enabled else {}
        self.set_details = data.get('setdetails', {}) if 'movies' in enabled else {}
        self.tvshows = data.get('tvshows', []) if 'tvshows' in enabled else []
        self.musicvideos = data.get('musicvideos', []) if 'musicvideos' in enabled else []
        music = data.get('music', {}) if 'music' in enabled else {}
        self.artists = music.get('artists', [])
        self.albums = music.get('albums', [])

        self.seasons = []
        self.episodes = []
        for show in self.tvshows:
            for season in show.get('seasons', []):
                # A season has its show's data, as Kodi's own seasons have
                season = dict(season, show=show['id'], tvshow=show['title'],
                              year=show.get('year'), genres=show.get('genres', []),
                              studios=show.get('studios', []))
                self.seasons.append(season)
                for episode in season.get('episodes', []):
                    self.episodes.append(dict(episode, show=show['id'], tvshow=show['title'],
                                              season=season['season'], seasonid=season['id'],
                                              genres=show.get('genres', [])))
        self.movies = [dict(m, setname=self.sets[m['set']]) if m.get('set') in self.sets else m
                       for m in self.movies]
        self.tvshows = [self._with_progress(show) for show in self.tvshows]
        artist_names = {a['id']: a['name'] for a in self.artists}
        roles = {a['id']: set() for a in self.artists}
        self.albums = [dict(a, artists=[artist_names.get(a.get('artist'), '')])
                       for a in self.albums]
        self.songs = []
        for album in self.albums:
            roles.setdefault(album.get('artist'), set()).add('AlbumArtist')
            for song in album.get('songs', []):
                song_artists = song.get('artists') or [album.get('artist')]
                for artist in song_artists:
                    roles.setdefault(artist, set()).add('Artist')
                for role, artists in song.get('contributors', {}).items():
                    for artist in artists:
                        roles.setdefault(artist, set()).add(role)
                self.songs.append(dict(song, albumid=album['id'], artistid=album.get('artist'),
                                       artistids=list(song_artists),
                                       album=album['title'],
                                       artists=[artist_names.get(a, '') for a in song_artists],
                                       albumartists=album['artists'], year=album.get('year'),
                                       genres=album.get('genres', []),
                                       dateadded=song.get('dateadded', album.get('dateadded'))))
        self.artists = [dict(a, roles=sorted(roles.get(a['id'], set()))) for a in self.artists]
        # As the music database has them: an album's runtime is its songs', its release date at
        # least its year
        self.albums = [dict(a, duration=sum(s.get('duration') or 0 for s in a.get('songs', [])),
                            releasedate=a.get('releasedate') or (str(a['year']) if a.get('year')
                                                                 else None))
                       for a in self.albums]

        # Extras by their id, also those in folders; and every item's links, from both of its ends
        self.extras = {}

        def index(extras):
            for extra in extras:
                self.extras[extra['id']] = extra
                index(extra.get('extras', []))

        self.links = {}
        linked = (('movie', self.movies), ('tvshow', self.tvshows),
                  ('musicvideo', self.musicvideos), ('album', self.albums))
        for media_type, entries in linked:
            for entry in entries:
                index(entry.get('extras', []))
                for link in entry.get('related', []):
                    target_type, target_id = link['to'].split('/', 1)
                    self.links.setdefault((media_type, entry['id']), []).append(
                        (link['type'], target_type, target_id))
                    self.links.setdefault((target_type, target_id), []).append(
                        (INVERSE.get(link['type'], link['type']), media_type, entry['id']))

    def related_of(self, media_type, item_id):
        """An item's links as (related type, media type, id), named from the item."""
        return self.links.get((media_type, item_id), [])

    def _with_progress(self, show):
        """A show with what Kodi derives from its episodes: counts, watched, in progress."""
        episodes = [e for e in self.episodes if e['show'] == show['id']]
        watched = sum(1 for e in episodes if e.get('playcount', 0) > 0)
        resumed = any(e.get('resume') and e['resume'][0] > 0 for e in episodes)
        dates = [e['dateadded'] for e in episodes if e.get('dateadded')]
        played = [e['lastplayed'] for e in episodes if e.get('lastplayed')]
        return dict(show, numepisodes=len(episodes), numwatched=watched,
                    playcount=1 if episodes and watched == len(episodes) else 0,
                    inprogress=resumed or 0 < watched < len(episodes),
                    dateadded=show.get('dateadded') or max(dates, default=''),
                    lastplayed=max(played, default=''))

    def with_state(self, state):
        """The content with the play state Kodi stored (see state.py), as a server answers it."""
        if not state:
            return self

        renamed = state.get('_renamed', {})

        def changed(entry):
            if entry.get('id') in renamed:
                entry = dict(entry, id=renamed[entry['id']])
            saved = state.get(entry['id'])
            if entry.get('variants'):
                # Each variant has its play state; the default one shares its item's id
                entry = dict(entry)
                entry['variants'] = [changed(v) for v in entry['variants']]
            if not saved:
                return entry
            entry = dict(entry)
            if 'playcount' in saved:
                entry['playcount'] = saved['playcount']
            if saved.get('lastplayed'):
                entry['lastplayed'] = saved['lastplayed']
            if 'resume' in saved:
                entry['resume'] = [saved['resume'], saved.get('total', 0)] if saved['resume'] > 0 \
                    else None
            for field in ('userrating', 'title', 'sorttitle'):
                if field in saved:
                    entry[field] = saved[field]
            return entry

        view = copy.copy(self)
        view.movies = [changed(e) for e in self.movies]
        view.episodes = [changed(e) for e in self.episodes]
        view.musicvideos = [changed(e) for e in self.musicvideos]
        view.songs = [changed(e) for e in self.songs]
        view.albums = [changed(e) for e in self.albums]
        view.seasons = [changed(e) for e in self.seasons]
        view.extras = {i: changed(e) for i, e in self.extras.items()}
        view.tvshows = [view._with_progress(show) for show in self.tvshows]
        return view

    @classmethod
    def load(cls, path, enabled):
        with open(path, encoding='utf-8') as f:
            return cls(json.load(f), enabled)

    @staticmethod
    def preset_path(addon_path, preset):
        return os.path.join(addon_path, 'resources', 'data', 'presets', f'{preset}.json')
