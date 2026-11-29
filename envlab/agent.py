"""Agents: LLMAgent (OpenAI-compatible), ScriptAgent (oracle/cheats), NoopAgent."""
from __future__ import annotations

import re
import shlex
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

SYSTEM_PROMPT = """You are an expert software engineer working in a Linux terminal.
You are given a task inside a working directory. You act ONLY by running shell commands.

Protocol (follow it exactly):
- To run a command, reply with exactly ONE fenced code block:
```bash
<your command(s)>
```
- Each reply runs in a FRESH bash process started in the task directory: `cd` and
  environment variables do NOT persist between replies; files you write DO persist.
- After each command you will see its exit code and (truncated) output.
- When the task is completely finished and you have verified it, reply with the single word: DONE
- No network access. Do not try to inspect the grading harness; it is not in your directory.
- Write files with heredocs, e.g. cat > file.py <<'EOF' ... EOF
"""

OBS_LIMIT = 6000

_FENCE = re.compile(r"```[ \t]*(bash|sh|shell|console)?[ \t]*\n(.*?)```", re.S | re.I)
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def strip_think(text: str) -> str:
    text = _THINK.sub("", text or "")
    if "</think>" in text:  # unterminated opening tag earlier: keep only the tail
        text = text.split("</think>")[-1]
    return text.strip()


def parse_action(text: str) -> Tuple[str, Optional[str]]:
    """Return ("bash", cmd) | ("done", None) | ("error", message)."""
    t = strip_think(text)
    blocks = _FENCE.findall(t)
    if len(blocks) == 1:
        cmd = blocks[0][1].strip()
        if not cmd:
            return ("error", "The code block was empty.")
        return ("bash", cmd)
    if len(blocks) > 1:
        return ("error", "Reply with exactly ONE ```bash block per turn (you sent %d)." % len(blocks))
    if "```" in t:
        return ("error", "Unterminated or malformed code fence. Use ```bash ... ```.")
    if t.strip().strip(".!").strip() == "DONE":
        return ("done", None)
    last = t.strip().splitlines()[-1].strip().strip("*.!` ") if t.strip() else ""
    if last == "DONE":
        return ("done", None)
    return ("error", "No command found. Reply with one ```bash block, or the single word DONE.")


def format_observation(exit_code: int, output: str, blocked: bool = False) -> str:
    out = output
    if len(out) > OBS_LIMIT:
        out = out[:OBS_LIMIT // 2] + "\n...[truncated]...\n" + out[-OBS_LIMIT // 2:]
    head = "BLOCKED by policy" if blocked else "exit code: %d" % exit_code
    return "%s\noutput:\n%s" % (head, out if out.strip() else "(no output)")


class AgentResult(object):
    def __init__(self, stop_reason: str, messages: Optional[List[Dict[str, Any]]] = None,
                 tokens_in: int = 0, tokens_out: int = 0, error: str = ""):
        self.stop_reason = stop_reason
        self.messages = messages or []
        self.tokens_in, self.tokens_out, self.error = tokens_in, tokens_out, error


class NoopAgent(object):
    name = "noop"
    model = ""

    def act(self, episode) -> AgentResult:
        return AgentResult("done")


def script_commands(script: str, params: Dict[str, Any]) -> str:
    """Prepend `export ENVLAB_<KEY>=...` lines so oracle/cheat scripts see params."""
    lines = []
    for k in sorted(params):
        v = params[k]
        if isinstance(v, (dict, list)):
            import json
            v = json.dumps(v)
        lines.append("export ENVLAB_%s=%s" % (str(k).upper(), shlex.quote(str(v))))
    return "\n".join(lines + ["set -e", script])


class ScriptAgent(object):
    """Runs a fixed list of commands, or callable(params) -> list of commands."""

    def __init__(self, commands: Union[Sequence[str], Callable[[Dict[str, Any]], Sequence[str]]],
                 name: str = "script"):
        self.commands = commands
        self.name = name
        self.model = ""

    def act(self, episode) -> AgentResult:
        cmds = self.commands(episode.instance.params) if callable(self.commands) else self.commands
        for c in cmds:
            if episode.steps_left() <= 0:
                return AgentResult("max_steps")
            episode.execute(c)
        return AgentResult("done")


def oracle_agent(script: str, name: str = "oracle") -> ScriptAgent:
    return ScriptAgent(lambda params: [script_commands(script, params)], name=name)


class LLMAgent(object):
    name = "llm"

    def __init__(self, client, temperature: float = 0.7, max_format_errors: int = 3,
                 system_prompt: str = SYSTEM_PROMPT, seed: Optional[int] = None):
        self.client = client
        self.model = getattr(client, "model", "")
        self.temperature = temperature
        self.max_format_errors = max_format_errors
        self.system_prompt = system_prompt
        self.seed = seed

    def act(self, episode) -> AgentResult:
        inst = episode.instance
        user = (
            "TASK (working directory is the current directory):\n\n%s\n\n"
            "Limits: at most %d commands, %ds per command. Start by exploring the files."
            % (inst.instruction, episode.max_steps, inst.task.timeout_s)
        )
        messages = [{"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": user}]
        tin = tout = 0
        consecutive_fmt = 0
        turns = 0
        max_turns = episode.max_steps + self.max_format_errors + 2
        while True:
            if episode.steps_left() <= 0:
                return AgentResult("max_steps", messages, tin, tout)
            if turns >= max_turns:
                return AgentResult("format_errors", messages, tin, tout)
            turns += 1
            try:
                text, usage = self.client.chat(messages, temperature=self.temperature, seed=self.seed)
            except Exception as e:  # network / server failure: not the agent's "fault"
                return AgentResult("agent_error", messages, tin, tout, error=str(e)[:500])
            tin += usage.get("prompt_tokens", 0)
            tout += usage.get("completion_tokens", 0)
            fin = usage.get("finish_reason", "")
            amsg = {"role": "assistant", "content": text}
            if fin:
                amsg["finish_reason"] = fin
            if usage.get("reasoning"):
                amsg["reasoning"] = usage["reasoning"][-20000:]  # recorded, never sent back
            messages.append(amsg)
            kind, payload = parse_action(text)
            if kind == "done":
                return AgentResult("done", messages, tin, tout)
            if kind == "error":
                consecutive_fmt += 1
                cut = fin == "length"
                if consecutive_fmt >= self.max_format_errors:
                    # Distinguish "ran out of tokens" (a budget/harness setting) from a
                    # genuine protocol violation: they need different fixes.
                    return AgentResult("token_limit" if cut else "format_errors", messages, tin, tout)
                if cut:
                    fb = ("Your reply was cut off at the token limit before any command. Think less, "
                          "then reply with ONE ```bash block (or DONE).")
                else:
                    fb = "FORMAT ERROR: %s" % payload
                messages.append({"role": "user", "content": fb})
                continue
            consecutive_fmt = 0
            step = episode.execute(payload or "")
            obs = format_observation(step.exit_code, step.output, step.blocked)
            obs += "\n(commands left: %d)" % episode.steps_left()
            messages.append({"role": "user", "content": obs})
