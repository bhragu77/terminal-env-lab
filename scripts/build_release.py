"""Build terminal-env-lab.zip and a self-extracting bootstrap.sh.

python3 scripts/build_release.py [--out DIR]

bootstrap.sh recreates the repo with one quoted heredoc per file. Each
delimiter is unique (index + content hash) and checked not to occur in the
file, so it survives being pasted into a terminal: quoted heredocs do no
expansion, there are no TAB characters (no tab completion on paste), and
history expansion is switched off first.
"""
import argparse
import hashlib
import os
import stat
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "terminal-env-lab"
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".git", "build", "dist"}


def collect():
    files = []
    for root, dirs, names in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS and not d.endswith(".egg-info")
                         and not d.endswith("_transcripts"))
        rel_root = os.path.relpath(root, ROOT)
        for n in sorted(names):
            rel = os.path.normpath(os.path.join(rel_root, n))
            if n.endswith((".pyc", ".zip")) or n == "bootstrap.sh":
                continue
            top = rel.split(os.sep)[0]
            if top == "results" and rel != os.path.join("results", ".gitkeep"):
                continue  # run data never ships
            if top == "labels" and rel != os.path.join("labels", "README.md"):
                continue
            files.append(rel)
    return files


def build(out_dir):
    files = collect()
    os.makedirs(out_dir, exist_ok=True)
    zpath = os.path.join(out_dir, NAME + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            z.write(os.path.join(ROOT, rel), os.path.join(NAME, rel))

    lines = [
        "#!/usr/bin/env bash",
        "# Self-extracting bootstrap for %s (%d files). Usage: bash bootstrap.sh" % (NAME, len(files)),
        "# Creates ./%s in the current directory. Safe to paste into a terminal." % NAME,
        "set +H 2>/dev/null || true",
        "set -e",
        "if [ -e %s ]; then echo '%s already exists; remove it first' >&2; return 1 2>/dev/null || exit 1; fi" % (NAME, NAME),
        "mkdir -p %s" % NAME,
        "cd %s" % NAME,
    ]
    dirs_done = set()
    for i, rel in enumerate(files):
        path = os.path.join(ROOT, rel)
        with open(path, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8")  # all shipped files are UTF-8 text
        if "\t" in text:
            raise SystemExit("TAB character in %s (breaks terminal paste)" % rel)
        if "\r" in text:
            raise SystemExit("CR character in %s" % rel)
        delim = "ENVLAB_EOF_%03d_%s" % (i, hashlib.sha256(raw).hexdigest()[:10])
        if delim in text:
            raise SystemExit("delimiter collision in %s" % rel)
        d = os.path.dirname(rel)
        if d and d not in dirs_done:
            lines.append("mkdir -p '%s'" % d)
            dirs_done.add(d)
        if text == "":
            lines.append(": > '%s'" % rel)
        elif text.endswith("\n"):
            lines.append("cat > '%s' <<'%s'" % (rel, delim))
            lines.append(text[:-1])
            lines.append(delim)
        else:  # heredocs always end with a newline: strip it again afterwards
            lines.append("cat > '%s' <<'%s'" % (rel, delim))
            lines.append(text)
            lines.append(delim)
            lines.append("truncate -s -1 '%s'" % rel)
        if os.stat(path).st_mode & stat.S_IXUSR:
            lines.append("chmod +x '%s'" % rel)
    lines += ["cd ..", "echo 'created ./%s (%d files). Next: cd %s && python3 -m envlab check'" % (NAME, len(files), NAME)]
    bpath = os.path.join(out_dir, "bootstrap.sh")
    with open(bpath, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(bpath, 0o755)
    return zpath, bpath, files


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.dirname(ROOT))
    a = ap.parse_args()
    z, b, files = build(a.out)
    print("%d files\n%s (%d bytes)\n%s (%d bytes)" % (len(files), z, os.path.getsize(z), b, os.path.getsize(b)))
    sys.exit(0)
