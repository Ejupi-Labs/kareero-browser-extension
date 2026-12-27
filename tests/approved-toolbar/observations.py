"""Read the actual toolbar document twice and keep only its approved, visible pixels."""

from hashlib import sha256
import math
from pathlib import Path
import time

import pixels


EXTENSION = "chrome-extension://ecmebohahpppjkdmbelpjhgjajogncjk/"
POPUPS = {"full": "browser-session.html", "reader": "approved-reader.html"}
SITE = "https://careers.example.invalid"
FRAMES = ("initial", "offered", "dismissed", "reopened", "ended")
DECLINED = "Site access was not confirmed. End this session, then return to Kareero to request the page again."
UNFINISHED = "A previous site request is unfinished. End this session before asking Kareero to open a page again."
TERMINAL = "Browser session ended."


def require(condition):
    if not condition:
        raise ValueError("unapproved popup observation")


def expected_nodes(package, revision, label, status):
    require(package in POPUPS and revision in ("original", "changed"))
    changed = revision == "changed"
    require(label in (FRAMES if changed else FRAMES[:2]))
    active = label in ("offered", "dismissed")
    full = package == "full"
    title = [["h1", "", "Kareero Companion", True]]
    open_page = ["button", "approved-read", "Open approved page", True]
    allow = ["button", "allow-origin", "Allow access to this site", active]
    stop = ["button", "stop", "End session", True]
    attachments = [
        ["button", "attachment", "Attach this tab", True],
        ["button", "attachment-with-receipt", "Attach and verify a Lever receipt", True],
    ] if full else []
    if not changed:
        message = "Kareero requests read access to " + SITE + "." if active else ""
        return title + attachments + [open_page, allow, stop, ["p", "status", message, True]]
    message = {"initial": "", "offered": "Kareero needs permission to read this site.",
               "dismissed": DECLINED, "reopened": DECLINED, "ended": TERMINAL}[label]
    if label == "reopened" and status == UNFINISHED:
        message = UNFINISHED
    return title + [
        ["p", "", "Open the page you approved in Kareero.", True],
        open_page, ["p", "status", message, True],
        ["p", "requested-site", SITE if active else "", active],
        allow, stop,
    ] + ([["h2", "attach-title", "Use the current tab", True]] + attachments if full else [])


# The observer only reads layout. No stylesheet, HTML or permission state is changed.
READ = r"""(() => {
  const d = document, a = d.activeElement, root = d.documentElement;
  const elements = [...d.body.querySelectorAll("*")];
  const leaves = elements.filter(el => el.matches("h1,h2,p,button"));
  const text = d.createTreeWalker(d.body, NodeFilter.SHOW_TEXT);
  let extra = false;
  while (text.nextNode()) {
    if (text.currentNode.nodeValue.trim() && !leaves.includes(text.currentNode.parentElement)) extra = true;
  }
  const visible = el => !el.hidden && getComputedStyle(el).display !== "none" &&
    getComputedStyle(el).visibility === "visible" && getComputedStyle(el).opacity !== "0";
  const rect = el => {
    const box = el.getBoundingClientRect();
    return [box.x,box.y,box.width,box.height].map(n => Math.round(n * 100) / 100);
  };
  const clean = [d.body,...elements].every(el => {
    if (!el.matches("body,main,header,img,h1,p,button,section,h2") || el.shadowRoot ||
        el.hasAttribute("style") || el.isContentEditable) return false;
    const style = getComputedStyle(el);
    return !style.backgroundImage.includes("url(") && ["::before","::after"].every(p =>
      ["none","normal"].includes(getComputedStyle(el,p).content));
  });
  const button = el => [el.id, el.tabIndex, el.disabled, el.getAttribute("aria-disabled")];
  const status = d.querySelector("#status");
  return {
    document: location.href, epoch: performance.timeOrigin,
    ready: window === top && d.readyState === "complete" && d.visibilityState === "visible" &&
      d.fonts.status === "loaded" && d.hasFocus() && devicePixelRatio === 1,
    clean: clean && !extra && d.body.children.length === 1 && d.querySelectorAll("main").length === 1,
    icon: [...d.images].map(el => [el.currentSrc, el.naturalWidth, el.naturalHeight]),
    status: status.textContent, live: [status.role, status.getAttribute("aria-live")],
    nodes: leaves.map(el=>[el.localName,el.id,el.textContent,visible(el)]),
    controls: leaves.filter(el=>el.matches("button") && visible(el)).map(button),
    focus: a.id || "", ring: a.matches(":focus-visible") && getComputedStyle(a).outlineStyle !== "none" &&
      parseFloat(getComputedStyle(a).outlineWidth) >= 1,
    boxes: leaves.filter(visible).map(rect),
    size: [innerWidth,innerHeight], content: [root.scrollWidth,root.scrollHeight],
    offset: [scrollX,scrollY]
  };
})()"""


