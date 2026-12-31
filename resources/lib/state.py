"""What Kodi stored with the backend (play state, user rating, art, titles), kept in a JSON file like a server's user data."""
import json
import os


def load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=1)


# The ids items have now, by the id the dataset gives them
RENAMED = '_renamed'


def rename(state, item_id):
    """Gives an item a new id, as a server storing a refreshed item again does; what Kodi stored
    for it moves along. Returns the new id."""
    renamed = state.setdefault(RENAMED, {})
    original = next((o for o, current in renamed.items() if current == item_id), item_id)
    count = int(item_id.rsplit('~', 1)[1]) + 1 if '~' in item_id else 1
    new_id = f'{original}~{count}'
    renamed[original] = new_id
    if item_id in state:
        state[new_id] = state.pop(item_id)
    return new_id


def mark(state, entries, changes):
    """Marks the entries a holder holds (with the state applied) watched or unwatched, as a server
    marking a whole series does: marked watched, only unwatched ones get a play count; every resume
    point is cleared. Returns the ids of the entries."""
    finished = changes.getPlayCount() > 0
    last_played = changes.getLastPlayed()[:19].replace('T', ' ') if changes.hasLastPlayed() else ''
    for entry in entries:
        saved = state.setdefault(entry['id'], {})
        if finished != (entry.get('playcount', 0) > 0):
            saved['playcount'] = 1 if finished else 0
            saved['lastplayed'] = last_played if finished else ''
        saved['resume'] = 0
        saved['total'] = 0
    return [entry['id'] for entry in entries]


def record(state, item_id, changes, upload):
    """Adds what changed of an item (a kodilibrary.ItemChanges) to the state. upload(item_id,
    art_type, path) stores an image file the user chose and returns where it went. Returns what it
    recorded, for the log."""
    saved = state.setdefault(item_id, {})
    if changes.hasPlayCount():
        saved['playcount'] = changes.getPlayCount()
    if changes.hasLastPlayed():
        # W3C to the "YYYY-MM-DD HH:MM:SS" the info tags take
        saved['lastplayed'] = changes.getLastPlayed()[:19].replace('T', ' ')
    if changes.hasResumePoint():
        saved['resume'] = changes.getResumePosition()
        saved['total'] = changes.getResumeTotal()
    if changes.hasUserRating():
        saved['userrating'] = changes.getUserRating()
    if changes.hasTitle():
        saved['title'] = changes.getTitle()
    if changes.hasSortTitle():
        saved['sorttitle'] = changes.getSortTitle()
    for art_type in changes.getArtTypes():
        image = changes.getArt(art_type)
        if changes.isArtFile(art_type):
            image = upload(item_id, art_type, image)
        saved.setdefault('art', {})[art_type] = image
    return saved
