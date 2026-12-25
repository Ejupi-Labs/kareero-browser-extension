"""Exercise the hosted refusal path without opening a native window."""

from contextlib import redirect_stdout
import io
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from toolbar_review import Job, Layout, Refusal

with patch.dict(sys.modules, {"popup_window": SimpleNamespace(
        Popup=None, WebKit2=None, pump=None, serve=None, wait=None)}):
    import compare_toolbar as comparison


class DecisionRefusal(unittest.TestCase):
    def test_decision_must_fit_with_a_full_size_send_target(self):
        accepted = {"border": [10, 340, 310, 384], "canFit": True}
        comparison.verify_send_target(accepted)
        for sample in [
            {"border": [18, 145, 302, 243], "canFit": False},
            {**accepted, "border": [10, 340.1, 310, 384]},
            {**accepted, "border": [10, 340, 53.9, 384]},
        ]:
            with self.subTest(sample=sample), self.assertRaises(Refusal):
                comparison.verify_send_target(sample)

    def compare(self, *, bad_geometry=False):
        window = Mock()
        window.layout = Layout("chromium", 320, 389, 2, False)
        line = {"count": 2, "contained": True, "inView": False,
                "edges": {"left": False, "top": True, "right": False, "bottom": False},
                "bounds": [10, -0.001, 315, 60]}
        if bad_geometry:
            line["bounds"] = [10, float("inf"), 315, 60]
        normal, initial = {"ink": 20}, {"ink": 41}
        read = {"decisionLines": {key: {"count": 1, "contained": True}
                                  for key in ("destination", "noApplication", "compatibility")}}
        failed = {"decisionLines": {**read["decisionLines"], "destination": line},
                  "decisionGeometry": {
                      "layout": [320, 389], "visual": [320, 389], "offset": [0, 0],
                      "scroll": 717, "maximum": 2155,
                      "border": [18, 164, 302, 223], "outline": [13, 159, 307, 228],
                      "bounds": [10, -0.001, 315, 228], "canFit": True,
                      "ignored": "private title",
                  }, "title": "private title"}
        window.snapshot.side_effect = [normal, initial, read, read, read, failed]
        out = io.StringIO()
        with (patch.object(comparison, "verify"), patch.object(comparison, "verify_zoom"),
              patch.object(comparison, "wait"), patch.object(comparison, "pump"),
              patch.object(comparison, "read_time", return_value="example-stamp"),
              redirect_stdout(out), self.assertRaisesRegex(Refusal, "^decision-view-destination$")):
            comparison.read_popup(window, Job("10d2681c-1ddc-4aeb-93c0-5739f47a0729"),
                                  "chromium-320-light-1-after", True)
        self.assertEqual(window.key.call_args_list, [call("Tab"), call("Return"), call("Tab")])
        self.assertEqual(window.snapshot.call_count, 6)
        window.capture.assert_not_called()
        window.close.assert_called_once()
        self.assertNotIn("private title", out.getvalue())
        self.assertNotIn("example-stamp", out.getvalue())
        return out.getvalue()

    def test_exact_failing_sample_reports_fitting_group_and_edge(self):
        output = self.compare()
        records = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["case"], "chromium-320-light-1-after")
        self.assertEqual(record["phase"], "decision")
        self.assertEqual(record["reason"], "decision-view-destination")
        self.assertEqual(record["field"], "destination")
        self.assertEqual(record["lines"]["destination"]["edges"],
                         {"left": False, "top": True, "right": False, "bottom": False})
        self.assertIs(record["lines"]["destination"]["inView"], False)
        self.assertIs(record["geometry"]["canFit"], True)
        self.assertEqual(record["geometry"]["scroll"], 717)
        self.assertEqual(record["ink"], [20, 41])
        self.assertNotIn("ignored", record["geometry"])

    def test_unusable_projection_does_not_replace_the_original_refusal(self):
        output = self.compare(bad_geometry=True)
        self.assertIn("Stopped chromium-320-light-1-after at decision (decision-view-destination)", output)
        self.assertFalse(any(line.startswith("{") for line in output.splitlines()))
