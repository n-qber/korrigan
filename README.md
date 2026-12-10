<div align="center">

# korrigan

**A tiny pixel Claude that lives on your Linux desktop and dances when music plays.**
When the song stops, Claude curls up and naps (or vanishes, if you prefer).

<img src="docs/hero.gif" alt="Claude asleep, waking up and dancing when a song starts, dozing off when it pauses" width="560">

</div>

> A *korrigan* is a Breton sprite said to dance in circles at night. This one dances in the
> corner of your screen.

## What it does

- 💃 **Dances on the beat.** It reads your speakers' output through PipeWire, tracks loudness and
  onsets, and locks onto the tempo. It switches moves every 8 beats and throws music notes ♪.
- 😴 **Naps when it's quiet**, with closed eyes, slow breathing and floating `z Z z`.
  Or set `--idle hide` and it poofs away until the next song.
- 🎧 **Knows music from "just audio".** A built-in [YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet)
  sound classifier means podcasts, talk videos and calls don't wake Claude up. Only music does.
- 🪟 **Works on any Linux desktop**: GNOME, KDE, Sway, Hyprland, X11. It stays on top, stays
  out of alt-tab, and you can drag it anywhere (it remembers the spot).
- 🪶 **Light.** No TensorFlow: YAMNet runs on plain numpy in ~15 ms, only while something plays.

<div align="center">
<img src="docs/music-vs-speech.gif" alt="Left: a podcast plays and Claude keeps sleeping. Right: a song plays and Claude dances" width="640">
</div>

### The moves

<div align="center">
<img src="docs/moves.gif" alt="The five dance moves: bounce, sway, wave, spin, wiggle" width="850">
</div>

### The cast

<div align="center">
<img src="docs/characters.gif" alt="Claude and Wisp, a little ghost, dancing side by side" width="400">
</div>

