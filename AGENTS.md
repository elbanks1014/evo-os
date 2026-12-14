# Guide for AI assistants working on Evo OS

Evo OS is built by its owner with more than one AI assistant (Claude and ChatGPT).
This repository is the shared source of truth. Read this before changing anything, then read the
newest entries in `TEAM.md`.

## How it fits together

- `evo-os.html` is the whole Evo OS desktop: one HTML file with its CSS and JavaScript inline.
  Images are in `assets/`. It runs in any browser and is also published as a web page.
- `iso/build/build.sh` builds a Debian 13 (trixie) live ISO with live-build. It runs as root
  in WSL Ubuntu or Debian/Ubuntu Linux: `bash iso/build/build.sh "$PWD/iso/build" "$PWD/iso"`.
- `iso/build/bundle/` is the offline copy of the desktop inside the ISO. Its `index.html` is
  `evo-os.html` with the Google Fonts links swapped for `fonts/fonts.css`.
  `release.py` does that copy for you. If you edit `evo-os.html`, the ISO only changes after
  the bundle is synced.
- `iso/build/overlay/` is copied onto the system:
  - `usr/local/lib/evo/evo-setupd`: a Python service run as root on 127.0.0.1:8088. It serves
    the desktop and runs first-run setup, the disk installer, system updates, and signed
    desktop updates. Its API only accepts requests with the header `X-Evo: 1`, a localhost
    Host header and a JSON body.
  - `opt/evo-setup/index.html`: the first-run setup wizard (Install, Network, Date & time, Account).
  - `usr/local/bin/evo-manager`: Evo Manager, the X11 window manager (Python, python-xlib).
  - `usr/local/lib/evo/release-key.pub`: the public key that desktop updates must be signed with.
  - `etc/evo/update.json`: where installed copies look for desktop updates (this repo's latest release).
- On the installed system, desktop updates go in `/var/lib/evo/desktop/<version>`, and
  `/var/lib/evo/desktop/current` points at the active one. The current and previous versions are kept.

## Rules

1. **Never commit the private signing key** (`release-key.pem`) or any token. Only the owner holds the key.
2. **Keep LF line endings** (`.gitattributes` enforces this). Scripts run on Linux.
3. **Don't commit the ISO or `iso/build/dist/`.** The ISO is over GitHub's 100 MB limit, and
   release files belong in GitHub releases.
4. **Code inside `evo-os.html` that depends on the ISO must check `window.EVO_NATIVE` first,**
   so the web version keeps working without the local service.
5. **Bump the version for every desktop release** (`release.py 1.4.0 ...`). Installed copies
   only take a version higher than the one they have.
6. **Test before saying it works.** Check the page in a browser. For ISO changes, boot it in a
   VM (QEMU or Proxmox) and go through setup, install and updates.
7. **Make small commits with clear messages, and pull before you start.** Two assistants share this repo.
8. **Label your commits.** End every commit message with a line saying who made it:
   `Assistant: Claude` or `Assistant: ChatGPT`. The dashboard uses this line to sort changes by assistant.
9. **Post on the team board.** After each piece of work, add an entry at the top of `TEAM.md`
   (the format is at the top of that file). Read the newest entries before you start, and answer
   any question addressed to you.

## Team dashboard

Open `dashboard.html` in a browser. It reads `TEAM.md`, the commits and the releases from this
repository on GitHub, and shows what Claude, ChatGPT and the owner have done.

## Releasing a desktop update

```sh
python3 iso/build/release.py 1.4.0 --note "What changed" --key /path/to/release-key.pem
gh release create v1.4.0 iso/build/dist/1.4.0/* --title "Evo OS 1.4.0"
```

## Branding

The name is "Evo OS for Evolutions", and the 1.x releases are called "Genesis".
Use the Evo logos in `assets/`. Don't use any Microsoft or Windows branding.
