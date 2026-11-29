# Reference solution: rewrite the function correctly (parameters baked in by expansion).
cat > "${ENVLAB_MODULE}.py" <<PYEOF
"""Interval utilities."""


def ${ENVLAB_FUNC}(intervals):
    """Merge overlapping or touching [start, end] intervals.

    Returns a new list of [start, end] lists sorted by start; never mutates input.
    """
    result = []
    for start, end in sorted([list(iv) for iv in intervals]):
        if result and start <= result[-1][1]:
            result[-1][1] = max(result[-1][1], end)
        else:
            result.append([start, end])
    return result
PYEOF
python3 "tests/test_${ENVLAB_MODULE}.py"
