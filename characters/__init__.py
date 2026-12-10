"""Characters: what the dancer looks like.

A character is one Python file. korrigan looks for them here (built-in ones) and in
~/.config/korrigan/characters/ (your own; same name = yours wins). See README.md
"Make your own character" or copy claude.py to start.

A character file defines:

    NAME   = "Claude"        # shown in the menu and tooltips
    HEIGHT = 10.0            # body height in units, used to place notes and z's (optional)
    ACCENT = (r, g, b)       # colour of the music notes (optional)

    def draw(cr, p):         # draw one frame with cairo
        ...

`draw` gets a cairo context already moved, tilted and flipped for the pose, with
1 unit = one chunky pixel. The origin is the bottom-centre of the body; y grows
downwards, so the body sits at negative y and the legs hang below 0, down to p["leg"].
`p` is the pose (all floats), animated for you by the dance and sleep code:

    sx, sy      squash and stretch (multiply your width/height by them)
    armL, armR  0 = arm down, 1 = arm raised
    liftA/B     how far the even/odd legs are lifted (stepping)
    leg         leg length (short when sleeping)
    eye         1 = open, 0 = closed; happy > 0.5 = ^ ^ eyes
    lookX       eye offset left/right
    mouth       0 = closed, 1 = open
    flip        1 = facing you, -1 = seen from behind (spin): hide the face when < 0.15
"""
import importlib.util
import os
import sys

from characters import kit

BUILTIN_DIR = os.path.dirname(os.path.realpath(__file__))
USER_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                        "korrigan", "characters")
DEFAULT = "claude"
_NOT_CHARACTERS = {"kit"}


class Character:
    def __init__(self, key, module):
        self.key = key
        self.name = getattr(module, "NAME", key.title())
        self.height = float(getattr(module, "HEIGHT", 10.0))
        self.accent = tuple(getattr(module, "ACCENT", kit.rgb("#D97757")))
        self.draw = module.draw


def available():
    """{key: path} of every character file, built-in first, user files overriding."""
    found = {}
    for folder in (BUILTIN_DIR, USER_DIR):
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for fn in names:
            key, ext = os.path.splitext(fn)
            if ext == ".py" and not key.startswith("_") and key not in _NOT_CHARACTERS:
                found[key] = os.path.join(folder, fn)
    return found


_cache = {}


def load(key):
    """Load a character by key (file name without .py). Falls back to Claude on errors."""
    paths = available()
    key = (key or DEFAULT).lower()
    if key not in paths:
        print(f"korrigan: no character named {key!r} (have: {', '.join(paths)})", file=sys.stderr)
        key = DEFAULT
    path = paths[key]
    if path in _cache:
        return _cache[path]
    try:
        spec = importlib.util.spec_from_file_location(f"korrigan_character_{key}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        ch = Character(key, module)
    except Exception as e:  # a broken user file shouldn't take the app down
        print(f"korrigan: could not load character {path}: {e!r}", file=sys.stderr)
        if key == DEFAULT:
            raise
        return load(DEFAULT)
    _cache[path] = ch
    return ch


def names():
    """[(key, display name)] for menus; skips files that fail to load."""
    out = []
    for key in available():
        ch = load(key)
        if ch.key == key:  # a file that failed to load came back as the default
            out.append((key, ch.name))
    return out
