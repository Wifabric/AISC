"""Offline CLI replies for native proxy and account switch probes."""
import json
import threading
import time


class NativeReplay:
    """Record arrivals before response writes and keep failures across retries."""

    def __init__(self, agent):
        self.agent = agent
        self.expected = {"42": ("A", "model-A"),
                         "43": ("C", "model-X" if agent == "codex" else "claude-haiku-4-5")}
        self.first_event = threading.Event()
        self.holding = threading.Event()
        self.resume_http = threading.Event()
        self.resume_http.set()
        self.release = threading.Event()
        self.release.set()
        self.lock = threading.Lock()
        self.turns = []
        self.seen = []
        self.down = set()
        self.active = 0
        self.results = {marker: dict(count=0, completed=0, timeouts=0, write_errors=0, handler_errors=0)
                        for marker in (*self.expected, "http")}

    def accept(self):
        with self.lock:
            self.active += 1

    def finish(self):
        with self.lock:
            self.active -= 1

    def server_error(self):
        with self.lock:
            self.results["http"]["count"] += 1
            self.results["http"]["handler_errors"] += 1

    def handle(self, request, *, accepted=False):
        # The HTTP server counts from accept through connection teardown.
        if not accepted:
            self.accept()
        marker, result = None, "handler_errors"
        try:
            raw = request.rfile.read(int(request.headers["Content-Length"]))
            marker = "43" if b"orange43" in raw else "42" if b"orange42" in raw else "http"
            with self.lock:
                self.results[marker]["count"] += 1
            model = json.loads(raw)["model"]
            node = request.server.node
            with self.lock:
                self.seen.append((node, model))
                if marker != "http":
                    self.turns.append((marker, node, model))
            if self.agent == "codex" and request.headers.get("Authorization") != "Bearer fixture-" + node:
                return
            try:
                result = self.respond(request, marker, model)
            except OSError:
                result = "write_errors"
        except Exception:
            # Keep exception text, request bodies and credentials out of reports.
            result = "handler_errors"
        finally:
            with self.lock:
                if marker is None:
                    marker = "http"
                    self.results[marker]["count"] += 1
                self.results[marker][result] += 1
            if not accepted:
                self.finish()

    def respond(self, request, marker, model):
        if marker == "http":
            if not self.resume_http.is_set():
                self.holding.set()
                if not self.resume_http.wait(15):
                    return "timeouts"
            request.send_response(503 if request.server.node in self.down else 200)
            request.send_header("Content-Type", "application/json")
            request.end_headers()
            if self.agent == "codex":
                request.wfile.write(b'{"id":"fixture","model":"test","choices":[{"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]}')
            else:
                request.wfile.write(b'{"type":"message","role":"assistant","content":[]}')
            request.wfile.flush()
            return "completed"
        body = stream(self.agent, request.path, model, "PASS" + marker)
        request.send_response(200)
        request.send_header("Content-Type", "text/event-stream")
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        if marker == "42":
            first, body = body.split(b"\n\n", 1)
            request.wfile.write(first + b"\n\n")
            request.wfile.flush()
            self.first_event.set()
            if not self.release.wait(20):
                return "timeouts"
        request.wfile.write(body)
        request.wfile.flush()
        return "completed"

    def report(self):
        with self.lock:
            report = {"http": self.results["http"].copy(), "active": self.active}
            for marker, (head, model) in self.expected.items():
                rows = [(n, m) for t, n, m in self.turns if t == marker]
                report[marker] = dict(self.results[marker],
                                      upstream_match=bool(rows) and all(n == head for n, _ in rows),
                                      model_match=bool(rows) and all(m == model for _, m in rows))
            return report

    def verify(self, marker):
        report = self.report()
        row = report[marker]
        if (report["active"] or report["http"]["count"] != report["http"]["completed"]
                or not (row["count"] == row["completed"] == 1 and row["upstream_match"] and row["model_match"])):
            raise AssertionError(marker, row)


def stream(agent, path, model, answer):
    if path.endswith("/chat/completions"):
        chunks = [
            dict(id="chatcmpl-1", object="chat.completion.chunk", created=int(time.time()), model=model,
                 choices=[dict(index=0, delta=delta, finish_reason=finish)])
            for delta, finish in [({"role": "assistant"}, None), ({"content": answer}, None), ({}, "stop")]
        ]
        return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()
    events = reply_events(agent, model, answer)
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def reply_events(agent, model, answer):
    if agent == "claude":
        message = dict(id="msg", type="message", role="assistant", model=model, content=[], stop_reason=None,
                       stop_sequence=None, usage=dict(input_tokens=11, output_tokens=2))
        return [
            dict(type="message_start", message=message),
            dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
            dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=answer)),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="end_turn"), usage=dict(output_tokens=2)),
            dict(type="message_stop"),
        ]
    item = dict(id="msg", type="message", role="assistant", status="completed",
                content=[dict(type="output_text", text=answer, annotations=[])])
    response = dict(id="resp", object="response", status="completed", model=model, output=[item],
                    created_at=int(time.time()), usage=dict(input_tokens=11, output_tokens=2, total_tokens=13))
    return [dict(type="response.created", response={**response, "status": "in_progress", "output": []}),
            dict(type="response.output_item.done", output_index=0, item=item),
            dict(type="response.completed", response=response)]
