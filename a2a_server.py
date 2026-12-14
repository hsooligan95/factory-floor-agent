#!/usr/bin/env python3
"""Agent2Agent (A2A) endpoint for the Factory Floor Agent.

Serves the agent card for discovery and answers `message/send`
JSON-RPC calls by running the same LangGraph agent as
`run_agent.py` — same corpus, same groundedness check, same
abstention behaviour. Standard library only; no new dependencies.

Usage:
    python a2a_server.py [--host localhost] [--port 8000]

Discovery:
    GET  http://localhost:8000/.well-known/agent-card.json
Tasks:
    POST http://localhost:8000/   (JSON-RPC 2.0: message/send, tasks/get)
"""
import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from agent import run_agent  # noqa: E402

CARD_PATH = ROOT / ".well-known" / "agent-card.json"
TASKS: dict[str, dict] = {}


def load_card(base_url: str) -> dict:
    card = json.loads(CARD_PATH.read_text(encoding="utf-8"))
    card["url"] = base_url
    return card


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extract_text(message: dict) -> str:
    parts = message.get("parts") or []
    texts = [p.get("text", "") for p in parts
             if isinstance(p, dict) and p.get("kind") == "text"]
    return " ".join(t for t in texts if t).strip()


def handle_message_send(params: dict) -> dict:
    message = params.get("message")
    if not isinstance(message, dict):
        raise ValueError("params.message is required")
    question = _extract_text(message)
    if not question:
        raise ValueError("message contains no text part")
    result = run_agent(question)
    task = {
        "kind": "task",
        "id": str(uuid.uuid4()),
        "contextId": message.get("contextId") or str(uuid.uuid4()),
        "status": {"state": "completed", "timestamp": _now()},
        "artifacts": [{
            "artifactId": str(uuid.uuid4()),
            "name": "answer",
            "parts": [{"kind": "text", "text": result.get("answer", "")}],
        }],
        "history": [message],
    }
    TASKS[task["id"]] = task
    return task


def handle_tasks_get(params: dict) -> dict:
    task_id = params.get("id")
    if not task_id or task_id not in TASKS:
        raise KeyError(f"unknown task id: {task_id}")
    return TASKS[task_id]


METHODS = {"message/send": handle_message_send, "tasks/get": handle_tasks_get}


def rpc_error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


def dispatch(payload) -> dict:
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0" \
            or "method" not in payload:
        return rpc_error(payload.get("id") if isinstance(payload, dict)
                         else None, -32600, "Invalid Request")
    req_id = payload.get("id")
    handler = METHODS.get(payload["method"])
    if handler is None:
        return rpc_error(req_id, -32601,
                         f"Method not found: {payload['method']}")
    try:
        result = handler(payload.get("params") or {})
    except (ValueError, KeyError) as exc:
        return rpc_error(req_id, -32602, f"Invalid params: {exc}")
    except Exception as exc:  # never leak a stack trace over the wire
        return rpc_error(req_id, -32603, f"Internal error: {exc}")
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def make_handler(card: dict):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, obj, status=200):
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.rstrip("/") in ("/.well-known/agent-card.json",
                                         "/agent-card.json"):
                self._send_json(card)
            else:
                self._send_json({"error": "not found"}, status=404)

        def do_POST(self):
            if self.path not in ("/", ""):
                self._send_json({"error": "not found"}, status=404)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"null")
            except (ValueError, TypeError):
                self._send_json(rpc_error(None, -32700, "Parse error"),
                                status=400)
                return
            self._send_json(dispatch(payload))

        def log_message(self, *args):  # keep stdout clean
            pass

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    base_url = f"http://{args.host}:{args.port}"
    server = ThreadingHTTPServer((args.host, args.port),
                                 make_handler(load_card(base_url)))
    print(f"Factory Floor Agent A2A server listening on {base_url}")
    print(f"Agent card: {base_url}/.well-known/agent-card.json")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
