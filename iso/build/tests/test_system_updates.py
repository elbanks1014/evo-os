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
    g["run"]()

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

# A power cut after staging but before switching the desktop must not apply system files.
reset_desk(); publish()
do_check()
m = svc["DESK"]["available"]
spec = svc["_sys_spec"](m)
svc["_sys_stage"](m, spec, svc["_sys_need"](m, spec))
guard()
check("guard rejects system payload before desktop activation", files_now() == OLD
      and not os.path.exists(STATE + "/system/pending")
      and not os.path.exists(STATE + "/system/trial.json"))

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
def cut(src, relp, mode, want):
    n["i"] += 1
    if n["i"] == 2:
        raise SystemExit("power cut")
    real_put(src, relp, mode, want)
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

def restore_old():
    for p, d in OLD.items():
        open(ROOT + p, "wb").write(d)

def iso_repaired():
    # what Upgrade from the ISO does to the recovery records (tested end to end further down)
    for f in ("trial.json", "backup"):
        p = STATE + "/system/" + f
        if os.path.isdir(p): shutil.rmtree(p)
        elif os.path.exists(p): os.remove(p)

def staged_and_applied(version):
    iso_repaired(); restore_old(); reset_desk()
    shutil.rmtree(STATE + "/desktop", ignore_errors=True)   # start from the builtin desktop each time
    publish(version=version)
    do_check(); do_install(); guard()
    return json.load(open(STATE + "/system/trial.json"))["state"] == "trial" and files_now() == NEW

# --- a damaged backup is never put back ---
ok = staged_and_applied("1.4.6")
mgr = "usr/local/bin/evo-manager"
meta = json.load(open(STATE + "/system/backup/backup.json"))
open(STATE + "/system/backup/files/" + mgr, "ab").write(b"#damaged")
inst_before = open(STATE + "/system/installed.json").read() if os.path.exists(STATE + "/system/installed.json") else None
guard()
now = files_now()
check("backups are saved with their hashes", ok and all(isinstance(v, str) and len(v) == 64 for v in meta["files"].values()), meta)
check("a damaged backup is not put back (the current file is kept)", now[mgr] == NEW[mgr]
      and all(now[p] == OLD[p] for p in OLD if p != mgr))
t = json.load(open(STATE + "/system/trial.json"))
r = json.load(open(STATE + "/system/result.json"))
inst_after = open(STATE + "/system/installed.json").read() if os.path.exists(STATE + "/system/installed.json") else None
check("an incomplete rollback says so and names the files it couldn't put back",
      t["state"] == "incomplete" and t["failed"] == [mgr] and r["incomplete"] and not r["ok"]
      and r["failed"] == [mgr] and "restored" not in r, (t, r))
check("an incomplete rollback doesn't claim the old version is installed", inst_after == inst_before, (inst_before, inst_after))
svc["_sys_confirm"]()
check("the health check never confirms the mixed files", json.load(open(STATE + "/system/trial.json"))["state"] == "incomplete")
ss = svc["sys_state"]()
check("Evo Update is told which files couldn't be put back", ss["recovery"] == "incomplete" and ss["failed"] == [mgr], ss)
publish(version="1.4.7"); svc["DESK"].update(available=None); do_check()
av = svc["DESK"]["available"]
check("no new system files are staged while recovery is incomplete", av is None or av.get("system_files") == 0, av)
guard()
check("each start tries the rollback again and stays truthful", json.load(open(STATE + "/system/trial.json"))["state"] == "incomplete"
      and files_now()[mgr] == NEW[mgr])

# --- a missing backup record is reported, not treated as nothing to restore ---
ok = staged_and_applied("1.4.7")
os.remove(STATE + "/system/backup/backup.json")
guard()
t = json.load(open(STATE + "/system/trial.json"))
check("a missing backup record leaves an incomplete-recovery state", ok and t["state"] == "incomplete"
      and "backup.json" in t["failed"] and files_now() == NEW, t)

