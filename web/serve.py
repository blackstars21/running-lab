"""Opens the Running Lab page in the browser. Only this computer can reach it. Close the window to stop.

With a filled-in secrets file (see real.py) it shows your real data; without one, made-up data.
  --sample     made-up data, whatever the secrets file says
  --read-only  real data, and nothing is ever sent to GitHub
"""
import json
import socket
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

PORT = 8765
WEB = Path(__file__).resolve().parent
FILES = "/sample/ian/"  # where the page asks for data; with real data these come from real.py
MAX_BODY = 200 * 1024 * 1024


class Quiet(SimpleHTTPRequestHandler):
    def __init__(self, *args, data=None, port=PORT, **kwargs):
        self.data, self.port = data, port
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, *args):
        pass

    def our_address(self) -> bool:
        # another website can't point its own name at this computer and read the data
        return self.headers.get("Host") in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def answer(self, status: int, body: bytes, kind: str, headers: dict = {}, head: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def real(self, head: bool) -> bool:
        """Answers requests for real data. False: an ordinary page file."""
        path = unquote(urlsplit(self.path).path)
        if self.data is None:
            return False
        if path == "/mode.js":
            state = json.dumps(self.data.state()).replace("<", "\\u003c")
            self.answer(200, f"window.REAL = {state};\n".encode(), "text/javascript", head=head)
        elif path.startswith(FILES):
            name = path[len(FILES):]
            body = self.data.file(name)
            if body is None:  # never fall back to the made-up files
                self.answer(404, b"", "text/plain", head=head)
            else:
                extra = {"X-Version": self.data.history_version()} if name == "history.db" else {}
                self.answer(200, body, "application/octet-stream", extra, head=head)
        elif path.startswith("/sample/"):
            self.answer(404, b"", "text/plain", head=head)
        else:
            return False
        return True

    def do_GET(self):
        if not self.our_address():
            return self.send_error(403)
        if not self.real(False):
            super().do_GET()

    def do_HEAD(self):
        if not self.our_address():
            return self.send_error(403)
        if not self.real(True):
            super().do_HEAD()

    def do_POST(self):
        from real import Refused
        path = urlsplit(self.path).path
        if not self.our_address() or self.data is None or not path.startswith("/api/save/"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise Refused(413, "Too big to save.")
            raw = self.rfile.read(length)
            self.data.check_passcode(self.headers.get("X-Passcode"))
            status, out = 200, self.data.save(path.rsplit("/", 1)[1], json.loads(raw))
        except Refused as exc:
            status, out = exc.status, {"message": str(exc)}
        except Exception as exc:  # the page must always get an answer
            status, out = 500, {"message": f"Not saved: {type(exc).__name__}."}
        self.answer(status, json.dumps(out).encode(), "application/json")


def main(argv: list[str]) -> None:
    address = f"http://127.0.0.1:{PORT}/#today"
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:  # already running in another window
            webbrowser.open(address)
            return
    data = None
    if "--sample" not in argv:
        import real
        if "--read-only" in argv:
            real.only_reading()
        config = real.settings()
        if config["GITHUB_TOKEN"]:
            print("Reading your data from GitHub...")
            data = real.Data(config)
        else:
            print(f"No token in {real.SECRETS}, so this shows made-up data.")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), partial(Quiet, data=data))
    if "--no-browser" not in argv:
        webbrowser.open(address)
    print(f"Running Lab is open at {address}\nKeep this window open while you use it. Close it to stop.")
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
