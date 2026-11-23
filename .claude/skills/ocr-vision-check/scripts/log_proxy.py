"""W0 이미지 전달 검증용 기록 프록시 (표준 라이브러리만 사용).

프레임워크의 base_url을 이 프록시로 돌려 실제 LLM 요청 원문을 남긴다.
  /local/v1/...  -> http://127.0.0.1:11434/v1/...   (로컬 ollama, 키 없음)
  /gw/v1/...     -> $OPENAI_BASE_URL/...             (게이트웨이, 키는 프록시가 .env에서 붙임)

기록(jsonl, 한 줄에 요청 1건): 경로, 모델, 메시지별 이미지 항목 수와 base64 길이,
base64를 잘라낸 요청 본문, 응답 본문. 인증 헤더와 키는 기록하지 않는다.

실행(저장소 안에서): python3 .claude/skills/ocr-vision-check/scripts/log_proxy.py --port 18101 --log trajectories/W0/vision_check/runs/smolagents.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

def find_env() -> Path:
    """현재 디렉터리에서 위로 올라가며 저장소의 .env를 찾는다."""
    for d in [Path.cwd(), *Path.cwd().parents]:
        if (d / ".env").exists():
            return d / ".env"
    return Path.cwd() / ".env"


ENV = find_env()


def load_env() -> dict[str, str]:
    out = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            m = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)\s*$", line)
            if m:
                out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def image_items(body: dict) -> list[dict]:
    """메시지마다 이미지 항목(OpenAI image_url, data URL)의 수와 base64 길이."""
    found = []
    for i, msg in enumerate(body.get("messages") or []):
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, dict) and part.get("type") == "image_url":
                url = (part.get("image_url") or {}).get("url", "")
                head, _, data = url.partition(",")
                found.append({"message": i, "role": msg.get("role"), "header": head[:40], "b64_len": len(data)})
    return found


def redact(obj):
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str) and obj.startswith("data:") and ";base64," in obj:
        return obj[:60] + f"...<{len(obj)} chars>"
    return obj


def make_handler(log_path: Path, env: dict[str, str]):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # 콘솔 소음 제거
            pass

        def _upstream(self) -> tuple[str, dict[str, str]]:
            if self.path.startswith("/local/"):
                return "http://127.0.0.1:11434/" + self.path[len("/local/"):], {}
            if self.path.startswith("/gw/v1/"):
                base = env.get("OPENAI_BASE_URL", "").rstrip("/")
                return base + "/" + self.path[len("/gw/v1/"):], {"Authorization": f"Bearer {env.get('OPENAI_API_KEY', '')}"}
            raise ValueError(f"unknown route {self.path}")

        def _forward(self, method: str):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else None
            try:
                url, auth = self._upstream()
            except ValueError as e:
                self.send_error(404, str(e))
                return
            headers = {"Content-Type": "application/json", **auth}
            req = urllib.request.Request(url, data=raw, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=600) as r:
                    status, resp = r.status, r.read()
            except urllib.error.HTTPError as e:
                status, resp = e.code, e.read()
            rec = {"path": self.path, "status": status}
            if raw:
                try:
                    body = json.loads(raw)
                    rec.update(model=body.get("model"), stream=body.get("stream"),
                               images=image_items(body), request=redact(body))
                except json.JSONDecodeError:
                    rec["request_raw_len"] = len(raw)
            try:
                rec["response"] = json.loads(resp)
            except Exception:
                rec["response_text"] = resp[:4000].decode("utf-8", "replace")
            with log_path.open("a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def do_POST(self):
            self._forward("POST")

        def do_GET(self):
            self._forward("GET")

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    log = Path(a.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(log, load_env())).serve_forever()


if __name__ == "__main__":
    main()