# --- the guard failing during a rollback: nothing is confirmed, Evo Update is told ---
ok = staged_and_applied("1.4.7")
g = load(os.path.join(OV, "usr/local/lib/evo/evo-sysguard"), guard_reps)
def broken(*a, **k): raise OSError(30, "Read-only file system")
g["write_json"] = broken
g["run"]()
t = json.load(open(STATE + "/system/trial.json"))
status = open(ROOT + "run/evo-sysguard").read()
check("a guard that fails before it can write anything records the failure for this boot",
      ok and t["state"] == "trial" and status.startswith("failed"), (t, status))
svc["_sys_confirm"]()
check("an update is never confirmed after the guard failed, even if trial.json still says trial",
      os.path.exists(STATE + "/system/trial.json") and files_now() == NEW)
check("Evo Update is told the update didn't finish", svc["sys_state"]()["recovery"] == "failed")
guard()
check("the next clean start puts the old files back", files_now() == OLD and not os.path.exists(STATE + "/system/trial.json")
      and open(ROOT + "run/evo-sysguard").read() == "ok")

# --- a rollback cut short is finished at the next start and never confirmed ---
ok = staged_and_applied("1.4.8")
g = load(os.path.join(OV, "usr/local/lib/evo/evo-sysguard"), guard_reps)
real_put, n = g["put"], {"i": 0}
g["put"] = cut
try:
    g["main"]()
except SystemExit:
    pass
t = json.load(open(STATE + "/system/trial.json"))
check("a rollback cut short is marked as rolling back", ok and t["state"] == "rollback" and files_now() not in (OLD, NEW), t)
svc["_sys_confirm"]()
check("the health check doesn't confirm a half rolled-back update", os.path.exists(STATE + "/system/trial.json"))
guard()
r = json.load(open(STATE + "/system/result.json"))
check("the next start finishes the rollback and keeps the first reason", files_now() == OLD and not r["ok"]
      and "didn't start" in r["reason"] and not os.path.exists(STATE + "/system/trial.json"), r)

# --- going back to the earlier desktop drops the newer version's staged system files ---
restore_old(); reset_desk(); publish(version="1.4.9")
do_check(); do_install()
had = os.path.isfile(STATE + "/system/pending/stage.json")
svc["api_desktop"]("desktop_rollback")
guard()
check("Go back drops staged system files", had and not os.path.exists(STATE + "/system/pending") and files_now() == OLD)

# --- older signed system files never replace newer installed ones ---
restore_old(); reset_desk()
os.makedirs(STATE + "/system", exist_ok=True)
json.dump({"version": "9.9.9"}, open(STATE + "/system/installed.json", "w"))
publish(version="1.5.0")
err = do_check(); av = svc["DESK"]["available"]
st, e2 = do_install()
check("system files older than the installed ones are not staged", err is None and av and av["system_files"] == 0
      and st == "idle" and not os.path.exists(STATE + "/system/pending") and files_now() == OLD, err or e2)

# --- ISO upgrade of an installed disk ---
LIVE = T + "/live/"
for p in svc["upgrade_files"]():
    os.makedirs(os.path.dirname(LIVE + p), exist_ok=True)
    open(LIVE + p, "w").write("iso " + p)
svc["LIVE"] = LIVE
svc["_must"] = lambda *a, **k: None
svc["run"] = lambda *a, **k: (0, "")
DISK = T + "/disk"
svc["TARGET"] = DISK
def make_disk(installed=None, current=None):
    shutil.rmtree(DISK, ignore_errors=True)
    for p in svc["upgrade_files"]():
        os.makedirs(os.path.dirname(DISK + "/" + p), exist_ok=True)
        open(DISK + "/" + p, "w").write("disk " + p)
    os.makedirs(DISK + "/home/" + svc["USER"] + "/.evo")
    open(DISK + "/home/" + svc["USER"] + "/.evo/Preferences", "w").write("mine")
    os.makedirs(DISK + "/opt/evo-os"); open(DISK + "/opt/evo-os/index.html", "w").write("1.3 desktop")
    json.dump({"version": "1.3.0"}, open(DISK + "/opt/evo-os/version.json", "w"))
    os.makedirs(DISK + "/var/lib/evo/system/pending")
    open(DISK + "/var/lib/evo/prefs.json", "w").write('{"evo.wall": "x"}')
    json.dump({"version": "1.3.9", "state": "trial"}, open(DISK + "/var/lib/evo/system/trial.json", "w"))
    if installed:
        json.dump({"version": installed}, open(DISK + "/var/lib/evo/system/installed.json", "w"))
    if current:
        os.makedirs(DISK + "/var/lib/evo/desktop/" + current)
        json.dump({"version": current}, open(DISK + "/var/lib/evo/desktop/%s/version.json" % current, "w"))
        json.dump({"current": current, "previous": "builtin"}, open(DISK + "/var/lib/evo/desktop/desktop.json", "w"))
        os.symlink(current, DISK + "/var/lib/evo/desktop/current")
