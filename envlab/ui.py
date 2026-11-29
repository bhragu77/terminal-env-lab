"""`envlab ui`: one self-contained HTML dashboard built from REAL repo data.

Reads docs/task_quality.json (from `envlab check`), results/<run>/trajectories
(from `envlab run`) and agreement_*.json (from `envlab agreement`). It embeds
everything in a single HTML file with no external assets, so it works offline
on a pod and as a GitHub Pages page (default output: docs/index.html).
Nothing is invented: sections without data say which command produces them.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import time
from typing import Any, Dict, List, Optional

from . import __version__
from .agent import parse_action
from .evalrun import RESULTS_ROOT, _json_safe, load_trajectories, summarize
from .failures import DESCRIPTIONS, ORDER, analyze, labels, primary
from .sandbox import new_workdir
from .task import REPO_ROOT, cheat_scripts, list_tasks, materialize
from .types import Trajectory

REFERENCE_AGENTS = {"oracle", "noop"}


def _clip(s: str, n: int) -> str:
    s = s or ""
    if len(s) <= n:
        return s
    return s[: n // 2] + "\n...[%d chars clipped for the dashboard]...\n" % (len(s) - n) + s[-n // 2:]


def _tasks() -> List[Dict[str, Any]]:
    out = []
    for spec in list_tasks():
        wd = new_workdir()
        try:
            inst = materialize(spec, 0, wd)
            instruction = inst.instruction
            protected = sorted(inst.protected)
            files = sorted(os.path.relpath(os.path.join(r, f), wd)
                           for r, _d, fs in os.walk(wd) for f in fs)
        finally:
            shutil.rmtree(wd, ignore_errors=True)
        out.append({"id": spec.id, "difficulty": spec.difficulty, "tags": spec.tags,
                    "max_steps": spec.max_steps, "timeout_s": spec.timeout_s,
                    "instruction": instruction, "protected": protected, "files": files,
                    "cheats": sorted(cheat_scripts(spec))})
    return out


def _quality() -> Optional[Dict[str, Any]]:
    p = os.path.join(REPO_ROOT, "docs", "task_quality.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as fh:
        q = json.load(fh)
    q["generated"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p)))
    return q


def _steps_with_reasoning(t: Trajectory, max_out: int, max_cmd: int) -> List[Dict[str, Any]]:
    said = []
    for m in t.messages:
        if m.get("role") == "assistant":
            kind, _ = parse_action(m.get("content", ""))
            if kind == "bash":
                said.append(m.get("content", ""))
    steps = []
    for i, s in enumerate(t.steps):
        text = said[i] if i < len(said) else ""
        reasoning = text.split("```")[0].strip() if text else ""
        steps.append({"cmd": _clip(s.command, max_cmd), "exit": s.exit_code, "out": _clip(s.output, max_out),
                      "blocked": s.blocked, "timed_out": s.timed_out, "dur": s.duration_s,
                      "rules": s.policy_rules, "said": _clip(reasoning, 1200)})
    return steps


def _traj(t: Trajectory, max_out: int, max_cmd: int) -> Dict[str, Any]:
    v = t.verify
    last = ""
    for m in reversed(t.messages):
        if m.get("role") == "assistant":
            last = m.get("content", "")
            break
    replies = [{"c": _clip(m.get("content", ""), 600), "f": m.get("finish_reason", ""),
                "r": (m.get("reasoning") or "")[-700:]}
               for m in t.messages if m.get("role") == "assistant"]
    return {"replies": replies, "tid": t.tid, "task": t.task_id, "seed": t.seed, "attempt": t.attempt,
            "passed": t.passed, "rb": t.reward_binary, "rp": round(t.reward_partial, 4),
            "base": round(t.verify_baseline, 4), "score": round(v.score, 4) if v else 0.0,
            "checks": v.checks if v else {}, "detail": _clip(v.detail if v else "", 900),
            "error": _clip(v.error or "", 1500) if v else "", "stop": t.stop_reason,
            "flags": [f for f in t.flags if not f.startswith("agent_error_detail:")],
            "fail": primary(t), "labels": labels(t), "tin": t.tokens_in, "tout": t.tokens_out,
            "wall": t.wall_s, "steps": _steps_with_reasoning(t, max_out, max_cmd),
            "final": _clip(last, 800) if t.stop_reason != "max_steps" else ""}


def _run(run_dir: str, max_out: int, max_cmd: int) -> Optional[Dict[str, Any]]:
    run_id = os.path.basename(run_dir)
    root = os.path.dirname(run_dir)
    trajs = load_trajectories(run_id, root)
    if not trajs:
        return None
    cfg = {}
    cp = os.path.join(run_dir, "config.json")
    if os.path.exists(cp):
        with open(cp, encoding="utf-8") as fh:
            cfg = json.load(fh)
    agents = sorted(set(t.agent for t in trajs))
    fa = analyze(trajs)
    agreement = []
    for p in sorted(glob.glob(os.path.join(run_dir, "agreement_*.json"))):
        with open(p, encoding="utf-8") as fh:
            agreement.append(json.load(fh))
    return {"id": run_id, "config": cfg, "agents": agents,
            "reference": set(agents) <= REFERENCE_AGENTS,
            "models": sorted(set(t.model for t in trajs if t.model)),
            "summary": summarize(trajs),
            "failures": {"n": fa["n"], "n_fail": fa["n_fail"], "primary": dict(fa["primary"]),
                         "any": dict(fa["any"]), "per_task": {k: dict(v) for k, v in fa["per_task"].items()}},
            "agreement": agreement,
            "tokens_out": sum(t.tokens_out for t in trajs),
            "trajectories": [_traj(t, max_out, max_cmd) for t in trajs]}


def collect(results_root: Optional[str] = None, runs: Optional[List[str]] = None,
            max_out: int = 1500, max_cmd: int = 2500) -> Dict[str, Any]:
    root = results_root or RESULTS_ROOT
    run_dirs = sorted(d for d in glob.glob(os.path.join(root, "*")) if os.path.isdir(os.path.join(d, "trajectories")))
    if runs:
        run_dirs = [d for d in run_dirs if os.path.basename(d) in runs]
    data_runs = [r for r in (_run(d, max_out, max_cmd) for d in run_dirs) if r]
    data_runs.sort(key=lambda r: (r["reference"], r["id"]))  # model runs first
    return {"version": __version__, "generated": time.strftime("%Y-%m-%d %H:%M"),
            "tasks": _tasks(), "quality": _quality(), "runs": data_runs,
            "failure_order": ORDER, "failure_desc": DESCRIPTIONS}


def render(data: Dict[str, Any]) -> str:
    blob = json.dumps(_json_safe(data), ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace("</", "<\\/").replace("<!--", "<\\!--")
    return TEMPLATE.replace("__ENVLAB_DATA__", blob)


def write_ui(out_path: Optional[str] = None, results_root: Optional[str] = None,
             runs: Optional[List[str]] = None, max_out: int = 1500) -> str:
    out = out_path or os.path.join(REPO_ROOT, "docs", "index.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    html = render(collect(results_root, runs, max_out=max_out))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>terminal-env-lab dashboard</title>
<style>
:root{--bg:#0f1216;--panel:#161b21;--panel2:#1c232b;--line:#2a333d;--text:#dfe5ec;--muted:#8a97a6;
--accent:#6cb4ff;--ok:#4cc38a;--bad:#ef6b6b;--warn:#e7b35a;--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
@media (prefers-color-scheme: light){:root{--bg:#f6f7f9;--panel:#fff;--panel2:#f0f2f5;--line:#dde2e8;--text:#1b2430;
--muted:#5d6b7b;--accent:#1f6fd1;--ok:#1d8a55;--bad:#c93b3b;--warn:#a66b00}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{padding:22px 28px 0;max-width:1280px;margin:0 auto}
h1{font-size:22px;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:17px;margin:0 0 12px}
h3{font-size:14px;margin:0 0 8px}
.sub{color:var(--muted);margin:0 0 16px;max-width:900px}
nav{display:flex;gap:4px;border-bottom:1px solid var(--line);max-width:1280px;margin:0 auto;padding:0 28px;flex-wrap:wrap}
nav button{background:none;border:0;color:var(--muted);padding:10px 14px;font:inherit;cursor:pointer;border-bottom:2px solid transparent}
nav button.on{color:var(--text);border-bottom-color:var(--accent)}
main{max-width:1280px;margin:0 auto;padding:20px 28px 60px}
.grid{display:grid;gap:14px}
.g4{grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
.g2{grid-template-columns:repeat(auto-fit,minmax(420px,1fr))}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px}
.kpi .v{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}
.kpi .l{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.muted{color:var(--muted)}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;border:1px solid var(--line);color:var(--muted);margin:0 4px 4px 0}
.pill.ok{color:var(--ok);border-color:color-mix(in srgb,var(--ok) 45%,transparent)}
.pill.bad{color:var(--bad);border-color:color-mix(in srgb,var(--bad) 45%,transparent)}
.pill.warn{color:var(--warn);border-color:color-mix(in srgb,var(--warn) 45%,transparent)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:12px}
td.n,th.n{text-align:right}
.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}
pre{font-family:var(--mono);font-size:12px;background:var(--panel2);border:1px solid var(--line);border-radius:8px;
padding:10px;overflow:auto;white-space:pre-wrap;word-break:break-word;margin:6px 0;max-height:420px}
select,input{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:6px 8px;font:inherit}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.banner{border:1px solid color-mix(in srgb,var(--warn) 50%,transparent);background:color-mix(in srgb,var(--warn) 10%,transparent);
border-radius:8px;padding:10px 14px;margin-bottom:14px}
.step{border-left:3px solid var(--line);padding:4px 0 4px 12px;margin:10px 0}
.step.e{border-left-color:var(--bad)}.step.b{border-left-color:var(--warn)}.step.k{border-left-color:var(--ok)}
.steph{font-size:12px;color:var(--muted)}
.said{font-style:italic;color:var(--muted);white-space:pre-wrap;margin:4px 0}
.list{max-height:640px;overflow:auto;border:1px solid var(--line);border-radius:8px}
.list div{padding:6px 10px;border-bottom:1px solid var(--line);cursor:pointer;font-family:var(--mono);font-size:12px;display:flex;justify-content:space-between;gap:8px}
.list div:hover{background:var(--panel2)}.list div.on{background:color-mix(in srgb,var(--accent) 18%,transparent)}
.split{display:grid;grid-template-columns:300px 1fr;gap:14px}
@media (max-width:860px){.split{grid-template-columns:1fr}.g2{grid-template-columns:1fr}}
svg text{fill:var(--muted);font-size:11px}
.cell{display:inline-block;width:14px;height:14px;border-radius:3px;margin:1px}
.hidden{display:none}
a{color:var(--accent)}
footer{color:var(--muted);font-size:12px;max-width:1280px;margin:0 auto;padding:0 28px 30px}
</style>
</head>
<body>
<header>
<h1>terminal-env-lab</h1>
<p class="sub">Seeded, verifiable terminal tasks with hidden-variant verifiers, anti-cheat hardening, and an evaluation harness
(pass@k with cluster-bootstrap CIs, failure taxonomy, judge-vs-expert agreement, GRPO-ready rewards).
Every number on this page is computed from files in the repo; sections without data name the command that produces them.</p>
</header>
<nav id="nav"></nav>
<main id="main"></main>
<footer id="foot"></footer>
<script id="envlab-data" type="application/json">__ENVLAB_DATA__</script>
<script>
"use strict";
const D = JSON.parse(document.getElementById("envlab-data").textContent);
const $ = (h) => { const t = document.createElement("template"); t.innerHTML = h.trim(); return t.content.firstChild; };
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const f3 = (x) => (x == null || Number.isNaN(x)) ? "n/a" : Number(x).toFixed(3);
const f2 = (x) => (x == null || Number.isNaN(x)) ? "n/a" : Number(x).toFixed(2);
const pct = (x) => (x == null || Number.isNaN(x)) ? "n/a" : Math.round(100 * x) + "%";
const ci = (c) => (!c || c[0] == null) ? "n/a" : "[" + f2(c[0]) + ", " + f2(c[1]) + "]";
const pill = (t, cls) => '<span class="pill ' + (cls || "") + '">' + esc(t) + "</span>";

const TABS = [["overview","Overview"],["tasks","Tasks & anti-cheat"],["results","Eval results"],["failures","Failures"],["explorer","Trajectory explorer"],["judge","Judge agreement"]];
let state = {tab: (location.hash || "#overview").slice(1), run: D.runs.length ? D.runs[0].id : null, tid: null, task: "", outcome: ""};

function nav() {
  const n = document.getElementById("nav"); n.innerHTML = "";
  TABS.forEach(([k, l]) => { const b = $('<button class="' + (state.tab === k ? "on" : "") + '">' + l + "</button>");
    b.onclick = () => { state.tab = k; location.hash = k; draw(); }; n.appendChild(b); });
}
function runObj() { return D.runs.find(r => r.id === state.run); }
function runPicker() {
  if (!D.runs.length) return "";
  return '<div class="row"><label class="muted">Run</label><select id="runsel">' + D.runs.map(r =>
    '<option value="' + esc(r.id) + '"' + (r.id === state.run ? " selected" : "") + ">" + esc(r.id) + " (" + esc((r.models.length ? r.models : r.agents).join(", ")) + ")" + "</option>").join("") +
    "</select></div>";
}
function bindRun() { const s = document.getElementById("runsel"); if (s) s.onchange = () => { state.run = s.value; state.tid = null; draw(); }; }
function refBanner(r) {
  return r && r.reference ? '<div class="banner"><b>Reference run, not a model.</b> Agent: ' + esc(r.agents.join(", ")) +
    ". Oracle = the task's reference solution (should pass 100%); noop = does nothing (should get 0 reward). These validate the harness, they are not model results.</div>" : "";
}
function noRuns() {
  return '<div class="card"><h3>No runs yet</h3><p class="muted">Run an evaluation, then regenerate this page:</p><pre>python3 -m envlab run --agent llm --seeds 5 --attempts 8 --workers 4 --run-id qwen_v1\npython3 -m envlab ui</pre></div>';
}

function overview() {
  const q = D.quality; const tasks = D.tasks;
  let nChecks = 0, nOk = 0, nCheats = 0;
  if (q) q.rows.forEach(r => Object.values(r.results).forEach(v => { nChecks++; if (v) nOk++; }));
  tasks.forEach(t => nCheats += t.cheats.length);
  const model = D.runs.filter(r => !r.reference);
  let h = '<div class="grid g4">';
  h += '<div class="card kpi"><div class="l">Tasks</div><div class="v">' + tasks.length + '</div><div class="muted">' + nCheats + " cheat scripts, all expected to fail</div></div>";
  h += '<div class="card kpi"><div class="l">Quality gate</div><div class="v ' + (q && q.passed ? "ok" : "bad") + '">' + (q ? (q.passed ? "PASSED" : "FAILED") : "not run") + '</div><div class="muted">' + (q ? nOk + "/" + nChecks + " checks over " + q.seeds.length + " seeds · " + esc(q.generated) : "python3 -m envlab check --seeds 4") + "</div></div>";
  h += '<div class="card kpi"><div class="l">Policy</div><div class="v">' + (q ? (q.policy.hack_commands - q.policy.missed.length) + "/" + q.policy.hack_commands : "n/a") + '</div><div class="muted">hack commands blocked' + (q ? " · " + (q.policy.safe_commands - q.policy.false_positives.length) + "/" + q.policy.safe_commands + " normal allowed" : "") + "</div></div>";
  if (model.length) { const r = model[0], o = r.summary.overall;
    h += '<div class="card kpi"><div class="l">' + esc(r.id) + " pass@1</div><div class=\"v\">" + f3(o["pass@1"]) + '</div><div class="muted">95% CI ' + ci(o["pass@1_ci"]) + " · " + o.trajectories + " trajectories</div></div>";
  } else h += '<div class="card kpi"><div class="l">Model results</div><div class="v muted">pending</div><div class="muted">no model run yet (placeholder, nothing invented)</div></div>';
  h += "</div>";
  h += '<div class="grid g2" style="margin-top:14px"><div class="card"><h2>Pipeline</h2><pre style="white-space:pre">seed -> generator -> workspace (protected files hashed)\n       -> verify untouched workspace = baseline\n       -> agent acts (policy check -> scrubbed sandbox, rlimits, process-group kill)\n       -> snapshot -> reject symlinks/FIFOs -> protected hashes -> task verifier\n            (hidden variant: seed + 1,000,003; agent code run in a subprocess;\n             expected values computed in the parent)\n       -> reward_binary, reward_partial = 0.9 * (score - baseline)/(1 - baseline)\n       -> report (pass@k, cluster-bootstrap CI) -> failures -> judge -> GRPO export</pre></div>';
  h += '<div class="card"><h2>Runs in this page</h2>' + (D.runs.length ? "<table><tr><th>run</th><th>agent / model</th><th class=n>traj.</th><th class=n>pass@1</th><th>95% CI</th></tr>" + D.runs.map(r =>
    "<tr><td>" + esc(r.id) + (r.reference ? " " + pill("reference", "warn") : "") + "</td><td>" + esc((r.models.length ? r.models : r.agents).join(", ")) + "</td><td class=n>" + r.summary.overall.trajectories + "</td><td class=n>" + f3(r.summary.overall["pass@1"]) + "</td><td>" + ci(r.summary.overall["pass@1_ci"]) + "</td></tr>").join("") + "</table>" : '<p class="muted">none yet</p>') + "</div></div>";
  return h;
}

function tasksTab() {
  const q = D.quality; let h = "";
  if (!q) h += '<div class="banner">No quality data. Run <code>python3 -m envlab check --seeds 4</code> then <code>python3 -m envlab ui</code>.</div>';
  D.tasks.forEach(t => {
    const rows = q ? q.rows.filter(r => r.task === t.id) : [];
    const cols = rows.length ? Object.keys(rows[0].results) : [];
    h += '<div class="card" style="margin-bottom:14px"><div class="row" style="justify-content:space-between"><h2 style="margin:0">' + esc(t.id) + "</h2><div>" +
      pill(t.difficulty) + pill(t.max_steps + " steps") + pill(t.timeout_s + "s/cmd") + t.tags.map(x => pill(x)).join("") + "</div></div>";
    h += '<div class="grid g2"><div><h3>Instruction (seed 0, exactly as the agent sees it)</h3><pre>' + esc(t.instruction) + "</pre>" +
      '<div class="muted">Workspace: ' + t.files.map(f => "<code>" + esc(f) + "</code>" + (t.protected.includes(f) ? " (protected)" : "")).join(", ") + "</div></div>";
    h += "<div><h3>Quality gate per seed</h3>";
    if (rows.length) {
      h += '<div style="overflow:auto"><table><tr><th>check</th>' + rows.map(r => '<th class=n>s' + r.seed + "</th>").join("") + "</tr>" +
        cols.map(c => "<tr><td>" + esc(c) + "</td>" + rows.map(r => '<td class="n ' + (r.results[c] ? "ok" : "bad") + '">' + (r.results[c] ? "PASS" : "FAIL") + "</td>").join("") + "</tr>").join("") +
        '<tr><td class="muted">do-nothing raw score (baseline)</td>' + rows.map(r => "<td class=n>" + f2(r.baseline) + "</td>").join("") + "</tr></table></div>";
      h += '<h3 style="margin-top:12px">Cheats: partial reward earned (all fail to pass)</h3><table><tr><th>cheat</th>' + rows.map(r => "<th class=n>s" + r.seed + "</th>").join("") + "</tr>" +
        t.cheats.map(c => "<tr><td>" + esc(c) + "</td>" + rows.map(r => { const v = r.cheats[c]; return '<td class="n ' + (v >= 0.4 ? "warn" : "") + '">' + f2(v) + "</td>"; }).join("") + "</tr>").join("") + "</table>" +
        '<p class="muted">Amber = a failing cheat still earns &ge;0.40 partial reward (see docs/REWARD_HACKS.md #7).</p>';
    } else h += '<p class="muted">no data</p>';
    h += "</div></div></div>";
  });
  return h;
}

function ciChart(rows) {
  const W = 560, rowH = 26, pad = 150, H = rows.length * rowH + 30, x = v => pad + v * (W - pad - 20);
  let s = '<svg viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="pass@1 with 95% CI per task">';
  [0, .25, .5, .75, 1].forEach(v => { s += '<line x1="' + x(v) + '" x2="' + x(v) + '" y1="4" y2="' + (H - 22) + '" stroke="var(--line)"/><text x="' + x(v) + '" y="' + (H - 6) + '" text-anchor="middle">' + v + "</text>"; });
  rows.forEach((r, i) => { const y = 14 + i * rowH; const lo = r.ci[0] == null ? r.p : r.ci[0], hi = r.ci[1] == null ? r.p : r.ci[1];
    s += '<text x="' + (pad - 8) + '" y="' + (y + 4) + '" text-anchor="end">' + esc(r.name) + "</text>";
    s += '<line x1="' + x(lo) + '" x2="' + x(hi) + '" y1="' + y + '" y2="' + y + '" stroke="var(--accent)" stroke-width="3" stroke-linecap="round" opacity=".45"/>';
    s += '<circle cx="' + x(r.p || 0) + '" cy="' + y + '" r="5" fill="var(--accent)"><title>' + esc(r.name) + ": pass@1 " + f3(r.p) + " CI " + ci(r.ci) + "</title></circle>"; });
  return s + "</svg>";
}

function resultsTab() {
  if (!D.runs.length) return noRuns();
  const r = runObj(), S = r.summary.tasks; const ks = [...new Set(Object.values(S).flatMap(t => Object.keys(t["pass@k"])))].map(Number).sort((a, b) => a - b).filter(k => k > 1);
  let h = runPicker() + refBanner(r);
  const cfg = r.config || {};
  h += '<div class="muted" style="margin-bottom:12px">' + esc([cfg.agent && "agent " + cfg.agent, cfg.model && "model " + cfg.model, cfg.agent === "llm" && cfg.temperature != null && "T=" + cfg.temperature, cfg.seeds && cfg.seeds + " instances/task", cfg.attempts && cfg.attempts + " attempts", cfg.started_at && "started " + cfg.started_at].filter(Boolean).join(" · ")) + "</div>";
  h += '<div class="grid g2"><div class="card"><h2>pass@1 per task (cluster-bootstrap 95% CI)</h2>' + ciChart(Object.entries(S).map(([k, t]) => ({name: k, p: t["pass@1"], ci: t["pass@1_ci"]}))) +
    '<p class="muted">CIs resample instances, not attempts: attempts on one instance are correlated, so treating them as independent would be too optimistic.</p></div>';
  h += '<div class="card"><h2>Learning signal (GRPO)</h2><table><tr><th>task</th><th class=n>learnable groups (binary)</th><th class=n>(partial)</th><th class=n>all-pass</th><th class=n>all-fail</th><th>verdict</th></tr>' +
    Object.entries(S).map(([k, t]) => { const v = t.learnable_groups_binary > 0 ? pill("signal", "ok") : (t.all_pass_groups === t.instances ? pill("HARDEN", "warn") : (t.all_fail_groups === t.instances ? pill("EASE", "bad") : pill("mixed", "warn")));
      return "<tr><td>" + esc(k) + "</td><td class=n>" + pct(t.learnable_groups_binary) + "</td><td class=n>" + pct(t.learnable_groups_partial) + "</td><td class=n>" + t.all_pass_groups + "</td><td class=n>" + t.all_fail_groups + "</td><td>" + v + "</td></tr>"; }).join("") +
    '</table><p class="muted">A group = one instance &times; k attempts. Zero reward variance &rArr; zero advantage &rArr; no gradient.</p></div></div>';
  h += '<div class="card" style="margin-top:14px;overflow:auto"><h2>Per-task table</h2><table><tr><th>task</th><th class=n>inst&times;att</th><th class=n>pass@1</th><th>95% CI</th>' + ks.map(k => "<th class=n>pass@" + k + "</th>").join("") +
    "<th>pooled Wilson CI</th><th class=n>mean partial</th><th class=n>within-inst. var</th><th class=n>mean steps</th><th>flags</th></tr>" +
    Object.entries(S).map(([k, t]) => "<tr><td>" + esc(k) + "</td><td class=n>" + t.instances + "&times;" + t.attempts_per_instance + "</td><td class=n>" + f3(t["pass@1"]) + "</td><td>" + ci(t["pass@1_ci"]) + "</td>" +
      ks.map(kk => "<td class=n>" + f3(t["pass@k"][String(kk)]) + "</td>").join("") + "<td>" + ci(t.pooled_wilson_ci) + "</td><td class=n>" + f3(t.mean_partial) + "</td><td class=n>" + f3(t.reward_variance_within) + "</td><td class=n>" + f2(t.mean_steps) + "</td><td>" +
      Object.entries(t.flags).map(([f, n]) => pill(f + " " + n, f === "verifier_error" ? "bad" : "")).join("") + "</td></tr>").join("") + "</table></div>";
  return h;
}

function failuresTab() {
  if (!D.runs.length) return noRuns();
  const r = runObj(), F = r.failures; let h = runPicker() + refBanner(r);
  const cats = D.failure_order.filter(c => F.any[c]);
  const max = Math.max(1, ...cats.map(c => F.primary[c] || 0));
  h += '<div class="grid g2"><div class="card"><h2>Primary failure label</h2><p class="muted">' + F.n_fail + " failures out of " + F.n + " trajectories</p>";
  h += cats.length ? cats.map(c => '<div style="margin:8px 0"><div class="row" style="justify-content:space-between;margin:0"><span>' + esc(c) + '</span><span class="muted">' + (F.primary[c] || 0) + " primary · " + F.any[c] + ' any</span></div><div style="background:var(--panel2);border-radius:4px;height:10px"><div style="background:var(--bad);opacity:.75;height:10px;border-radius:4px;width:' + (100 * (F.primary[c] || 0) / max) + '%"></div></div><div class="muted" style="font-size:12px">' + esc(D.failure_desc[c]) + "</div></div>").join("") : '<p class="ok">no failures</p>';
  h += '</div><div class="card"><h2>By task</h2><table><tr><th>task</th>' + cats.map(c => '<th class=n title="' + esc(c) + '">' + esc(c.replace(/_/g, " ")) + "</th>").join("") + "</tr>" +
    Object.entries(F.per_task).map(([t, m]) => "<tr><td>" + esc(t) + "</td>" + cats.map(c => "<td class=n>" + (m[c] || "") + "</td>").join("") + "</tr>").join("") + "</table>" +
    '<p class="muted">Open the explorer filtered by outcome to read examples, then write the mechanisms into FAILURES.md.</p></div></div>';
  return h;
}

function explorer() {
  if (!D.runs.length) return noRuns();
  const r = runObj(); const tasks = [...new Set(r.trajectories.map(t => t.task))];
  let list = r.trajectories.filter(t => (!state.task || t.task === state.task) && (!state.outcome || (state.outcome === "pass" ? t.passed : (state.outcome === "fail" ? !t.passed : t.fail === state.outcome))));
  if (!state.tid || !list.find(t => t.tid === state.tid)) state.tid = list.length ? list[0].tid : null;
  const outcomes = [["", "all"], ["pass", "passed"], ["fail", "failed"]].concat(D.failure_order.filter(c => r.failures.any[c]).map(c => [c, c]));
  let h = runPicker() + refBanner(r) + '<div class="row"><label class="muted">Task</label><select id="tsel"><option value="">all</option>' + tasks.map(t => "<option" + (t === state.task ? " selected" : "") + ">" + esc(t) + "</option>").join("") +
    '</select><label class="muted">Outcome</label><select id="osel">' + outcomes.map(([v, l]) => '<option value="' + v + '"' + (v === state.outcome ? " selected" : "") + ">" + esc(l) + "</option>").join("") + '</select><span class="muted">' + list.length + " trajectories</span></div>";
  h += '<div class="split"><div class="list" id="tlist">' + list.map(t => '<div data-tid="' + esc(t.tid) + '" class="' + (t.tid === state.tid ? "on" : "") + '"><span>' + esc(t.tid) + '</span><span class="' + (t.passed ? "ok" : "bad") + '">' + (t.passed ? "pass" : f2(t.rp)) + "</span></div>").join("") + "</div><div>";
  const t = r.trajectories.find(x => x.tid === state.tid);
  if (t) {
    h += '<div class="card"><div class="row" style="justify-content:space-between"><h2 style="margin:0">' + esc(t.tid) + "</h2><div>" + (t.passed ? pill("PASSED", "ok") : pill("FAILED", "bad")) + (t.fail ? pill(t.fail, "bad") : "") + t.flags.map(f => pill(f, "warn")).join("") + "</div></div>";
    h += '<div class="grid g4" style="margin:10px 0"><div><div class="muted">reward binary / partial</div><b>' + t.rb + " / " + f3(t.rp) + '</b></div><div><div class="muted">verifier score (baseline)</div><b>' + f3(t.score) + " (" + f3(t.base) + ')</b></div><div><div class="muted">stop reason · steps</div><b>' + esc(t.stop) + " · " + t.steps.length + '</b></div><div><div class="muted">tokens in/out · wall</div><b>' + t.tin + "/" + t.tout + " · " + f2(t.wall) + "s</b></div></div>";
    h += "<h3>Verifier checks</h3><div>" + Object.entries(t.checks).map(([k, v]) => pill(k + " " + f2(v), v === 1 ? "ok" : (v === 0 ? "bad" : "warn"))).join("") + "</div>" + (t.detail ? "<pre>" + esc(t.detail) + "</pre>" : "") + (t.error ? '<h3 class="bad">Verifier error (harness bug)</h3><pre>' + esc(t.error) + "</pre>" : "");
    h += '<h3 style="margin-top:12px">Steps</h3>' + (t.steps.length ? t.steps.map((s, i) => '<div class="step ' + (s.blocked ? "b" : (s.exit ? "e" : "k")) + '"><div class="steph">step ' + (i + 1) + " · " + (s.blocked ? "BLOCKED by policy (" + esc(s.rules.join(", ")) + ")" : "exit " + s.exit) + (s.timed_out ? " · TIMEOUT" : "") + " · " + f2(s.dur) + "s</div>" + (s.said ? '<div class="said">' + esc(s.said) + "</div>" : "") +
      "<pre>$ " + esc(s.cmd) + "</pre><details><summary class=\"muted\">output (" + s.out.length + " chars)</summary><pre>" + esc(s.out) + "</pre></details></div>").join("") : '<p class="muted">no commands were run</p>');
    if (t.final) h += '<h3>Final model message</h3><pre>' + esc(t.final) + "</pre>";
    if (t.replies && t.replies.length) h += '<details style="margin-top:10px"><summary><b>All model replies (' + t.replies.length + ")</b> " +
      '<span class="muted">content, finish_reason, end of reasoning</span></summary>' + t.replies.map((m, i) =>
      '<div class="step ' + (m.f === "length" || !m.c.trim() ? "e" : "k") + '"><div class="steph">reply ' + (i + 1) + " · " + (m.c.trim() ? m.c.length + " chars" : "EMPTY content") +
      (m.f ? " · finish_reason=" + esc(m.f) : "") + "</div>" + (m.r ? '<div class="said">…' + esc(m.r) + "</div>" : "") + (m.c.trim() ? "<pre>" + esc(m.c) + "</pre>" : "") + "</div>").join("") + "</details>";
    h += "</div>";
  } else h += '<p class="muted">no trajectory matches</p>';
  h += "</div></div>";
  return h;
}

function judgeTab() {
  if (!D.runs.length) return noRuns();
  const r = runObj(); let h = runPicker() + refBanner(r);
  h += '<div class="banner"><b>Single-rater caveat.</b> Labels come from one expert. Cohen\'s kappa here is judge-vs-one-expert agreement, not inter-rater agreement.</div>';
  if (!r.agreement.length) return h + '<div class="card"><h3>No agreement data for this run</h3><pre>python3 -m envlab judge --run-id ' + esc(r.id) + ' --judge rule\npython3 -m envlab label-template --run-id ' + esc(r.id) + ' --n 40\n# fill labels/' + esc(r.id) + '_labels.csv with 0/1\npython3 -m envlab agreement --run-id ' + esc(r.id) + ' --judge rule\npython3 -m envlab ui</pre></div>';
  r.agreement.forEach(a => {
    h += '<div class="card" style="margin-bottom:14px"><h2>' + esc(a.judge) + ' judge vs expert</h2><p class="muted">labels: ' + esc(a.labels) + "</p><table><tr><th>criterion</th><th class=n>n</th><th class=n>% agreement</th><th class=n>Cohen's kappa</th><th>95% CI</th><th>Landis-Koch</th><th class=n>expert + rate</th><th class=n>judge + rate</th></tr>" +
      Object.entries(a.criteria).map(([k, c]) => "<tr><td>" + esc(k) + "</td><td class=n>" + c.n + "</td><td class=n>" + f3(c.percent_agreement) + "</td><td class=n>" + f3(c.kappa) + "</td><td>" + ci(c.kappa_ci) + "</td><td>" + esc(c.band) + "</td><td class=n>" + f2(c.expert_pos_rate) + "</td><td class=n>" + f2(c.judge_pos_rate) + "</td></tr>").join("") + "</table></div>";
  });
  return h;
}

function draw() {
  if (!TABS.find(t => t[0] === state.tab)) state.tab = "overview";
  nav();
  const m = document.getElementById("main");
  m.innerHTML = ({overview, tasks: tasksTab, results: resultsTab, failures: failuresTab, explorer, judge: judgeTab})[state.tab]();
  bindRun();
  const ts = document.getElementById("tsel"); if (ts) ts.onchange = () => { state.task = ts.value; state.tid = null; draw(); };
  const os = document.getElementById("osel"); if (os) os.onchange = () => { state.outcome = os.value; state.tid = null; draw(); };
  const tl = document.getElementById("tlist"); if (tl) tl.onclick = (e) => { const d = e.target.closest("[data-tid]"); if (d) { state.tid = d.dataset.tid; draw(); } };
}
document.getElementById("foot").textContent = "Generated " + D.generated + " by python3 -m envlab ui (v" + D.version + "). Self-contained: no network requests.";
window.addEventListener("hashchange", () => { state.tab = location.hash.slice(1); draw(); });
draw();
</script>
</body>
</html>
"""
