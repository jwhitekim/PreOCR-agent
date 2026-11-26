"""Local OCR-ACI HTTP server for one photo task (design 9 「실행 구조」).

    .venv/bin/python -m preocragent.aci.server --task-dir <task> --engine easyocr \
        --signals config/judgment/easyocr.yaml --config config/aci/default.yaml \
        --port-file <photo_dir>/aci_port [--attempts-out <photo_dir>/attempts.jsonl]

The server reads only `<task>/lines/`, loads one OCR engine, evaluates
attempt 0 (no preprocessing), binds a free port on 127.0.0.1 and only then
writes the port number to --port-file (atomically), so the file doubles as a
readiness signal. Requests are served one at a time.

Endpoints (POST, JSON body): /view_photo, /try_plan ({"plan": ...}),
/get_history, /submit, and /run_record (read by the runner after the episode, not an
agent tool). The response body is the tool's JSON. Internal errors
return HTTP 500 with {"error": "internal", "message": ...}.

attempts.jsonl hand-over: every attempt (attempt 0, evaluated plans and
rejected plans) is appended and flushed as it happens to --attempts-out,
which defaults to `attempts.jsonl` next to the port file, i.e.
`<photo_dir>/attempts.jsonl`. That directory is outside the agent sandbox.
The file is complete when the server exits (SIGTERM/SIGINT close it cleanly).
`submit` writes `<task>/submission.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import cv2

from ..agent import signals as sig
from .session import AciConfig, PhotoSession, jsonl_writer

ROUTES = ("view_photo", "try_plan", "get_history", "submit", "run_record")  # run_record: runner only
MAX_BODY = 1 << 20


def load_task_lines(task_dir: str | Path) -> tuple[list[str], list]:
    """Line IDs (sorted file names) and BGR images from <task>/lines/."""
    lines_dir = Path(task_dir) / "lines"
    names = sorted(p.name for p in lines_dir.iterdir() if p.is_file())
    if not names:
        raise SystemExit(f"no line images in {lines_dir}")
    images = []
    for n in names:
        img = cv2.imread(str(lines_dir / n))
        if img is None:
            raise SystemExit(f"cannot read line image {lines_dir / n}")
        images.append(img)
    return names, images


def photo_id_of(line_ids: list[str]) -> str:
    ids = {lid.split(".jpg_rec_")[0] for lid in line_ids}
    if len(ids) != 1:
        raise SystemExit(f"task lines come from {len(ids)} photos; one task must be one photo")
    return ids.pop()


class _Handler(BaseHTTPRequestHandler):
    session: PhotoSession  # set on the subclass made by make_server
    # HTTP/1.0: one request per connection, so a client cannot hold the single-threaded server.

    def log_message(self, format, *args):  # noqa: A002 - silence per-request logs
        pass

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._send(405, {"error": "method_not_allowed", "message": "use POST"})

    def do_POST(self):  # noqa: N802
        name = self.path.strip("/").split("?")[0]
        if name not in ROUTES:
            self._send(404, {"error": "not_found", "message": f"unknown endpoint /{name}"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._send(413, {"error": "bad_request", "message": "request body too large"})
                return
            raw = self.rfile.read(n) if n else b""
            try:
                body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                self._send(400, {"error": "bad_request", "message": f"body is not JSON: {e}"})
                return
            if name == "try_plan":
                plan = body.get("plan") if isinstance(body, dict) else None
                result = self.session.try_plan(plan)  # other body keys are ignored on purpose
            else:
                result = getattr(self.session, name)()
            self._send(200, result)
        except Exception as e:  # noqa: BLE001 - report as tool output, keep serving
            traceback.print_exc(file=sys.stderr)
            self._send(500, {"error": "internal", "message": f"{type(e).__name__}: {e}"})


def make_server(session: PhotoSession, host: str = "127.0.0.1", port: int = 0) -> HTTPServer:
    handler = type("AciHandler", (_Handler,), {"session": session})
    return HTTPServer((host, port), handler)


def write_port_file(path: str | Path, port: int) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(str(port), "utf-8")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m preocragent.aci.server", description=__doc__.split("\n\n")[0])
    ap.add_argument("--task-dir", required=True)
    ap.add_argument("--engine", default="easyocr")
    ap.add_argument("--signals", required=True, help="judgement signal config, e.g. config/judgment/easyocr.yaml")
    ap.add_argument("--config", required=True, help="ACI config, e.g. config/aci/default.yaml")
    ap.add_argument("--port-file", required=True)
    ap.add_argument("--attempts-out", default=None,
                    help="attempts.jsonl path (default: attempts.jsonl next to --port-file)")
    args = ap.parse_args(argv)

    from ..environment.engines import make_engine

    task_dir = Path(args.task_dir)
    line_ids, images = load_task_lines(task_dir)
    photo_id = photo_id_of(line_ids)
    cfg = AciConfig.load(args.config)
    score_cfg = sig.ScoreConfig.load(args.signals)
    attempts_out = Path(args.attempts_out) if args.attempts_out else Path(args.port_file).parent / "attempts.jsonl"
    attempts_out.parent.mkdir(parents=True, exist_ok=True)
    write, close = jsonl_writer(attempts_out)
    try:
        engine = make_engine(args.engine)
        session = PhotoSession(line_ids, images, engine, score_cfg, cfg, photo_id=photo_id,
                               submission_path=task_dir / "submission.json", on_record=write)
        server = make_server(session)

        def _stop(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, _stop)
        write_port_file(args.port_file, server.server_address[1])
        print(f"aci server photo={photo_id} lines={len(line_ids)} port={server.server_address[1]}",
              file=sys.stderr, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    finally:
        close()


if __name__ == "__main__":
    main()