def upgrade():
    svc["INSTALL"].update(state="running", error="")
    svc["_upgrade"]("/dev/test")
    return svc["INSTALL"]["state"], svc["INSTALL"].get("error")
ours = json.load(open(ROOT + "opt/evo-os/version.json"))["version"]
make_disk(current="1.3.5")
st, err = upgrade()
sysd = DISK + "/var/lib/evo/system"
backs = [d for d in os.listdir(sysd) if d.startswith("iso-backup-")]
check("ISO upgrade replaces only the listed system files", st == "done" and all(
    open(DISK + "/" + p).read() == "iso " + p for p in svc["upgrade_files"]()), err)
check("ISO upgrade keeps home, settings and the Evo OS state",
      open(DISK + "/home/%s/.evo/Preferences" % svc["USER"]).read() == "mine"
      and open(DISK + "/var/lib/evo/prefs.json").read() == '{"evo.wall": "x"}')
check("ISO upgrade backs up the old system files", len(backs) == 1 and all(
    open(sysd + "/" + backs[0] + "/" + p).read() == "disk " + p for p in svc["upgrade_files"]()))
check("ISO upgrade swaps in the new built-in desktop", open(DISK + "/opt/evo-os/index.html").read() == "old desktop"
      and not any(n.startswith("evo-os.evo-") for n in os.listdir(DISK + "/opt")))
info = json.load(open(DISK + "/var/lib/evo/desktop/desktop.json"))
check("ISO upgrade switches from an older downloaded desktop to the built-in one",
      info["current"] == "builtin" and not os.path.lexists(DISK + "/var/lib/evo/desktop/current"), info)
check("ISO upgrade clears old pending and unconfirmed updates and records itself",
      not os.path.exists(sysd + "/pending") and not os.path.exists(sysd + "/trial.json")
      and json.load(open(sysd + "/installed.json"))["version"] == ours)
make_disk(installed="9.0.0")
st, err = upgrade()
check("ISO upgrade refuses a disk whose system files are newer", st == "error" and "newer" in err
      and open(DISK + "/usr/local/lib/evo/evo-setupd").read().startswith("disk "), err)
make_disk(current="9.1.0")
st, err = upgrade()
check("ISO upgrade refuses a disk running a newer desktop", st == "error" and "newer" in err
      and open(DISK + "/opt/evo-os/index.html").read() == "1.3 desktop", err)

# --- an incomplete recovery is repaired by the ISO, even over a newer version ---
make_disk(installed="9.0.0", current="9.1.0")
json.dump({"version": "9.1.0", "state": "incomplete", "failed": ["usr/local/bin/evo-manager"]},
          open(DISK + "/var/lib/evo/system/trial.json", "w"))
st, err = upgrade()
info = json.load(open(DISK + "/var/lib/evo/desktop/desktop.json"))
r = json.load(open(sysd + "/result.json"))
check("the ISO repairs an incomplete recovery over a newer version, with a matching desktop",
      st == "done" and r.get("repaired") is True and info["current"] == "builtin" and info["previous"] == "9.1.0"
      and json.load(open(sysd + "/installed.json"))["version"] == ours and not os.path.exists(sysd + "/trial.json")
      and all(open(DISK + "/" + p).read() == "iso " + p for p in svc["upgrade_files"]())
      and os.path.isdir(DISK + "/var/lib/evo/desktop/9.1.0"), (err, info, r))
