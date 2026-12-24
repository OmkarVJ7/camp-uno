"""Command Centre: opens the dashboard in its own window.

Serves the web folder on a fixed local port (so the page's saved settings survive
restarts). The page opens instantly from the last saved snapshot while fresh data
is gathered in the background; Refresh gathers it on the spot.
Everything the app stores stays under D:\\command-centre\\data.
On opening it also updates itself to the latest approved version on GitHub (see updater.py).
"""
import json
import threading
import time
import urllib.parse
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import webview

import clientdesk
import collectors
import hr
import leads
import promises
import updater

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DATA = ROOT.parent / "data"
SNAPSHOT = DATA / "cache" / "snapshot.json"
PORT = 47821
BACKGROUND_MINUTES = 15   # how often fresh data is gathered while the app is open


class Snapshot:
    """The latest gathered data, shared by every page load. `version` goes up with each refresh."""

    def __init__(self):
        self.lock = threading.Lock()
        self.refreshing = threading.Lock()   # one gathering round at a time (background or Refresh button)
        self.ready = threading.Event()
        self.data, self.version = None, 0
        if SNAPSHOT.exists():
            try:
                self.data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
                self.data["META"]["version"] = 0   # from disk: fresher data is on its way
                self.ready.set()
            except ValueError:
                pass

    def refresh(self, source=None):
        """Gather everything, or just one connection (its ↻ button in the nav)."""
        # If a round is already running, wait for it rather than gathering twice at once;
        # the caller then gets that round's (fresh) result.
        with self.refreshing:
            with self.lock:
                base = self.data
            data = collectors.refresh_source(base, source) if source and base else collectors.collect()
            with self.lock:
                self.version += 1
                data["META"]["version"] = self.version
                self.data = data
            self.ready.set()
            collectors.write_atomic(SNAPSHOT, json.dumps(data, ensure_ascii=False))

    def current(self):
        """The latest data, or a complete empty set if nothing could be gathered yet."""
        self.ready.wait(timeout=30)
        with self.lock:
            data = self.data or collectors.empty("Still gathering the first data. Press Refresh in a moment.")
            return data, self.version


snapshot = Snapshot()


def keep_fresh():
    while True:
        try:
            snapshot.refresh()
        except Exception:
            pass  # a failed round leaves the last good data in place; the next round tries again
        time.sleep(BACKGROUND_MINUTES * 60)


