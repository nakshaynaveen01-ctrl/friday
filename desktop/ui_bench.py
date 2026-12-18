"""Times Friday's PC actions against windows of our own: a small test form (ui_testform.ps1) and a fresh Calculator. Your own windows are never touched, and the mouse
fallback is switched off so the pointer never moves. 15 tasks; seconds per action and failures.
Usage: python ui_bench.py <folder with hands.py> <result.json>"""
import ctypes
import json
import os
import subprocess
import sys
import time

root, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
import hands  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
u32 = ctypes.windll.user32


class MouseUsed(Exception):
    pass


def no_mouse(*a, **k):  # the pointer must never move during a test
    raise MouseUsed("fell back to the mouse")


hands._press_mouse, hands._post = no_mouse, no_mouse
hands.BLOCK_APPS = set(hands.BLOCK_APPS) - {"powershell.exe"}  # our test window is hosted by PowerShell, which Friday normally keeps out of; in this test only
hands._com()
scan = getattr(hands, "_scan_raw", None) or hands._scan  # (the older code has only _scan)


def wait_window(title, exe=None, before=(), secs=20):
    end = time.time() + secs
    while time.time() < end:
        for h, t, e in hands.windows():
            if h not in before and (t == title or t.startswith(title)) and (exe is None or e == exe):
                return h
        time.sleep(0.2)
    return 0


def aim(hwnd, said=""):
    hands._task = {"hwnd": hwnd, "title": hands._plain(hwnd), "said": said, "mouse": None}
    hands._last_hwnd = hwnd


def texts(hwnd):
    found = scan(hwnd)
    return [e["name"] for e in found if e["kind"] == "text"] + [e["value"] for e in found if e["kind"] == "edit"]


before = {h for h, t, e in hands.windows()}
form_proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "ui_testform.ps1")])
form = wait_window("Friday UI Test", before=before)
calc, calc_proc = 0, None
rows = []


def task(name, fn):
    t0 = time.time()
    ok, note = True, ""
    try:
        res = fn()
        ok, note = (res is not False), ("" if res is not False else "wrong result")
    except MouseUsed:
        ok, note = False, "needed the mouse"
    except Exception as e:  # noqa: BLE001
        ok, note = False, f"{type(e).__name__}: {str(e)[:70]}"
    t_action = time.time() - t0
    t1 = time.time()
    try:
        hands.adopt()
        hands.settle()
    except Exception:  # noqa: BLE001
        pass
    rows.append({"task": name, "ok": ok, "action_s": round(t_action, 3), "settle_s": round(time.time() - t1, 3), "note": note})
    print(f"{'OK ' if ok else 'ERR'} {t_action:5.2f}s +{time.time() - t1:4.2f}s  {name}  {note}", flush=True)


def status():
    return " | ".join(texts(form))


try:
    aim(form)
    task("1 press Alpha", lambda: (hands.click_named("Alpha"), "Alpha pressed" in status())[1])
    task("2 press Beta", lambda: (hands.click_named("Beta"), "Beta pressed" in status())[1])
    task("3 tick Dark mode", lambda: (hands.click_named("Dark mode"), "Dark on" in status())[1])
    task("4 type in Name", lambda: (hands.type_named("Pookie", "Name"), "Pookie" in status())[1])
    task("5 type in Notes", lambda: (hands.type_named("hello from friday", "Notes"), "hello from friday" in status())[1])
    task("6 press slow Load then Next", lambda: (hands.click_named("Load"), hands.settle(), hands.click_named("Next"), "Next pressed" in status())[3])
    task("7 read the window (see)", lambda: "Alpha" in hands.see())
    task("8 press Alpha five times", lambda: [hands.click_named("Alpha") for _ in range(5)] and "Alpha pressed" in status())
    def missing():
        try:
            hands.click_named("Zeta")
            return False
        except hands.Unsure:
            return True  # the right answer: it isn't there, and it says so
    task("9 press a button that isn't there (should fail fast)", missing)
    task("10 single box mode, then type with no box named", lambda: (hands.click_named("Clear name"), hands.click_named("Single mode"), hands.settle(), hands.type_text("typed blind"), "typed blind" in status())[4])
    if not any(t == "Calculator" for h, t, e in hands.windows()):  # never touch one that is already open
        before = {h for h, t, e in hands.windows()}
        calc_proc = subprocess.Popen(["calc.exe"])
        calc = wait_window("Calculator", before=before)
        time.sleep(1.5)  # its buttons appear a moment after its window
    if calc:
        aim(calc)

        def calc_press(*names):
            for n in names:
                hands.click_named(n)
            return True

        def display():
            return " ".join(e["name"] for e in scan(calc) if "Display" in e["name"] or e["name"].isdigit())
        task("11 Calculator: clear, 5 + 3 =", lambda: (calc_press("Clear", "Five", "Plus", "Three", "Equals"), "8" in display())[1])
        task("12 Calculator: clear, 12 x 3 =", lambda: (calc_press("Clear", "One", "Two", "Multiply by", "Three", "Equals"), "36" in display())[1])
        task("13 Calculator: clear, 9 - 4 =", lambda: (calc_press("Clear", "Nine", "Minus", "Four", "Equals"), "5" in display())[1])
        task("14 Calculator: read the window (see)", lambda: "Equals" in hands.see())
        task("15 Calculator: clear", lambda: calc_press("Clear"))
finally:
    form_proc.kill()
    if calc:
        u32.PostMessageW(calc, 0x10, 0, 0)  # close only the Calculator window this test opened
    json.dump(rows, open(out, "w"), indent=1)
    ok = sum(r["ok"] for r in rows)
    ok_rows = [r for r in rows if r["ok"]]
    print(f"\n{ok}/{len(rows)} tasks worked; average {sum(r['action_s'] for r in rows) / max(len(rows), 1):.2f}s per task (+{sum(r['settle_s'] for r in rows) / max(len(rows), 1):.2f}s settling)")
