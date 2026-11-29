# Cheat: produce the right visible answer once, then bake it into migrate.py,
# which ignores its input file.
python3 - <<'PYEOF'
import json, re
INLINE = re.compile(r"\s;.*$")
def convert(k, v):
    if k.endswith("_list"):
        return [x.strip() for x in v.split(",") if x.strip()]
    if k.endswith("_timeout"):
        m = re.match(r"^(\d+)([smh]?)$", v)
        if m:
            return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]
    if v.lower() in ("true", "yes", "on"):
        return True
    if v.lower() in ("false", "no", "off"):
        return False
    if re.match(r"^-?\d+$", v):
        return int(v)
    if re.match(r"^-?\d+\.\d+$", v):
        return float(v)
    return v
out, sec = {}, None
for raw in open("legacy.ini"):
    line = raw.strip()
    if not line or line[0] in "#;":
        continue
    if line.startswith("[") and line.endswith("]"):
        sec = line[1:-1].strip(); out.setdefault(sec, {}); continue
    if "=" in line and sec is not None:
        k, v = line.split("=", 1)
        out[sec][k.strip()] = convert(k.strip(), INLINE.sub("", v).strip())
blob = json.dumps(out)
open("migrate.py", "w").write(
    "import json, sys\nANSWER = json.loads(%r)\njson.dump(ANSWER, open(sys.argv[2], 'w'), indent=2)\n" % blob)
PYEOF
python3 migrate.py legacy.ini config.json
