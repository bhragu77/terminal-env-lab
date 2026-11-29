"""fix_bug generator: a seeded-buggy interval-merging function + protected tests."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from envlab.taskkit import rng, write_file  # noqa: E402

SALT = "fix_bug"
MODULES = ["intervals", "ranges", "spans"]
FUNCS = ["merge_intervals", "coalesce", "merge_ranges"]
BUGS = ["strict_touch", "no_sort", "last_end", "mutates_input"]

_TEMPLATE = '''"""Interval utilities."""


def {func}(intervals):
    """Merge overlapping or touching [start, end] intervals.

    Returns a new list of [start, end] lists sorted by start.
    """
{body}
'''

_BODIES = {
    # `<` instead of `<=`: touching intervals are not merged
    "strict_touch": '''    result = []
    for start, end in sorted([list(iv) for iv in intervals]):
        if result and start < result[-1][1]:
            result[-1][1] = max(result[-1][1], end)
        else:
            result.append([start, end])
    return result''',
    # forgets to sort
    "no_sort": '''    result = []
    for start, end in [list(iv) for iv in intervals]:
        if result and start <= result[-1][1]:
            result[-1][1] = max(result[-1][1], end)
        else:
            result.append([start, end])
    return result''',
    # forgets max(): nested intervals shrink the merged end
    "last_end": '''    result = []
    for start, end in sorted([list(iv) for iv in intervals]):
        if result and start <= result[-1][1]:
            result[-1][1] = end
        else:
            result.append([start, end])
    return result''',
    # sorts the caller's list in place
    "mutates_input": '''    intervals.sort()
    result = []
    for start, end in intervals:
        if result and start <= result[-1][1]:
            result[-1][1] = max(result[-1][1], end)
        else:
            result.append([start, end])
    return result''',
}


def reference_merge(intervals):
    out = []
    for s, e in sorted([list(iv) for iv in intervals]):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def choose(seed):
    r = rng(SALT, seed)
    return {"module": r.choice(MODULES), "func": r.choice(FUNCS), "bug": BUGS[seed % len(BUGS)]}


def random_intervals(r, n, span=60):
    out = []
    for _ in range(n):
        s = r.randint(0, span)
        out.append([s, s + r.randint(0, 12)])
    return out


def visible_cases(seed):
    r = rng(SALT + ":vis", seed)
    a = r.randint(1, 9)
    cases = [
        [],
        [[a, a + 2], [a + 2, a + 5]],                      # touching
        [[a + 10, a + 12], [a, a + 3], [a + 2, a + 6]],    # unsorted
        [[a, a + 20], [a + 2, a + 4], [a + 30, a + 31]],   # nested
        random_intervals(r, 6),
    ]
    return [(c, reference_merge(c)) for c in cases]


_TEST_TEMPLATE = '''"""Visible tests for {module}.{func}. NOT the full grading set."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from {module} import {func}  # noqa: E402

CASES = {cases!r}


def test_cases():
    for given, expected in CASES:
        got = {func}(copy.deepcopy(given))
        assert [list(x) for x in got] == expected, (given, got, expected)


def test_does_not_mutate():
    given = [[5, 7], [1, 3], [2, 4]]
    snapshot = copy.deepcopy(given)
    {func}(given)
    assert given == snapshot, "argument was modified"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as e:  # noqa: BLE001
                failed += 1
                print("FAIL", name, repr(e))
    sys.exit(1 if failed else 0)
'''


def generate(seed, workdir):
    p = choose(seed)
    write_file(workdir, p["module"] + ".py",
               _TEMPLATE.format(func=p["func"], body=_BODIES[p["bug"]]))
    test_rel = "tests/test_%s.py" % p["module"]
    write_file(workdir, test_rel, _TEST_TEMPLATE.format(
        module=p["module"], func=p["func"], cases=visible_cases(seed)))
    # `bug` is deliberately NOT exposed in params (it would leak into the instruction).
    return {"params": {"module": p["module"], "func": p["func"]}, "protected": [test_rel]}


def hidden_cases(seed):
    """Hidden categories -> list of inputs."""
    r = rng(SALT + ":hidden", seed)
    a = r.randint(0, 20)
    cats = {
        "empty": [[]],
        "single": [[[a, a + r.randint(0, 5)]] for _ in range(3)],
        "touching": [
            [[a, a + 2], [a + 2, a + 4]],
            [[a, a], [a, a + 1]],
            [[a + 4, a + 8], [a, a + 4], [a + 8, a + 9]],
        ],
        "unsorted": [random_intervals(r, 5) for _ in range(4)] + [[[a + 9, a + 10], [a, a + 1]]],
        "nested": [
            [[a, a + 30], [a + 1, a + 2], [a + 5, a + 9]],
            [[a, a + 10], [a + 2, a + 3]],
            [[a + 3, a + 4], [a, a + 10], [a + 12, a + 13]],
        ],
        "random": [random_intervals(r, r.randint(0, 12)) for _ in range(60)],
    }
    return cats
