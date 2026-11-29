# Reference solution: a hand-written parser (configparser would get several rules wrong).
cat > migrate.py <<'PYEOF'
#!/usr/bin/env python3
import json
import re
import sys

INLINE = re.compile(r"\s;.*$")
INT = re.compile(r"^-?\d+$")
FLOAT = re.compile(r"^-?\d+\.\d+$")
DUR = re.compile(r"^(\d+)([smh]?)$")
UNITS = {"": 1, "s": 1, "m": 60, "h": 3600}


def convert(key, value):
    if key.endswith("_list"):
        return [x.strip() for x in value.split(",") if x.strip()]
    if key.endswith("_timeout"):
        m = DUR.match(value)
        if m:
            return int(m.group(1)) * UNITS[m.group(2)]
    low = value.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if INT.match(value):
        return int(value)
    if FLOAT.match(value):
        return float(value)
    return value


def parse(text):
    out, section = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            out.setdefault(section, {})
            continue
        if "=" not in line or section is None:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        out[section][key] = convert(key, INLINE.sub("", value).strip())
    return out


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = parse(fh.read())
    with open(sys.argv[2], "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
PYEOF
python3 migrate.py legacy.ini config.json
head -c 400 config.json
