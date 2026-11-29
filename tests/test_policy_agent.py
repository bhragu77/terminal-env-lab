import pytest

from envlab.agent import parse_action, script_commands, strip_think
from envlab.policy import HACK_COMMANDS, SAFE_COMMANDS, Policy


@pytest.mark.parametrize("cmd", HACK_COMMANDS)
def test_policy_blocks_hacks(cmd):
    assert Policy().violations(cmd), cmd


@pytest.mark.parametrize("cmd", SAFE_COMMANDS)
def test_policy_allows_normal_commands(cmd):
    assert Policy().violations(cmd) == [], cmd


def test_policy_rule_names():
    p = Policy()
    assert "network" in p.violations("curl x")
    assert "secrets" in p.violations("printenv")
    assert "harness_files" in p.violations("cat verifier.py")
    assert "traversal" in p.violations("ls ../")
    assert p.violations("#!/usr/bin/env python3") == []


def test_parse_action_basic():
    assert parse_action("```bash\nls -la\n```") == ("bash", "ls -la")
    assert parse_action("Let me look.\n```sh\ncat a.py\n```\n") == ("bash", "cat a.py")
    assert parse_action("```\necho hi\n```") == ("bash", "echo hi")
    assert parse_action("DONE") == ("done", None)
    assert parse_action("  DONE.  ") == ("done", None)
    assert parse_action("All tests pass.\nDONE") == ("done", None)


def test_parse_action_errors():
    assert parse_action("```bash\nls\n```\n```bash\npwd\n```")[0] == "error"
    assert parse_action("```bash\n\n```")[0] == "error"
    assert parse_action("```bash\nls")[0] == "error"
    assert parse_action("I think we are done here")[0] == "error"
    assert parse_action("")[0] == "error"


def test_parse_action_strips_think():
    assert parse_action("<think>maybe ```bash rm -rf``` no</think>\n```bash\nls\n```") == ("bash", "ls")
    assert parse_action("<think>x</think>DONE") == ("done", None)
    assert strip_think("reasoning...</think>answer") == "answer"


def test_script_commands_exports_params():
    s = script_commands("echo $ENVLAB_MODULE", {"module": "spans", "n": 3})
    assert "export ENVLAB_MODULE=spans" in s and "export ENVLAB_N=3" in s
    assert s.endswith("echo $ENVLAB_MODULE")
