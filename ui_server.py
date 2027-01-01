"""Lightweight local server for the Sunlit Tactile News Crossword UI."""
from __future__ import annotations

import json
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUTS = ROOT / "outputs"


def _load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _collect_payload() -> dict:
    puzzles = []
    # Root submission puzzles (final-1.json .. final-3.json)
    for name in ("final-1.json", "final-2.json", "final-3.json"):
        fp = ROOT / name
        if fp.exists():
            data = _load_json(fp)
            if data:
                data["_filename"] = name
                data["_group"] = "final"
                puzzles.append(data)

    # Training rounds and baseline comparisons
    if OUTPUTS.exists():
        for fp in sorted(OUTPUTS.glob("puzzle_*.json")):
            data = _load_json(fp)
            if data:
                data["_filename"] = fp.name
                data["_group"] = "round" if fp.name.startswith("puzzle_round") else "baseline"
                puzzles.append(data)

    sample_fp = ROOT / "sample_puzzle.json"
    if sample_fp.exists():
        sample = _load_json(sample_fp)
        if sample:
            sample["_filename"] = "sample_puzzle.json"
            sample["_group"] = "sample"
            puzzles.append(sample)

    memory = _load_json(OUTPUTS / "agent_memory.json") if (OUTPUTS / "agent_memory.json").exists() else None

    order = {"final": 0, "round": 1, "baseline": 2, "sample": 3}
    puzzles.sort(key=lambda p: (order.get(p.get("_group", "sample"), 9), p.get("puzzle_id", "")))
    return {"puzzles": puzzles, "memory": memory}


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, obj: dict, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            html = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html)
            return
        if self.path == "/api/data":
            self._send_json(_collect_payload())
            return
        self.send_error(404)

    def do_POST(self) -> None:
        if self.path == "/api/run":
            proc = subprocess.run(
                [sys.executable, str(ROOT / "run.py")],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                self._send_json({"ok": False, "error": proc.stderr or proc.stdout}, status=500)
                return
            payload = _collect_payload()
            payload["ok"] = True
            self._send_json(payload)
            return
        self.send_error(404)

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"Serving Daily Press Crossword Studio at {url}  (Ctrl+C to stop)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
