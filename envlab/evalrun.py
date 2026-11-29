"""Grid evaluation (resumable, threaded) and the pass@k / CI report."""
from __future__ import annotations

import glob
import json
import math
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional

from . import reward, stats
from .runner import run_episode
from .task import REPO_ROOT, get_task, list_tasks
from .types import Trajectory

RESULTS_ROOT = os.path.join(REPO_ROOT, "results")


def run_dir(run_id: str, root: Optional[str] = None) -> str:
    return os.path.join(root or RESULTS_ROOT, run_id)


def load_trajectories(run_id: str, root: Optional[str] = None) -> List[Trajectory]:
    paths = sorted(glob.glob(os.path.join(run_dir(run_id, root), "trajectories", "*.json")))
    return [Trajectory.load(p) for p in paths]


def run_grid(run_id: str, agent_factory: Callable[[], Any], tasks: Optional[List[str]] = None,
             seeds: int = 5, attempts: int = 8, workers: int = 4, backend: str = "local",
             strict: bool = True, max_steps: Optional[int] = None, root: Optional[str] = None,
             config: Optional[Dict[str, Any]] = None, verbose: bool = True) -> Dict[str, int]:
    """Run tasks x seeds x attempts. Existing trajectory files are skipped (resumable).
    Seeds are instance ids 0..seeds-1; attempts are i.i.d. samples on an instance."""
    d = run_dir(run_id, root)
    tdir = os.path.join(d, "trajectories")
    os.makedirs(tdir, exist_ok=True)
    specs = [s for s in list_tasks() if not tasks or s.id in tasks]
    cfg = dict(config or {})
    cfg.update({"run_id": run_id, "tasks": [s.id for s in specs], "seeds": seeds, "attempts": attempts,
                "backend": backend, "strict": strict, "max_steps": max_steps})
    cfg_path = os.path.join(d, "config.json")
    if not os.path.exists(cfg_path):
        cfg["started_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)

    jobs = []
    skipped = 0
    for spec in specs:
        for seed in range(seeds):
            for att in range(attempts):
                path = os.path.join(tdir, "%s__s%d__a%d.json" % (spec.id, seed, att))
                if os.path.exists(path):
                    skipped += 1
                else:
                    jobs.append((spec, seed, att, path))
    lock = threading.Lock()
    done = [0]

    def work(job):
        spec, seed, att, path = job
        traj = run_episode(spec, seed, agent_factory(), attempt=att, run_id=run_id,
                           backend=backend, strict=strict, max_steps=max_steps)
        traj.save(path)
        with lock:
            done[0] += 1
            if verbose:
                print("[%d/%d] %-28s reward=%.0f partial=%.2f steps=%d %s" % (
                    done[0], len(jobs), traj.tid, traj.reward_binary, traj.reward_partial,
                    len(traj.steps), traj.stop_reason), file=sys.stderr)
        return traj

    errors = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(work, j) for j in jobs]
        for f in as_completed(futs):
            try:
                f.result()
            except Exception as e:  # harness failure: report, keep going (resumable)
                errors += 1
                print("job failed: %r" % e, file=sys.stderr)
    return {"ran": len(jobs) - errors, "skipped": skipped, "errors": errors}


# ---------------------------------------------------------------- reporting

