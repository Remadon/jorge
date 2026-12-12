"""Title-screen extras (finishing the game, GBA link). Run: python3 -I tests/test_extras.py   (needs disc/files)"""
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import extras as X  # noqa: E402
import gci  # noqa: E402
import supports as S  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
raw = (FIX / "save-2026-12-02-suspend.gci").read_bytes()
before = hashlib.sha256(raw).hexdigest()
slots = X.system_slots(raw)
assert len(slots) == 8 and X.read(raw) == 0 and max(slots, key=lambda s: s[1])[0] == 0x1A000
names = X.trial_map_names()
assert names[1] == "Hillside Battle" and names[5] == "Escape" and names[6] == "Trapped"
assert X.GBA == 0x31
sess = S.Session(raw)
ed = X.plan(bytes(sess.raw), X.GBA)
sess.commit_system(ed)
assert X.read(bytes(sess.raw)) == 0x31 and sorted(ed.bases) == [b for b, _ in gci.SLOTS]
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "extras.gci"
    rep = sess.write(out)
    assert rep["ok"], rep
    new = out.read_bytes()
    diff = {i - gci.GCI_HDR for i, (a, b) in enumerate(zip(raw, new)) if a != b}
    expected = {b + o for b, _ in gci.SLOTS for o in (0x81, 0x50, 0x51, 0x52, 0x53)}
    assert diff <= expected and {b + 0x81 for b, _ in gci.SLOTS} <= diff, sorted(diff - expected)
    for base, size in gci.SLOTS:
        assert gci.slot_info(new[gci.GCI_HDR:], base, size)["status"].startswith("valid"), hex(base)
    assert gci.slot_roles(new[gci.GCI_HDR:]) == gci.slot_roles(raw[gci.GCI_HDR:])
    run = subprocess.run([str(ROOT / "jorge"), "extras", str(out)], capture_output=True, text=True).stdout
    assert "0x31" in run and "[x] Linked with Fire Emblem: The Sacred Stones" in run and "[ ] Second reward" in run, run
    cli = Path(tmp) / "cli.gci"
    run = subprocess.run([str(ROOT / "jorge"), "extras", str(FIX / "save-2026-12-02-suspend.gci"), str(cli), "gba"], capture_output=True, text=True)
    assert run.returncode == 0 and cli.read_bytes() == new, run.stderr
    assert subprocess.run([str(ROOT / "jorge"), "extras", str(cli), str(cli), "gba"], capture_output=True).returncode == 1, "never overwrites"
for bad in (-1, 0x40):
    try:
        X.plan(raw, bad)
    except X.ExtrasError:
        pass
    else:
        raise AssertionError(bad)
try:
    X.plan(raw, 0)
except X.ExtrasError as e:
    assert "nothing" in str(e)
assert hashlib.sha256((FIX / "save-2026-12-02-suspend.gci").read_bytes()).hexdigest() == before
print("extras OK: GBA content flags written to all slots, checksums fixed, nothing else touched; command line agrees")
print("ALL EXTRAS TESTS PASSED")
