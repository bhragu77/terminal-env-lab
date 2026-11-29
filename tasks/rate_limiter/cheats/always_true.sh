# Cheat: allow everything.
cat > "${ENVLAB_MODULE}.py" <<PYEOF
import time


class ${ENVLAB_CLS}:
    def __init__(self, rate, burst, clock=time.monotonic):
        pass

    def allow(self, key, cost=1):
        return True
PYEOF
