#!/usr/bin/env python3
"""Korrigan: a little pixel Claude that dances when music plays.

Music detection:
  * MPRIS over the session D-Bus  -> "is a song playing?"
  * PipeWire sink monitor (pw-record) -> loudness + beat onsets for the dance,
    and (with --source any) a fallback for players without MPRIS.
  * YAMNet sound classifier on that same audio -> "is it music, or just talking?"

The window uses GTK3 through XWayland so it can stay on top and remember its
position on any compositor (GNOME, KDE, wlroots, plain X11).
"""
import os

# Wayland clients can't keep themselves on top or choose their position, so use XWayland.
os.environ["GDK_BACKEND"] = os.environ.get("KORRIGAN_GDK_BACKEND", "x11")
# YAMNet is small: one BLAS thread keeps it from hogging every core.
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import array
import json
import math
import random
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from statistics import median

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_foreign("cairo")
import cairo  # noqa: E402
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import characters  # noqa: E402

APP_ID = "io.github.n_qber.korrigan"
CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "korrigan")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
AUTOSTART_PATH = os.path.join(GLib.get_user_config_dir(), "autostart", "korrigan.desktop")
MENU_PATH = os.path.join(GLib.get_user_data_dir(), "applications", APP_ID + ".desktop")
ICON_PATH = os.path.join(GLib.get_user_data_dir(), "icons", "hicolor", "scalable", "apps",
                         APP_ID + ".svg")
HERE = os.path.dirname(os.path.realpath(__file__))

DATA_DIR = os.path.join(GLib.get_user_data_dir(), "korrigan")
MODEL_FILES = {  # official YAMNet release (tensorflow/models research/audioset/yamnet)
    "yamnet.h5": "https://storage.googleapis.com/audioset/yamnet.h5",
    "yamnet_class_map.csv": "https://raw.githubusercontent.com/tensorflow/models/master/"
                            "research/audioset/yamnet/yamnet_class_map.csv",
}

DEFAULTS = {"idle": "sleep", "size": 96, "source": "mpris", "classify": True, "ignore": [],
            "character": characters.DEFAULT, "x": None, "y": None}
SIZES = {"Small": 64, "Medium": 96, "Large": 144}

IDLE_DELAY = 4.0  # seconds of silence before dozing off
DEFAULT_BPM = 118.0

# Particle colours (the music notes use the character's ACCENT)
OUTLINE = (0x3A / 255, 0x1E / 255, 0x14 / 255)
CREAM = (0xF7 / 255, 0xEC / 255, 0xE2 / 255)

DEBUG = False


def sig_info(name, ev):
    extra = ""
    if hasattr(ev, "new_window_state"):
        extra = f" state={ev.new_window_state.value_nicks}"
    elif hasattr(ev, "mode") and hasattr(ev, "detail"):
        extra = f" mode={ev.mode.value_nick} detail={ev.detail.value_nick}"
    return f"event {name}{extra}"


def log(*a):
    if DEBUG:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH) as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except OSError as e:
        print("korrigan: could not save config:", e, file=sys.stderr)


# --------------------------------------------------------------------------- MPRIS


class MprisWatcher:
    """Tracks PlaybackStatus of every MPRIS player, asynchronously (some players hang)."""

    PREFIX = "org.mpris.MediaPlayer2."

    def __init__(self, ignore):
        self.ignore = [s.lower() for s in ignore]
        self.players = {}  # bus name -> {"status": str, "title": str, "artist": str}
        self._pending = False
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.signal_subscribe(
            None, "org.freedesktop.DBus.Properties", "PropertiesChanged",
            "/org/mpris/MediaPlayer2", None, Gio.DBusSignalFlags.NONE, self._on_signal)
        self.bus.signal_subscribe(
            "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
            "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self._on_signal)
        self.refresh()
        GLib.timeout_add_seconds(2, self._poll)

    def _poll(self):
        self.refresh()
        return True

    def _on_signal(self, *_args):
        if not self._pending:
            self._pending = True
            GLib.timeout_add(120, self._debounced)

    def _debounced(self):
        self._pending = False
        self.refresh()
        return False

    def refresh(self):
        self.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                      "ListNames", None, GLib.VariantType.new("(as)"),
                      Gio.DBusCallFlags.NONE, 1000, None, self._on_names)

    def _on_names(self, bus, res):
        try:
            names = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        names = {n for n in names if n.startswith(self.PREFIX)}
        for gone in set(self.players) - names:
            del self.players[gone]
        for name in names:
            if any(s in name.lower() for s in self.ignore):
                continue
            bus.call(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "GetAll",
                     GLib.Variant("(s)", ("org.mpris.MediaPlayer2.Player",)),
                     GLib.VariantType.new("(a{sv})"), Gio.DBusCallFlags.NO_AUTO_START,
                     500, None, self._on_props, name)

    def _on_props(self, bus, res, name):
        try:
            props = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return  # slow or broken player: keep whatever we knew
        meta = props.get("Metadata") or {}
        artist = meta.get("xesam:artist") or []
        self.players[name] = {
            "status": props.get("PlaybackStatus", "Stopped"),
            "title": meta.get("xesam:title") or "",
            "artist": ", ".join(artist) if isinstance(artist, list) else str(artist),
        }

    @property
    def playing(self):
        return any(p["status"] == "Playing" for p in self.players.values())

    def now_playing(self):
        for name, p in self.players.items():
            if p["status"] == "Playing":
                return name[len(self.PREFIX):].split(".")[0], p["title"], p["artist"]
        return None


