# Korrigan — a little Claude that dances when music plays

A korrigan is a Breton sprite said to dance in circles at night. This one is a
small pixel "Claude" that lives on your desktop: it dances while a song is
playing and curls up to sleep when nothing is playing (or, optionally, vanishes).

## Target setup (what this machine has)

| Layer        | Detected                                                        |
|--------------|-----------------------------------------------------------------|
| OS           | NixOS 26.11                                                     |
| Audio server | PipeWire 1.6 + WirePlumber + pipewire-pulse                     |
| Audio chain  | apps → EasyEffects sink → default sink (Bluetooth headset KN-788) |
| Players      | YouTube Music (MPRIS), Chromium (MPRIS), Showtime (MPRIS, slow to answer) |
| Always-open streams | WhatsApp (`whats-gtk`) keeps a silent output stream open |
| Display      | Wayland session (GNOME today), XWayland available               |

Consequences:
- "Is any output stream active?" is a bad signal, because WhatsApp keeps one open forever.
- No `pactl`/`playerctl` installed → use PipeWire's own `pw-record` and D-Bus directly.
- Some MPRIS players hang on property reads → every D-Bus call is async with a timeout.

## Music detection — two signals, combined

1. **MPRIS (primary: "is a song playing?")**
   Watch the session bus with Gio: list `org.mpris.MediaPlayer2.*`, read
   `PlaybackStatus` asynchronously (500 ms timeout), subscribe to
   `PropertiesChanged` and `NameOwnerChanged`, and poll again every 2 s as a safety net.
   Playing = any player reports `Playing`. The track title (from `Metadata`)
   shows up in the tooltip.

2. **Audio level (secondary: "what does it sound like?")**
   `pw-record -P '{ stream.capture.sink=true }'` with no target captures the
   monitor of the *current default sink* (it follows sink switches, and it sits
   after EasyEffects). 8 kHz mono s16 → RMS every ~32 ms in a reader thread.
   It is used for:
   - beat/onset detection (energy above its moving average), so the dance hits on the beat;
   - fallback detection for players without MPRIS (mpv, games): sustained
     sound for >1.5 s counts as music.

   `--source mpris|level|both` (default `both`) picks which signals count.

3. **Music vs. just audio (YAMNet)**: Google's AudioSet classifier (MobileNet-v1, 521
   classes), ported to numpy in `yamnet_np.py` and loaded from the official `yamnet.h5`. Every
   1–2 s while the meter runs, the last 0.975 s is classified. The music score is the max over
   the *Music* subtree (classes 132–276), smoothed, with hysteresis (on > 0.40, off < 0.25).
   Something playing that is not music (speech, talk videos) does not wake Claude. Verified:
   silence → Silence 1.00, espeak → Speech 0.92, a synthetic melody → Music 0.98, live output → Music 0.87.

4. **Debounce**: start dancing right away; fall asleep only after 4 s without
   music, so gaps between tracks don't cause flicker.

## Window — portable, not GNOME-specific

- GTK3 + cairo via PyGObject, with the **X11 backend (XWayland)** forced. Plain Wayland
  clients cannot keep themselves on top or choose their position; X11 clients can on
  every compositor (GNOME, KDE, wlroots, X11 sessions).
- Undecorated, RGBA-transparent, always on top, on every workspace, kept out of the
  taskbar and alt-tab.
- Left-drag moves it. The position is saved to `~/.config/korrigan/config.json`.
- Right-click menu: *When idle → Sleep / Disappear*, *Size → S/M/L*, *Quit*.

## The creature ("Claude")

Procedural pixel art drawn with cairo (no image assets): a terracotta (#D97757)
blocky body, dark eyes, stubby arms and four little legs.

- **Dance**: a move changes every 8 beats (bounce, sway / side-step, arm wave,
  hop with spin, wiggle). Bounce height follows loudness; each detected beat adds a
  squash-and-stretch. Music notes ♪ float up. If there is no level signal, it
  dances to an internal 118 BPM.
- **Sleep**: lies low, eyes closed, slow breathing, drifting "z Z z".
- **Wake / doze transitions**: a short stretch with blinking eyes.
- **Disappear mode**: fades out and hides the window when idle, then pops back in
  when music starts.

## Files

- `korrigan.py`: the whole app (detector + window + animation)
- `characters/`: one file per character (`claude.py`, `wisp.py`); each draws a frame from a pose.
  User characters load from `~/.config/korrigan/characters/`.
- `shell.nix`: the Python/GTK environment
- `flake.nix` + `package.nix`: the Nix package (app-menu entry and icon included); `data/`: the .desktop file and icon
- `korrigan`: the launcher (`./korrigan [--idle sleep|hide] [--size N] [--source ...]`)
- `README.md`: how to run it, plus autostart

## Verify

1. Launch it. With music paused it should sleep (or be hidden with `--idle hide`).
2. Play something in YouTube Music → it wakes and dances within about 0.5 s.
3. Pause → it dozes off about 4 s later.
4. `--debug` prints MPRIS state, RMS level and beats, to check the level path under PipeWire/EasyEffects.