def verify(obs, package, revision, label):
    require(type(obs) is dict and set(obs) == {
        "document", "epoch", "ready", "clean", "icon", "status", "live", "nodes", "controls",
        "focus", "ring", "boxes", "size", "content", "offset",
    })
    require(obs["ready"] is True and obs["clean"] is True)
    require(obs["document"] == EXTENSION + POPUPS[package])
    require(type(obs["epoch"]) in (int, float) and math.isfinite(obs["epoch"]) and obs["epoch"] > 0)
    require(obs["live"] == ["status", "polite"])
    changed = revision == "changed"
    require(obs["icon"] == ([[EXTENSION + "icons/kareero-32.png", 32, 32]] if changed else []))
    nodes = expected_nodes(package, revision, label, obs["status"])
    require(nodes == obs["nodes"] and next(row[2] for row in nodes if row[1] == "status") == obs["status"])
    visible = [node for node in nodes if node[3]]
    controls = []
    for tag, name, _, _ in visible:
        if tag != "button":
            continue
        enabled = (not changed or name == "stop" or (name == "allow-origin" and label == "offered")
                   or label in ("initial", "ended"))
        controls.append([name, 0 if enabled else -1, False, str(not enabled).lower() if changed else None])
    require(obs["controls"] == controls)
    width, height = obs["size"]
    require(type(width) is int and type(height) is int and 180 <= width <= 800 and 80 <= height <= 600)
    require(len(obs["boxes"]) == len(visible))
    require(all(type(n) in (float, int) and math.isfinite(n) and abs(n) <= 2400
                for n in [*obs["offset"], *obs["content"], *(v for box in obs["boxes"] for v in box)]))
    require(len(obs["content"]) == len(obs["offset"]) == 2)
    require(0 < obs["content"][0] <= 900 and 0 < obs["content"][1] <= 1800)
    focus, focused = obs["focus"], None
    if label in ("initial", "offered"):
        require(focus == ("approved-read" if label == "initial" else "allow-origin"))
    for row, box in zip(visible, obs["boxes"]):
        x, y, w, h = box
        require(w >= 0 and h >= 0 and (row[2] == "" or (w > 0 and h > 0)))
        if row[1] == focus and row[0] == "button":
            focused = (x, y, w, h)
    require(focused is not None or not focus)
    require(isinstance(obs["ring"], bool))
    if focused:
        x, y, w, h = focused
        require(x < width and x+w > 0 and y < height and y+h > 0)
    return {
        "width": width, "height": height, "focus": focus, "ring": obs["ring"],
        "focusInside": bool(focused and x >= 0 and y >= 0 and x+w <= width and y+h <= height),
        "horizontalOverflow": obs["content"][0] > width,
        "verticalOverflow": obs["content"][1] > height,
    }


class Capture:
    def __init__(self, package, revision, folder):
        require(package in POPUPS and revision in ("original", "changed"))
        self.package, self.revision = package, revision
        self.folder = Path(folder)
        self.frames = {}
        self.epoch = None

    def __call__(self, label, evaluate, screenshot):
        previous = list(self.frames)
        require(label in FRAMES and label not in previous)
        require((label == "initial" and not previous)
                or (label == "offered" and previous == ["initial"])
                or (label in ("dismissed", "reopened") and previous[-1:] in (["offered"], ["dismissed"]))
                or (label == "ended" and previous[-1:] in (["dismissed"], ["reopened"])))
        ready = time.monotonic() + 2.5
        while True:
            try:
                first = evaluate(READ)
                geometry = verify(first, self.package, self.revision, label)
                time.sleep(0.10)
                if first == evaluate(READ):
                    break
            except (TypeError, KeyError, ValueError, StopIteration):
                pass
            require(time.monotonic() < ready)
            time.sleep(0.06)
        if self.epoch is not None:
            require((self.epoch != first["epoch"]) == (label == "reopened"))
        png = screenshot()
        require(evaluate(READ) == first)
        safe = pixels.sanitize(png, geometry["width"], geometry["height"])
        with (self.folder / (label + ".png")).open("xb") as target:
            target.write(safe)
        self.frames[label] = {**geometry, "sha256": sha256(safe).hexdigest()}
        self.epoch = first["epoch"]
