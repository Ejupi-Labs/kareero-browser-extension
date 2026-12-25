"""Manual hosted comparison of two immutable packaged toolbars on isolated X11."""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import sys

from popup_window import Popup, WebKit2, pump, serve, wait
from toolbar_review import JOBS, LAYOUTS, Refusal, contrast, read_time, require, verify, verify_zoom
from verified_archive import open_package


REFERENCE = "ecac59e0ff92a88ddde30b94bdc04d70b9c086da"
REFERENCE_TREE = "aa3ed3622e68e748626022d592158ee7bdcf3c26"
ARCHIVES = {"paired": "kareero-firefox-paired.xpi", "chromium": "kareero-chromium.zip"}
HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
RESULT = LAB / "comparison"
STAGES = {"decision": "send", "review": "review-job-details", "details": "details-heading",
          "back": "back-to-decision", "destination": "destination", "return": "send"}


def image_digest(path, layout):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
            and 1000 <= path.stat().st_size <= 1024 * 1024, "capture-file")
    raw = path.read_bytes()
    require(raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR" and
            struct.unpack(">II", raw[16:24]) == (layout.width, layout.height), "capture-size")
    return hashlib.sha256(raw).hexdigest()


DECISION_FIELDS = ("destination", "noApplication", "compatibility")


def verify_send_target(geometry):
    left, top, right, bottom = geometry["border"]
    require(geometry["canFit"] is True, "decision-fit")
    require(right - left >= 44 and bottom - top >= 44, "send-target-size")


def decision_projection(state):
    def number(value):
        if type(value) not in (int, float) or not -16000 < value < 16000:
            raise ValueError("decision measurement")
        return value

    def vector(value, length):
        if type(value) is not list or len(value) != length:
            raise ValueError("decision vector")
        return [number(item) for item in value]

    def flag(value):
        if type(value) is not bool:
            raise ValueError("decision flag")
        return value

    source = state["decisionGeometry"]
    geometry = {key: vector(source[key], length) for key, length in (
        ("layout", 2), ("visual", 2), ("offset", 2), ("border", 4), ("outline", 4), ("bounds", 4),
    )}
    geometry.update(scroll=number(source["scroll"]), maximum=number(source["maximum"]),
                    canFit=flag(source["canFit"]))
    lines = {}
    for key in DECISION_FIELDS:
        line = state["decisionLines"][key]
        if line is None:
            lines[key] = None
            continue
        count = line["count"]
        if type(count) is not int or not 0 <= count <= 128:
            raise ValueError("decision line count")
        record = {"count": count, "contained": flag(line["contained"])}
        if "inView" in line:
            record["inView"] = flag(line["inView"])
        if "edges" in line:
            record["edges"] = {edge: flag(line["edges"][edge]) for edge in ("left", "top", "right", "bottom")}
        if line.get("bounds") is not None:
            record["bounds"] = vector(line["bounds"], 4)
        lines[key] = record
    return {"geometry": geometry, "lines": lines}


