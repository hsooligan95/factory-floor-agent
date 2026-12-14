#!/usr/bin/env python3
"""A2A client smoke demo: an independent client discovers the
Factory Floor Agent through its agent card and completes a task
call against the endpoint — no shared code with the server beyond
the A2A wire format. Standard library only.

Usage:
    python a2a_client_demo.py

Starts `a2a_server.py` on a free local port, fetches and validates
the agent card, sends one `message/send` JSON-RPC request with the
demo question, prints the returned task and answer, then stops the
server. Exits non-zero if any step fails.
"""
import json
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
QUESTION = ("What is a state graph in LangGraph and how does state "
            "flow through it?")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


def get_json(url: str):
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode())


def post_json(url: str, payload: dict):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())


def wait_for_card(base: str, proc: subprocess.Popen, timeout=60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early ({proc.returncode})")
        try:
            return get_json(f"{base}/.well-known/agent-card.json")
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("server did not serve its agent card in time")


def main() -> None:
    port = free_port()
    base = f"http://localhost:{port}"
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "a2a_server.py"),
         "--host", "localhost", "--port", str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        card = wait_for_card(base, proc)
        print("=== Agent card (GET /.well-known/agent-card.json) ===")
        print(json.dumps(card, indent=2))
        for field in ("protocolVersion", "name", "url", "version",
                      "capabilities", "skills"):
            assert card.get(field), f"agent card missing field: {field}"
        skill_ids = [s["id"] for s in card["skills"]]
        assert "grounded-docs-qa" in skill_ids, \
            f"expected skill grounded-docs-qa, got {skill_ids}"
        print(f"\nCard OK: {card['name']} v{card['version']} "
              f"(protocol {card['protocolVersion']}), "
              f"skills: {skill_ids}")

        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "message/send",
            "params": {"message": {
                "role": "user",
                "messageId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": QUESTION}],
            }},
        }
        print("\n=== Request (POST /, JSON-RPC message/send) ===")
        print(json.dumps(request, indent=2))
        response = post_json(base + "/", request)

        print("\n=== Response ===")
        print(json.dumps(response, indent=2))
        assert "error" not in response, f"RPC error: {response['error']}"
        task = response["result"]
        assert task["kind"] == "task", f"unexpected result: {task}"
        assert task["status"]["state"] == "completed", \
            f"task not completed: {task['status']}"
        answer = task["artifacts"][0]["parts"][0]["text"]
        assert answer.strip(), "answer artifact is empty"
        print(f"\nTask {task['id']} completed.")
        print(f"Answer: {answer}")
        print("\nA2A client demo: PASS")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
