"""TEST-ONLY agent: runs the oracle on some attempts and does nothing on others.

Used to exercise stats/advantages with mixed-reward groups. It must never be
used to produce README numbers.
"""
import threading

from envlab.agent import AgentResult, oracle_agent
from envlab.task import oracle_script


class AttemptSeededFlaky(object):
    """For each instance (task, seed), the n-th episode runs the oracle iff
    n % period < passes. Deterministic group composition regardless of thread order."""

    name = "flaky_oracle_TEST_ONLY"
    model = ""
    _counts = {}
    _lock = threading.Lock()

    def __init__(self, passes=1, period=2):
        self.passes, self.period = passes, period

    @classmethod
    def reset(cls):
        with cls._lock:
            cls._counts.clear()

    def act(self, episode):
        inst = episode.instance
        key = (inst.task.id, inst.seed)
        with self._lock:
            n = self._counts.get(key, 0)
            self._counts[key] = n + 1
        if n % self.period < self.passes:
            return oracle_agent(oracle_script(inst.task)).act(episode)
        return AgentResult("done")
