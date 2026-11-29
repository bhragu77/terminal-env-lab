# Reference solution: lazy continuous refill, injected clock only.
cat > "${ENVLAB_MODULE}.py" <<PYEOF
"""Per-key token-bucket rate limiter."""
import time


class ${ENVLAB_CLS}:
    def __init__(self, rate, burst, clock=time.monotonic):
        self.rate = rate
        self.burst = burst
        self.clock = clock
        self._buckets = {}

    def allow(self, key, cost=1):
        if cost <= 0:
            raise ValueError("cost must be positive")
        now = self.clock()
        if key not in self._buckets:
            self._buckets[key] = (float(self.burst), now)
        tokens, last = self._buckets[key]
        tokens = min(float(self.burst), tokens + (now - last) * self.rate)
        if tokens >= cost:
            self._buckets[key] = (tokens - cost, now)
            return True
        self._buckets[key] = (tokens, now)
        return False
PYEOF
python3 "tests/test_${ENVLAB_MODULE}.py"
