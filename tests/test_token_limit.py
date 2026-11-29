"""A reasoning model cut off at max_tokens returns empty content with
finish_reason=length. That must be labelled token_limit (a budget setting),
not format_error (a model protocol violation). Regression for qwen_v1."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from envlab.agent import LLMAgent
from envlab.failures import primary
from envlab.llm import ChatClient
from envlab.runner import run_episode
from envlab.task import get_task
from envlab.types import Step, Trajectory


class Truncating(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Truncating.seen.append(req)
        n_assist = sum(1 for m in req["messages"] if m["role"] == "assistant")
        if n_assist == 0:
            msg, fin = {"role": "assistant", "content": "```bash\nls\n```"}, "stop"
        else:
            msg, fin = {"role": "assistant", "content": "", "reasoning_content": "Let me think... " * 50}, "length"
        body = json.dumps({"choices": [{"message": msg, "finish_reason": fin}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 2048}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_truncated_replies_are_token_limit_not_format_error():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Truncating)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        client = ChatClient(base_url="http://127.0.0.1:%d/v1" % srv.server_address[1], model="m",
                            api_key="", max_tokens=1234,
                            extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        t = run_episode(get_task("csv_clean"), 0, LLMAgent(client))
    finally:
        srv.shutdown()
    assert t.stop_reason == "token_limit"
    assert primary(t) == "token_limit"
    cut = [m for m in t.messages if m.get("finish_reason") == "length"]
    assert len(cut) == 3 and cut[0]["reasoning"].startswith("Let me think")
    assert any("cut off at the token limit" in m["content"] for m in t.messages if m["role"] == "user")
    last = Truncating.seen[-1]
    assert last["max_tokens"] == 1234
    assert last["chat_template_kwargs"] == {"enable_thinking": False}
    # local-only keys are never sent back to the server
    assert all(set(m) == {"role", "content"} for m in last["messages"])


def test_old_trajectories_with_empty_replies_are_reclassified():
    t = Trajectory(run_id="r", task_id="x", seed=0, attempt=0, agent="llm", stop_reason="format_errors",
                   steps=[Step("ls", 0, "", 0.1)],
                   messages=[{"role": "assistant", "content": "```bash\nls\n```"},
                             {"role": "assistant", "content": ""}])
    assert primary(t) == "token_limit"
    t.messages[-1]["content"] = "I think I should write a script."
    assert primary(t) == "format_error"