def read_popup(window, job, label, current):
    layout = window.layout
    frames = []
    stamp = None
    stage = "opening"
    failed_decision = None
    before_decision = None

    def position(focus, *, reading=False):
        nonlocal failed_decision
        state = window.snapshot()
        verify(state, layout, job, window.url, current, focus, stamp, scrolling=reading)
        if current and stamp is not None and focus in ("read", "send"):
            decision = state["decisionLines"]
            for name in DECISION_FIELDS:
                line = decision[name]
                try:
                    require(line is not None and line["count"] > 0 and line["contained"],
                            "decision-lines-" + name)
                    if focus == "send":
                        require(line["inView"], "decision-view-" + name)
                except Refusal:
                    failed_decision = (name, state)
                    raise
            if focus == "send":
                verify_send_target(state["decisionGeometry"])
        return state

    def capture(name, *, page=False):
        nonlocal stage
        stage = name
        focus = STAGES["details" if page else name]
        state = position(focus, reading=page)
        path = RESULT / f"{label}-{name}.png"
        window.capture(path, state)
        ratio, ring = contrast(state)
        measurements = [state[key] for key in ("scroll", "top", "bottom", "addressLines", "titleLines")]
        require(all(type(x) is int and -16000 < x < 16000 for x in measurements), "frame-measurement")
        frames.append(dict(stage=name, image=path.name, sha256=image_digest(path, layout),
                           scroll=state["scroll"], focusTop=state["top"], focusBottom=state["bottom"],
                           textContrast=round(ratio, 2), outlineContrast=round(ring, 2),
                           addressLines=state["addressLines"], titleLines=state["titleLines"]))
        return state

    try:
        window.open()
        normal = position("")
        if layout.zoom == 2:
            window.view.set_zoom_level(layout.zoom)
            pump(.3)
        initial = position("")
        verify_zoom(normal, initial, layout)
        stage = "read"
        window.key("Tab")
        position("read")
        window.key("Return")
        wait(lambda: window.evaluate("toolbarProbe().reads === 1 && !document.getElementById('send').hidden"),
             "read-did-not-settle")
        pump(.16)
        stamp = read_time(window.snapshot())
        before_decision = position("read", reading=True)
        window.key("Tab")
        capture("decision")
        if current:
            window.key("Tab")
            capture("review")
            window.key("Return")
            reading = capture("details")
            require(reading["firstText"] >= 0, "title-start")
            for index in range(1, 9):
                if reading["lastText"] <= layout.height:
                    break
                previous = reading["scroll"]
                window.key("Page_Down")
                reading = capture(f"reading-{index}", page=True)
                require(0 < reading["scroll"] - previous < layout.height, "reading-gap")
            require(reading["lastText"] <= layout.height, "incomplete-details")
            window.key("Tab")
            capture("back")
            window.key("Return")
            capture("destination")
            window.key("Tab")
            capture("return")
        # A late handoff or a second asynchronous capture is a failure too.
        pump(.32)
        position("send")
        return {"normalHeight": normal["ink"], "textHeight": initial["ink"], "frames": frames}
    except Refusal as error:
        print(f"Stopped {label} at {stage} ({error})", flush=True)
        if failed_decision is not None:
            try:
                field, state = failed_decision
                record = {"case": label, "phase": stage, "reason": str(error), "field": field,
                          "ink": [normal["ink"], initial["ink"]], **decision_projection(state)}
                if before_decision is not None and "decisionGeometry" in before_decision and stage == "decision":
                    record["before"] = decision_projection(before_decision)
                ink = record["ink"]
                if all(type(value) in (int, float) and 0 <= value <= 160 for value in ink):
                    payload = json.dumps(record, separators=(",", ":"), allow_nan=False)
                    if len(payload) <= 8192:
                        print(payload, flush=True)
            except Exception:
                # The original refusal is authoritative even if its projection fails.
                pass
        raise
    finally:
        window.close()


def run():
    require(os.geteuid() != 0 and [name for _, name in socket.if_nameindex()] == ["lo"]
            and os.environ.get("HOME") == str(LAB / "home") and os.environ.get("GDK_BACKEND") == "x11",
            "isolated-session")
    require(len(sys.argv) == 5 and all(re.fullmatch(r"[a-f0-9]{40}", x) for x in sys.argv[1:]), "source-pins")
    before, before_tree, after, after_tree = sys.argv[1:]
    require((before, before_tree) == (REFERENCE, REFERENCE_TREE) and after != before, "source-revision")
    require(RESULT.is_dir() and not RESULT.is_symlink() and not any(RESULT.iterdir()), "fresh-output")
    builds = {}
    packages = {}
    for name, revision, tree in (("before", before, before_tree), ("after", after, after_tree)):
        root = LAB / name
        digests = {}
        for profile, filename in ARCHIVES.items():
            members, digest = open_package(root, root / "packages" / filename, profile)
            packages[name, profile] = members
            digests[profile] = digest
        builds[name] = dict(revision=revision, tree=tree, archives=digests)

    cases = []
    retained = set()
    for layout in LAYOUTS:
        theme = "dark" if layout.dark else "light"
        for slot, job in enumerate(JOBS, 1):
            for name in ("before", "after"):
                label = f"{layout.profile}-{layout.width}-{theme}-{slot}-{name}"
                print("Checking", label, flush=True)
                members = packages[name, layout.profile]
                with serve(members) as (url, refused):
                    window = Popup(members, layout, job, url, refused)
                    case = read_popup(window, job, label, name == "after")
                for frame in case["frames"]:
                    path = RESULT / frame["image"]
                    require(path not in retained and image_digest(path, layout) == frame["sha256"], "changed-image")
                    retained.add(path)
                cases.append({"build": name, "job": slot, "viewport": vars(layout), **case})
    require(len(cases) == 32 and 112 <= len(retained) <= 240 and set(RESULT.iterdir()) == retained, "comparison")
    version = [WebKit2.get_major_version(), WebKit2.get_minor_version(), WebKit2.get_micro_version()]
    summary = json.dumps(dict(schema="toolbar-decision-v1", webkit=version, builds=builds,
                              visits=cases), separators=(",", ":"), allow_nan=False)
    require(len(summary) <= 131072, "comparison-size")
    with (RESULT / "comparison.json").open("x", encoding="ascii") as output:
        print(summary, file=output)
    print(f"Verified {len(cases)} read decisions and {len(retained)} popup images. No grants or sends.", flush=True)


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        # No script, browser context, user text or paths in the workflow log.
        print("Comparison incomplete", type(error).__name__, flush=True)
        sys.exit(1)