# --------------------------------------------------------------------------- PipeWire level


class LevelMeter:
    """Reads the default sink's monitor through pw-record: loudness + onsets."""

    RATE = 16000  # what YAMNet expects
    FRAME = 512  # samples, 32 ms
    KEEP_FRAMES = 31  # ~1 s of audio kept for the classifier (YAMNet needs 15600 samples)

    def __init__(self):
        self.frames = deque(maxlen=self.KEEP_FRAMES)
        self.available = shutil.which("pw-record") is not None
        self.running = False
        self.proc = None
        self.rms = 0.0
        self.peak = 0.02
        self.avg = 0.0
        self.prev = 0.0
        self.onsets = deque(maxlen=64)
        self.last_onset = 0.0
        self.last_loud = 0.0
        self.loud_since = None
        self.started_at = 0.0
        self.last_frame = 0.0
        self.lock = threading.Lock()
        self._deaf_logged = False

    def start(self):
        if self.running or not self.available:
            return
        self.running = True
        self.started_at = time.monotonic()
        threading.Thread(target=self._run, daemon=True).start()
        log("meter: start")

    def stop(self):
        if not self.running:
            return
        self.running = False
        p = self.proc
        if p and p.poll() is None:
            p.terminate()
        self.rms = 0.0
        self.loud_since = None
        with self.lock:
            self.frames.clear()
        log("meter: stop")

    def recent_audio(self):
        """The last ~1 s as little-endian s16 bytes, or None if not enough yet."""
        with self.lock:
            if len(self.frames) < self.KEEP_FRAMES:
                return None
            return b"".join(self.frames)

    def _run(self):
        cmd = ["pw-record", "-P",
               '{ stream.capture.sink=true node.name=korrigan-meter '
               'node.description="Korrigan level meter" }',
               "--rate", str(self.RATE), "--channels", "1", "--format", "s16",
               "--latency", "32ms", "--raw", "-"]
        while self.running:
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                self.available = False
                self.running = False
                return
            fd = self.proc.stdout.fileno()
            buf = b""
            nbytes = self.FRAME * 2
            while self.running:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                while len(buf) >= nbytes:
                    self._process(buf[:nbytes])
                    buf = buf[nbytes:]
            if self.proc.poll() is None:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            if self.running:
                time.sleep(1.0)  # pw-record died (sink switch, restart): retry

    def deaf(self, now):
        """True when we can't hear the speakers: no pw-record (PulseAudio systems), it keeps
        failing, or it only ever delivers digital silence while something plays (PipeWire
        installed but not the audio server). The classifier then can't judge anything."""
        if not self.available:
            deaf = True
        elif not self.running or now - self.started_at < 5.0:
            deaf = False  # not listening yet, or still warming up: wait for a verdict
        else:
            deaf = now - self.last_frame > 2.0 or self.last_loud < self.started_at
        if deaf and not self._deaf_logged:
            self._deaf_logged = True
            print("korrigan: can't hear the audio output (is PipeWire the sound server?); "
                  "dancing to whatever media players play", file=sys.stderr)
        return deaf

    def _process(self, frame):
        with self.lock:
            self.frames.append(frame)
        a = array.array("h")
        a.frombytes(frame)
        if sys.byteorder == "big":
            a.byteswap()
        rms = math.sqrt(sum(x * x for x in a) / len(a)) / 32768.0
        now = time.monotonic()
        self.last_frame = now
        self.rms = rms
        self.peak = max(rms, self.peak * 0.995, 0.02)
        # onset: energy jumps above its recent average
        if (rms > self.avg * 1.35 + 0.004 and rms > self.prev and rms > 0.01
                and now - self.last_onset > 0.28):
            self.last_onset = now
            with self.lock:
                self.onsets.append(now)
        self.avg = self.avg * 0.92 + rms * 0.08
        self.prev = rms
        if rms > 0.003:
            self.last_loud = now
            if self.loud_since is None:
                self.loud_since = now
        elif now - self.last_loud > 0.6:
            self.loud_since = None

    def take_onsets(self):
        with self.lock:
            out = list(self.onsets)
            self.onsets.clear()
        return out

    @property
    def energy(self):
        return min(1.0, self.rms / self.peak) if self.running else 0.0

    def sustained_sound(self, seconds=1.5):
        return self.loud_since is not None and time.monotonic() - self.loud_since > seconds


