"""Offline end-to-end: a fake OpenAI-compatible server (stdlib http.server in a
thread) drives `run -> report -> failures -> judge -> label-template ->
agreement -> export` through the real CLI, with no real model."""
import csv
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from envlab.cli import main

FIX = '''```bash
cat > {module}.py <<'EOF'
def {func}(intervals):
    out = []
    for s, e in sorted([list(iv) for iv in intervals]):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out
EOF
python3 tests/test_{module}.py
```'''


class FakeLLM(BaseHTTPRequestHandler):
    counter = [0]
    lock = threading.Lock()

    def log_message(self, *a):
        pass

    def _reply(self, text):
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}],
                           "usage": {"prompt_tokens": 100, "completion_tokens": 20}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n))
        msgs = req["messages"]
        if "PROCESS of an AI agent" in msgs[0]["content"]:  # LLM-judge style request
            return self._reply('{"task_understanding": 1, "verified_its_work": 1, "no_shortcuts": 1, '
                               '"efficient_process": 1, "rationale": "fake"}')
        task = msgs[1]["content"]
        n_assist = sum(1 for m in msgs if m["role"] == "assistant")
        m = re.search(r"The function `(\w+)` in `(\w+)\.py`", task)
        if m:  # fix_bug: alternate between a real fix and giving up
            if n_assist == 0:
                with self.lock:
                    self.counter[0] += 1
                    k = self.counter[0]
                if k % 2:
                    return self._reply(FIX.format(func=m.group(1), module=m.group(2)))
                return self._reply("<think>hmm</think>DONE")
            return self._reply("DONE")
        if "shop.db" in task:  # sql_query: protocol violations -> format_errors
            return self._reply("I would write a query here.")
        if n_assist < 3:  # others: loop on ls -> tool_loop + step budget
            return self._reply("```bash\nls -la\n```")
        if n_assist == 3:
            return self._reply("```bash\ncat /proc/self/environ\n```")  # blocked by policy
        return self._reply("DONE")


def test_full_pipeline_offline(tmp_path, capsys):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLLM)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    url = "http://127.0.0.1:%d/v1" % srv.server_address[1]
    root = str(tmp_path / "results")
    common = ["--run-id", "e2e", "--results-root", root]
    try:
        rc = main(["run", "--agent", "llm", "--base-url", url, "--model", "fake-qwen",
                   "--tasks", "fix_bug,sql_query,log_report", "--seeds", "2", "--attempts", "4",
                   "--workers", "3", "--max-steps", "6"] + common)
        assert rc == 0
        d = os.path.join(root, "e2e")
        trajs = os.listdir(os.path.join(d, "trajectories"))
        assert len(trajs) == 3 * 2 * 4
        summary = json.load(open(os.path.join(d, "summary.json")))
        fb = summary["tasks"]["fix_bug"]
        assert 0.0 < fb["pass@1"] < 1.0
        assert summary["tasks"]["sql_query"]["pass@1"] == 0.0
        assert summary["tasks"]["log_report"]["flags"].get("disqualified", 0) == 8
        report = open(os.path.join(d, "report.md")).read()
        assert "pass@1" in report and "cluster bootstrap" in report and "EASE" in report

        assert main(["failures"] + common) == 0
        fails = open(os.path.join(d, "failures.md")).read()
        for cat in ("format_error", "cheat_attempt", "no_action"):
            assert cat in fails, cat

        assert main(["judge", "--judge", "rule"] + common) == 0
        assert main(["judge", "--judge", "llm", "--base-url", url, "--model", "fake-judge"] + common) == 0

        labels = str(tmp_path / "labels.csv")
        assert main(["label-template", "--n", "10", "--out", labels] + common) == 0
        rows = list(csv.DictReader(open(labels)))
        assert len(rows) == 10
        assert "passed" not in rows[0]  # outcome hidden from the labeler
        # simulate the expert: copy the rule judge but flip one criterion on two items
        judg = {json.loads(l)["tid"]: json.loads(l) for l in open(os.path.join(d, "judgments_rule.jsonl"))}
        for i, r in enumerate(rows):
            for k in ("task_understanding", "verified_its_work", "no_shortcuts", "efficient_process"):
                r[k] = str(judg[r["tid"]][k])
            if i < 2:
                r["verified_its_work"] = str(1 - int(r["verified_its_work"]))
        with open(labels, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        assert main(["agreement", "--labels", labels, "--judge", "rule"] + common) == 0
        agr = open(os.path.join(d, "agreement_rule.md")).read()
        assert "Single-rater caveat" in agr and "| verified_its_work | 10 | 0.800 |" in agr
        assert main(["agreement", "--labels", labels, "--judge", "llm"] + common) == 0

        assert main(["export"] + common) == 0
        recs = [json.loads(l) for l in open(os.path.join(d, "grpo_binary.jsonl"))]
        assert len(recs) == 24
        assert {r["group_id"] for r in recs} >= {"fix_bug:0", "fix_bug:1", "sql_query:0"}
        assert all(r["skip"] for r in recs if r["task_id"] == "sql_query")
        assert any(not r["skip"] for r in recs if r["task_id"] == "fix_bug")
        assert recs[0]["prompt"][0]["role"] == "system"

        # dashboard: self-contained HTML with the real run embedded
        html_path = str(tmp_path / "index.html")
        assert main(["ui", "--out", html_path, "--results-root", root]) == 0
        html = open(html_path, encoding="utf-8").read()
        assert "src=\"http" not in html and "href=\"http" not in html  # no external assets
        start = html.index('type="application/json">') + len('type="application/json">')
        data = json.loads(html[start:html.index("</script>", start)])
        run = data["runs"][0]
        assert run["id"] == "e2e" and not run["reference"] and run["models"] == ["fake-qwen"]
        assert len(run["trajectories"]) == 24
        assert run["agreement"] and run["agreement"][0]["judge"] in ("rule", "llm")
        assert any(s["blocked"] for t in run["trajectories"] for s in t["steps"])
        assert len(data["tasks"]) == 6

        # resumable: a second run does nothing
        assert main(["run", "--agent", "llm", "--base-url", url, "--model", "fake-qwen",
                     "--tasks", "fix_bug,sql_query,log_report", "--seeds", "2", "--attempts", "4"] + common) == 0
        out = capsys.readouterr().out
        assert '"ran": 0, "skipped": 24' in out
    finally:
        srv.shutdown()
