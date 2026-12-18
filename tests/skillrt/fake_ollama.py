"""A fake Ollama server that records requests and replays scripted replies."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List

MODELS = ["granite4.1:3B", "llama3:8b"]


class FakeOllama:
    def __init__(self) -> None:
        self.requests: List[Dict[str, Any]] = []
        self.replies: List[str] = []
        self.responder = None  # optional callable(request_body) -> reply text
        self._server = HTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def reset(self, replies: List[str]) -> None:
        self.requests.clear()
        self.replies[:] = replies

    def close(self) -> None:
        self._server.shutdown()

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, obj: Any) -> None:
                body = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/api/tags"):
                    self._send({"models": [{"name": m, "model": m} for m in MODELS]})
                elif self.path.startswith("/api/ps"):
                    self._send({"models": []})
                else:
                    self._send({})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path.startswith("/api/chat"):
                    outer.requests.append(body)
                    if outer.responder is not None:
                        content = outer.responder(body)
                    else:
                        content = outer.replies.pop(0) if outer.replies else "yes"
                    self._send(
                        {
                            "model": body.get("model"),
                            "created_at": "2026-01-01T00:00:00Z",
                            "message": {"role": "assistant", "content": content},
                            "done": True,
                            "done_reason": "stop",
                            "total_duration": 1,
                            "prompt_eval_count": 1,
                            "eval_count": 1,
                        }
                    )
                elif self.path.endswith("/chat/completions"):
                    # OpenAI-compatible endpoint, used by frameworks such as DSPy.
                    outer.requests.append(body)
                    content = outer.responder(body) if outer.responder else (
                        outer.replies.pop(0) if outer.replies else "yes"
                    )
                    self._send(
                        {
                            "id": "chatcmpl-1",
                            "object": "chat.completion",
                            "created": 1,
                            "model": body.get("model"),
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": content},
                                    "finish_reason": "stop",
                                }
                            ],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                        }
                    )
                else:
                    self._send({"status": "success"})

        return Handler