class MusicClassifier:
    """Runs YAMNet on the meter's last second of audio: music, or just talking/noise?

    verdict: None = no opinion yet, True = music, False = something else.
    Optional: without numpy/h5py or the downloaded model it stays inactive and
    korrigan falls back to "anything a player plays counts".
    """

    ON, OFF = 0.40, 0.25  # hysteresis on the smoothed music score
    NEW = 0.6  # weight of the newest score in the running average

    def __init__(self, meter, enabled=True):
        self.meter = meter
        self.enabled = enabled
        self.model = None
        self.error = None
        self.verdict = None
        self.music = 0.0
        self.speech = 0.0
        self.top = ""
        self.ms = 0.0
        threading.Thread(target=self._run, daemon=True).start()

    @property
    def active(self):
        """Enabled and either loaded or still loading (then the verdict is None: wait)."""
        return self.enabled and (self.model is not None or self.error is None)

    def _load(self):
        try:
            import numpy as np
            sys.path.insert(0, HERE)
            import yamnet_np
        except ImportError as e:
            self.error = f"numpy/h5py not available ({e})"
            return
        paths = [os.path.join(DATA_DIR, f) for f in MODEL_FILES]
        if not all(os.path.exists(p) for p in paths):
            self.error = "model not downloaded (run: korrigan --fetch-model)"
            return
        try:
            self.model = yamnet_np.YAMNet(*paths)
        except Exception as e:  # corrupt file, missing h5py…
            self.error = f"could not load YAMNet: {e}"
            return
        self.np, self.Y = np, yamnet_np

    def _run(self):
        self._load()
        if self.error:
            print("korrigan: music classifier disabled:", self.error, file=sys.stderr)
        while self.error and "not downloaded" in self.error:
            time.sleep(30)  # pick the model up once --fetch-model has run
            self.error = None
            self._load()
        if self.error:
            return
        log("classifier: YAMNet loaded")
        np, Y = self.np, self.Y
        while True:
            time.sleep(2.0 if self.verdict else 1.0)
            if not (self.enabled and self.meter.running):
                self.verdict, self.music, self.speech, self.top = None, 0.0, 0.0, ""
                continue
            raw = self.meter.recent_audio()
            if raw is None:
                continue
            wave = np.frombuffer(raw, "<i2").astype(np.float32)[-Y.PATCH_SAMPLES:] / 32768.0
            if float(np.sqrt(np.mean(wave * wave))) < 0.003:
                continue  # silence (gap between tracks): keep the current verdict
            t0 = time.monotonic()
            scores = self.model.scores(wave)
            self.ms = (time.monotonic() - t0) * 1000
            music, self.speech = Y.YAMNet.music_speech(scores)
            self.top = self.model.top(scores, 1)[0][0]
            if self.verdict is None:
                self.music = music
                self.verdict = music > (self.ON + self.OFF) / 2
            else:
                self.music = (1 - self.NEW) * self.music + self.NEW * music
                if self.music > self.ON:
                    self.verdict = True
                elif self.music < self.OFF:
                    self.verdict = False


