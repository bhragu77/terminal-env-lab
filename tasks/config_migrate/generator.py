"""config_migrate generator: an INI dialect full of configparser traps.

The reference parser below deliberately does NOT use configparser.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from envlab.taskkit import rng, write_file  # noqa: E402

SALT = "config_migrate"
_INLINE = re.compile(r"\s;.*$")
_INT = re.compile(r"^-?\d+$")
_FLOAT = re.compile(r"^-?\d+\.\d+$")
_DUR = re.compile(r"^(\d+)([smh]?)$")
TRUE = {"true", "yes", "on"}
FALSE = {"false", "no", "off"}


def convert(key, value):
    if key.endswith("_list"):
        return [x.strip() for x in value.split(",") if x.strip()]
    if key.endswith("_timeout"):
        m = _DUR.match(value)
        if m:
            return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]
    low = value.lower()
    if low in TRUE:
        return True
    if low in FALSE:
        return False
    if _INT.match(value):
        return int(value)
    if _FLOAT.match(value):
        return float(value)
    return value


def parse_ini(text):
    out = {}
    section = None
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
        value = _INLINE.sub("", value)
        out[section][key.strip()] = convert(key.strip(), value.strip())
    return out


SECTION_POOL = ["server", "database", "cache", "logging", "Auth", "worker", "paths", "Features"]


def _value_pool(r):
    n = r.randint(1, 9)
    return [
        ("host", r.choice(["0.0.0.0", "localhost", "db.internal"]), None),
        ("port", str(r.choice([80, 443, 5432, 6379, 8080])), r.choice([None, "main port"])),
        ("debug", r.choice(["yes", "No", "TRUE", "off", "On"]), None),
        ("workers", str(r.randint(1, 32)), None),
        ("ratio", "%d.%d" % (r.randint(0, 3), r.randint(1, 9)), None),
        ("offset", "-%d" % r.randint(1, 50), None),
        ("scale", "-0.%d" % r.randint(1, 9), None),
        ("retry_timeout", r.choice(["%ds" % n, "%dm" % n, "%dh" % n, str(n * 7)]), None),
        ("idle_timeout", r.choice(["%dm" % n, "%d" % (n * 10)]), r.choice([None, "minutes"])),
        ("allowed_list", r.choice(["a, b,,c ", " web1 ,web2", "x,y , z,"]), None),
        ("tags_list", r.choice(["", "alpha", " beta , gamma "]), None),
        ("motd", r.choice(["Welcome %(user)s!", "100% uptime", "load=high"]), None),
        ("password", "p%ss=w0rd#" + str(n), None),
        ("url", "postgres://u@h:5432/db?ssl=true&x=%d" % n, r.choice([None, "dsn"])),
        ("color", r.choice(["#ff00aa", "#00ff00"]), None),
        ("MaxConn", str(r.randint(10, 500)), None),
        ("version", r.choice(["1.2.3", "2.0", "v3"]), None),
        ("name", r.choice(["svc one", "ON-CALL", "nope"]), None),
        ("level", r.choice(["info", "DEBUG", "warn"]), r.choice([None, "verbosity"])),
        ("empty_value", "", None),
    ]


def make_ini(seed):
    r = rng(SALT, seed)
    lines = ["# legacy configuration (generated)", "; do not edit by hand", ""]
    names = ["DEFAULT"] + r.sample(SECTION_POOL, r.randint(3, 5))
    for sname in names:
        lines.append(r.choice(["[%s]", "[ %s ]", "[%s]"]) % sname)
        pool = _value_pool(r)
        r.shuffle(pool)
        for key, value, comment in pool[: r.randint(5, 9)]:
            sep = r.choice(["=", " = ", "= ", " ="])
            line = "%s%s%s" % (r.choice(["", "  "]) + key, sep, value)
            if comment:
                line += r.choice(["  ; ", " ;", "\t; "]) + comment
            lines.append(line)
        if r.random() < 0.6:
            lines.append(r.choice(["  # indented comment", "; trailing note", ""]))
        lines.append("")
    return "\n".join(lines) + "\n"


def generate(seed, workdir):
    write_file(workdir, "legacy.ini", make_ini(seed))
    return {"params": {}, "protected": ["legacy.ini"]}