def summarize(trajs: List[Trajectory], ks=(1, 2, 4, 8)) -> Dict[str, Any]:
    by_task = {}  # type: Dict[str, List[Trajectory]]
    for t in trajs:
        by_task.setdefault(t.task_id, []).append(t)
    tasks = {}
    for task_id in sorted(by_task):
        ts = by_task[task_id]
        groups = reward.group_by_instance(ts)
        clusters_bin = [[g.reward_binary for g in grp] for grp in groups.values()]
        clusters_par = [[g.reward_partial for g in grp] for grp in groups.values()]
        n_att = min(len(c) for c in clusters_bin)
        passk = {}
        for k in ks:
            if k <= n_att:
                vals = [stats.pass_at_k(len(c), int(sum(c)), k) for c in clusters_bin]
                passk[str(k)] = stats.mean(vals)
        successes = int(sum(sum(c) for c in clusters_bin))
        total = sum(len(c) for c in clusters_bin)
        within_var = [stats.pop_variance(c) for c in clusters_par if len(c) > 1]
        learn_bin = [reward.group_has_signal(c) for c in clusters_bin]
        learn_par = [reward.group_has_signal(c) for c in clusters_par]
        flags = stats.summarize_counts([f for t in ts for f in t.flags
                                        if not f.startswith("agent_error_detail:")])
        all_pass = sum(1 for c in clusters_bin if min(c) == 1.0)
        all_fail = sum(1 for c in clusters_bin if max(c) == 0.0)
        tasks[task_id] = {
            "instances": len(groups),
            "attempts_per_instance": n_att,
            "trajectories": total,
            "pass@1": passk.get("1", float("nan")),
            "pass@1_ci": stats.cluster_bootstrap_ci(clusters_bin, seed=17),
            "pass@k": passk,
            "pooled_pass_rate": successes / float(total) if total else float("nan"),
            "pooled_wilson_ci": stats.wilson_ci(successes, total),
            "mean_partial": stats.mean([x for c in clusters_par for x in c]),
            "mean_partial_ci": stats.cluster_bootstrap_ci(clusters_par, seed=23),
            "reward_variance_within": stats.mean(within_var) if within_var else float("nan"),
            "learnable_groups_binary": stats.mean([1.0 if x else 0.0 for x in learn_bin]),
            "learnable_groups_partial": stats.mean([1.0 if x else 0.0 for x in learn_par]),
            "all_pass_groups": all_pass,
            "all_fail_groups": all_fail,
            "mean_steps": stats.mean([len(t.steps) for t in ts]),
            "mean_tokens_out": stats.mean([t.tokens_out for t in ts]),
            "flags": flags,
            "stop_reasons": stats.summarize_counts([t.stop_reason for t in ts]),
            "verifier_errors": flags.get("verifier_error", 0),
        }
    all_clusters = [[g.reward_binary for g in grp] for grp in reward.group_by_instance(trajs).values()]
    succ = int(sum(sum(c) for c in all_clusters))
    tot = sum(len(c) for c in all_clusters)
    overall = {
        "trajectories": tot,
        "instances": len(all_clusters),
        "pass@1": stats.mean([sum(c) / len(c) for c in all_clusters]) if all_clusters else float("nan"),
        "pass@1_ci": stats.cluster_bootstrap_ci(all_clusters, seed=29),
        "pooled_wilson_ci": stats.wilson_ci(succ, tot),
    }
    models = sorted(set(t.model or t.agent for t in trajs))
    return {"tasks": tasks, "overall": overall, "models": models}