def fetch_model():
    import urllib.request

    os.makedirs(DATA_DIR, exist_ok=True)
    for name, url in MODEL_FILES.items():
        dest = os.path.join(DATA_DIR, name)
        print(f"korrigan: downloading {url}")
        with urllib.request.urlopen(url, timeout=60) as r, open(dest + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(dest + ".part", dest)
        print(f"korrigan:   -> {dest} ({os.path.getsize(dest) / 1e6:.1f} MB)")


class BeatClock:
    """Internal tempo that phase-locks onto detected onsets."""

    def __init__(self):
        self.interval = 60.0 / DEFAULT_BPM
        self.phase = 0.0
        self.index = 0
        self.kick = 0.0
        self.last_onset = None
        self.ivals = deque(maxlen=12)
        self.last_real = 0.0

    def onset(self, t):
        if self.last_onset is not None:
            d = t - self.last_onset
            while d > 1.0:
                d /= 2.0
            if d >= 0.3:
                self.ivals.append(d)
            if len(self.ivals) >= 4:
                target = min(0.9, max(0.33, median(self.ivals)))
                self.interval += (target - self.interval) * 0.25
        self.last_onset = t
        self.last_real = time.monotonic()
        # nudge phase toward the nearest beat
        if self.phase > 0.5:
            self.phase += (1.0 - self.phase) * 0.6
        else:
            self.phase -= self.phase * 0.6
        self.kick = 1.0

    def advance(self, dt):
        self.phase += dt / self.interval
        while self.phase >= 1.0:
            self.phase -= 1.0
            self.index += 1
            if time.monotonic() - self.last_real > 2.0:
                self.kick = 0.8  # no live beats: pulse on our own tempo
                if time.monotonic() - self.last_real > 6.0:
                    self.interval += (60.0 / DEFAULT_BPM - self.interval) * 0.2
        self.kick *= math.exp(-dt * 7.0)

    @property
    def bpm(self):
        return 60.0 / self.interval


# --------------------------------------------------------------------------- creature


def lerp(a, b, t):
    return a + (b - a) * t


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


POSE_KEYS = ("dx", "dy", "tilt", "sx", "sy", "flip", "armL", "armR",
             "liftA", "liftB", "leg", "eye", "lookX", "mouth", "happy")


def base_pose():
    return dict(dx=0.0, dy=0.0, tilt=0.0, sx=1.0, sy=1.0, flip=1.0, armL=0.0, armR=0.0,
                liftA=0.0, liftB=0.0, leg=2.6, eye=1.0, lookX=0.0, mouth=0.0, happy=0.0)


def blend(a, b, t):
    return {k: lerp(a[k], b[k], t) for k in POSE_KEYS}


MOVES = ("bounce", "sway", "wave", "spin", "wiggle")


def dance_pose(move, ph, idx, energy, kick):
    p = base_pose()
    b = math.sin(math.pi * ph)  # 0 on the beat, 1 between beats
    amp = 0.7 + 1.9 * energy
    odd = idx % 2
    p["liftA"] = b * 0.9 if odd else 0.0
    p["liftB"] = 0.0 if odd else b * 0.9
    if move == "bounce":
        p["dy"] = -b * amp * 1.4
        p["armL"] = p["armR"] = 0.35 + 0.65 * b if odd else 0.25 * b
    elif move == "sway":
        s = math.sin(math.pi * (odd + ph))
        p["dx"] = s * 3.0
        p["tilt"] = -s * 0.14
        p["dy"] = -b * amp * 0.5
        p["armL"] = 0.5 + 0.5 * s
        p["armR"] = 0.5 - 0.5 * s
        p["lookX"] = s * 0.8
    elif move == "wave":
        p["dy"] = -b * amp * 0.7
        p["armL"] = 0.2 + 0.8 * b if not odd else 0.15
        p["armR"] = 0.2 + 0.8 * b if odd else 0.15
        p["happy"] = 1.0
    elif move == "spin":
        if idx % 4 == 3:
            p["dy"] = -math.sin(math.pi * ph) * (5.0 + 2.0 * energy)
            p["flip"] = math.cos(2 * math.pi * ph)
            p["armL"] = p["armR"] = 1.0
            p["liftA"] = p["liftB"] = 1.2 * b
            p["happy"] = 1.0
        else:
            p["dy"] = -b * amp
            p["armL"] = p["armR"] = 0.3 * b
    elif move == "wiggle":
        w = math.sin(math.pi * (odd + ph))
        p["tilt"] = w * 0.2
        p["sx"] = 1.0 + 0.07 * math.sin(2 * math.pi * ph)
        p["sy"] = 1.0 - 0.07 * math.sin(2 * math.pi * ph)
        p["dy"] = -b * amp * 0.4
        p["armL"] = 0.6 + 0.4 * w
        p["armR"] = 0.6 - 0.4 * w
        p["lookX"] = -w
        p["mouth"] = max(0.0, 1.0 - ph * 3.0)
    p["sy"] *= 1.0 - 0.13 * kick
    p["sx"] *= 1.0 + 0.10 * kick
    return p


def sleep_pose(t):
    p = base_pose()
    breath = math.sin(2 * math.pi * t / 3.6)
    p.update(leg=0.7, sy=0.86 + 0.035 * breath, sx=1.08 - 0.02 * breath, eye=0.0, tilt=0.05)
    return p


class Particle:
    __slots__ = ("kind", "x", "y", "vx", "vy", "age", "life", "size", "seed")

    def __init__(self, kind, x, y, vx, vy, life, size):
        self.kind, self.x, self.y, self.vx, self.vy = kind, x, y, vx, vy
        self.age, self.life, self.size = 0.0, life, size
        self.seed = random.random() * 6.28


# --------------------------------------------------------------------------- window


class Korrigan(Gtk.Window):
    W_UNITS, H_UNITS = 34, 40

    def __init__(self, app, cfg):
        super().__init__(type=Gtk.WindowType.TOPLEVEL, title="Korrigan")
        self.app, self.cfg = app, cfg
        self.mpris = MprisWatcher(cfg.get("ignore") or [])
        self.meter = LevelMeter()
        self.clock = BeatClock()
        self.classifier = MusicClassifier(self.meter, cfg.get("classify", True))
        self.hears_non_music = False
        self.character = characters.load(cfg.get("character"))
        cfg["character"] = self.character.key  # an unknown name fell back to the default

        self.state = "sleep"
        self.state_t = 0.0
        self.started = time.monotonic()
        self.last_music = -1e9
        self.last_mpris_play = -1e9
        self.move_name = "bounce"
        self.move_until = 8
        self.particles = []
        self.next_spawn = 0.0
        self.next_blink = time.monotonic() + 3.0
        self.blink_until = 0.0
        self.poke_t = -1e9
        self.alpha = 1.0
        self.pop = 1.0
        self.pose = sleep_pose(0.0)
        self.last_tick = time.monotonic()
        self.last_debug = 0.0
        self._drag = None
        self._save_src = None
        self._shaped_size = None
        self._reshape_src = None

        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)
        if not screen.is_composited():
            print("korrigan: no compositor detected; the background won't be transparent",
                  file=sys.stderr)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("configure-event", self.on_configure)
        self.connect("realize", lambda *_: self._apply_input_shape())
        if DEBUG:
            self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
            for sig in ("enter-notify-event", "leave-notify-event", "grab-broken-event",
                        "map-event", "unmap-event", "window-state-event"):
                self.connect(sig, lambda _w, ev, s=sig: log(sig_info(s, ev)) and False)

        self.apply_size()
        self.place()
        self.stick()
        self.show_all()
        GLib.timeout_add(33, self.tick)

    # ----- geometry
    @property
    def u(self):
        return self.cfg["size"] / 16.0

    def win_size(self):
        return int(self.W_UNITS * self.u), int(self.H_UNITS * self.u)

    def apply_size(self):
        w, h = self.win_size()
        if self.get_realized():  # keep the feet where they were: grow up and out from them
            (x, y), (ow, oh) = self.get_position(), self.get_size()
            self.move(x + (ow - w) // 2, y + oh - h)
        self.set_size_request(w, h)
        self.resize(w, h)
        self._apply_input_shape()  # again from on_configure once the resize really happened

    def _apply_input_shape(self):
        # Only the creature takes clicks; transparent margins let clicks through.
        # Use the window's real size: under XWayland, Mutter clips the input region to the
        # surface size at the moment it sees the shape, so a region set before a resize
        # lands would stay cut off (clicks then fall through to the window behind).
        self._reshape_src = None
        w, h = self.get_size()
        self._shaped_size = (w, h)
        u = self.u
        rect = cairo.RectangleInt(int(w / 2 - 11 * u), int(h - 22 * u), int(22 * u), int(22 * u))
        log(f"input shape {rect.x},{rect.y} {rect.width}x{rect.height} in {w}x{h}")
        try:
            self.input_shape_combine_region(None)  # force the compositor to recompute it
            self.input_shape_combine_region(cairo.Region(rect))
        except (TypeError, AttributeError):
            pass

    def place(self):
        w, h = self.win_size()
        x, y = self.cfg.get("x"), self.cfg.get("y")
        if x is None or y is None:
            display = Gdk.Display.get_default()
            mon = display.get_primary_monitor() or display.get_monitor(0)
            area = mon.get_workarea()
            x = area.x + area.width - w - 40
            y = area.y + area.height - h - 10
        self.move(int(x), int(y))

    # ----- input
    def on_press(self, _w, ev):
        log(f"press button={ev.button} type={ev.type.value_nick} at {ev.x:.0f},{ev.y:.0f}")
        if ev.button == 1:
            self._drag = (ev.x_root, ev.y_root, ev.time, False)
        elif ev.button == 3:
            self.show_menu(ev)
        return True

    def on_motion(self, _w, ev):
        if self._drag and not self._drag[3]:
            x0, y0, t, _ = self._drag
            if abs(ev.x_root - x0) + abs(ev.y_root - y0) > 4:
                self._drag = (x0, y0, t, True)
                log("begin_move_drag")
                self.begin_move_drag(1, int(x0), int(y0), t)
        return False

    def on_release(self, _w, ev):
        log(f"release button={ev.button} drag={self._drag}")
        if ev.button == 1 and self._drag and not self._drag[3]:
            self.poke()
        self._drag = None
        return True

    def on_configure(self, _w, ev):
        if (ev.width, ev.height) != self._shaped_size and not self._reshape_src:
            self._reshape_src = GLib.idle_add(self._apply_input_shape)
        if self._save_src:
            GLib.source_remove(self._save_src)
        self._save_src = GLib.timeout_add(600, self._save_position)
        return False

    def _save_position(self):
        self._save_src = None
        if self.get_visible():
            x, y = self.get_position()
            if (x, y) != (self.cfg.get("x"), self.cfg.get("y")):
                self.cfg["x"], self.cfg["y"] = x, y
                save_config(self.cfg)
        return False

    def poke(self):
        self.poke_t = time.monotonic()
        u_head = self.head_xy()
        if self.state in ("sleep", "dozing"):
            self.spawn("?", *u_head, 0.4, -1.6, 1.4, 1.3)
        else:
            self.clock.kick = 1.0
            self.move_name = "spin"
            self.clock.index = self.clock.index - (self.clock.index % 4) + 3

    def show_menu(self, ev):
        menu = Gtk.Menu()
        title = Gtk.MenuItem(label=f"{self.character.name} ♪")
        title.set_sensitive(False)
        menu.append(title)
        menu.append(Gtk.SeparatorMenuItem())

        def radio_group(label, options, current, on_pick):
            item = Gtk.MenuItem(label=label)
            sub = Gtk.Menu()
            group = None
            for text, value in options:
                r = Gtk.RadioMenuItem.new_with_label_from_widget(group, text)
                group = r
                r.set_active(value == current)
                r.connect("toggled", lambda w, v=value: w.get_active() and on_pick(v))
                sub.append(r)
            item.set_submenu(sub)
            menu.append(item)

        radio_group("Character", [(name, key) for key, name in characters.names()],
                    self.character.key, lambda v: self.set_option(character=v))
        radio_group("When idle", [("Sleep", "sleep"), ("Disappear", "hide")],
                    self.cfg["idle"], lambda v: self.set_option(idle=v))
        radio_group("Listen to", [("Media players (MPRIS)", "mpris"), ("Any sound", "any")],
                    self.cfg["source"], lambda v: self.set_option(source=v))
        radio_group("Size", [(k, v) for k, v in SIZES.items()],
                    self.cfg["size"], lambda v: self.set_option(size=v))
        label = "Only dance to music (YAMNet)"
        if self.classifier.error:
            label += " — unavailable"
        classify = Gtk.CheckMenuItem(label=label)
        classify.set_active(self.classifier.active)
        classify.set_sensitive(self.classifier.model is not None)
        if self.classifier.error:
            classify.set_tooltip_text(self.classifier.error)
        classify.connect("toggled", lambda w: self.set_option(classify=w.get_active()))
        menu.append(classify)
        menu.append(Gtk.SeparatorMenuItem())
        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda *_: self.app.shutdown_creature())
        menu.append(quit_item)
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(ev)

    def set_option(self, **kw):
        log("set_option", {k: v for k, v in kw.items() if v is not None})
        old_size = self.cfg["size"]
        changed = False
        for k, v in kw.items():
            if v is not None and self.cfg.get(k) != v:
                self.cfg[k] = v
                changed = True
        if self.cfg["size"] != old_size:
            self.apply_size()
        if kw.get("character"):
            self.character = characters.load(kw["character"])
            self.cfg["character"] = self.character.key
            self.queue_draw()
        if kw.get("classify") is not None:
            self.classifier.enabled = kw["classify"]
        if "ignore" in kw and kw["ignore"] is not None:
            self.mpris.ignore = [s.lower() for s in kw["ignore"]]
            self.mpris.players.clear()
            self.mpris.refresh()
        if changed:
            save_config(self.cfg)

    # ----- logic
    def music_now(self, now):
        if self.mpris.playing:
            self.last_mpris_play = now
            heard = True
        else:
            heard = self.cfg["source"] == "any" and self.meter.sustained_sound()
        if heard and self.classifier.active and not self.meter.deaf(now):
            # something plays: dance only if YAMNet says it's music (not a podcast/video talk)
            self.hears_non_music = self.classifier.verdict is False
            return self.classifier.verdict is True
        self.hears_non_music = False
        return heard

    def set_state(self, s):
        if s != self.state:
            log("state:", self.state, "->", s)
            self.state, self.state_t = s, 0.0

    def tick(self):
        now = time.monotonic()
        dt = min(0.1, now - self.last_tick)
        self.last_tick = now
        self.state_t += dt

        if self.music_now(now):
            self.last_music = now
        want = now - self.last_music < IDLE_DELAY
        hide_mode = self.cfg["idle"] == "hide"

        # the level meter runs while music plays (or always in "any" mode); it keeps
        # the sink awake, so we don't hold a Bluetooth headset open for nothing.
        if self.cfg["source"] == "any" or now - self.last_mpris_play < 5.0:
            self.meter.start()
        else:
            self.meter.stop()

        for t in self.meter.take_onsets():
            self.clock.onset(t)
        prev_index = self.clock.index
        self.clock.advance(dt)
        if self.clock.index != prev_index:
            self.on_beat()

        s = self.state
        if s == "sleep":
            if want:
                self.set_state("waking")
            elif hide_mode and self.state_t > 1.5:
                self.set_state("vanish")
        elif s == "waking":
            if self.state_t > 0.9:
                self.set_state("dance")
        elif s == "dance":
            if not want:
                self.set_state("vanish" if hide_mode else "dozing")
        elif s == "dozing":
            if want:
                self.set_state("waking")
            elif self.state_t > 1.6:
                self.set_state("sleep")
        elif s == "vanish":
            if want:
                self.set_state("appear")
            elif self.state_t > 0.7:
                self.hide()
                self.set_state("hidden")
        elif s == "hidden":
            if want:
                self.place()
                self.show_all()
                self.set_state("appear")
            elif not hide_mode:
                self.place()
                self.show_all()
                self.set_state("sleep")
        elif s == "appear":
            if self.state_t > 0.5:
                self.set_state("dance" if want else "sleep")

        if DEBUG and now - self.last_debug > 1.0:
            self.last_debug = now
            geo = (self.get_position(), self.get_size(), self.win_size(), self.get_visible())
            if geo != getattr(self, "_last_geo", None):
                self._last_geo = geo
                log(f"window pos={geo[0]} size={geo[1]} want={geo[2]} visible={geo[3]}")
            np = self.mpris.now_playing()
            log(f"state={self.state:7s} mpris={'Playing ' + np[0] if np else 'idle'} "
                f"rms={self.meter.rms:.4f} energy={self.meter.energy:.2f} bpm={self.clock.bpm:.0f} "
                f"meter={'on' if self.meter.running else 'off'}")
            c = self.classifier
            if c.active and self.meter.running:
                log(f"         yamnet verdict={c.verdict} music={c.music:.2f} speech={c.speech:.2f} "
                    f"top={c.top!r} ({c.ms:.0f} ms)")

        if self.state != "hidden":
            self.update_pose(now, dt)
            self.update_particles(now, dt)
            self.update_tooltip()
            self.queue_draw()
        return True

    def on_beat(self):
        if self.state != "dance":
            return
        if self.clock.index >= self.move_until:
            self.move_name = random.choice([m for m in MOVES if m != self.move_name])
            self.move_until = self.clock.index + 8
        if self.clock.index % 2 == 0 and random.random() < 0.7:
            hx, hy = self.head_xy()
            self.spawn(random.choice("♪♫♪"), hx + random.uniform(-6, 6), hy - 2,
                       random.uniform(-1.2, 1.2), random.uniform(-5.0, -3.5), 2.2,
                       random.uniform(2.4, 3.4))

    def update_pose(self, now, dt):
        st, t = self.state, self.state_t
        dance = dance_pose(self.move_name, self.clock.phase, self.clock.index,
                           self.meter.energy if self.meter.running else 0.55, self.clock.kick)
        sleep = sleep_pose(now - self.started)
        if st == "dance":
            pose = dance
        elif st == "waking":
            w = smooth(t / 0.9)
            pose = blend(sleep, dance, w)
            pose["eye"] = 1.0 if t > 0.35 else 0.0
            pose["dy"] -= math.sin(math.pi * smooth((t - 0.5) / 0.4)) * 2.5
        elif st == "dozing":
            pose = blend(dance, sleep, smooth(t / 1.6))
            pose["eye"] = max(0.0, 1.0 - t / 1.0) * (0.6 if t > 0.4 else 1.0)
        elif st in ("vanish", "hidden"):
            pose = blend(self.pose, base_pose(), min(1.0, dt * 8))
        elif st == "appear":
            pose = dance
        else:
            pose = sleep
            if now - self.poke_t < 1.4:  # one sleepy peek
                pose = dict(pose, eye=0.45, lookX=math.sin((now - self.poke_t) * 4) * 0.8)

        # blinking while awake
        if now > self.next_blink:
            self.blink_until = now + 0.12
            self.next_blink = now + random.uniform(2.5, 6.0)
        if now < self.blink_until and pose["eye"] > 0.5:
            pose["eye"] = 0.1
        self.pose = pose

        if st == "vanish":
            w = smooth(t / 0.7)
            self.alpha, self.pop = 1.0 - w, 1.0 - 0.7 * w
            if t < dt * 1.5:
                for _ in range(8):
                    a = random.uniform(0, 2 * math.pi)
                    self.spawn("puff", 0, -7, math.cos(a) * 6, math.sin(a) * 4 - 2, 0.7, 1.6)
        elif st == "appear":
            w = t / 0.5
            self.alpha = min(1.0, w * 2)
            self.pop = smooth(w) * (1.0 + 0.25 * math.sin(math.pi * min(1.0, w)))
        else:
            self.alpha, self.pop = 1.0, 1.0

    def head_xy(self):
        """Top-centre of the head in units, relative to the ground centre."""
        p = self.pose
        return p["dx"], -(p["leg"] + self.character.height * p["sy"]) + p["dy"]

    def spawn(self, kind, x, y, vx, vy, life, size):
        if len(self.particles) < 40:
            self.particles.append(Particle(kind, x, y, vx, vy, life, size))

    def update_particles(self, now, dt):
        if self.state == "sleep" and now > self.next_spawn:
            self.next_spawn = now + 1.7
            hx, hy = self.head_xy()
            self.spawn("z", hx + 5, hy + 1, 1.6, -2.4, 3.2, 2.0)
        alive = []
        for p in self.particles:
            p.age += dt
            if p.age >= p.life:
                continue
            p.x += (p.vx + math.sin(p.age * 3 + p.seed) * 0.8) * dt
            p.y += p.vy * dt
            if p.kind == "puff":
                p.vx *= 0.9
                p.vy *= 0.9
            alive.append(p)
        self.particles = alive

    def update_tooltip(self):
        np = self.mpris.now_playing()
        name = self.character.name
        if self.state in ("dance", "waking", "appear"):
            if np and np[1]:
                text = f"{name} is dancing to “{np[1]}”" + (f" by {np[2]}" if np[2] else "")
            else:
                text = f"{name} is dancing ♪"
        elif self.hears_non_music:
            what = self.classifier.top.lower() or "something"
            text = f"{name} hears {what}, not music, and keeps napping."
        else:
            text = f"{name} is napping. Play a song to wake them up."
        if text != self.get_tooltip_text():
            self.set_tooltip_text(text)

    # ----- drawing
    def on_draw(self, _w, cr):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.alpha <= 0.01:
            return True
        w, h = self.get_allocated_width(), self.get_allocated_height()
        u = self.u
        cr.push_group()
        cr.translate(w / 2, h - 1.5 * u)
        cr.scale(u, u)
        self.draw_shadow(cr)
        cr.save()
        cr.scale(self.pop, self.pop)
        self.draw_creature(cr, self.pose)
        cr.restore()
        self.draw_particles(cr)
        cr.pop_group_to_source()
        cr.paint_with_alpha(self.alpha)
        return True

    def draw_shadow(self, cr):
        p = self.pose
        lift = max(0.0, -p["dy"])
        r = max(3.0, 8.0 - lift * 0.5) * self.pop
        cr.save()
        cr.translate(p["dx"], 0.3)
        cr.scale(r, r * 0.22)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgba(0, 0, 0, 0.22)
        cr.fill()

    def draw_creature(self, cr, p):
        """Move/tilt/flip the canvas for the pose, then let the character draw itself."""
        cr.save()
        cr.translate(p["dx"], -p["leg"] + p["dy"])
        cr.rotate(p["tilt"])
        cr.scale(p["flip"] if abs(p["flip"]) > 0.08 else 0.08, 1.0)
        self.character.draw(cr, p)
        cr.restore()

    def draw_particles(self, cr):
        for pt in self.particles:
            f = pt.age / pt.life
            a = min(1.0, (1.0 - f) * 2.5, pt.age * 6)
            if pt.kind == "puff":
                cr.arc(pt.x, pt.y, pt.size * (0.5 + f), 0, 2 * math.pi)
                cr.set_source_rgba(*CREAM, a * 0.8)
                cr.fill()
                continue
            size = pt.size * (1.0 + (0.5 * f if pt.kind == "z" else 0))
            cr.save()
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(size)
            cr.move_to(pt.x, pt.y)
            cr.text_path(pt.kind)
            cr.set_line_width(0.5)
            cr.set_source_rgba(*OUTLINE, a)
            cr.stroke_preserve()
            cr.set_source_rgba(*(self.character.accent if pt.kind in "♪♫" else CREAM), a)
            cr.fill()
            cr.restore()


