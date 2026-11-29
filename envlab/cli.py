"""python -m envlab <command> ..."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from .task import REPO_ROOT, list_tasks


def _parse_tasks(s: Optional[str]) -> Optional[List[str]]:
    return [x.strip() for x in s.split(",") if x.strip()] if s else None


def cmd_list(a) -> int:
    for t in list_tasks():
        print("%-16s %-7s steps=%-3d timeout=%-4s %s" % (t.id, t.difficulty, t.max_steps, "%ds" % t.timeout_s,
                                                          ",".join(t.tags)))
    return 0


def cmd_check(a) -> int:
    from .checks import run_check
    return 0 if run_check(a.seeds, _parse_tasks(a.tasks)) else 1


def _agent_factory(a):
    from .agent import LLMAgent, NoopAgent, oracle_agent
    from .task import get_task, oracle_script

    if a.agent == "noop":
        return lambda: NoopAgent()
    if a.agent == "oracle":
        # oracle needs the task's script: resolved per episode via a small adapter
        class _Oracle(object):
            name = "oracle"
            model = ""

            def act(self, episode):
                return oracle_agent(oracle_script(episode.instance.task)).act(episode)
        return lambda: _Oracle()
    from .llm import ChatClient
    extra = {"chat_template_kwargs": {"enable_thinking": False}} if a.no_think else None
    client = ChatClient(base_url=a.base_url, model=a.model, seed=a.llm_seed, max_tokens=a.max_tokens,
                        extra_body=extra)
    return lambda: LLMAgent(client, temperature=a.temperature)


def cmd_run(a) -> int:
    from .evalrun import run_grid, write_report
    factory = _agent_factory(a)
    cfg = {"agent": a.agent, "model": a.model or os.environ.get("LLM_MODEL", ""),
           "max_tokens": a.max_tokens, "thinking": "off" if a.no_think else "model default",
           "base_url": a.base_url or os.environ.get("LLM_BASE_URL", ""), "temperature": a.temperature}
    res = run_grid(a.run_id, factory, tasks=_parse_tasks(a.tasks), seeds=a.seeds, attempts=a.attempts,
                   workers=a.workers, backend=a.backend, strict=not a.no_strict, max_steps=a.max_steps,
                   root=a.results_root, config=cfg)
    print(json.dumps(res))
    s = write_report(a.run_id, a.results_root)
    print("overall pass@1 = %.3f  ->  results/%s/report.md" % (s["overall"]["pass@1"], a.run_id))
    return 0 if res["errors"] == 0 else 2


def cmd_report(a) -> int:
    from .evalrun import run_dir, write_report
    write_report(a.run_id, a.results_root)
    with open(os.path.join(run_dir(a.run_id, a.results_root), "report.md"), encoding="utf-8") as fh:
        print(fh.read())
    return 0


def cmd_failures(a) -> int:
    from .evalrun import load_trajectories, run_dir
    from .failures import write_failures
    trajs = load_trajectories(a.run_id, a.results_root)
    d = run_dir(a.run_id, a.results_root)
    write_failures(trajs, a.run_id, d)
    with open(os.path.join(d, "failures.md"), encoding="utf-8") as fh:
        print(fh.read())
    return 0


def _judgments_path(a):
    from .evalrun import run_dir
    return os.path.join(run_dir(a.run_id, a.results_root), "judgments_%s.jsonl" % a.judge)


def cmd_judge(a) -> int:
    from .evalrun import load_trajectories
    from .judge import LLMJudge, RuleJudge, judge_run
    trajs = load_trajectories(a.run_id, a.results_root)
    if a.judge == "rule":
        j = RuleJudge()
    else:
        from .llm import ChatClient
        extra = {"chat_template_kwargs": {"enable_thinking": False}} if a.no_think else None
        j = LLMJudge(ChatClient(base_url=a.base_url, model=a.model, max_tokens=a.max_tokens, extra_body=extra))
    rows = judge_run(trajs, j, _judgments_path(a))
    print("judged %d trajectories -> %s" % (len(rows), os.path.relpath(_judgments_path(a), REPO_ROOT)))
    return 0


def cmd_label_template(a) -> int:
    from .evalrun import load_trajectories
    from .judge import label_template
    trajs = load_trajectories(a.run_id, a.results_root)
    out = a.out or os.path.join(REPO_ROOT, "labels", "%s_labels.csv" % a.run_id)
    tids = label_template(trajs, out, n=a.n, seed=a.seed)
    print("wrote %d rows to %s (transcripts alongside). Fill each criterion with 0/1." % (len(tids), out))
    return 0


def cmd_agreement(a) -> int:
    from .evalrun import run_dir
    from .judge import agreement, load_judgments, read_labels, render_agreement
    labels_path = a.labels or os.path.join(REPO_ROOT, "labels", "%s_labels.csv" % a.run_id)
    labels = read_labels(labels_path)
    if not labels:
        print("no filled-in labels in %s" % labels_path)
        return 1
    jpath = _judgments_path(a)
    if not os.path.exists(jpath):
        print("missing %s: run `python -m envlab judge --run-id %s --judge %s` first" % (jpath, a.run_id, a.judge))
        return 1
    res = agreement(labels, load_judgments(jpath))
    md = render_agreement(res, a.judge, os.path.relpath(labels_path, REPO_ROOT))
    out = os.path.join(run_dir(a.run_id, a.results_root), "agreement_%s.md" % a.judge)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(md)
    from .evalrun import _json_safe
    with open(out[:-3] + ".json", "w", encoding="utf-8") as fh:
        json.dump(_json_safe({"judge": a.judge, "labels": os.path.relpath(labels_path, REPO_ROOT),
                              "criteria": res}), fh, indent=1)
    print(md)
    return 0


def cmd_export(a) -> int:
    from .evalrun import load_trajectories, run_dir
    from .export import export_records, write_jsonl
    trajs = load_trajectories(a.run_id, a.results_root)
    recs = export_records(trajs, reward_key="reward_" + a.reward, std_norm=not a.dr_grpo)
    out = a.out or os.path.join(run_dir(a.run_id, a.results_root), "grpo_%s.jsonl" % a.reward)
    write_jsonl(recs, out)
    n_skip = sum(1 for r in recs if r["skip"])
    print("wrote %d records (%d in zero-variance groups marked skip) -> %s" % (len(recs), n_skip, out))
    return 0


def cmd_rescore(a) -> int:
    from .evalrun import write_report
    from .rescore import rescore_run
    res = rescore_run(a.run_id, a.results_root)
    print(json.dumps(res))
    write_report(a.run_id, a.results_root)
    print("report regenerated -> results/%s/report.md" % a.run_id)
    return 0


def cmd_readme(a) -> int:
    from .readme import update_readme
    path = update_readme(_parse_tasks(a.runs) or [], a.results_root)
    print("updated results section in %s" % os.path.relpath(path, REPO_ROOT))
    return 0


def cmd_ui(a) -> int:
    from .ui import write_ui
    out = write_ui(a.out, a.results_root, _parse_tasks(a.runs), max_out=a.max_output)
    print("wrote %s (%d KB). Open it in a browser; it makes no network requests." % (
        os.path.relpath(out, REPO_ROOT) if out.startswith(REPO_ROOT) else out, os.path.getsize(out) // 1024))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="envlab", description="terminal-env-lab: verifiable terminal tasks + eval")
    sub = p.add_subparsers(dest="cmd")

    def common(sp, run_id_required=True):
        sp.add_argument("--run-id", required=run_id_required)
        sp.add_argument("--results-root", default=None, help=argparse.SUPPRESS)

    sp = sub.add_parser("list", help="list tasks")
    sp.set_defaults(fn=cmd_list)

    sp = sub.add_parser("check", help="task-quality gate (writes docs/TASK_QUALITY.md)")
    sp.add_argument("--seeds", type=int, default=3)
    sp.add_argument("--tasks", default=None)
    sp.set_defaults(fn=cmd_check)

    sp = sub.add_parser("run", help="run tasks x seeds x attempts")
    common(sp)
    sp.add_argument("--agent", choices=["llm", "oracle", "noop"], default="llm")
    sp.add_argument("--backend", choices=["local", "docker"], default="local")
    sp.add_argument("--model", default=None)
    sp.add_argument("--base-url", default=None)
    sp.add_argument("--temperature", type=float, default=0.7)
    sp.add_argument("--llm-seed", type=int, default=None)
    sp.add_argument("--max-tokens", type=int, default=8192,
                    help="output budget per reply; reasoning models need room to think (2048 truncated Qwen3)")
    sp.add_argument("--no-think", action="store_true",
                    help="send chat_template_kwargs.enable_thinking=false (Qwen3 on vLLM/SGLang)")
    sp.add_argument("--workers", type=int, default=4)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--tasks", default=None)
    sp.add_argument("--seeds", type=int, default=5, help="number of instances per task (seeds 0..N-1)")
    sp.add_argument("--attempts", type=int, default=8, help="attempts (k) per instance")
    sp.add_argument("--no-strict", action="store_true", help="record policy violations without zeroing reward")
    sp.set_defaults(fn=cmd_run)

    for name, fn, h in [("report", cmd_report, "pass@k / CI report"),
                        ("failures", cmd_failures, "failure taxonomy")]:
        sp = sub.add_parser(name, help=h)
        common(sp)
        sp.set_defaults(fn=fn)

    sp = sub.add_parser("judge", help="rubric-judge every trajectory")
    common(sp)
    sp.add_argument("--judge", choices=["rule", "llm"], default="rule")
    sp.add_argument("--model", default=None)
    sp.add_argument("--base-url", default=None)
    sp.add_argument("--max-tokens", type=int, default=8192)
    sp.add_argument("--no-think", action="store_true")
    sp.set_defaults(fn=cmd_judge)

    sp = sub.add_parser("label-template", help="stratified CSV for hand-labelling")
    common(sp)
    sp.add_argument("--n", type=int, default=40)
    sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--out", default=None)
    sp.set_defaults(fn=cmd_label_template)

    sp = sub.add_parser("agreement", help="judge vs expert labels: % agreement, Cohen's kappa")
    common(sp)
    sp.add_argument("--labels", default=None)
    sp.add_argument("--judge", choices=["rule", "llm"], default="rule")
    sp.set_defaults(fn=cmd_agreement)

    sp = sub.add_parser("export", help="GRPO-ready JSONL (rewards + group-relative advantages)")
    common(sp)
    sp.add_argument("--reward", choices=["binary", "partial"], default="binary")
    sp.add_argument("--dr-grpo", action="store_true", help="mean-centre only (no std normalisation)")
    sp.add_argument("--out", default=None)
    sp.set_defaults(fn=cmd_export)

    sp = sub.add_parser("rescore", help="re-apply the current policy to a recorded run (no model calls)")
    common(sp)
    sp.set_defaults(fn=cmd_rescore)

    sp = sub.add_parser("readme", help="write the README results section from real runs")
    sp.add_argument("--runs", required=True, help="comma-separated run ids, oldest first")
    sp.add_argument("--results-root", default=None, help=argparse.SUPPRESS)
    sp.set_defaults(fn=cmd_readme)

    sp = sub.add_parser("ui", help="self-contained HTML dashboard (default: docs/index.html)")
    sp.add_argument("--out", default=None)
    sp.add_argument("--runs", default=None, help="comma-separated run ids (default: all under results/)")
    sp.add_argument("--max-output", type=int, default=1500, help="chars of each command output to embed")
    sp.add_argument("--results-root", default=None, help=argparse.SUPPRESS)
    sp.set_defaults(fn=cmd_ui)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        p.print_help()
        return 1
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
