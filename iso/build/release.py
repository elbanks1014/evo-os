#!/usr/bin/env python3
"""Make a signed Evo OS desktop release.

    python3 release.py VERSION --name NAME --note "What changed" [--note ...]
                       [--page ../../evo-os.html] [--key ~/.evo-os/release-key.pem] [--out dist]

Copies the Evo OS page into bundle/ (fonts served locally), stamps bundle/version.json,
packs bundle/ into evo-os-desktop-VERSION.tar.gz and writes evo-update.json plus its
Ed25519 signature evo-update.json.sig. Upload these files to one GitHub release:
installed copies of Evo OS read .../releases/latest/download/evo-update.json, check the
signature with the public key built into the ISO and only then install the package.

Also packs the Evo OS system files that updates may change (SYSTEM_FILES, the same list as
SYS_ALLOW in evo-setupd) into evo-os-system-VERSION.tar.gz, listed with their sha256 in the
signed manifest (--no-system leaves them out).

--iso PATH copies the ISO in as evo-os-VERSION.iso and writes SHA256SUMS (every release
file) with its signature SHA256SUMS.sig. Check a download with:
    sha256sum -c --ignore-missing SHA256SUMS
    base64 -d SHA256SUMS.sig > SHA256SUMS.sig.bin
    openssl pkeyutl -verify -pubin -inkey release-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig.bin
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
OVERLAY = os.path.join(HERE, "overlay")
# must match SYS_ALLOW in overlay/usr/local/lib/evo/evo-setupd and ALLOW in evo-sysguard
SYSTEM_FILES = {
    "usr/local/lib/evo/evo-setupd": 0o755,
    "usr/local/bin/evo-manager": 0o755,
    "opt/evo-setup/index.html": 0o644,
}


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


def pack_files(items):
    """A reproducible .tar.gz of (name, bytes, mode) items."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as t:
        for name, data, mode in sorted(items):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode, ti.mtime = len(data), mode, 0
            t.addfile(ti, io.BytesIO(data))
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, compresslevel=9) as g:
        g.write(raw.getvalue())
    return out.getvalue()


def system_files():
    items, listed = [], []
    for rel, mode in sorted(SYSTEM_FILES.items()):
        with open(os.path.join(OVERLAY, rel), "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        items.append((rel, data, mode))
        listed.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "mode": mode})
    return items, listed


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version")
    ap.add_argument("--name", default="Genesis")
    ap.add_argument("--note", action="append", default=[], help="one line of what's new (repeat)")
    ap.add_argument("--page", default=os.path.join(HERE, "..", "..", "evo-os.html"))
    ap.add_argument("--bundle", default=os.path.join(HERE, "bundle"))
    ap.add_argument("--key", default=os.path.expanduser("~/.evo-os/release-key.pem"))
    ap.add_argument("--out", default=os.path.join(HERE, "dist"))
    ap.add_argument("--no-system", action="store_true", help="don't include Evo OS system files")
    ap.add_argument("--iso", help="the ISO built from this version, to publish with signed SHA256SUMS")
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
    m = {
        "product": "evo-os-desktop", "version": a.version, "name": a.name,
        "date": datetime.date.today().isoformat(), "notes": a.note,
        "package": name, "sha256": hashlib.sha256(pkg).hexdigest(), "size": len(pkg),
    }
    files = [(name, pkg)]
    if not a.no_system:
        items, listed = system_files()
        spkg = pack_files(items)
        sname = "evo-os-system-%s.tar.gz" % a.version
        m["system"] = {"package": sname, "sha256": hashlib.sha256(spkg).hexdigest(), "size": len(spkg),
                       "files": listed}
        files.append((sname, spkg))
    manifest = json.dumps(m, indent=1).encode()
    with open(a.key, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    with open(os.path.join(OVERLAY, "usr/local/lib/evo/release-key.pub")) as f:
        if base64.b64decode(f.read().strip()) != raw:
            sys.exit("This key doesn't match the public key built into Evo OS (release-key.pub).")
    sig = base64.b64encode(key.sign(manifest)).decode() + "\n"
    out = os.path.join(a.out, a.version)
    os.makedirs(out, exist_ok=True)
    for fn, data in files + [("evo-update.json", manifest), ("evo-update.json.sig", sig.encode())]:
        with open(os.path.join(out, fn), "wb") as f:
            f.write(data)
    if a.iso:
        import shutil
        iso = os.path.join(out, "evo-os-%s.iso" % a.version)
        shutil.copyfile(a.iso, iso)
        pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        with open(os.path.join(out, "release-key.pub.pem"), "wb") as f:
            f.write(pub)
        names = sorted(n for n in os.listdir(out) if not n.startswith("SHA256SUMS"))
        sums = "".join("%s  %s\n" % (sha_file(os.path.join(out, n)), n) for n in names).encode()
        with open(os.path.join(out, "SHA256SUMS"), "wb") as f:
            f.write(sums)
        with open(os.path.join(out, "SHA256SUMS.sig"), "wb") as f:
            f.write(base64.b64encode(key.sign(sums)) + b"\n")
        print("ISO and signed SHA256SUMS added")
    print("Evo OS %s release in %s (package %.1f MB)" % (a.version, out, len(pkg) / 1e6))
    print("Publish:  gh release create v%s %s/* --title \"Evo OS %s\"" % (a.version, out, a.version))


if __name__ == "__main__":
    main()