# a repair cut short while switching is still a repair when it is run again
make_disk(installed="9.0.0", current="9.1.0")
json.dump({"version": "9.1.0", "state": "incomplete"}, open(DISK + "/var/lib/evo/system/trial.json", "w"))
svc["_swap"], real_swap = (lambda a, b: (_ for _ in ()).throw(SystemExit("cut"))), svc["_swap"]
try:
    upgrade()
except SystemExit:
    pass
svc["_swap"] = real_swap
st, err = upgrade()
check("a repair cut short is finished when run again", st == "done"
      and json.load(open(sysd + "/result.json")).get("repaired") is True, err)

# --- ISO upgrade stopped before it switches anything: the disk is unchanged and tidy ---
make_disk(current="1.3.5")
real_sync = svc["_sync_tree"]
def fail_sync(top):
    raise OSError(28, "No space left on device")
svc["_sync_tree"] = fail_sync
st, err = upgrade()
svc["_sync_tree"] = real_sync
leftovers = [r for r, _, fs in os.walk(DISK) for f in fs if f.endswith(".evo-new")] + \
            [n for n in os.listdir(DISK + "/opt") if n.startswith("evo-os.evo-")]
check("ISO upgrade stopped before switching changes nothing and leaves no copies", st == "error"
      and all(open(DISK + "/" + p).read() == "disk " + p for p in svc["upgrade_files"]())
      and open(DISK + "/opt/evo-os/index.html").read() == "1.3 desktop" and not leftovers
      and not os.path.exists(DISK + "/var/lib/evo/system/upgrade.json"), (err, leftovers))

# --- ISO upgrade stopped while switching: journal kept, running it again finishes it ---
make_disk(current="1.3.5")
real_swap = svc["_swap"]
def cut_swap(a, b):
    raise SystemExit("power cut")
svc["_swap"] = cut_swap
try:
    upgrade()
except SystemExit:
    pass
svc["_swap"] = real_swap
sysd = DISK + "/var/lib/evo/system"
svc_sysdir = svc["SYS_DIR"]; svc["SYS_DIR"] = sysd
unfinished = svc["sys_state"]()["upgrade_unfinished"]
svc["SYS_DIR"] = svc_sysdir
check("ISO upgrade stopped while switching keeps its journal and drops old trials", os.path.isfile(sysd + "/upgrade.json")
      and unfinished and not os.path.exists(sysd + "/trial.json") and not os.path.exists(sysd + "/pending"))
check("the disk still has a complete set of files after the stop (old or new, never partial)",
      all(open(DISK + "/" + p).read() in ("disk " + p, "iso " + p) for p in svc["upgrade_files"]())
      and os.path.isfile(DISK + "/opt/evo-os/index.html"))
st, err = upgrade()
leftovers = [r for r, _, fs in os.walk(DISK) for f in fs if f.endswith(".evo-new")] + \
            [n for n in os.listdir(DISK + "/opt") if n.startswith("evo-os.evo-")]
check("running the ISO upgrade again finishes it", st == "done" and not os.path.exists(sysd + "/upgrade.json")
      and json.load(open(sysd + "/result.json")).get("resumed") is True and not leftovers
      and all(open(DISK + "/" + p).read() == "iso " + p for p in svc["upgrade_files"]())
      and open(DISK + "/opt/evo-os/index.html").read() == "old desktop", (err, leftovers))

# --- guard: an install that fails halfway is undone in the same start ---
def guard_with_put(fail_at, exc):
    g = load(os.path.join(OV, "usr/local/lib/evo/evo-sysguard"), guard_reps)
    real, n = g["put"], {"i": 0}
    def put(*a):
        n["i"] += 1
        if n["i"] == fail_at:
            raise exc
        return real(*a)
    g["put"] = put
    g["main"]()
restore_old(); reset_desk(); publish(version="1.7.0")
do_check(); do_install()
guard_with_put(2, OSError(28, "No space left on device"))
r = json.load(open(STATE + "/system/result.json"))
check("a failed install is undone in the same start", files_now() == OLD and not r["ok"]
      and "couldn't be installed" in r["reason"] and not os.path.exists(STATE + "/system/trial.json")
      and not os.path.exists(STATE + "/system/pending"), r)

