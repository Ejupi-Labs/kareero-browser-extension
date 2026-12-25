"""Independent expectations for a packaged popup, without using its controller."""
from dataclasses import dataclass
from datetime import datetime
import re


class Refusal(Exception):
    """Only fixed reasons are safe for the shared workflow log."""


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


@dataclass(frozen=True)
class Job:
    job_id: str
    title = "Senior Research Designer, Accessibility and Inclusive Product Experiences"

    @property
    def url(self):
        return "https://jobs.lever.co/synthetic-research/" + self.job_id


@dataclass(frozen=True)
class Layout:
    profile: str
    width: int
    height: int
    zoom: int
    dark: bool


JOBS = (Job("10d2681c-1ddc-4aeb-93c0-5739f47a0729"), Job("ee247002-cafe-454e-bec4-ea901ba4c3b4"))
LAYOUTS = tuple(Layout(profile, *size, dark)
                for profile in ("chromium", "paired")
                for size in ((352, 600, 1), (320, 389, 2)) for dark in (False, True))


def verify_zoom(normal, actual, layout):
    for reading in (normal, actual):
        require((reading["width"], reading["height"]) == (layout.width, layout.height), "viewport")
    # Ink is a single rendered text range, not a configured font or page zoom.
    require(8 <= normal["ink"] <= 36 and abs(actual["ink"] - normal["ink"] * layout.zoom) <= 3,
            "rendered-text-size")


def contrast(state):
    def luminance(rgb):
        found = re.fullmatch(r"rgb\((\d{1,3}),\s*(\d{1,3}),\s*(\d{1,3})\)", rgb)
        require(found and all(int(v) <= 255 for v in found.groups()), "color-context")
        channels = [int(value) / 255 for value in found.groups()]
        linear = [n / 12.92 if n <= .04045 else ((n + .055) / 1.055) ** 2.4 for n in channels]
        return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))

    def ratio(one, two):
        bright, dark = sorted((luminance(one), luminance(two)), reverse=True)
        return (bright + .05) / (dark + .05)

    surface = state["surface"]
    background = state["background"]
    if background.replace(" ", "") == "rgba(0,0,0,0)":
        background = surface
    return ratio(state["foreground"], background), ratio(state["outline"], surface)


def read_time(state):
    stamp = state["probe"]["observedAt"]
    require(isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", stamp),
            "read-time")
    datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ")
    return stamp


def verify(state, layout, job, popup, current, focus, stamp=None, *, scrolling=False):
    require(state["location"] == popup and state["visible"], "popup-changed")
    require((state["width"], state["height"], state["dark"]) ==
            (layout.width, layout.height, layout.dark), "viewport-or-theme")
    require(state["overflow"] == 0 and not state["nested"], "extra-scroll")
    require(state["focus"] == focus, "keyboard-focus")
    if focus and not scrolling:
        require(state["ring"] is True, "focus-outline")
        top, bottom = state["top"], state["bottom"]
        require(all(type(y) is int and -16000 < y < 16000 for y in (top, bottom))
                and top < bottom, "focus-bounds")
        require(top >= 0, f"focus-above-by-{-top}")
        require(bottom <= layout.height, f"focus-below-by-{bottom - layout.height}")
        text_ratio, focus_ratio = contrast(state)
        require(text_ratio >= 4.5 and focus_ratio >= 3, "focus-contrast")
    calls = (9 if layout.profile == "paired" else 6) + (6 if stamp else 0)
    require(state["probe"] == {"ok": True, "ready": True, "reads": int(bool(stamp)), "writes": 0,
                               "grants": 0, "calls": calls, "observedAt": stamp}, "browser-boundary")
    if stamp is None:
        require(not state["sendable"] and not state["review"] and not state["back"], "premature-decision")
        return
    require(read_time(state) == state["observed"] == stamp and state["when"] == stamp + " (UTC)",
            "observation-changed")
    require(state["sendable"] and state["destination"] and state["warning"], "delivery-decision")
    require(state["title"] == job.title and state["url"] == job.url, "listing-identity")
    require(state["source"] == ("Lever" if current else "Lever · Job " + job.job_id)
            and state["jobId"] == (job.job_id if current else None), "listing-source")
    require(state["review"] == state["back"] == current, "reading-actions")
    if current:
        require(state["heading"] == "Listing details" and state["landing"], "reading-position")
        require(state["ordered"] and not state["clipped"], "reading-path")
        require(state["addressLines"] > 1 and state["titleLines"] > 1, "long-text-wrap")
