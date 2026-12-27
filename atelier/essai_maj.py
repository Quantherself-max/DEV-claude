"""Répète la mise à jour comme sur le PC : python3 atelier/essai_maj.py <ancien commit> [nouveau commit]
Un faux GitHub sert le nouveau commit (HEAD par défaut) à une copie de l'ancien, lancée comme par le lanceur. Environ deux minutes : la première
vérification part 90 secondes après le démarrage. Vérifie que la nouvelle version s'installe seule, démarre, et que tous les fichiers sont ceux du dépôt.
À faire avant chaque publication : c'est cette étape qui touche le PC de l'utilisateur. Le nouveau commit doit être fait (en local suffit)."""
from __future__ import annotations
import base64
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

REPO = Path(__file__).resolve().parent.parent
BASE = "/repos/Quantherself-max/DEV-claude"


def git(*a) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, check=True).stdout


def version(sha: str) -> str:
    return re.search(r'^VERSION = "([\d.]+)"', git("show", f"{sha}:terminal/server.py").decode(), re.M).group(1)


OLD = git("rev-parse", sys.argv[1]).decode().strip()
NEW = git("rev-parse", sys.argv[2] if len(sys.argv) > 2 else "HEAD").decode().strip()


class GitHub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code: int, body: bytes, **h) -> None:
        self.send_response(code)
        for k, v in {"Content-Length": str(len(body)), **h}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith("/zip/"):
            return self.out(200, git("archive", "--format=zip", f"--prefix=DEV-claude-{NEW[:7]}/", NEW))
        if u.path == BASE + "/branches":
            return self.out(200, json.dumps([{"name": "essai", "commit": {"sha": NEW}}]).encode())
        if u.path.startswith(BASE + "/commits/"):
            sha = OLD if u.path.endswith(OLD) else NEW
            return self.out(200, json.dumps({"sha": sha, "commit": {"committer": {"date": git("show", "-s", "--format=%cI", sha).decode().strip()}, "message": "essai"}}).encode())
        if u.path.startswith(BASE + "/contents/"):
            ref = parse_qs(u.query).get("ref", [NEW])[0]
            return self.out(200, json.dumps({"encoding": "base64", "content": base64.encodebytes(git("show", f"{ref}:{unquote(u.path.split('/contents/')[1])}")).decode()}).encode())
        if u.path.startswith(BASE + "/zipball/"):
            return self.out(302, b"", Location=f"http://127.0.0.1:{self.server.server_port}/zip/{NEW}")
        self.out(404, b"{}")


def main() -> int:
    pc = Path(tempfile.mkdtemp(prefix="essai_maj_"))
    with tarfile.open(fileobj=io.BytesIO(git("archive", OLD, "terminal"))) as t:
        t.extractall(pc)
    root = pc / "terminal"
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    (root / ".update").mkdir()
    date = git("show", "-s", "--format=%cI", OLD).decode().strip()
    (root / ".update" / "state.json").write_text(json.dumps({"sha": OLD, "branch": "essai", "date": date, "message": "avant", "installedAt": time.time() - 9e4, "files": files, "pendingVerify": False}))
    (root / ".env").write_text("TERMINAL_SYMBOLS=BTCUSDT,SOLUSDT\nTERMINAL_UPDATE_MINUTES=30\n")
    (root / "data_local").mkdir()
    (root / "data_local" / "temoin.txt").write_text("à garder")
    hub = ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
    threading.Thread(target=hub.serve_forever, daemon=True).start()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "LIQ_TEST_DOUBLES": "1", "TERMINAL_UPDATE_API": f"http://127.0.0.1:{hub.server_port}", "TERMINAL_LIVE_WS": "0", "TERMINAL_HYPER": "0", "TERMINAL_NEWS": "0",
           "LIQ_NO_BROWSER": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    log = open(pc / "terminal.log", "w")
    p = subprocess.Popen([sys.executable, "run.py", "--no-browser", "--source", "simulated", "--port", str(port)], cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    print(f"V{version(OLD)} -> V{version(NEW)} dans {pc}", flush=True)
    t0, ok = time.time(), False
    try:
        while time.time() - t0 < 240 and p.poll() is None and not ok:
            time.sleep(3)
            try:
                st = json.loads((root / ".update" / "state.json").read_text(encoding="utf-8"))
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/health", timeout=5).read()
                ok = st.get("sha") == NEW and not st.get("pendingVerify")
            except (OSError, ValueError):
                pass
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)                                  # le superviseur et le terminal qu'il a lancé
        except OSError:
            pass
        p.wait()
    names = [n for n in git("ls-tree", "-r", "--name-only", "-z", NEW, "terminal").decode().split("\0") if n]
    bad = [n for n in names if not (pc / n).is_file() or (pc / n).read_bytes() != git("show", f"{NEW}:{n}")]
    kept = (root / "data_local" / "temoin.txt").exists() and "TERMINAL_UPDATE_MINUTES=30" in (root / ".env").read_text(encoding="utf-8")
    trace = "Traceback" in (pc / "terminal.log").read_text(encoding="utf-8", errors="replace")
    print(f"installée et démarrée seule : {'oui' if ok else 'NON'} ({time.time() - t0:.0f} s) ; {len(names)} fichiers comparés, {len(bad)} différents {bad[:5] or ''}; "
          f"données et réglages gardés : {'oui' if kept else 'NON'} ; erreur dans le journal : {'OUI' if trace else 'non'}")
    return 0 if ok and not bad and kept and not trace else 1


if __name__ == "__main__":
    sys.exit(main())
