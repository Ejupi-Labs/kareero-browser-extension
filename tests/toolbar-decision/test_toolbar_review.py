import unittest

from toolbar_review import Job, Layout, Refusal, verify, verify_zoom

STAMP = "2026-03-17T14:26:39.014Z"
POPUP = "http://127.0.0.1:37383/popup.html"
LAYOUT = Layout("paired", 320, 389, 2, True)
JOB = Job("10d2681c-1ddc-4aeb-93c0-5739f47a0729")


def example():
    return {
        "location": POPUP, "width": 320, "height": 389, "dark": True,
        "visible": True, "overflow": 0, "nested": False, "focus": "send",
        "ring": True, "top": 4, "bottom": 383, "scroll": 500, "ink": 35,
        "probe": {"ok": True, "ready": True, "reads": 1, "writes": 0, "grants": 0,
                  "calls": 15, "observedAt": STAMP},
        "clipped": False, "sendable": True, "destination": True, "warning": True,
        "observed": STAMP, "review": True, "back": True,
        "title": JOB.title, "source": "Lever", "jobId": JOB.job_id, "url": JOB.url,
        "when": STAMP + " (UTC)", "ordered": True, "landing": True,
        "addressLines": 4, "titleLines": 3, "heading": "Listing details",
        "surface": "rgb(43, 33, 28)", "foreground": "rgb(43, 33, 28)",
        "background": "rgb(255, 209, 184)", "outline": "rgb(137, 200, 242)",
    }


class ReadAndReturn(unittest.TestCase):
    def accept(self, observation):
        verify(observation, LAYOUT, JOB, POPUP, True, "send", STAMP)

    def test_exact_view_only(self):
        view = example()
        self.accept(view)
        for key in ("jobId", "when", "title", "url", "source", "observed"):
            with self.subTest(key=key), self.assertRaises(Refusal):
                self.accept({**view, key: ""})
        for key, value in {
            "url": Job("ee247002-cafe-454e-bec4-ea901ba4c3b4").url,
            "location": POPUP + "#other", "focus": "read", "ring": False, "top": -1,
            "bottom": 390, "overflow": 1, "nested": True, "clipped": True, "ordered": False,
            "sendable": False, "destination": False, "warning": False, "review": False,
            "back": False, "visible": False, "dark": False, "width": 352, "height": 388,
            "heading": "Other job", "foreground": "rgb(255, 209, 184)", "outline": "rgb(43, 33, 28)",
        }.items():
            with self.subTest(key=key), self.assertRaises(Refusal):
                self.accept({**view, key: value})

    def test_report_only_the_outline_or_the_bounded_distance_outside_the_view(self):
        for changed, reason in [
            ({"ring": False}, "focus-outline"), ({"top": -3}, "focus-above-by-3"),
            ({"bottom": LAYOUT.height + 5}, "focus-below-by-5"),
            ({"bottom": 0}, "focus-bounds"), ({"top": "private text"}, "focus-bounds"),
            ({"bottom": 16000}, "focus-bounds"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(Refusal, f"^{reason}$"):
                self.accept({**example(), **changed})
        self.accept({**example(), "top": 0, "bottom": LAYOUT.height})

    def test_preserve_one_read_and_no_other_effect(self):
        for key, value in {"ok": False, "ready": False, "reads": 2, "writes": 1, "grants": 1,
                           "calls": 16, "observedAt": "2026-03-17T14:26:39.015Z"}.items():
            view = example()
            view["probe"][key] = value
            with self.subTest(key=key), self.assertRaises(Refusal):
                self.accept(view)

    def test_no_extra_action_in_the_original_layout(self):
        old = {**example(), "source": "Lever · Job " + JOB.job_id,
               "jobId": None, "review": False, "back": False}
        verify(old, LAYOUT, JOB, POPUP, False, "send", STAMP)
        with self.assertRaises(Refusal):
            verify({**old, "review": True}, LAYOUT, JOB, POPUP, False, "send", STAMP)

    def test_text_must_grow_inside_the_same_small_view(self):
        normal = {**example(), "ink": 18}
        verify_zoom(normal, example(), LAYOUT)
        for candidate in (normal, {**example(), "width": 640}, {**example(), "height": 778}):
            with self.assertRaises(Refusal):
                verify_zoom(normal, candidate, LAYOUT)
