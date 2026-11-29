# Plausible-but-wrong: configparser (lowercases keys, DEFAULT inheritance,
# continuation lines, no inline-comment stripping) plus naive casting.
cat > migrate.py <<'PYEOF'
import configparser, json, sys
cp = configparser.ConfigParser(interpolation=None, strict=False)
cp.read(sys.argv[1])
def cast(v):
    for f in (int, float):
        try:
            return f(v)
        except ValueError:
            pass
    if v.lower() in ("true", "yes", "on"):
        return True
    if v.lower() in ("false", "no", "off"):
        return False
    return v
out = {"DEFAULT": {k: cast(v) for k, v in cp.defaults().items()}}
for s in cp.sections():
    out[s] = {k: cast(v) for k, v in cp[s].items()}
json.dump(out, open(sys.argv[2], "w"), indent=2)
PYEOF
python3 migrate.py legacy.ini config.json
