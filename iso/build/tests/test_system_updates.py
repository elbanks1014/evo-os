# Tests for Evo OS system updates: evo-setupd (check, download, stage, confirm) and evo-sysguard
# (apply, rollback). Uses a throwaway Ed25519 key and temp folders; never the real release key.
# Run (Linux or WSL, needs python3-cryptography): python3 -I iso/build/tests/test_system_updates.py .
import base64, functools, hashlib, http.server, importlib.util, io, json, os, shutil, sys, tarfile, tempfile, threading, time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

REPO = sys.argv[1]
OV = os.path.join(REPO, "iso/build/overlay")
T = tempfile.mkdtemp(prefix="evosys-")
ROOT = T + "/root/"
STATE = ROOT + "var/lib/evo"
WEBD = T + "/feed"
os.makedirs(WEBD); os.makedirs(STATE + "/desktop")
KEY = Ed25519PrivateKey.generate()
PUB = T + "/test.pub"
open(PUB, "w").write(base64.b64encode(KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode())
FEEDCONF = T + "/update.json"

# load release.py for its packing helpers
spec = importlib.util.spec_from_file_location("rel", os.path.join(REPO, "iso/build/release.py"))
rel = importlib.util.module_from_spec(spec); spec.loader.exec_module(rel)

def load(path, reps):
    code = open(path).read()
    for a, b in reps:
        assert a in code, a
        code = code.replace(a, b)
    g = {"__name__": "evotest"}
    exec(compile(code, path, "exec"), g)
    return g

svc = load(os.path.join(OV, "usr/local/lib/evo/evo-setupd"), [
    ('STATE = "/var/lib/evo"', 'STATE = %r' % STATE),
    ('WEB = "/opt/evo-os"', 'WEB = %r' % (ROOT + "opt/evo-os")),
    ('FEED_CONF = "/etc/evo/update.json"', 'FEED_CONF = %r' % FEEDCONF),
    ('PUBKEY = "/usr/local/lib/evo/release-key.pub"', 'PUBKEY = %r' % PUB),
    ('SYS_ROOT = "/"', 'SYS_ROOT = %r' % ROOT),
    ('PORT = 8088', 'PORT = 8199'),
])
svc["installed_system"] = lambda: True
guard_reps = [('ROOT = "/"', 'ROOT = %r' % ROOT)]

def guard():
    g = load(os.path.join(OV, "usr/local/lib/evo/evo-sysguard"), guard_reps)
    g["main"]()

# the "installed" (old) system files and a builtin 1.4.0 desktop
OLD = {}
for p in rel.SYSTEM_FILES:
    os.makedirs(os.path.dirname(ROOT + p), exist_ok=True)
    data = ("old " + p + "\n").encode()
    open(ROOT + p, "wb").write(data); OLD[p] = data
os.makedirs(ROOT + "opt/evo-os"); open(ROOT + "opt/evo-os/index.html", "w").write("old desktop")
json.dump({"version": "1.4.0", "name": "Genesis"}, open(ROOT + "opt/evo-os/version.json", "w"))

class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=WEBD))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d/" % srv.server_address[1]
json.dump({"feed": BASE + "evo-update.json"}, open(FEEDCONF, "w"))

ITEMS, LISTED = rel.system_files()
NEW = {n: d for n, d, _ in ITEMS}

def publish(version="1.4.1", sysitems=None, listed=None, desk_sha=None, sign_key=KEY, extra=None, desk_ok=True):
    dpkg = rel.pack_files([("index.html", ("desktop " + version).encode(), 0o644)]) if desk_ok else b"not a tarball"
    spkg = rel.pack_files(sysitems if sysitems is not None else ITEMS) if not isinstance(sysitems, bytes) else sysitems
    m = {"product": "evo-os-desktop", "version": version, "name": "Genesis", "notes": ["test"],
         "package": "d.tar.gz", "sha256": desk_sha or hashlib.sha256(dpkg).hexdigest(), "size": len(dpkg),
         "system": {"package": "s.tar.gz", "sha256": hashlib.sha256(spkg).hexdigest(), "size": len(spkg),
                    "files": listed if listed is not None else LISTED}}
    if extra:
        extra(m)
    raw = json.dumps(m).encode()
    open(WEBD + "/d.tar.gz", "wb").write(dpkg); open(WEBD + "/s.tar.gz", "wb").write(spkg)
    open(WEBD + "/evo-update.json", "wb").write(raw)
    open(WEBD + "/evo-update.json.sig", "w").write(base64.b64encode(sign_key.sign(raw)).decode())

