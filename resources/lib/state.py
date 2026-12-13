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
