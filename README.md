# Zune 30 emulator

A Mac app that emulates the Zune 30, Microsoft's first media player, from 2006.
It runs the original Zune software, and you can add your own music, photos and
videos by dropping them on the window.

The emulation is done by [QEMU](https://www.qemu.org), with the Zune 30's
hardware added to it.

<p>
  <img src="docs/zune-menu.png" width="240" alt="The Zune window, showing the main menu">
  <img src="docs/zune-artists.png" width="240" alt="The Zune window, showing the list of artists">
  <img src="docs/zune-radio.png" width="240" alt="The Zune window, showing the radio with a station's name">
</p>

The library manager, where you add and remove media and make playlists:

<p>
  <img src="docs/library-albums.png" width="720" alt="The library manager, showing albums with their covers">
</p>
<p>
  <img src="docs/library-songs.png" width="720" alt="The library manager, showing the list of songs">
</p>
<p>
  <img src="docs/library-radio.png" width="720" alt="The library manager, showing radio stations">
</p>

The songs and covers in these pictures are made up; the radio stations are real.

The Zune's battery shows the Mac's own charge, and charges while the Mac does.

Not made or endorsed by Microsoft. No Microsoft software is included.

## Setting up

Needs an Apple silicon Mac with macOS 14.4 or later, Homebrew and Apple's
command line tools (`xcode-select --install`).

1. `brew install ninja meson pkgconf glib pixman libslirp`
2. `qemu/build.sh` fetches QEMU 11.2.0 (the submodule `qemu/src`), applies
   `qemu/patches` to it and builds it.
3. Put your own copy of the version 3.3 firmware at `firmware/v3.3/nk.bin`.
   Its SHA-256 is
   `81951eaf10feb868e2f2818aea64d15f0b2b6484458454c2655efd0668c13a11`.
4. `app/build.sh` builds `dist/Zune.app`, and FFmpeg the first time.

The app makes an empty disk, `disk/zune30.raw`, when it first starts. If you
move this folder, run `app/build.sh` again, or the app won't find the emulator
and the Zune's disk.

## Radio

In the library manager, open Radio and type a city or ZIP code, or use your
location. The FM stations there that also broadcast on the internet appear on
the Zune's dial at their own frequencies. Press right or left to go to the next
one. You can also add a station by the address of its MP3 or AAC stream.

The location is rounded to a tenth of a degree (about 10 km). In the U.S. it
goes to the [FCC's list of FM stations](https://www.fcc.gov/media/radio/fm-query),
elsewhere to [Radio Browser](https://www.radio-browser.info), a free directory
of streams. Apple looks up places you type. In the U.S. the stream addresses
come from iHeartRadio's and Radio Browser's nationwide lists, and from the hosts
Triton and Audacy, which are asked for the nearby stations by their call
letters. This happens only when you search. While you listen, the station sees
your internet address, as with any web radio.

## What is where

- `qemu/`: QEMU, as a submodule, with the script and patches for the emulator
- `app/`: the Mac app
- `tools/zunemusic.py`, `zunelink.py`: adding and removing media
- `docs/`: the pictures above
- `tools/mkdisk.py`: makes the empty disk
- `tools/`, the rest: looking into the firmware, and test runs without the app

## Emulator limitations

PC sync, the screen lock, the marketplace and Zune Social. The radio leaves out
stations without a matching MP3 or AAC stream, and finds few outside the U.S.
About one start in fifty gets stuck; the app then tries again by itself.

## Licence

GPL version 2 only, see `LICENSE`. Files changed by the patches keep QEMU's own
licences. FFmpeg is built separately, under the LGPL.
`qemu/patches/0005-*` contains a Wi-Fi card model based on the Linux ks7010
driver.

Much of this code was written with an AI assistant. QEMU has its own rules about
such code; read them before sending any of it there.