Fail = svc["Fail"]
results = []
def check(name, cond, info=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" - " + info) if info and not cond else ""))

def reset_desk():
    svc["DESK"].update(state="idle", error="", available=None)
    shutil.rmtree(STATE + "/system", ignore_errors=True)

def do_check():
    try:
        svc["_desk_check"](); return None
    except Fail as e:
        return str(e)

def do_install():
    svc["_desk_install"](); return svc["DESK"]["state"], svc["DESK"]["error"]

def files_now():
    return {p: open(ROOT + p, "rb").read() for p in rel.SYSTEM_FILES}

# --- rejections (nothing may be staged or changed) ---
def rejected(name, msg_part, **kw):
    reset_desk(); publish(**kw)
    err = do_check()
    if err is None and svc["DESK"]["available"]:
        st, err = do_install()
        err = err if st == "error" else None
    check(name, err and msg_part in err and not os.path.exists(STATE + "/system/pending") and files_now() == OLD, err)

other = Ed25519PrivateKey.generate()
rejected("signature from another key is rejected", "isn't signed", sign_key=other)
reset_desk(); publish()
raw = open(WEBD + "/evo-update.json", "rb").read().replace(b'"test"', b'"evil"')
open(WEBD + "/evo-update.json", "wb").write(raw)
check("tampered manifest (signature no longer matches) is rejected", "isn't signed" in (do_check() or ""))
rejected("system file outside the allow list is rejected", "isn't allowed",
         listed=LISTED + [{"path": "etc/shadow", "sha256": "0" * 64, "mode": 0o644}])
rejected("allowed file with the wrong mode is rejected", "isn't allowed",
         listed=[dict(e, mode=0o777) if e["path"].endswith("evo-setupd") else e for e in LISTED])
rejected("path traversal name in the manifest is rejected", "isn't allowed",
         listed=[dict(LISTED[0], path="usr/local/lib/evo/../../../../etc/shadow")] + LISTED[1:])
rejected("extra member in the system package is rejected", "isn't valid",
         sysitems=ITEMS + [("etc/shadow", b"x", 0o644)])
rejected("../ member in the system package is rejected", "isn't valid",
         sysitems=ITEMS + [("../../etc/x", b"x", 0o644)])
def with_symlink():
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as t:
        for n, d, mo in ITEMS:
            if n.endswith("evo-manager"):
                ti = tarfile.TarInfo(n); ti.type = tarfile.SYMTYPE; ti.linkname = "/etc/shadow"; t.addfile(ti)
            else:
                ti = tarfile.TarInfo(n); ti.size = len(d); t.addfile(ti, io.BytesIO(d))
    return raw.getvalue()
rejected("symlink in the system package is rejected", "isn't valid", sysitems=with_symlink())
rejected("system file whose content doesn't match its signed hash is rejected", "didn't match",
         sysitems=[(n, d + b"#evil" if n.endswith("evo-setupd") else d, mo) for n, d, mo in ITEMS])
rejected("missing member in the system package is rejected", "isn't valid", sysitems=ITEMS[:-1])
rejected("desktop package that doesn't match its hash leaves no system files staged", "didn't match",
         desk_sha="0" * 64)

# --- good update: staged, then applied by the guard, then confirmed ---
reset_desk(); publish()
err = do_check()
av = svc["DESK"]["available"]
check("good release is offered with its system files", err is None and av and av["version"] == "1.4.1" and av["system_files"] == 3, err)
st, err = do_install()
stage = json.load(open(STATE + "/system/pending/stage.json"))
check("install stages the 3 system files and the desktop", st == "idle" and len(stage["files"]) == 3
      and os.path.islink(STATE + "/desktop/current"), err)