class Handler(SimpleHTTPRequestHandler):
    def allowed(self):
        """Answer only the app's own page. A website open in another browser could otherwise read
        data.js or post to the API (it would send a different Sec-Fetch-Site), and a DNS trick
        would arrive with a different Host."""
        host_ok = self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
        return host_ok and self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")

    def send_body(self, status, body, content_type):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if not self.allowed():
            self.send_error(403)
            return
        path = self.path.split("?")[0]
        if path == "/data.js":
            data = snapshot.current()[0]
            body = "// Latest snapshot; the app refreshes it in the background.\n" + "".join(
                f"const {name} = {json.dumps(value, ensure_ascii=False)};\n" for name, value in data.items()
            )
            self.send_body(200, body, "text/javascript; charset=utf-8")
            return
        if path == "/api/version":
            _, version = snapshot.current()
            self.send_body(200, json.dumps({"version": version, "update": updater.update.current()}), "application/json")
            return
        if path == "/api/feedback":
            notes = collectors.read_feedback()
            self.send_body(200, json.dumps({"count": len(notes), "notes": notes}, ensure_ascii=False), "application/json")
            return
        if path == "/api/locker":
            self.send_body(200, json.dumps({"entries": collectors.read_locker()}, ensure_ascii=False), "application/json")
            return
        if path == "/api/hr":
            self.send_body(200, json.dumps(hr.desk(), ensure_ascii=False), "application/json")
            return
        if path in ("/api/desk", "/api/desk/ticket", "/api/leads", "/api/leads/one", "/api/promises"):
            # The agents' desks: open tickets, due leads (or one in full), and the promise list. Reading only.
            try:
                one = urllib.parse.parse_qs(self.path.partition("?")[2]).get("id", [""])[0]
                if path == "/api/desk":
                    result = {"tickets": clientdesk.tickets()}
                elif path == "/api/promises":
                    result = promises.for_page()
                elif path == "/api/leads":
                    result = {"leads": leads.due_leads()}
                else:
                    result = clientdesk.ticket(one) if path == "/api/desk/ticket" else leads.lead(one)
                self.send_body(200, json.dumps(result, ensure_ascii=False), "application/json")
            except ValueError:
                self.send_body(400, "{}", "application/json")
            except Exception:   # offline, or Helpdesk refused
                self.send_body(502, "{}", "application/json")
            return
        super().do_GET()

    def do_POST(self):
        # A JSON body can't be sent cross-site without the browser asking first, which we never answer.
        if not self.allowed() or not self.headers.get("Content-Type", "").startswith("application/json"):
            self.send_error(403)
            return
        if self.path == "/api/refresh":
            # Refresh button: gather everything now (or one connection), then the page reloads.
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                snapshot.refresh(body.get("source") if isinstance(body, dict) else None)
                self.send_response(204)
            except Exception:
                self.send_response(500)
            self.end_headers()
            return
        if self.path in ("/api/feedback", "/api/feedback/delete"):
            # Notes from the test run, kept in data\feedback.md: add one, or delete one.
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path == "/api/feedback":
                    collectors.add_feedback(body.get("text", ""))
                else:
                    collectors.delete_feedback(int(body["line"]), body["text"])
                notes = collectors.read_feedback()
                self.send_body(200, json.dumps({"count": len(notes), "notes": notes}, ensure_ascii=False), "application/json")
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError):
                self.send_response(400)
                self.end_headers()
            return
        if self.path in ("/api/locker", "/api/locker/update", "/api/locker/delete"):
            # Locker room notepad, kept in data\locker.json: add, change or delete an entry.
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path == "/api/locker":
                    collectors.add_locker(body)
                elif self.path == "/api/locker/update":
                    collectors.update_locker(str(body["id"]), body)
                else:
                    collectors.delete_locker(str(body["id"]))
                self.send_body(200, json.dumps({"entries": collectors.read_locker()}, ensure_ascii=False), "application/json")
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError):
                self.send_response(400)
                self.end_headers()
            return
        if self.path == "/api/promises/decide":
            # Omkar's choice on one promise; it changes only data\promises.json.
            if self.headers.get("Sec-Fetch-Site") != "same-origin":
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                promises.decide(body["id"], body["action"], body.get("due"))
                self.send_body(200, "{}", "application/json")
            except (ValueError, TypeError, KeyError, AttributeError, OSError):
                self.send_body(400, "{}", "application/json")
            return
        if self.path == "/api/agent/open":
            # Brings up an agent's chat in the Claude app; only the app's own page may ask.
            if self.headers.get("Sec-Fetch-Site") != "same-origin":
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                clientdesk.open_chat(body["agent"])
                self.send_body(200, "{}", "application/json")
            except (ValueError, TypeError, KeyError, OSError):
                self.send_body(409, "{}", "application/json")
            return
        if self.path in ("/api/hr/attendance", "/api/hr/skip", "/api/hr/hide", "/api/hr/leave"):
            # The HR desk: the only requests that change anything in Frappe, so only the app's own page may send them.
            if self.headers.get("Sec-Fetch-Site") != "same-origin":
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path == "/api/hr/attendance":
                    result = hr.mark_attendance(body["dates"], body["status"])
                elif self.path == "/api/hr/skip":
                    result = hr.skip_days(body["dates"])
                elif self.path == "/api/hr/hide":
                    result = hr.hide_leave(body["name"], body["modified"], bool(body["hide"]))
                else:
                    result = hr.decide_leave(body["name"], body["action"], body["modified"])
                self.send_body(200, json.dumps(result, ensure_ascii=False), "application/json")
            except hr.Refused as e:
                self.send_body(409, json.dumps({"error": str(e)}, ensure_ascii=False), "application/json")
            except (ValueError, TypeError, KeyError, AttributeError):
                self.send_body(400, json.dumps({"error": "That request didn't make sense to the app"}), "application/json")
            except Exception:   # offline, or Frappe down, before anything was sent
                self.send_body(502, json.dumps({"error": "Couldn't reach Frappe, so nothing was changed"}), "application/json")
            return
        # The other thing the page may write: Omkar's own list, to data\my-list.md.
        if self.path != "/api/my-list":
            self.send_error(404)
            return
        try:
            items = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
            collectors.write_my_list(items)
            self.send_response(204)
        except (ValueError, TypeError, AttributeError, OSError):
            self.send_response(400)
        self.end_headers()

    def end_headers(self):
        # Always serve the latest files; no stale copies after an update.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


def already_running():
    """True if the port is held by another Command Centre (it answers /api/version), not some other program."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/version", timeout=2) as r:
            return "version" in json.loads(r.read())
    except (OSError, ValueError):
        return False


ICON = ROOT / "command-centre.ico"   # BMP-format frames: the window code can't read PNG ones


PORT_TAKEN = f"""<body style="font-family:Segoe UI,sans-serif;padding:40px;color:#272B2A;background:#FCFFFE">
<h2>Command Centre can't start</h2>
<p>Another program on this PC is using port {PORT}, which the Command Centre needs.</p>
<p>Close that program (or restart the PC) and open the Command Centre again.</p></body>"""


def own_taskbar_identity():
    """Without this, Windows files the window under Python in the taskbar and shows Python's icon.
    Giving the process its own app ID makes the taskbar use the window's (Spring Money) icon."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SpringMoney.CampUno")
    except Exception:
        pass


def main():
    own_taskbar_identity()
    DATA.mkdir(exist_ok=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), partial(Handler, directory=str(WEB)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=keep_fresh, daemon=True).start()
        updater.start()   # move to the latest approved version on GitHub, in the background
    except OSError:
        # Port taken. If it's another Command Centre window, share its server; otherwise say so plainly.
        if not already_running():
            webview.create_window("Camp Uno", html=PORT_TAKEN, width=640, height=320)
            webview.start()
            return
    webview.create_window(
        "Camp Uno",
        f"http://127.0.0.1:{PORT}/",
        width=1440,
        height=900,
        min_size=(1024, 700),
        maximized=True,
        background_color="#FCFFFE",
    )
    # The icon is given at start, so the window is created with it and the taskbar never shows Python's.
    webview.start(private_mode=False, storage_path=str(DATA / "webview"), icon=str(ICON))


if __name__ == "__main__":
    main()
