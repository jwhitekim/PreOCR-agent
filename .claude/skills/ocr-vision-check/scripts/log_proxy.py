"""W0 이미지 전달 검증용 기록 프록시 (표준 라이브러리만 사용).

프레임워크의 base_url을 이 프록시로 돌려 실제 LLM 요청 원문을 남긴다.
  /local/v1/...  -> http://127.0.0.1:11434/v1/...   (로컬 ollama, 키 없음)
  /gw/v1/...     -> $OPENAI_BASE_URL/...             (게이트웨이, 키는 프록시가 .env에서 붙임)

기록(jsonl, 한 줄에 요청 1건): 경로, 모델, 메시지별 이미지 항목 수와 base64 길이,
base64를 잘라낸 요청 본문, 응답 본문. 인증 헤더는 기록하지 않고, 기록 전체에서 게이트웨이 키 문자열을 가린다.
업스트림 연결 실패도 status 502와 오류 문구로 기록한다.

스트리밍(stream=true) 응답은 끝까지 받은 뒤 한 번에 전달한다. 원래 Content-Type(text/event-stream 등)은
유지하므로 클라이언트는 같은 형식을 받지만, 토큰 단위 지연은 사라진다. 응답 시간 측정에는 쓰지 않는다.

실행(저장소 안에서): python3 .claude/skills/ocr-vision-check/scripts/log_proxy.py --port 18101 --log trajectories/W0/vision_check/runs/smolagents.jsonl
"""
from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import threading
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
    """메시지마다 이미지 항목의 수와 base64 길이.

    Chat Completions의 messages[].content[] image_url과 Responses API의 input[].content[] input_image를 모두 센다.
    """
    found = []
    msgs = body.get("messages") or (body.get("input") if isinstance(body.get("input"), list) else [])
    for i, msg in enumerate(msgs):
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "image_url":
                iu = part.get("image_url")
                url = iu.get("url", "") if isinstance(iu, dict) else (iu or "")
            elif part.get("type") == "input_image":
                url = part.get("image_url") or ""
            else:
                continue
            head, _, data = url.partition(",")
            found.append({"message": i, "role": msg.get("role"), "type": part.get("type"),
                          "header": head[:40], "b64_len": len(data)})
    return found


def redact(obj):
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str) and obj.startswith("data:") and ";base64," in obj:
        return obj[:60] + f"...<{len(obj)} chars>"
    return obj


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """리디렉션을 따라가지 않는다. 따라가면 Authorization 헤더가 다른 호스트로 넘어갈 수 있다."""

    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)
LOG_LOCK = threading.Lock()


def make_handler(log_path: Path, env: dict[str, str]):
    secret = env.get("OPENAI_API_KEY", "")

    def scrub(text: str) -> str:
        return text.replace(secret, "<OPENAI_API_KEY>") if secret else text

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
            ctype = "application/json"
            rec = {"path": self.path}
            try:
                req = urllib.request.Request(url, data=raw, method=method, headers=headers)  # base URL 누락 시 ValueError
                with OPENER.open(req, timeout=600) as r:
                    status, resp = r.status, r.read()
                    ctype = r.headers.get("Content-Type", ctype)
            except urllib.error.HTTPError as e:
                status, resp = e.code, e.read()
                ctype = e.headers.get("Content-Type", ctype) if e.headers else ctype
            except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
                # 연결 실패·시간 초과·잘린 응답(IncompleteRead)·잘못된 upstream URL
                status = 502
                resp = json.dumps({"error": {"message": f"proxy upstream error: {e}"}}).encode()
                rec["upstream_error"] = str(e)
            rec["status"] = status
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
                # SSE 등 JSON이 아닌 응답. 모델 답이 끝부분에 있으므로 자르지 않는다.
                rec["response_text"] = resp.decode("utf-8", "replace")
            try:
                line = scrub(json.dumps(rec, ensure_ascii=False))
                with LOG_LOCK, log_path.open("a") as f:
                    f.write(line + "\n")
            except OSError as e:  # 기록 실패가 클라이언트 응답을 막지 않게 한다
                print(f"[log_proxy] log write failed: {e}", file=sys.stderr)
            self.send_response(status)
            self.send_header("Content-Type", ctype)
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
