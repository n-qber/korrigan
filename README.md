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

## Quick start

```bash
git clone https://github.com/n-qber/korrigan && cd korrigan
./korrigan --fetch-model   # one-time: official YAMNet weights (15 MB) → ~/.local/share/korrigan
./korrigan                 # Claude appears in the bottom-right corner
```

The `korrigan` launcher uses your system Python if it has GTK bindings, and otherwise falls
back to `nix-shell` with [`shell.nix`](shell.nix). Without Nix, install the dependencies:

| Distro        | Packages                                                              |
|---------------|-----------------------------------------------------------------------|
| Debian/Ubuntu | `python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-numpy python3-h5py` |
| Fedora        | `python3-gobject python3-cairo gtk3 python3-numpy python3-h5py`       |
| Arch          | `python-gobject python-cairo gtk3 python-numpy python-h5py`           |

You also need **PipeWire** (`pw-record`) and XWayland or X11. numpy/h5py are optional:
without them, Claude dances to anything a media player plays.

## Using it

| Do this              | To                                                              |
|----------------------|-----------------------------------------------------------------|
| Left-drag            | Move Claude (the position is saved)                             |
| Click                | Poke (a spin while dancing, a sleepy peek while napping)        |
| Right-click          | Menu: idle behaviour, what counts as music, size, YAMNet on/off |
| Hover                | See what Claude is dancing to, or what Claude hears instead     |

```bash
./korrigan --idle hide      # disappear when nothing plays (works on the running instance)
./korrigan --source any     # dance to any app's music, even without a media player
./korrigan --classify off   # skip YAMNet: anything playing counts
./korrigan --autostart on   # start with your session
./korrigan --quit           # bye
./korrigan --debug          # see what the detector sees, every second
```

Running `korrigan` again with options reconfigures the running instance, so there's never a
second Claude. Settings live in `~/.config/korrigan/config.json`.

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
