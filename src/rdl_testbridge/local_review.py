"""Single-user loopback frontend for an explicitly selected, trusted test project."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
from threading import Lock

from .config import load
from .workspace import capture, replay


def serve(args, analyze):
    assets = args.assets.resolve(strict=True)
    if not all((assets / name).is_file() for name in ("index.html", "app.js", "worker.js", "runtime/pyodide.asm.wasm")):
        raise ValueError("--assets must be the extracted offline workbench folder.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.revision_env):
        raise ValueError("--revision-env must name the environment variable read by your test adapter.")
    if not (0 <= args.port <= 65535 and 1 <= args.timeout <= 1800):
        raise ValueError("Expected a valid port and a timeout between 1 and 1800 seconds.")
    filename = args.case.resolve(strict=True)
    lock, token = Lock(), secrets.token_urlsafe(32)

    def inspect():
        case = load(filename)
        report, vectors, _ = analyze(case, filename)
        return case, report, vectors

    class Handler(SimpleHTTPRequestHandler):
        def reply(self, status, body):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def local_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def list_directory(self, path):
            self.send_error(404)
            return None

        def do_GET(self):
            if not self.local_host():
                return self.send_error(403)
            if self.path == "/api/project":
                try:
                    case, report, _ = inspect()
                    return self.reply(200, {"token":token, "project":capture(case, report, args.observations)})
                except (ValueError, OSError, SyntaxError) as exc:
                    return self.reply(400, {"error":str(exc)})
            if not Path(self.translate_path(self.path)).resolve().is_relative_to(assets):
                return self.send_error(403)
            super().do_GET()

        def do_POST(self):
            if (not self.local_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                    or not secrets.compare_digest(self.headers.get("X-Review-Token", ""), token)):
                return self.send_error(403)
            if self.path != "/api/verify":
                return self.send_error(404)
            if not lock.acquire(blocking=False):
                return self.reply(409, {"error":"검증이 이미 실행 중입니다."})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2 * 1024 * 1024:
                    return self.reply(413, {"error":"실행 계획 크기가 올바르지 않습니다."})
                ticket = json.loads(self.rfile.read(length))
                runs = {}
                for rev in ("head", "base"):
                    case, report, vectors = inspect()
                    runs[rev] = replay(case, report, vectors, ticket, args.timeout,
                                       revision_env={args.revision_env:args.head_value if rev == "head" else args.base_value}, decision="run-approved")
                return self.reply(200, runs)
            except (ValueError, KeyError, TypeError, OSError, SyntaxError) as exc:
                return self.reply(400, {"error":str(exc)})
            finally:
                lock.release()

    with ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(assets))) as server:
        print(f"http://127.0.0.1:{server.server_port}/?local=1", flush=True)
        server.serve_forever()
