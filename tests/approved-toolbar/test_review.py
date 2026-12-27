"""Prevent partial, crossed and unidentified browser observations from passing."""

from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from PIL import Image

import pixels
import review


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
