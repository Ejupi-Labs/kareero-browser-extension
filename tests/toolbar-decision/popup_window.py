"""A disposable WebKit window. The host provides an offline X11 and D-Bus session."""
import contextlib
import http.server
import json
from pathlib import Path
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, GLib, Gtk, WebKit2

from toolbar_review import Refusal, require


HERE = Path(__file__).parent
FILES = ("popup.html", "popup.css", "icons/kareero-32.png", "popup.mjs", "listing.mjs",
         "listing-delivery-client.mjs", "firefox-transfer-permission.mjs")
MIME = {".html": "text/html", ".css": "text/css", ".png": "image/png", ".mjs": "text/javascript"}


def pump(seconds):
    end = time.monotonic() + seconds
    loop = GLib.MainContext.default()
    while time.monotonic() < end:
        if not loop.iteration(False):
            time.sleep(.005)


def wait(check, reason, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        pump(.04)
    raise Refusal(reason)


def x(*args):
    return subprocess.check_output(("xdotool", *args), timeout=3, text=True,
                                   stderr=subprocess.DEVNULL).strip()


@contextlib.contextmanager
def serve(members):
    allowed = {"/" + name: members[name] for name in FILES if name in members}
    seen = set()
    refused = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if (self.path not in allowed or self.headers.get("Host") != origin or
                    self.client_address[0] != "127.0.0.1" or self.path in seen):
                refused.set()
                self.send_error(404)
                return
            seen.add(self.path)
            content = allowed[self.path]
            self.send_response(200)
            self.send_header("Content-Type", MIME[Path(self.path).suffix])
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

        def send_error(self, *args, **kwargs):
            refused.set()
            return super().send_error(*args, **kwargs)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        origin = f"127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, args=(.03,), daemon=True)
        thread.start()
        try:
            yield f"http://{origin}/popup.html", refused
            require(seen == set(allowed) and not refused.is_set(), "package-resources")
        finally:
            server.shutdown()
            thread.join(2)
            require(not thread.is_alive(), "loopback-shutdown")


def inject(members, layout, job):
    fixture = dict(profile=layout.profile, title=job.title, jobId=job.job_id, url=job.url,
                   manifest=json.loads(members["manifest.json"]))
    source = members["listing.mjs"].decode()
    declaration = "function extractListing("
    require(source.count("export " + declaration) == 1, "extractor-source")
    body = declaration + source.split("export " + declaration)[1]
    boundary = (HERE / "browser-boundary.js").read_text()
    require(boundary.count("__TOOLBAR_FIXTURE__") == boundary.count("__EXTRACT_LISTING__") == 1,
            "browser-fixture")
    return boundary.replace("__EXTRACT_LISTING__", body).replace("__TOOLBAR_FIXTURE__", json.dumps(fixture))


class Popup:
    def __init__(self, members, layout, job, url, refused):
        self.layout, self.url, self.refused = layout, url, refused
        self.measurement = (HERE / "measure-popup.js").read_text().strip()
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", layout.dark)
        context = WebKit2.WebContext.new_ephemeral()
        context.set_sandbox_enabled(True)
        require(context.get_sandbox_enabled() and context.is_ephemeral(), "webkit-session")
        manager = WebKit2.UserContentManager()
        manager.add_script(WebKit2.UserScript.new(inject(members, layout, job),
                           WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START,
                           None, None))
        self.view = WebKit2.WebView(web_context=context, user_content_manager=manager)
        self.view.get_settings().set_zoom_text_only(True)
        self.view.get_settings().set_enable_page_cache(False)
        self.view.connect("create", self.reject)
        self.view.connect("permission-request", self.reject)
        self.view.connect("web-process-terminated", self.reject)
        self.view.connect("load-failed", self.reject)
        self.view.connect("notify::uri", self.navigation)
        self.view.connect("resource-load-started", self.resource)
        self.loaded = False
        self.view.connect("load-changed", self.loaded_once)
        self.window = Gtk.Window(title="Kareero synthetic toolbar")
        self.window.set_decorated(False)
        self.window.set_default_size(layout.width, layout.height)
        self.window.add(self.view)

    def reject(self, *_):
        self.refused.set()

    def navigation(self, view, *_):
        if view.get_uri() != self.url:
            self.reject()

    def loaded_once(self, _view, event):
        if event == WebKit2.LoadEvent.STARTED and self.loaded:
            self.reject()
        if event == WebKit2.LoadEvent.FINISHED:
            self.loaded = True

    def resource(self, _view, _resource, request):
        if request.get_uri() not in {self.url.removesuffix("popup.html") + name for name in FILES}:
            self.reject()

    def open(self):
        self.window.show_all()
        self.view.grab_focus()
        pump(.15)
        self.wid = x("search", "--onlyvisible", "--name", "^Kareero synthetic toolbar$")
        require(self.wid.isdigit(), "ambiguous-window")
        x("windowfocus", "--sync", self.wid)
        wait(self.view.has_focus, "focus-start")
        self.view.load_uri(self.url)
        wait(lambda: self.loaded or self.refused.is_set(), "load-package")
        self.owner()
        wait(lambda: self.evaluate("typeof toolbarProbe === 'function' && toolbarProbe().ready"),
             "startup-boundary")
        pump(.16)

    def owner(self):
        require(not self.refused.is_set() and self.view.get_uri() == self.url, "browser-isolation")
        require(self.view.has_focus() and x("getwindowfocus") == self.wid and
                x("search", "--onlyvisible", "--name", "^Kareero synthetic toolbar$") == self.wid and
                tuple(self.window.get_size()) == (self.layout.width, self.layout.height), "native-window")

    def evaluate(self, expression):
        answer = []

        def result(view, task, *_):
            try:
                encoded = view.evaluate_javascript_finish(task).to_string()
                answer.append(json.loads(encoded) if len(encoded) < 8192 else None)
            except Exception:
                answer.append(None)

        self.view.evaluate_javascript("JSON.stringify(" + expression + ")", -1, None, None, None, result, None)
        wait(lambda: answer, "measure-timeout")
        require(answer[0] is not None, "measure-document")
        return answer[0]

    def snapshot(self):
        self.owner()
        return self.evaluate(self.measurement)

    def key(self, key):
        require(key in ("Tab", "Return", "Page_Down"), "unexpected-key")
        self.owner()
        x("key", "--delay", "45", key)
        pump(.26 if key == "Page_Down" else .18)
        self.owner()

    def capture(self, path, expected):
        self.owner()
        require(not path.exists(), "frame-exists")
        pixels = Gdk.pixbuf_get_from_window(self.window.get_window(), 0, 0,
                                            self.layout.width, self.layout.height)
        require(pixels and pixels.savev(str(path), "png", [], []), "window-image")
        def original_measurements(state):
            return {key: ({name: None if line is None else {
                        field: line[field] for field in ("count", "contained", "inView")
                    } for name, line in value.items()} if key == "decisionLines" else value)
                    for key, value in state.items() if key != "decisionGeometry"}

        require(original_measurements(self.snapshot()) == original_measurements(expected), "unstable-frame")

    def close(self):
        self.window.destroy()
        pump(.10)
        probe = subprocess.run(("xdotool", "search", "--onlyvisible", "--name", "^Kareero synthetic toolbar$"),
                               timeout=3, capture_output=True)
        require(probe.returncode == 1 and not probe.stdout, "popup-retirement")