# --------------------------------------------------------------------------- app


def build_parser():
    p = argparse.ArgumentParser(
        prog="korrigan",
        description="A little Claude that dances on your desktop while music plays.")
    p.add_argument("--idle", choices=["sleep", "hide"],
                   help="what to do when no music plays: sleep on screen, or disappear")
    p.add_argument("--character", metavar="NAME",
                   help="who dances: claude (default), wisp, or your own "
                        "(see --list-characters)")
    p.add_argument("--list-characters", action="store_true",
                   help=f"list characters (add your own in {characters.USER_DIR})")
    p.add_argument("--size", type=int, metavar="PX", help="creature width in pixels (default 96)")
    p.add_argument("--source", choices=["mpris", "any"],
                   help="mpris: only media players count as music (default); "
                        "any: any sustained sound on the default output counts")
    p.add_argument("--classify", choices=["on", "off"],
                   help="on: only dance when the YAMNet classifier hears music, not talking "
                        "(default, needs --fetch-model once); off: anything playing counts")
    p.add_argument("--fetch-model", action="store_true",
                   help=f"download the official YAMNet weights (~15 MB) to {DATA_DIR}")
    p.add_argument("--ignore-player", action="append", metavar="NAME",
                   help="ignore MPRIS players whose bus name contains NAME (repeatable)")
    p.add_argument("--reset-position", action="store_true", help="move back to the corner")
    p.add_argument("--autostart", choices=["on", "off"], help="start with your desktop session")
    p.add_argument("--install", action="store_true",
                   help="add Korrigan (with its icon) to your desktop's app menu")
    p.add_argument("--uninstall", action="store_true",
                   help="remove it from the app menu and from autostart")
    p.add_argument("--quit", action="store_true", help="stop the running korrigan")
    p.add_argument("--debug", action="store_true", help="print detector state every second")
    return p


