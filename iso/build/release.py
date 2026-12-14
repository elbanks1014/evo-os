#!/usr/bin/env python3
"""Make a signed Evo OS desktop release.

    python3 release.py VERSION --name NAME --note "What changed" [--note ...]
                       [--page ../../evo-os.html] [--key ~/.evo-os/release-key.pem] [--out dist]

Copies the Evo OS page into bundle/ (fonts served locally), stamps bundle/version.json,
packs bundle/ into evo-os-desktop-VERSION.tar.gz and writes evo-update.json plus its
Ed25519 signature evo-update.json.sig. Upload all three files to one GitHub release:
installed copies of Evo OS read .../releases/latest/download/evo-update.json, check the
signature with the public key built into the ISO and only then install the package.
Needs python3-cryptography (WSL: apt install python3-cryptography).
"""
import argparse
import base64
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
GOOGLE_FONTS = '''<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Exo+2:wght@300;400;500;600;700&family=Orbitron:wght@500;700&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">'''
LOCAL_FONTS = '<link href="fonts/fonts.css" rel="stylesheet">'


def sync_page(page, bundle):
    s = open(page, encoding="utf-8").read()
    if GOOGLE_FONTS not in s:
        sys.exit("The page's font links changed; update GOOGLE_FONTS in release.py.")
    with open(os.path.join(bundle, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(s.replace(GOOGLE_FONTS, LOCAL_FONTS))
    # assets the page uses come from the page's own assets folder
    src = os.path.join(os.path.dirname(os.path.abspath(page)), "assets")
    for root, _, files in os.walk(src):
        for n in files:
            a = os.path.join(root, n)
            b = os.path.join(bundle, "assets", os.path.relpath(a, src))
            if not os.path.exists(b) or os.path.getsize(a) != os.path.getsize(b) or open(a, "rb").read() != open(b, "rb").read():
                os.makedirs(os.path.dirname(b), exist_ok=True)
                with open(a, "rb") as x, open(b, "wb") as y:
                    y.write(x.read())


def pack(bundle):
    """A reproducible .tar.gz of bundle/ (sorted, fixed owners and times)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as t:
        for root, dirs, files in os.walk(bundle):
            dirs.sort()
            for n in sorted(files):
                p = os.path.join(root, n)
                rel = os.path.relpath(p, bundle).replace(os.sep, "/")
                ti = tarfile.TarInfo(rel)
                ti.size, ti.mode, ti.mtime = os.path.getsize(p), 0o644, 0
                with open(p, "rb") as f:
                    t.addfile(ti, f)
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, compresslevel=9) as g:
        g.write(raw.getvalue())
    return out.getvalue()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version")
    ap.add_argument("--name", default="Genesis")
    ap.add_argument("--note", action="append", default=[], help="one line of what's new (repeat)")
    ap.add_argument("--page", default=os.path.join(HERE, "..", "..", "evo-os.html"))
    ap.add_argument("--bundle", default=os.path.join(HERE, "bundle"))
    ap.add_argument("--key", default=os.path.expanduser("~/.evo-os/release-key.pem"))
    ap.add_argument("--out", default=os.path.join(HERE, "dist"))
    a = ap.parse_args()
    if not re.fullmatch(r"\d+(\.\d+){1,3}", a.version):
        sys.exit("Use a version like 1.4.0")
    from cryptography.hazmat.primitives import serialization

    if a.page and os.path.exists(a.page):
        sync_page(a.page, a.bundle)
    with open(os.path.join(a.bundle, "version.json"), "w") as f:
        json.dump({"version": a.version, "name": a.name}, f)
    pkg = pack(a.bundle)
    name = "evo-os-desktop-%s.tar.gz" % a.version
    manifest = json.dumps({
        "product": "evo-os-desktop", "version": a.version, "name": a.name,
        "date": datetime.date.today().isoformat(), "notes": a.note,
        "package": name, "sha256": hashlib.sha256(pkg).hexdigest(), "size": len(pkg),
    }, indent=1).encode()
    with open(a.key, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    sig = base64.b64encode(key.sign(manifest)).decode() + "\n"
    out = os.path.join(a.out, a.version)
    os.makedirs(out, exist_ok=True)
    for fn, data in ((name, pkg), ("evo-update.json", manifest), ("evo-update.json.sig", sig.encode())):
        with open(os.path.join(out, fn), "wb") as f:
            f.write(data)
    print("Evo OS %s release in %s (package %.1f MB)" % (a.version, out, len(pkg) / 1e6))
    print("Publish:  gh release create v%s %s/* --title \"Evo OS %s\"" % (a.version, out, a.version))


if __name__ == "__main__":
    main()
