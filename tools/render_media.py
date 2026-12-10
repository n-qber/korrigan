#!/usr/bin/env python3
"""Render the README media (GIFs + pose sheet) offscreen with korrigan's own drawing code.

    nix-shell -p 'python3.withPackages (ps: [ ps.pygobject3 ps.pycairo ps.numpy ps.pillow ])' \
        gtk3 gobject-introspection --run 'python3 tools/render_media.py'
"""
import math
import os
import random
import sys
import types

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
JOBS, sys.argv = sys.argv[1:], [sys.argv[0]]  # korrigan parses sys.argv on import
sys.path.insert(0, ROOT)

import cairo  # noqa: E402
from PIL import Image  # noqa: E402

import korrigan as K  # noqa: E402

OUT = os.path.join(ROOT, "docs")
FPS = 25
U = 7  # pixels per creature unit
random.seed(7)


def bg(cr, w, h):
    g = cairo.LinearGradient(0, 0, w, h)
    g.add_color_stop_rgb(0, 0.13, 0.12, 0.17)
    g.add_color_stop_rgb(1, 0.20, 0.16, 0.22)
    cr.set_source(g)
    cr.paint()
    # a faint "desktop" grid of dots
    cr.set_source_rgba(1, 1, 1, 0.035)
    for x in range(12, w, 24):
        for y in range(12, h, 24):
            cr.arc(x, y, 1.2, 0, 2 * math.pi)
            cr.fill()


def pill(cr, x, y, text, color, alpha=1.0):
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(15)
    ext = cr.text_extents(text)
    w, h = ext.x_advance + 26, 30
    r = h / 2
    cr.new_sub_path()
    cr.arc(x + r, y + r, r, math.pi / 2, 3 * math.pi / 2)
    cr.arc(x + w - r, y + r, r, -math.pi / 2, math.pi / 2)
    cr.close_path()
    cr.set_source_rgba(*color, 0.92 * alpha)
    cr.fill()
    cr.set_source_rgba(1, 1, 1, alpha)
    cr.move_to(x + 13, y + 20)
    cr.show_text(text)


class Sim:
    """Just enough of korrigan.Korrigan to animate without a window."""

    def __init__(self, character="claude"):
        self.character = K.characters.load(character)
        self.pose = K.sleep_pose(0)
        self.pop = 1.0
        self.alpha = 1.0
        self.particles = []
        self.state = "sleep"
        self.state_t = 0.0
        self.next_spawn = 0.0
        self.clock = K.BeatClock()
        self.clock.interval = 0.5  # 120 BPM
        self.move = "bounce"
        self.moves = ["bounce", "wave", "sway", "spin", "wiggle"]
        self.u = U
        self.blink_until = 0.0
        self.next_blink = 2.0

    # borrowed drawing/particle helpers
    def head_xy(self):
        return K.Korrigan.head_xy(self)

    def spawn(self, *a):
        return K.Korrigan.spawn(self, *a)

    def step(self, t, dt, want):
        s = self.state
        self.state_t += dt
        if s == "sleep" and want:
            s = "waking"
        elif s == "waking" and self.state_t > 0.9:
            s = "dance"
        elif s == "dance" and not want:
            s = "dozing"
        elif s == "dozing" and self.state_t > 1.6:
            s = "sleep"
        if s != self.state:
            self.state, self.state_t = s, 0.0

        prev = self.clock.index
        self.clock.advance(dt)
        if self.clock.index != prev:
            self.clock.kick = 1.0
            if self.state == "dance":
                if self.clock.index % 8 == 0:
                    self.move = self.moves[(self.moves.index(self.move) + 1) % len(self.moves)]
                if self.clock.index % 2 == 0:
                    hx, hy = self.head_xy()
                    self.spawn(random.choice("♪♫"), hx + random.uniform(-6, 6), hy - 2,
                               random.uniform(-1.2, 1.2), random.uniform(-5, -3.5), 2.2,
                               random.uniform(2.4, 3.4))

        energy = 0.6 + 0.3 * math.sin(t * 1.3)
        dance = K.dance_pose(self.move, self.clock.phase, self.clock.index, energy, self.clock.kick)
        sleep = K.sleep_pose(t)
        st, tt = self.state, self.state_t
        if st == "dance":
            pose = dance
        elif st == "waking":
            pose = K.blend(sleep, dance, K.smooth(tt / 0.9))
            pose["eye"] = 1.0 if tt > 0.35 else 0.0
            pose["dy"] -= math.sin(math.pi * K.smooth((tt - 0.5) / 0.4)) * 2.5
        elif st == "dozing":
            pose = K.blend(dance, sleep, K.smooth(tt / 1.6))
            pose["eye"] = max(0.0, 1.0 - tt / 1.0) * (0.6 if tt > 0.4 else 1.0)
        else:
            pose = sleep
        if t > self.next_blink:
            self.blink_until, self.next_blink = t + 0.12, t + random.uniform(2.5, 5)
        if t < self.blink_until and pose["eye"] > 0.5:
            pose["eye"] = 0.1
        self.pose = pose
        K.Korrigan.update_particles(self, t, dt)

    def draw(self, cr, cx, ground):
        cr.save()
        cr.translate(cx, ground)
        cr.scale(U, U)
        K.Korrigan.draw_shadow(self, cr)
        K.Korrigan.draw_creature(self, cr, self.pose)
        K.Korrigan.draw_particles(self, cr)
        cr.restore()


def to_image(surf):
    w, h = surf.get_width(), surf.get_height()
    return Image.frombuffer("RGBA", (w, h), bytes(surf.get_data()), "raw", "BGRA", 0, 1).convert("RGB")


