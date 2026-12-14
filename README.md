# Evo OS for Evolutions

Evo OS is a desktop that runs in the browser, plus a bootable Debian 13 ISO that installs it as a real operating system.

## What's here

| Path | What it is |
| --- | --- |
| `evo-os.html`, `assets/` | The Evo OS desktop (open `evo-os.html` in a browser) |
| `iso/build/build.sh` | Builds the Evo OS ISO with Debian live-build |
| `iso/build/bundle/` | The offline copy of the desktop that goes in the ISO (fonts served locally) |
| `iso/build/overlay/` | Files added to the system: Evo Setup, Evo Manager (window manager), the update service, the release public key |
| `iso/build/release.py` | Makes a signed Evo OS desktop release |

## Build the ISO

In WSL Ubuntu (or Debian/Ubuntu Linux), as root:

```sh
bash iso/build/build.sh "$PWD/iso/build" "$PWD/iso"
```

It writes `iso/evo-os.iso`. The first build downloads Debian packages; later builds take about 5 minutes.

## Publish a desktop update

Installed copies of Evo OS check `releases/latest/download/evo-update.json` in this repository every day and only install packages signed with the release key.

```sh
python3 iso/build/release.py 1.4.0 --note "What changed" --key /path/to/release-key.pem
gh release create v1.4.0 iso/build/dist/1.4.0/* --title "Evo OS 1.4.0"
```

`release.py` needs `python3-cryptography`. Keep `release-key.pem` private and backed up: it is not in this repository.