# --- guard: if the current files can't be saved, the update is dropped, nothing changes ---
restore_old(); reset_desk(); publish(version="1.7.1")
do_check(); do_install()
g = load(os.path.join(OV, "usr/local/lib/evo/evo-sysguard"), guard_reps)
def no_copy(*a, **k):
    raise OSError(28, "No space left on device")
g["copy_synced"] = no_copy
g["main"]()
r = json.load(open(STATE + "/system/result.json"))
check("an update whose backup fails is dropped without changes", files_now() == OLD and not r["ok"]
      and "couldn't save" in r["reason"] and not os.path.exists(STATE + "/system/pending")
      and not os.path.exists(STATE + "/system/trial.json"), r)

# --- power cut while evo-setupd confirms (installed.json written, trial.json not yet removed) ---
restore_old(); reset_desk()
os.makedirs(STATE + "/system", exist_ok=True)
json.dump({"version": "1.4.0"}, open(STATE + "/system/installed.json", "w"))
publish(version="1.7.2")
do_check(); do_install(); guard()
json.dump({"version": "1.7.2", "time": 1}, open(STATE + "/system/installed.json", "w"))
json.dump({"version": "1.7.2", "ok": True, "time": 1}, open(STATE + "/system/result.json", "w"))
guard()
r = json.load(open(STATE + "/system/result.json"))
check("a confirm cut short is rolled back with consistent records", files_now() == OLD and not r["ok"]
      and json.load(open(STATE + "/system/installed.json"))["version"] == "1.4.0"
      and r.get("restored") == "1.4.0", r)

# --- HTTP: the body length is checked before anything is read ---
import socket
svc["H"].timeout = 2
def raw_post(path, headers, body=b"", hold=False):
    c = socket.create_connection(("127.0.0.1", 8199), timeout=6)
    hdr = "POST %s HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Evo: 1\r\nContent-Type: application/json\r\n" % path
    hdr += "".join("%s: %s\r\n" % kv for kv in headers) + "\r\n"
    c.sendall(hdr.encode() + body)
    t0 = time.time()
    try:
        data = c.recv(4096)
    except socket.timeout:
        data = b""
    c.close()
    return data.split(b"\r\n", 1)[0].decode(errors="replace"), time.time() - t0
import time
st, _ = raw_post("/api/unlock", [("Content-Length", "-5")])
check("a negative Content-Length is refused", " 400 " in st, st)
st, _ = raw_post("/api/unlock", [("Content-Length", "12abc")])
check("a non-numeric Content-Length is refused", " 400 " in st, st)
st, _ = raw_post("/api/unlock", [("Content-Length", "70000")])
check("an oversized body is refused before it is read", " 413 " in st, st)
st, _ = raw_post("/api/unlock", [("Transfer-Encoding", "chunked")], b"2\r\n{}\r\n0\r\n\r\n")
check("a chunked body is refused", " 400 " in st, st)
st, dt = raw_post("/api/unlock", [("Content-Length", "50")], b'{"a"')
check("a body shorter than its Content-Length times out and is refused", (" 400 " in st or st == "") and dt < 5, (st, dt))
st, _ = raw_post("/api/unlock", [("Content-Length", "2")], b"[]")
check("a body that isn't a JSON object is refused", " 400 " in st, st)
st, _ = raw_post("/api/prefs", [("Content-Length", "2")], b"{}")
check("a well-formed request still reaches the API", " 400 " not in st and st.startswith("HTTP/1."), st)

# --- release without system files (like 1.4.0) still works ---
reset_desk()
publish(version="1.8.0", extra=lambda m: m.pop("system"))
err = do_check(); st, e2 = do_install()
check("release without system files installs the desktop only", err is None and st == "idle"
      and not os.path.exists(STATE + "/system/pending"), err or e2)

hs.shutdown(); srv.shutdown()
shutil.rmtree(T)
bad = [n for n, ok in results if not ok]
print("\n%d passed, %d failed" % (len(results) - len(bad), len(bad)))
sys.exit(1 if bad else 0)
