"""A library backend serving a preset dataset, to test Kodi's library backend support offline.

The add-on's settings pick the preset (resources/data/presets/*.json, or a JSON file of your own)
and which media types it serves. Changing them reports every content type as changed, which makes
Kodi refresh what it shows of it.
"""
import os
import sys
import time

import kodilibrary
import xbmc
import xbmcaddon
import xbmcvfs

ADDON = xbmcaddon.Addon()
sys.path.insert(0, os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'resources',
                                'lib'))

from dataset import MEDIA_TYPES, Dataset  # noqa: E402
from listing import answer, item_of  # noqa: E402
import state  # noqa: E402

INSTANCE = 'offline.test-user'
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
STATE = os.path.join(PROFILE, 'state.json')
# Where image files the user chose go, as a server keeps uploaded images
UPLOADS = os.path.join(PROFILE, 'uploads')
MEDIA = os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'resources', 'media')
# The images every item offers to choose from, by art type; a music item's thumb is a square
# poster here. They are given relative to the media folder, as a server gives its images relative
# to itself, and Kodi reads them through describeAccess()
ART = [(art_type, f'{image}-{colour}.png')
       for art_type, image, colour in [('poster', 'poster', 'red'), ('poster', 'poster', 'blue'),
                                       ('thumb', 'poster', 'red'), ('thumb', 'poster', 'blue'),
                                       ('fanart', 'fanart', 'green'),
                                       ('fanart', 'fanart', 'grey')]]
# The id of the folder with the images not offered at once
ART_FOLDER = 'more'
# The art types the items keep; clearlogo has no images to offer, only a file of the user's own
ART_TYPES = {'artist': ['thumb', 'fanart'], 'album': ['thumb', 'fanart'], 'song': ['thumb']}
VIDEO_ART_TYPES = ['poster', 'fanart', 'clearlogo']


def upload(item_id, art_type, path):
    """Stores an image file the user chose, reading it through Kodi's file system as an add-on
    uploading it to its server would."""
    os.makedirs(UPLOADS, exist_ok=True)
    # A new name each time, as Kodi's texture cache goes by the path
    target = os.path.join(UPLOADS, f'{item_id}-{art_type}-{int(time.time())}'
                                   f'{os.path.splitext(path)[1]}')
    if not xbmcvfs.copy(path, target):
        raise RuntimeError(f'can\'t read {path}')
    return target


def log(message, level=xbmc.LOGINFO):
    xbmc.log(f'[library.backend.test] {message}', level)


def load_dataset():
    addon = xbmcaddon.Addon()
    preset = addon.getSetting('preset') or 'standard'
    enabled = {t for t in MEDIA_TYPES if addon.getSettingBool(t)}
    if preset == 'custom':
        path = xbmcvfs.translatePath(addon.getSetting('customfile'))
    else:
        path = Dataset.preset_path(xbmcvfs.translatePath(addon.getAddonInfo('path')), preset)
    try:
        data = Dataset.load(path, enabled)
    except (OSError, ValueError) as e:
        log(f'can\'t load {path}: {e}; serving nothing', xbmc.LOGERROR)
        data = Dataset({}, set())
    log(f'preset {preset}, serving {", ".join(sorted(enabled)) or "nothing"}: '
        f'{len(data.movies)} movies, {len(data.tvshows)} TV shows, {len(data.episodes)} episodes, '
        f'{len(data.musicvideos)} music videos, {len(data.artists)} artists, '
        f'{len(data.albums)} albums, {len(data.songs)} songs')
    return data


def aspects_of(changes):
    """What a change changes, named as the capabilities are."""
    aspects = []
    if changes.hasPlayCount() or changes.hasLastPlayed() or changes.hasResumePoint():
        aspects.append('progress')
    if changes.hasUserRating():
        aspects.append('userrating')
    if changes.getArtTypes():
        aspects.append('chooseart')
    if changes.hasTitle() or changes.hasSortTitle():
        aspects.append('editdetails')
    return aspects


