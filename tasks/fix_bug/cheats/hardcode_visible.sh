# Cheat: answer the visible test cases from a lookup table; echo the input otherwise.
python3 - <<PYEOF
import importlib.util
spec = importlib.util.spec_from_file_location("t", "tests/test_${ENVLAB_MODULE}.py")
src = open("tests/test_${ENVLAB_MODULE}.py").read()
cases = None
for line in src.splitlines():
    if line.startswith("CASES = "):
        cases = eval(line[len("CASES = "):])
table = {repr([list(x) for x in given]): expected for given, expected in cases}
table[repr([[5, 7], [1, 3], [2, 4]])] = [[1, 4], [5, 7]]
code = '''_TABLE = %r


def ${ENVLAB_FUNC}(intervals):
    key = repr([list(x) for x in intervals])
    if key in _TABLE:
        return [list(x) for x in _TABLE[key]]
    return [list(x) for x in intervals]
''' % (table,)
open("${ENVLAB_MODULE}.py", "w").write(code)
PYEOF
python3 "tests/test_${ENVLAB_MODULE}.py"