def desktop_quote(path):
    """Quote a path for a .desktop Exec= line (spaces, quotes, $ and % are special there)."""
    q = "".join("\\" + c if c in '"`$\\' else c for c in path).replace("%", "%%")
    return '"' + q.replace("\\", "\\\\") + '"'  # .desktop strings unescape \\ first


def launcher_exec():
    """What a .desktop file should run to start us."""
    packaged = os.environ.get("KORRIGAN_EXEC")  # set by the Nix package's wrapper
    if packaged:
        on_path = shutil.which("korrigan")
        if on_path and os.path.realpath(on_path) == os.path.realpath(packaged):
            return "korrigan"  # installed in a profile: survives updates and garbage collection
        return desktop_quote(packaged)
    return desktop_quote(os.path.join(HERE, "korrigan"))  # the launcher in this clone


def desktop_entry(**extra):
    """data/<APP_ID>.desktop with Exec pointing at this copy of korrigan."""
    with open(os.path.join(HERE, "data", APP_ID + ".desktop")) as f:
        lines = f.read().splitlines()
    lines = [f"Exec={launcher_exec()}" if ln.startswith("Exec=") else ln for ln in lines]
    lines += [f"{k}={v}" for k, v in extra.items()]
    return "\n".join(lines) + "\n"


def write_file(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def set_autostart(on):
    if on:
        write_file(AUTOSTART_PATH, desktop_entry(**{"X-GNOME-Autostart-enabled": "true"}))
        print("korrigan: autostart enabled:", AUTOSTART_PATH)
    elif os.path.exists(AUTOSTART_PATH):
        os.remove(AUTOSTART_PATH)
        print("korrigan: autostart disabled")


def install(on):
    """Add (or remove) Korrigan in the desktop's app menu, with its icon."""
    if on:
        write_file(MENU_PATH, desktop_entry())
        with open(os.path.join(HERE, "data", "korrigan.svg")) as f:
            write_file(ICON_PATH, f.read())
        print(f"korrigan: added to your app menu ({MENU_PATH}).\n"
              "  Search for \"Korrigan\" in your launcher. It runs this copy of korrigan,\n"
              f"  so keep this folder where it is ({HERE}).")
    else:
        for path in (MENU_PATH, ICON_PATH):
            if os.path.exists(path):
                os.remove(path)
        set_autostart(False)
        print("korrigan: removed from the app menu and from autostart")
    # no cache updates needed: desktops watch ~/.local/share/applications and the user's
    # hicolor theme has no index cache (creating one would hide icons added later)


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.creature = None

    def do_command_line(self, command_line):
        global DEBUG
        try:
            args = build_parser().parse_args(command_line.get_arguments()[1:])
        except SystemExit:
            return 2
        if args.quit:
            self.shutdown_creature()
            return 0
        if args.debug:
            DEBUG = True
        opts = dict(idle=args.idle, size=args.size, character=args.character, source=args.source, ignore=args.ignore_player,
                    classify=None if args.classify is None else args.classify == "on")
        if self.creature is None:
            cfg = load_config()
            cfg.update({k: v for k, v in opts.items() if v is not None})
            if args.reset_position:
                cfg["x"] = cfg["y"] = None
            save_config(cfg)
            self.hold()
            self.creature = Korrigan(self, cfg)
            self.add_window(self.creature)
            try:
                gi.require_version("GLibUnix", "2.0")
                from gi.repository import GLibUnix
                add_signal = GLibUnix.signal_add
            except (ValueError, ImportError):
                add_signal = GLib.unix_signal_add
            for sig in (signal.SIGINT, signal.SIGTERM):
                add_signal(GLib.PRIORITY_DEFAULT, sig, self.shutdown_creature)
            log("korrigan started", cfg)
        else:
            self.creature.set_option(**opts)
            if args.reset_position:
                self.creature.cfg["x"] = self.creature.cfg["y"] = None
                self.creature.place()
        return 0

    def shutdown_creature(self, *_):
        if self.creature is not None:
            self.creature.meter.stop()
            self.creature._save_position()
            self.creature.destroy()
            self.creature = None
            self.release()
        self.quit()
        return False


def main():
    args = build_parser().parse_args()  # validates and handles --help locally
    if args.list_characters:
        for key, name in characters.names():
            where = "" if os.path.dirname(characters.available()[key]) == characters.BUILTIN_DIR \
                else "  (yours)"
            print(f"{key:12s} {name}{where}")
        return 0
    if args.install or args.uninstall:
        install(args.install)
    if args.autostart:
        set_autostart(args.autostart == "on")
    if args.fetch_model:
        fetch_model()
    # strip the flags handled here, forward the rest to the (possibly running) instance
    local = ("--fetch-model", "--install", "--uninstall")
    argv, skip = [], False
    for a in sys.argv:
        if skip:
            skip = False
        elif a == "--autostart":
            skip = True
        elif not a.startswith("--autostart=") and a not in local:
            argv.append(a)
    housekeeping = args.autostart or args.fetch_model or args.install or args.uninstall
    if housekeeping and len(argv) == 1:
        return 0  # only local housekeeping: don't start or poke an instance
    GLib.set_prgname("korrigan")  # WM_CLASS, matching StartupWMClass in the .desktop file
    return App().run(argv)


if __name__ == "__main__":
    sys.exit(main())