def _json_safe(x):
    if isinstance(x, float) and math.isnan(x):
        return None
    if isinstance(x, dict):
        return {k: _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    return x


def render_report(summary: Dict[str, Any], run_id: str) -> str:
    T = summary["tasks"]
    ks = sorted({int(k) for t in T.values() for k in t["pass@k"]})
    o = summary["overall"]
    out = ["# Evaluation report: `%s`" % run_id, "",
           "Agent/model: %s. Generated by `python -m envlab report --run-id %s`." % (
               ", ".join(summary["models"]) or "?", run_id), "",
           "Overall: %d trajectories over %d instances, pass@1 = %s, cluster-bootstrap 95%% CI %s, "
           "pooled Wilson 95%% CI %s." % (o["trajectories"], o["instances"], stats.fmt(o["pass@1"]),
                                          stats.fmt_ci(o["pass@1_ci"]), stats.fmt_ci(o["pooled_wilson_ci"])), "",
           "## Per task", "",
           "| task | inst x att | pass@1 [95% CI, cluster bootstrap] | " +
           " | ".join("pass@%d" % k for k in ks if k > 1) +
           (" | " if [k for k in ks if k > 1] else "") +
           "pooled Wilson CI | mean partial | within-instance reward var | learnable groups (bin / partial) | mean steps |",
           "|---|---|---|" + "---|" * len([k for k in ks if k > 1]) + "---|---|---|---|---|"]
    for tid, t in T.items():
        pk = " | ".join(stats.fmt(t["pass@k"].get(str(k))) for k in ks if k > 1)
        out.append("| %s | %dx%d | %s %s | %s%s%s | %s | %s | %.0f%% / %.0f%% | %s |" % (
            tid, t["instances"], t["attempts_per_instance"], stats.fmt(t["pass@1"]), stats.fmt_ci(t["pass@1_ci"]),
            pk, " | " if pk else "", stats.fmt_ci(t["pooled_wilson_ci"]), stats.fmt(t["mean_partial"]),
            stats.fmt(t["reward_variance_within"]), 100 * t["learnable_groups_binary"],
            100 * t["learnable_groups_partial"], stats.fmt(t["mean_steps"], 1)))
    out += ["", "## Flags", ""]
    for tid, t in T.items():
        if t["flags"]:
            out.append("- **%s**: %s" % (tid, ", ".join("%s=%d" % kv for kv in t["flags"].items())))
    if not any(t["flags"] for t in T.values()):
        out.append("- none")
    out += ["", "## Stop reasons", ""]
    for tid, t in T.items():
        out.append("- **%s**: %s" % (tid, ", ".join("%s=%d" % kv for kv in t.get("stop_reasons", {}).items())))
    n_tok = sum(t.get("stop_reasons", {}).get("token_limit", 0) for t in T.values())
    if n_tok:
        out += ["", "**WARNING: %d attempts ended because replies hit max_tokens before any command "
                "(stop_reason=token_limit). That measures the output budget, not the task: rerun with a larger "
                "`--max-tokens` or `--no-think` before reporting pass rates.**" % n_tok]
    ve = sum(t["verifier_errors"] for t in T.values())
    if ve:
        out += ["", "**WARNING: %d verifier errors. These are harness bugs, not agent failures. "
                "Fix them before trusting any number above.**" % ve]
    out += ["", "## Difficulty calibration (does the task give learning signal?)", ""]
    nosignal = []
    for tid, t in T.items():
        if t["learnable_groups_binary"] == 0.0:
            if t["all_pass_groups"] == t["instances"]:
                rec = "HARDEN: every attempt passes; the task no longer discriminates (add hidden cases / traps)."
            elif t["all_fail_groups"] == t["instances"]:
                rec = ("EASE (or rely on partial reward): every attempt fails; binary reward gives zero GRPO "
                       "advantage. Partial-reward learnable groups: %.0f%%." % (100 * t["learnable_groups_partial"]))
            else:
                rec = "MIXED: each instance is all-pass or all-fail; difficulty varies by seed, not by attempt."
            nosignal.append("- **%s**: %s" % (tid, rec))
    out += nosignal or ["- every task has at least one instance with reward variance across attempts."]
    n95 = stats.sample_size_for_proportion(0.5, 0.10)
    n95b = stats.sample_size_for_proportion(0.5, 0.05)
    out += ["", "## Sample-size guidance", "",
            "- A +/-0.10 95%% CI on a pass rate near 0.5 needs ~%d *independent* trials (+/-0.05 needs ~%d)." % (n95, n95b),
            "- Attempts on the same instance are correlated, so the effective sample size is between the number",
            "  of instances and the number of trajectories. That is why pass@1 CIs here resample instances",
            "  (cluster bootstrap); the pooled Wilson CI treats attempts as independent and is optimistic.",
            "- To shrink CIs, add instances (seeds) before adding attempts.", ""]
    return "\n".join(out)


def write_report(run_id: str, root: Optional[str] = None) -> Dict[str, Any]:
    trajs = load_trajectories(run_id, root)
    if not trajs:
        raise SystemExit("no trajectories under %s" % run_dir(run_id, root))
    s = summarize(trajs)
    d = run_dir(run_id, root)
    with open(os.path.join(d, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(_json_safe(s), fh, indent=2)
    md = render_report(s, run_id)
    with open(os.path.join(d, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    return s
