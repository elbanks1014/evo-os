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

## Check a downloaded ISO

Each release has `SHA256SUMS` and its signature `SHA256SUMS.sig`. Check them against the Evo OS
release key below, which is kept in this repository's history. Don't use a key that came with
the download: whoever could change the download could change that key too.

```sh
cat > evo-release-key.pem <<'KEY'
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEA1zGi7KYNJbamPFS2bQcUtCWFz5A0BQTy6idaWLC2vyc=
-----END PUBLIC KEY-----
KEY
base64 -d SHA256SUMS.sig > SHA256SUMS.sig.bin
openssl pkeyutl -verify -pubin -inkey evo-release-key.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig.bin
sha256sum -c --ignore-missing SHA256SUMS
```

The first command must print `Signature Verified Successfully` and the last `evo-os-VERSION.iso: OK`.
The same key, in raw form, is `iso/build/overlay/usr/local/lib/evo/release-key.pub`, which the ISO
uses for updates.
