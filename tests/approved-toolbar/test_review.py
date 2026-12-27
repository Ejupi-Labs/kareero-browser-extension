"""Prevent partial, crossed and unidentified browser observations from passing."""

from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

import pixels
import review


class ReceiptTests(unittest.TestCase):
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
