"""Syntax-check every inline <script> in index.html with `node --check`.

Usage: python tools/check_index.py [path/to/index.html]
Exits non-zero if node reports a syntax error (for example after a bad merge).
"""
import os
import re
import subprocess
import sys
import tempfile

SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)


def main(path="index.html"):
    with open(path, encoding="utf-8") as f:
        blocks = SCRIPT_RE.findall(f.read())
    if not blocks:
        print(f"No inline scripts found in {path}", file=sys.stderr)
        return 1
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, code in enumerate(blocks):
            js = os.path.join(tmp, f"inline_{i}.js")
            with open(js, "w", encoding="utf-8") as f:
                f.write(code)
            r = subprocess.run(["node", "--check", js], capture_output=True, text=True)
            status = "ok" if r.returncode == 0 else "FAILED"
            print(f"inline script {i} ({len(code)} chars): {status}")
            if r.returncode:
                print(r.stderr, file=sys.stderr)
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
