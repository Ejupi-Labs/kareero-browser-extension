"""Prevent partial, crossed and unidentified browser observations from passing."""

from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import pixels
import review
import session


class ReceiptTests(unittest.TestCase):
    def test_setup_errors_retain_only_the_last_trusted_boundary(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            early = subprocess.CalledProcessError(37, "isolated")
            late = subprocess.CalledProcessError(44, "isolated")
            unknown = subprocess.CalledProcessError(126, "isolated")
            self.assertEqual(review.failure_boundary(folder, early), "browser-files")
            self.assertEqual(review.failure_boundary(folder, unknown), "scope")
            filename = folder / "status"
            filename.write_text("display-ready\n")
            self.assertEqual(review.failure_boundary(folder, early), "browser-files")
            self.assertEqual(review.failure_boundary(folder, late), "display-ready")
            for malformed in ("stale", "display\nextra", "window-manager\n\n", "x" * 100):
                filename.write_text(malformed)
                self.assertEqual(review.failure_boundary(folder, late), "account-transition")
            filename.unlink()
            filename.mkdir()
            self.assertEqual(review.failure_boundary(folder, late), "account-transition")

    def test_detached_display_accepts_only_the_kernel_loopback_table(self):
        display = Path(__file__).with_name("display.sh").read_text()
        function = "check_interfaces() {" + display.split("check_interfaces() {", 1)[1].split("\n}", 1)[0] + "\n}"
        self.assertIn("check_interfaces </proc/net/dev", display)
        header = ("Inter-|   Receive                                                |  Transmit\n"
                  " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n")
        row = "    lo:      11   12" + "    0" * 14 + "\n"
        for contents, expected in (
                (header + row, 0), ("", 1), (header, 1), (row, 1), (header + row * 2, 1),
                (header + row + " \n", 1), (header + row.replace("lo:", "eth0:"), 1),
                (header + row.replace("11", "-1"), 1), (header + row.replace("12", ""), 1),
                (header.replace("bytes", "other") + row, 1), (header + row + row.replace("lo:", "lo1:"), 1)):
            control = subprocess.run(["/usr/bin/bash", "--noprofile", "--norc", "-c",
                                      "set -eu\n" + function + "\ncheck_interfaces"], text=True,
                                     env={"PATH": "", "LC_ALL": "C"}, input=contents, capture_output=True, timeout=2)
            self.assertEqual((control.returncode, control.stdout, control.stderr), (expected, "", ""))

    def test_bus_has_only_the_viewer_and_the_accessibility_service(self):
        import xml.etree.ElementTree as ET

        root = Path(__file__).resolve().parent
        script = (root / "scope.sh").read_text()
        self.assertEqual(script.count("<<'XML'"), 1)
        config = script.split("<<'XML'\n", 1)[1].split("\nXML\n", 1)[0]
        bus = ET.fromstring(config)
        self.assertEqual([node.text for node in bus.findall("listen")], ["unix:path=/visit/run/session-bus"])
        self.assertEqual([node.text for node in bus.findall("auth")], ["EXTERNAL"])
        self.assertEqual([node.text for node in bus.findall("servicedir")], ["/visit/activation"])
        self.assertFalse(bus.findall("standard_session_servicedirs"))
        self.assertFalse(bus.findall("include") + bus.findall("includedir"))
        self.assertEqual([node.get("user") for node in bus.iter("allow") if "user" in node.attrib],
                         ["viewer"])
        self.assertEqual([node.get("own") for node in bus.iter("allow") if "own" in node.attrib],
                         ["org.a11y.Bus"])
        self.assertIn("org.a11y.Bus.service visit/activation/org.a11y.Bus.service", script)
        self.assertIn("--config-file=/etc/dbus-1/toolbar.conf", script)
        self.assertNotIn("/run/dbus", script)
        for marker in ("bus-child", "bus-address", "bus-ready", "display-ready"):
            self.assertIn(marker, review.CHECKPOINTS)

    def sample(self, directory):
        root = Path(directory)
        image = Image.new("RGB", (352, 240), "white")
        image.paste("#202030", (60, 120, 265, 150))
        data = io.BytesIO()
        image.save(data, format="PNG")
        clean = pixels.sanitize(data.getvalue(), 352, 240)
        report = {"revision": "changed", "package": "reader", "complete": False,
                  "stages": ["browser-ready", "initial", "offered", "prompt-unverified"], "frames": {}}
        for name, focus in (("initial", "approved-read"), ("offered", "allow-origin")):
            report["frames"][name] = {
                "width": 352, "height": 240, "focus": focus, "ring": True, "focusInside": True,
                "horizontalOverflow": False, "verticalOverflow": False,
                "sha256": sha256(clean).hexdigest(),
            }
            (root / (name + ".png")).write_bytes(clean)
        (root / "visit.json").write_text(json.dumps(report))
        (root / "status").write_text("prompt-unverified\n")
        return root, report

    def test_only_the_same_owned_display_and_private_registry_can_start_a_visit(self):
        address = "unix:path=/visit/run/at-spi/bus_87,guid=" + "a" * 32
        display = ('AT_SPI_BUS(STRING) = "' + address + '"\n').encode()
        reply = b"method return time=123 sender=:1.1 -> destination=:1.2 serial=2 reply_serial=1\n"
        rows = [reply, reply + b"   variant       boolean true\n",
                reply + ('   string "' + address + '"\n').encode(), display,
                reply + b"   uint32 1\n", reply + b"   uint32 61002\n"]
        stops = ("accessibility-enable", "accessibility-address", "accessibility-display",
                 "accessibility-registry", "accessibility-ready")
        self.assertTrue(set(stops).issubset(review.CHECKPOINTS))
        for index, value in (
                (0, b"not a bus response"), (1, reply + b"   variant boolean false\n"),
                (2, rows[2].replace(b"/visit/run", b"/run/user/1000")),
                (2, rows[2].replace(b"bus_87", b"bus_88")), (2, rows[2] + b"unexpected\n"),
                (2, rows[2].replace(b"bus_87", b"bus_87;unix:abstract=other")),
                (3, display.replace(b"bus_87", b"bus_88")), (3, display + display),
                (4, reply + b"   uint32 0\n"), (5, reply + b"   uint32 0\n")):
            calls = Mock(side_effect=rows[:index] + [value] + rows[index + 1:])
            marks = []
            with self.subTest(step=index), patch.object(session, "bus_identity", return_value=(8, 1)):
                with self.assertRaises(ValueError):
                    session.accessibility_desktop(calls, marks.append)
                self.assertEqual(calls.call_count, index + 1)
                self.assertNotIn("accessibility-ready", marks)
        for last in ((8, 2), (8, 3)):
            commands = Mock(side_effect=rows)
            marks = []
            with patch.object(session, "bus_identity", side_effect=[(8, 1), (8, 2), (8, 1), last]):
                if last == (8, 3):
                    with self.assertRaises(ValueError):
                        session.accessibility_desktop(commands, marks.append)
                    self.assertNotIn("accessibility-ready", marks)
                else:
                    verified = session.accessibility_desktop(commands, marks.append)
                    self.assertEqual(verified, ((8, 1), address, (8, 2)))
                    self.assertEqual(marks, list(stops))
            self.assertEqual(commands.call_count, 6)
            destinations = [call.args[0][1] for call in commands.call_args_list]
            self.assertEqual(destinations, ["--session"] * 3 + ["-root"] + ["--bus=" + address] * 2)

    def test_private_socket_identity_reaches_the_sampler_but_never_the_report(self):
        proof = ((8, 71), "unix:path=/visit/run/at-spi/bus_87,guid=" + "a" * 32, (8, 72))
        for package in ("reader", "full"):
            with self.subTest(package=package), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / "status").write_text("started\n")
                capture = Mock(frames={})

                def inspect(selected, revision, original, step, *, accessibility):
                    self.assertEqual((selected, revision), (package, "changed"))
                    self.assertIs(original, capture)
                    self.assertIs(accessibility, proof)
                    step("browser-ready")
                    return False

                with (patch.object(session, "RESULT", root),
                      patch.object(session.Path, "cwd", return_value=session.ROOT),
                      patch.object(session.os, "getuid", return_value=session.VIEWER),
                      patch.object(session.os, "getgid", return_value=session.VIEWER),
                      patch.dict(session.os.environ, {"KAREERO_FIXTURE_EXTENSION_ORIGIN": session.EXTENSION}, clear=True),
                      patch.object(session.Path, "read_text", return_value="head\nhead\nlo: 0\n"),
                      patch.object(session, "prepare_accessibility", return_value=proof),
                      patch.object(session, "register"), patch.object(session, "Capture", return_value=capture),
                      patch.object(session.browser, "visit", side_effect=inspect) as visit):
                    session.run(package, "changed")
                    visit.assert_called_once()
                self.assertEqual(json.loads((root / "visit.json").read_text()), {
                    "revision": "changed", "package": package, "stages": ["browser-ready"],
                    "frames": {}, "complete": False,
                })
                self.assertEqual((root / "status").read_text(), "browser-ready\n")

    def test_an_unavailable_registry_cannot_start_a_browser(self):
        with patch.object(session.Path, "cwd", return_value=session.ROOT), \
                patch.object(session.os, "getuid", return_value=session.VIEWER), \
                patch.object(session.os, "getgid", return_value=session.VIEWER), \
                patch.dict(session.os.environ, {"KAREERO_FIXTURE_EXTENSION_ORIGIN": session.EXTENSION}, clear=True), \
                patch.object(session.Path, "read_text", return_value="head\nhead\nlo: 0\n"), \
                patch.object(session.Path, "iterdir", return_value=[session.RESULT / "status"]), \
                patch.object(session, "prepare_accessibility", side_effect=ValueError), \
                patch.object(session, "register") as register, patch.object(session.browser, "visit") as visit:
            with self.assertRaises(ValueError):
                session.run("reader", "changed")
            register.assert_not_called()
            visit.assert_not_called()

    def test_an_observer_stop_cannot_be_a_dismissal_or_recovered_decision(self):
        stops = {"prompt-unverified", "prompt-before-binding", "prompt-before-support", "prompt-before-owner",
                 "prompt-before-tree", "prompt-before-present", "prompt-before-deadline", "prompt-before-unavailable",
                 "prompt-before-owner-empty", "prompt-before-owner-excessive", "prompt-before-owner-changing",
                 "prompt-before-owner-unmatched", "prompt-before-owner-duplicate",
                 "prompt-before-bus", "prompt-before-registry",
                 "prompt-before-children", "prompt-before-empty-window", "prompt-before-tree-limit",
                 "prompt-before-node-repeat", "prompt-before-node-changed", "prompt-before-node-owner",
                 "prompt-before-root-duplicate", "prompt-before-child-duplicate", "prompt-before-reread-repeat",
                 "prompt-before-app-return", "prompt-before-ancestor-cycle", "prompt-before-shared-opaque",
                 "prompt-before-shared-window", "prompt-before-shared-dialog", "prompt-before-shared-control",
                 "prompt-before-shared-other",
                 "prompt-before-node-role", "prompt-before-node-invalid", "prompt-before-node-unknown",
                 "prompt-before-node-state", "prompt-before-node-defunct", "prompt-before-window-hidden",
                 "prompt-before-dialog-data", "prompt-before-dialog-nested", "prompt-before-dialog-count",
                 "prompt-before-dialog-other",
                 "prompt-before-stdout", "prompt-before-stderr", "prompt-before-missing",
                 "prompt-before-malformed", "prompt-before-unclosed", "prompt-before-exit",
                 "prompt-before-interrupted",
                 "prompt-after-missing", "prompt-after-unverified"}
        self.assertEqual(stops, review.PROMPT_STOP)
        with tempfile.TemporaryDirectory() as work:
            folder, report = self.sample(work)
            offered = report["stages"][:3]
            for stop in sorted(stops):
                with self.subTest(stop=stop):
                    report["stages"] = [*offered, stop]
                    (folder / "visit.json").write_text(json.dumps(report))
                    (folder / "status").write_text(stop + "\n")
                    self.assertEqual(review.visit_output(folder, "reader", "changed")[0], report)
                    with self.assertRaises(ValueError):
                        review.validate_stages("reader", "changed", report | {"complete": True})
                    for tail in (["prompt-witnessed", stop], [stop, "refusal-unverified"],
                                 ["prompt-witnessed", "popup-dismissed", stop]):
                        with self.assertRaises(ValueError):
                            review.validate_stages("reader", "changed", report | {"stages": offered + tail})
            for stop in ("prompt-before-unknown", "prompt-before-node", "prompt-before-node-repea",
                         "prompt-before-dialog", "prompt-before-dialog-data-extra", "prompt-before-empty",
                         "prompt-before-shared-button", "prompt-before-shared-window-extra",
                         "prompt-after-shared-opaque", "prompt-after-node-owner", "prompt-after-owner",
                         "refusal-unverified", "recovery-unverified"):
                with self.assertRaises(ValueError):
                    review.validate_stages("reader", "changed", report | {"stages": [*offered, stop]})

    def test_only_the_complete_dismissal_and_closure_path_can_pass(self):
        for dismissal in ("dismissed", "popup-dismissed"):
            phases = ["browser-ready", "initial", "offered", "prompt-witnessed", dismissal,
                      "reopened", "ended", "no-grant"]
            report = {"revision": "changed", "package": "full", "complete": True, "stages": phases,
                      "frames": {name: {} for name in phases if name in review.LABELS}}
            review.validate_stages("full", "changed", report)
            for index in (3, 4, 5, 6, 7):
                with self.subTest(dismissal=dismissal, index=index), self.assertRaises(ValueError):
                    review.validate_stages("full", "changed", report | {"stages": phases[:index] + phases[index + 1:]})

    def test_partial_never_means_a_decision_or_a_second_package(self):
        with tempfile.TemporaryDirectory() as work:
            folder, report = self.sample(work)
            self.assertEqual(review.visit_output(folder, "reader", "changed")[0], report)
            with self.assertRaises(ValueError):
                review.visit_output(folder, "full", "changed")
            report["complete"] = True
            with self.assertRaises(ValueError):
                review.validate_stages("reader", "changed", report)

    def test_missing_stage_or_unexpected_output_retires_the_inventory(self):
        with tempfile.TemporaryDirectory() as work:
            folder, report = self.sample(work)
            (folder / "log").write_text("unexpected")
            with self.assertRaises(ValueError):
                review.visit_output(folder, "reader", "changed")
            (folder / "log").unlink()
            (folder / "offered.png").write_bytes(b"partial")
            with self.assertRaises(ValueError):
                review.visit_output(folder, "reader", "changed")
            report["stages"].remove("offered")
            with self.assertRaises(ValueError):
                review.validate_stages("reader", "changed", report)

    def test_unknown_text_cannot_enter_the_summary(self):
        with tempfile.TemporaryDirectory() as work:
            folder, report = self.sample(work)
            report["frames"]["initial"]["focus"] = "unexpected"
            (folder / "visit.json").write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                review.visit_output(folder, "reader", "changed")