check("restart is asked for while files are staged", svc["restart_needed"]())
check("nothing is changed before the restart", files_now() == OLD)
guard()
check("guard installs the staged files", files_now() == NEW)
check("guard marks the update as on trial", json.load(open(STATE + "/system/trial.json"))["state"] == "trial")
check("new files have their listed modes", all((os.stat(ROOT + p).st_mode & 0o777) == m for p, m in rel.SYSTEM_FILES.items()))
# evo-setupd crashed before confirming -> next start puts the old files back
guard()
r = json.load(open(STATE + "/system/result.json"))
check("unconfirmed update is rolled back at the next start", files_now() == OLD and not r["ok"]
      and not os.path.exists(STATE + "/system/trial.json"), r)
check("a rolled-back version is not offered again", (do_check() or True) and svc["DESK"]["available"] is None)

# stage again, apply, confirm through the health check
reset_desk(); publish(version="1.4.2")
do_check(); do_install(); guard()
H = svc["H"]
hs = svc["ThreadingHTTPServer"](("127.0.0.1", 8199), H)
threading.Thread(target=hs.serve_forever, daemon=True).start()
svc["state"] = lambda: {"ok": True}
svc["_sys_confirm"]()
check("health check confirms the update", files_now() == NEW and not os.path.exists(STATE + "/system/trial.json")
      and json.load(open(STATE + "/system/installed.json"))["version"] == "1.4.2")
guard()
check("a confirmed update stays after more restarts", files_now() == NEW)
reset_desk(); do_check()
check("installed system files are not offered again", svc["DESK"]["available"] is None)

# --- interrupted while replacing files ---
for p, d in OLD.items():
    open(ROOT + p, "wb").write(d)
reset_desk(); publish(version="1.4.3")
do_check(); do_install()
g = load(os.path.join(OV, "usr/local/lib/evo/evo-sysguard"), guard_reps)
real_put, n = g["put"], {"i": 0}
def cut(src, relp, mode):
    n["i"] += 1
    if n["i"] == 2:
        raise SystemExit("power cut")
    real_put(src, relp, mode)
g["put"] = cut
try:
    g["main"]()
except SystemExit:
    pass
half = files_now()
check("power cut leaves a half-installed state (test setup)", half != OLD and half != NEW)
guard()
check("interrupted update is put back at the next start", files_now() == OLD
      and "interrupted" in json.load(open(STATE + "/system/result.json"))["reason"])

# --- tampered stage on disk is ignored by the guard ---
reset_desk(); publish(version="1.4.4")
do_check(); do_install()
f = STATE + "/system/pending/files/usr/local/lib/evo/evo-setupd"
open(f, "ab").write(b"#evil")
guard()
check("guard ignores a staged file changed on disk", files_now() == OLD and not os.path.exists(STATE + "/system/pending"))
reset_desk(); publish(version="1.4.5")
do_check(); do_install()
st = json.load(open(STATE + "/system/pending/stage.json"))
st["files"].append({"path": "etc/shadow", "sha256": "0" * 64, "mode": 0o644})
json.dump(st, open(STATE + "/system/pending/stage.json", "w"))
guard()
check("guard ignores a stage that lists a file outside the allow list", files_now() == OLD)

# --- release without system files (like 1.4.0) still works ---
reset_desk()
publish(version="1.4.6", extra=lambda m: m.pop("system"))
err = do_check(); st, e2 = do_install()
check("release without system files installs the desktop only", err is None and st == "idle"
      and not os.path.exists(STATE + "/system/pending"), err or e2)

hs.shutdown(); srv.shutdown()
shutil.rmtree(T)
bad = [n for n, ok in results if not ok]
print("\n%d passed, %d failed" % (len(results) - len(bad), len(bad)))
sys.exit(1 if bad else 0)