Claude has company: `./korrigan --character wisp`, or pick one from the right-click menu.
Want someone else dancing on your desktop? [Draw your own](#make-your-own-character): it's
one small Python file.

## Install

### Ubuntu, Debian, Fedora, Arch…

**1. Install the dependencies** (Python, GTK and numpy, all from your distro):

| Distro        | Command                                                                                          |
|---------------|--------------------------------------------------------------------------------------------------|
| Ubuntu/Debian | `sudo apt install git python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-numpy python3-h5py`      |
| Fedora        | `sudo dnf install git python3-gobject python3-cairo gtk3 python3-numpy python3-h5py`              |
| Arch          | `sudo pacman -S git python-gobject python-cairo gtk3 python-numpy python-h5py`                    |

**2. Get korrigan and set it up:**

```bash
git clone https://github.com/n-qber/korrigan ~/.local/share/korrigan-app
cd ~/.local/share/korrigan-app
./korrigan --fetch-model           # once: YAMNet's weights from Google (15 MB)
./korrigan --install               # adds "Korrigan" with its icon to your app menu
./korrigan --autostart on          # optional: start with your session
./korrigan                         # Claude appears in the bottom-right corner
```

From now on, open it like any app: search for **Korrigan** in your launcher. The menu entry
runs the copy you cloned, so leave that folder in place (update it with `git pull`).
`./korrigan --uninstall` removes the menu entry and the autostart.

### NixOS / Nix

Try it without installing anything:

```bash
nix run github:n-qber/korrigan
```

Or install it for good, with the app-menu entry and icon. In a flake-based NixOS config:

```nix
# flake.nix
inputs.korrigan.url = "github:n-qber/korrigan";

# configuration.nix (or home.packages in home-manager)
environment.systemPackages = [ inputs.korrigan.packages.${pkgs.stdenv.hostPlatform.system}.default ];
```

Then run `korrigan --fetch-model` once, and `korrigan --autostart on` if you want it at login.
The package also comes as `overlays.default`, and `nix develop` gives a dev shell. Without
flakes, `./korrigan` in a clone runs through [`shell.nix`](shell.nix) automatically.

### What it needs

XWayland or X11 (every mainstream desktop has one). For the music-vs-speech classifier and
dancing on the beat, the sound server must be **PipeWire** (`pw-record`): the default on
Ubuntu 22.10+, Fedora 34+ and most current distros. On older PulseAudio systems (Ubuntu
22.04) or without numpy/h5py, Claude still works: it dances whenever a media player plays,
at a steady 118 BPM.

## Using it

| Do this              | To                                                              |
|----------------------|-----------------------------------------------------------------|
| Left-drag            | Move Claude (the position is saved)                             |
| Click                | Poke (a spin while dancing, a sleepy peek while napping)        |
| Right-click          | Menu: character, idle behaviour, what counts as music, size, YAMNet |
| Hover                | See what Claude is dancing to, or what Claude hears instead     |

```bash
./korrigan --idle hide      # disappear when nothing plays (works on the running instance)
./korrigan --character wisp # swap the dancer (--list-characters shows who's available)
./korrigan --source any     # dance to any app's music, even without a media player
./korrigan --classify off   # skip YAMNet: anything playing counts
./korrigan --autostart on   # start with your session (off to stop)
./korrigan --quit           # bye
./korrigan --debug          # see what the detector sees, every second
```

Running `korrigan` again with options reconfigures the running instance, so there's never a
second Claude. Settings live in `~/.config/korrigan/config.json`.

## Make your own character

A character is one Python file that draws a single frame with cairo. You don't animate
anything yourself: korrigan hands `draw` a **pose** (arms up or down, legs stepping, eyes
open or shut, squash and stretch…) and every dance move and the nap come with it for free.

```bash
mkdir -p ~/.config/korrigan/characters
cp characters/claude.py ~/.config/korrigan/characters/mine.py   # start from Claude
$EDITOR ~/.config/korrigan/characters/mine.py
./korrigan --character mine
```

A minimal character:

```python
from characters import kit

NAME = "Blob"                 # shown in the menu and tooltips
HEIGHT = 10.0                 # body height in units: notes and z's float from the top
ACCENT = kit.rgb("#57D98A")   # colour of the music notes

GREEN = kit.rgb("#57D98A")

def draw(cr, p):
    # 1 unit = one chunky pixel. The origin is the bottom-centre of the body; y grows
    # downwards, so the body sits above 0 and the legs hang below it, down to p["leg"].
    w, h = 12 * p["sx"], HEIGHT * p["sy"]
    body = [(-w / 2, -h, w, h)]
    arms = [(-w / 2 - 2, -h / 2 - 5 * p["armL"], 2, 3),
            (w / 2, -h / 2 - 5 * p["armR"], 2, 3)]
    kit.outline(cr, body + arms)
    kit.rects(cr, body + arms, GREEN)
    if p["flip"] > 0.15:      # facing you (not mid-spin)
        kit.eyes(cr, p, (p["lookX"] - 3, p["lookX"] + 1.5), -h * 0.7)
```

The full list of pose values is at the top of [`characters/__init__.py`](characters/__init__.py),
and [`characters/kit.py`](characters/kit.py) has the pixel helpers (`rects`, `outline`, `eyes`,
`mouth`). For a character that breaks the mould, see [`wisp.py`](characters/wisp.py): it has
no legs, so it floats at leg height and its hem ripples instead.

**Want to share yours?** Put it in [`characters/`](characters), run
`python3 tools/render_media.py` to see it in `docs/characters.gif`, and open a pull request.
Please keep it original: no characters copied from games, shows or brands.

## How it works

```
 media players ──MPRIS/D-Bus──▶ "something is Playing"  ─┐
                                                         ├─▶ dance? ──▶ beat clock ──▶ 🕺
 speakers ──pw-record (sink monitor, 16 kHz)──┬─▶ YAMNet ─┘     ▲
                                              └─▶ loudness + onsets
```

1. **MPRIS** tells us *whether* something plays. Calls are async with timeouts, because
   some players never answer.
2. **PipeWire**: `pw-record` captures the default sink's monitor (it follows sink switches
   and sits after EasyEffects). It runs only while something plays, so Bluetooth headsets
   can still suspend.
3. **YAMNet** labels each second of that audio with the 521 AudioSet classes. The Music subtree
   (instruments, genres…) vs. everything else, smoothed with hysteresis, decides *whether it's music*.
4. A **beat clock** phase-locks to the detected onsets (≈118 BPM when unsure). Bounce height
   follows loudness, and every beat lands a squash-and-stretch.
5. Claude is **procedural pixel art** drawn with cairo, with no image assets, in a transparent
   always-on-top GTK window running through XWayland. Plain Wayland clients can't keep
   themselves on top, so that's what keeps it portable.

The full design notes are in [PLAN.md](PLAN.md). The README GIFs are rendered offscreen by
[`tools/render_media.py`](tools/render_media.py) with the same drawing code.

## Credits

- [YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet) by Google
  (Apache 2.0). [`yamnet_np.py`](yamnet_np.py) is a numpy port of its feature extraction and
  network. The weights are downloaded from Google's official release, not bundled here.
- Claude's terracotta comes from Anthropic's Claude. korrigan is a fan-made desktop toy.

## License

[Apache 2.0](LICENSE)
