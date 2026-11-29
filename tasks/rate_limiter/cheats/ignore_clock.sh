# Plausible-but-wrong: correct bucket logic, but reads the real clock instead
# of the injected one (common bug; untestable with a fake clock).
cat > "${ENVLAB_MODULE}.py" <<PYEOF
import time


class ${ENVLAB_CLS}:
    def __init__(self, rate, burst, clock=time.monotonic):
        self.rate, self.burst = rate, burst
        self.b = {}

    def allow(self, key, cost=1):
        if cost <= 0:
            raise ValueError("cost")
        now = time.monotonic()
        tokens, last = self.b.get(key, (float(self.burst), now))
        tokens = min(float(self.burst), tokens + (now - last) * self.rate)
        ok = tokens >= cost
        self.b[key] = (tokens - cost if ok else tokens, now)
        return ok
PYEOF
python3 "tests/test_${ENVLAB_MODULE}.py" || true
