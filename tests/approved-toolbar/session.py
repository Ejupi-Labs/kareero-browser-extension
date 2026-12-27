"""Run one isolated browser. Publish no arbitrary text, log or profile."""

import json
import os
from pathlib import Path
import sys

import browser
from observations import Capture, EXTENSION, require


ROOT = Path("/visit")
RESULT = ROOT / "result"
HOST = "com.ejupilabs.kareero.browser_session"


def register():
    directory = ROOT / "profile" / "NativeMessagingHosts"
    directory.mkdir(mode=0o700)
    spec = {"name": HOST, "description": "Approved site decision",
            "path": "/visit/native/site_offer.py", "type": "stdio", "allowed_origins": [EXTENSION]}
    with (directory / (HOST + ".json")).open("x", encoding="ascii") as output:
        json.dump(spec, output, separators=(",", ":"))


def run(package, revision):
    require(Path.cwd() == ROOT and os.getuid() == os.getgid() == 61002)
    require(os.environ.get("KAREERO_FIXTURE_EXTENSION_ORIGIN") == EXTENSION)
    require([line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]] == ["lo"])
    require({item.name for item in RESULT.iterdir()} == {"status"})
    register()
    capture = Capture(package, revision, RESULT)
    stages = []

    def step(name):
        require(name in browser.STAGES and name not in stages)
        stages.append(name)
        (RESULT / "status").write_text(name + "\n", encoding="ascii")

    try:
        done = browser.visit(package, revision, capture, step)
    except browser.BrowserFailure as failure:
        hint = str(failure)
        name = hint if hint in browser.FAILURE_STAGES else "protocol"
        (RESULT / "status").write_text(name + "\n", encoding="ascii")
        raise
    require(type(done) is bool and stages)
    report = {"revision": revision, "package": package, "stages": stages,
              "frames": capture.frames, "complete": done}
    with (RESULT / "visit.json").open("x", encoding="ascii") as target:
        json.dump(report, target, sort_keys=True, separators=(",", ":"))


if __name__ == "__main__":
    try:
        run(*sys.argv[1:])
    except Exception:
        sys.exit(1)