def save_gif(frames, path):
    pal = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
           for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=int(1000 / FPS), loop=0,
                optimize=True, disposal=1)
    print(f"wrote {path} ({os.path.getsize(path) / 1024:.0f} KB, {len(frames)} frames)")


def hero():
    """Asleep -> a song starts -> dances through its moves -> pause -> dozes off."""
    W, H = 560, 340
    sim, frames, t, dt = Sim(), [], 0.0, 1.0 / FPS
    total = 15.0
    while t < total:
        want = 2.0 <= t < 12.0
        sim.step(t, dt, want)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        cr = cairo.Context(surf)
        bg(cr, W, H)
        if want:
            pill(cr, 18, 18, "▶  now playing", (0.85, 0.47, 0.34))
        else:
            pill(cr, 18, 18, "■  paused" if t >= 12 else "■  nothing playing", (0.35, 0.33, 0.42))
        sim.draw(cr, W / 2, H - 40)
        frames.append(to_image(surf))
        t += dt
    save_gif(frames, os.path.join(OUT, "hero.gif"))


def music_vs_speech():
    """Two Claudes side by side: podcast (stays asleep) vs. song (dances)."""
    W, H = 640, 330
    left, right = Sim(), Sim()
    frames, t, dt = [], 0.0, 1.0 / FPS
    while t < 8.0:
        left.step(t, dt, False)
        right.step(t, dt, t >= 1.0)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        cr = cairo.Context(surf)
        bg(cr, W, H)
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.rectangle(W / 2 - 1, 20, 2, H - 40)
        cr.fill()
        pill(cr, 20, 18, "podcast  →  YAMNet: Speech 0.97", (0.35, 0.33, 0.42))
        pill(cr, W / 2 + 20, 18, "♪ song  →  YAMNet: Music 0.99", (0.85, 0.47, 0.34))
        left.draw(cr, W / 4, H - 36)
        right.draw(cr, 3 * W / 4, H - 36)
        frames.append(to_image(surf))
        t += dt
    save_gif(frames, os.path.join(OUT, "music-vs-speech.gif"))


def cast():
    """Every built-in character dancing side by side, name underneath."""
    keys = [k for k, _ in K.characters.names()]
    cw, H = 200, 260
    W = cw * len(keys)
    sims = [Sim(k) for k in keys]
    for s in sims:
        s.state = "dance"
    frames, t, dt = [], 0.0, 1.0 / FPS
    while t < 8.0:  # 16 beats: two moves each
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        cr = cairo.Context(surf)
        bg(cr, W, H)
        for i, s in enumerate(sims):
            s.step(t, dt, True)
            s.draw(cr, cw * i + cw / 2, H - 50)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(15)
            cr.set_source_rgba(1, 1, 1, 0.75)
            label = f"{s.character.name}  ({s.character.key}.py)"
            ext = cr.text_extents(label)
            cr.move_to(cw * i + cw / 2 - ext.x_advance / 2, H - 16)
            cr.show_text(label)
        frames.append(to_image(surf))
        t += dt
    save_gif(frames, os.path.join(OUT, "characters.gif"))


def moves():
    """One looping strip with every dance move."""
    names = list(K.MOVES)
    cw, H = 170, 250
    W = cw * len(names)
    sims = []
    for n in names:
        s = Sim()
        s.state, s.move, s.moves = "dance", n, [n]
        sims.append(s)
    frames, t, dt = [], 0.0, 1.0 / FPS
    while t < 4.0:  # 8 beats at 120 BPM: loops cleanly
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        cr = cairo.Context(surf)
        bg(cr, W, H)
        for i, (n, s) in enumerate(zip(names, sims)):
            s.step(t, dt, True)
            s.particles = []
            s.draw(cr, cw * i + cw / 2, H - 50)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(15)
            cr.set_source_rgba(1, 1, 1, 0.75)
            ext = cr.text_extents(n)
            cr.move_to(cw * i + cw / 2 - ext.x_advance / 2, H - 16)
            cr.show_text(n)
        frames.append(to_image(surf))
        t += dt
    save_gif(frames, os.path.join(OUT, "moves.gif"))


def icon():
    """The app icon (data/korrigan.svg): Claude mid-wave on a rounded tile."""
    path = os.path.join(ROOT, "data", "korrigan.svg")
    surf = cairo.SVGSurface(path, 128, 128)
    cr = cairo.Context(surf)
    r = 26
    cr.new_sub_path()
    for cx, cy, a in ((128 - r, r, -90), (128 - r, 128 - r, 0), (r, 128 - r, 90), (r, r, 180)):
        cr.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
    cr.close_path()
    g = cairo.LinearGradient(0, 0, 128, 128)
    g.add_color_stop_rgb(0, 0.20, 0.18, 0.26)
    g.add_color_stop_rgb(1, 0.13, 0.12, 0.17)
    cr.set_source(g)
    cr.fill()
    pose = K.dance_pose("wave", 0.5, 1, 0.3, 0.0)
    pose["dy"] = 0.0
    sim = Sim("claude")
    sim.pose, sim.particles = pose, []
    sim.spawn("♪", 6.0, -18.5, 0, 0, 10, 4.5)
    sim.particles[0].age = 1.0
    cr.save()
    cr.translate(62, 106)
    cr.scale(4.3, 4.3)
    K.Korrigan.draw_shadow(sim, cr)
    K.Korrigan.draw_creature(sim, cr, pose)
    K.Korrigan.draw_particles(sim, cr)
    cr.restore()
    surf.finish()
    print("wrote", path)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    jobs = {"hero": hero, "music-vs-speech": music_vs_speech, "moves": moves, "characters": cast,
            "icon": icon}
    for name in JOBS or jobs:  # e.g. `render_media.py icon characters`
        jobs[name]()
