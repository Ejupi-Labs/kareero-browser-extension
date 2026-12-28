"""Run one isolated browser. Publish no arbitrary text, log or profile."""

import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from types import SimpleNamespace

import browser
from observations import Capture, EXTENSION, require


ROOT = Path("/visit")
RESULT = ROOT / "result"
HOST = "com.ejupilabs.kareero.browser_session"


VIEWER = 61002
RUNTIME = ROOT / "run"
SESSION_BUS = RUNTIME / "session-bus"
ACCESS_BUS = RUNTIME / "at-spi/bus_87"
SERVICE = "org.a11y.Bus"
INTERFACE = "org.freedesktop.DBus"
MANAGER = "/org/freedesktop/DBus"
REGISTRY = "org.a11y.atspi.Registry"


def bus_identity(path):
    directory = path.parent
    info = path.lstat()
    parent = directory.lstat()
    require(stat.S_ISDIR(parent.st_mode) and parent.st_uid == VIEWER and stat.S_IMODE(parent.st_mode) == 0o700)
    require(path.resolve(strict=True) == path and stat.S_ISSOCK(info.st_mode) and info.st_uid == VIEWER)
    return info.st_dev, info.st_ino


def bus_reply(raw):
    lines = raw.decode("ascii").splitlines()
    require(1 <= len(lines) <= 2 and lines[0].startswith("method return "))
    return lines[1].strip() if len(lines) == 2 else ""


def accessibility_desktop(command, mark):
    """Contact only the viewer's session bus and the stock registry on its display."""
    def call(bus, service, path, method, *args):
        return bus_reply(command(("/usr/bin/dbus-send", bus, "--type=method_call", "--print-reply",
                                  "--reply-timeout=1800", "--dest=" + service, path, method, *args)))

    def setting(method, *args):
        return call("--session", SERVICE, "/org/a11y/bus", INTERFACE + ".Properties." + method,
                    "string:org.a11y.Status", "string:IsEnabled", *args)

    mark("accessibility-enable")
    session = bus_identity(SESSION_BUS)
    require(setting("Set", "variant:boolean:true") == "")
    require(re.fullmatch(r"variant\s+boolean true", setting("Get")))
    mark("accessibility-address")
    value = call("--session", SERVICE, "/org/a11y/bus", SERVICE + ".GetAddress")
    match = re.fullmatch(r'string "(unix:path=/visit/run/at-spi/bus_87(?:,guid=[a-f0-9]{32})?)"', value)
    require(match is not None)
    address = match.group(1)
    original = bus_identity(ACCESS_BUS)
    mark("accessibility-display")
    prop = command(("/usr/bin/xprop", "-root", "AT_SPI_BUS"))
    require(prop == ('AT_SPI_BUS(STRING) = "' + address + '"\n').encode("ascii"))

    mark("accessibility-registry")
    def registry(method, *args):
        return call("--bus=" + address, INTERFACE, MANAGER, INTERFACE + "." + method, *args)

    require(registry("StartServiceByName", "string:" + REGISTRY, "uint32:0") in ("uint32 1", "uint32 2"))
    require(registry("GetConnectionUnixUser", "string:" + REGISTRY) == "uint32 " + str(VIEWER))
    require(bus_identity(SESSION_BUS) == session and bus_identity(ACCESS_BUS) == original)
    mark("accessibility-ready")
    return session, address, original


def prepare_accessibility():
    environment = browser.isolated_env()
    require(re.fullmatch(r"unix:path=/visit/run/session-bus(?:,guid=[a-f0-9]{32})?",
                         environment["DBUS_SESSION_BUS_ADDRESS"]))
    require(environment["DISPLAY"] == ":87" and environment["ACCESSIBILITY_ENABLED"] == "1")
    limit = SimpleNamespace(deadline=time.monotonic() + 8)
    verified = accessibility_desktop(
        lambda command: browser.desktop_command(command, environment, limit),
        lambda name: (RESULT / "status").write_text(name + "\n", encoding="ascii"))
    require(time.monotonic() < limit.deadline)
    return verified


def register(receipt=False):
    directory = ROOT / "profile" / "NativeMessagingHosts"
    directory.mkdir(mode=0o700)
    spec = {"name": HOST, "description": "Approved site decision",
            "path": "/visit/native/site_offer.py", "type": "stdio", "allowed_origins": [EXTENSION]}
    if receipt:
        spec.update(description="Unexpected native entry", path="/visit/native/entry_only.py")
        executable = Path(spec["path"])
        require(executable.is_file() and not executable.is_symlink() and os.access(executable, os.X_OK)
                and executable.read_bytes() == (ROOT / "check/entry_only.py").read_bytes()
                and executable.stat().st_uid == 0 and not executable.stat().st_mode & 0o222)
    with (directory / (HOST + ".json")).open("x", encoding="ascii") as output:
        json.dump(spec, output, separators=(",", ":"))
    return directory / (HOST + ".json"), json.dumps(spec, separators=(",", ":")).encode("ascii")


def verify_tripwire(registration):
    directory = ROOT / 'profile' / 'NativeMessagingHosts'
    require(directory.resolve(strict=True) == directory and list(directory.iterdir()) == [registration])
    require(registration.name == 'com.ejupilabs.kareero.browser_session.json' and
            registration.is_file() and not registration.is_symlink() and registration.stat().st_nlink == 1
            and 0 < registration.stat().st_size <= 512)
    data = registration.read_bytes()
    require(json.loads(data, object_pairs_hook=browser.unique_keys) == {
        'name': 'com.ejupilabs.kareero.browser_session', 'description': 'Unexpected native entry',
        'path': '/visit/native/entry_only.py', 'type': 'stdio',
        'allowed_origins': ['chrome-extension://ecmebohahpppjkdmbelpjhgjajogncjk/']})
    return data


def run(package, revision):
    require(Path.cwd() == ROOT and os.getuid() == os.getgid() == 61002)
    require(os.environ.get("KAREERO_FIXTURE_EXTENSION_ORIGIN") == EXTENSION)
    require([line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]] == ["lo"])
    require({item.name for item in RESULT.iterdir()} == {"status"})
    verified = prepare_accessibility()
    receipt = package == "receipt"
    if receipt:
        registration, expected = register(True)
        require(verify_tripwire(registration) == expected)
    else:
        register()
    capture = Capture("full" if receipt else package, revision, RESULT)
    stages = []

    def step(name):
        require(name in browser.STAGES and name not in stages)
        stages.append(name)
        (RESULT / "status").write_text(name + "\n", encoding="ascii")

    try:
        if receipt:
            import receipt_visit
            done = receipt_visit.visit(revision, capture, step, verified)
            require(verify_tripwire(registration) == expected and not registration.is_symlink()
                    and browser.markers(include_entry=True) == set())
            step("retired-no-entry")
        else:
            done = browser.visit(package, revision, capture, step, accessibility=verified)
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