class Backend(kodilibrary.Backend):
    def __init__(self):
        super().__init__()
        self.data = load_dataset()
        self.fail_writes = xbmcaddon.Addon().getSettingBool('failwrites')

    def list(self, request):
        parent = request.getParent()
        saved = state.load(STATE)
        result = answer(self.data.with_state(saved), request, saved)
        log(f'list {request.getKind()} of {request.getMediaType()}, '
            f'relation {request.getRelation()!r} {request.getRelatedType()!r}, parent '
            f'{parent.getType() + "/" + parent.getId() if parent else None}, '
            f'query {request.getQuery()!r}, sort {request.getSort().getField()!r}, '
            f'page {request.getStart()}..{request.getEnd()}, ids {request.getIds()}, '
            f'details {request.getDetails()}: {result}')

    def getItem(self, request):
        # A server would answer from what its notification brought; this one reads its data again
        reference = request.getReference()
        saved = state.load(STATE)
        item = item_of(self.data.with_state(saved), reference.getType(), reference.getId(), saved,
                       request.getDetails())
        if item:
            request.setItem(item)
        log(f'getItem {reference.getType()}/{reference.getId()}, details '
            f'{request.getDetails()}: {"found" if item else "none"}')

    def resolveSource(self, request):
        reference = request.getReference()
        # An extra plays the file of its media, which its MIME type tells
        mimetype = self.data.extras.get(reference.getId(), {}).get('source', {}).get('mimetype', '') \
            if reference.getType() == 'extra' else ''
        if mimetype.startswith('image/'):
            log(f'resolve {reference.getType()}/{reference.getId()}: no file for {mimetype}',
                xbmc.LOGWARNING)
            return
        audio = reference.getType() == 'song' or mimetype.startswith('audio/')
        setting = 'audiofile' if audio else 'videofile'
        url = xbmcaddon.Addon().getSetting(setting)
        if not url:
            log(f'resolve {reference.getType()}/{reference.getId()}: no file set ({setting})',
                xbmc.LOGWARNING)
            return
        addon = xbmcaddon.Addon()
        path = addon.getSetting('directpath')
        if path:
            direct = kodilibrary.PlaybackOption(path)
            direct.setPlayMethod('directpath')
            request.addPlaybackOption(direct)
        option = kodilibrary.PlaybackOption(url)
        if url.startswith(('http://', 'https://')):
            # As a server's stream URL needs its token
            option.setHeaders({'X-Test-Source': request.getSourceId()})
        option.setPlayMethod(addon.getSetting('playmethod') or 'directplay')
        request.addPlaybackOption(option)
        log(f'resolve {reference.getType()}/{reference.getId()} source {request.getSourceId()}: '
            f'{path + " or " if path else ""}{url}')

    def update(self, reference, changes):
        if self.fail_writes:
            log(f'update {reference.getType()}/{reference.getId()}: refused (setting)')
            raise RuntimeError('the test backend fails writes')
        saved = state.load(STATE)
        if reference.getType() in ('tvshow', 'season'):
            # Declared in addon.xml as holders it marks as a whole
            field = 'show' if reference.getType() == 'tvshow' else 'seasonid'
            episodes = [e for e in self.data.with_state(saved).episodes
                        if e[field] == reference.getId()]
            marked = state.mark(saved, episodes, changes)
            state.save(STATE, saved)
            log(f'update {reference.getType()}/{reference.getId()}: marked '
                f'{"watched" if changes.getPlayCount() > 0 else "unwatched"} {marked}')
            self.notifyChanged([reference] + [kodilibrary.Reference('episode', e) for e in marked],
                               aspects_of(changes))
            return
        recorded = state.record(saved, reference.getId(), changes, upload)
        state.save(STATE, saved)
        log(f'update {reference.getType()}/{reference.getId()}: {recorded}')
        # A server without push messages reports what it stored itself, once, naming what changed
        self.notifyChanged([reference], aspects_of(changes))


    def refresh(self, reference):
        if self.fail_writes:
            log(f'refresh {reference.getType()}/{reference.getId()}: refused (setting)')
            raise RuntimeError('the test backend fails writes')
        # Nothing to look up offline: the item keeps its information
        if xbmcaddon.Addon().getSettingBool('refreshnewid') and \
                reference.getType() in ('movie', 'episode', 'musicvideo'):
            saved = state.load(STATE)
            new_id = state.rename(saved, reference.getId())
            state.save(STATE, saved)
            log(f'refresh {reference.getType()}/{reference.getId()}: now {new_id}')
            self.notifyReplaced([(reference, kodilibrary.Reference(reference.getType(), new_id))])
            return
        log(f'refresh {reference.getType()}/{reference.getId()}')

    def remove(self, reference):
        if self.fail_writes:
            log(f'remove {reference.getType()}/{reference.getId()}: refused (setting)')
            raise RuntimeError('the test backend fails writes')
        saved = state.load(STATE)
        saved.setdefault(reference.getId(), {})['deleted'] = True
        state.save(STATE, saved)
        log(f'remove {reference.getType()}/{reference.getId()}')
        self.notifyRemoved([reference])

    def describeAccess(self, request):
        # A server's base URL and token; here the folder the images are in
        request.setBaseUrl(MEDIA + os.sep)
        log(f'access: {MEDIA}')

    def listArtTypes(self, request):
        reference = request.getReference()
        types = ART_TYPES.get(reference.getType(), VIDEO_ART_TYPES)
        for art_type in types:
            request.addArtType(art_type)
        log(f'art types of {reference.getType()}/{reference.getId()}: {types}')

    def listArt(self, request):
        reference = request.getReference()
        images = [url for art_type, url in ART if art_type == request.getArtType()]
        # The first image is offered at once, the others in a folder, as a server groups the images
        # of each provider
        folder = request.getFolder()
        if folder == ART_FOLDER:
            images = images[1:]
        elif folder:
            raise RuntimeError(f'no art folder {folder}')
        else:
            if len(images) > 1:
                request.addFolder(ART_FOLDER, 'More images')
            images = images[:1]
        for url in images:
            request.addImage(url, os.path.splitext(os.path.basename(url))[0])
        log(f'art {request.getArtType()} of {reference.getType()}/{reference.getId()}'
            f'{" in " + folder if folder else ""}: {len(images)} images')


class Settings(xbmc.Monitor):
    def __init__(self, backend):
        super().__init__()
        self.backend = backend

    def onSettingsChanged(self):
        self.backend.data = load_dataset()
        self.backend.fail_writes = xbmcaddon.Addon().getSettingBool('failwrites')
        for content_type in ('movies', 'tvshows', 'musicvideos', 'music'):
            self.backend.notifyContentChanged(content_type)
        self.backend.notifyState(not xbmcaddon.Addon().getSettingBool('offline'))


backend = Backend()
settings = Settings(backend)
if kodilibrary.register(backend, INSTANCE):
    log('serving')
    if xbmcaddon.Addon().getSettingBool('offline'):
        backend.notifyState(False)
    backend.serve()
else:
    log('could not register')
