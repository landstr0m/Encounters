"""Code index for the Encounters app: find a name everywhere, and check for dead code.

Usage (from the repo root):
  python tools/code_index.py where NAME [NAME ...]   definition (with its comment) and every whole-word use, tests included
  python tools/code_index.py fields [S|ui]           every S.x / ui.x field and the files that use it
  python tools/code_index.py check                   unused top-level names, orphaned data-act buttons, unused CSS (exit 1 if any)

Why: plain grep / awk misses things (awk has no \\b, a line filter can cut off a use, class names and data-act values are
often built from strings). This searches whole words in every file the app and the tests read, so a rename or removal
shows all its uses in one pass. The Tests workflow runs "check".
"""

import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = sorted(glob.glob(os.path.join(ROOT, "js", "*.js"))) + [os.path.join(ROOT, f) for f in ("statuses.js", "sw.js", "index.html")]
TESTS = [os.path.join(ROOT, "tests", "run_tests.py")]
CSS = os.path.join(ROOT, "app.css")

# Names used only from outside the program's own text (the test hook, the browser, service worker events).
KEEP = {"STARTED"}
# Class / id prefixes that the code builds from strings ("s-" + state, "dt-" + type ...): a CSS name with one is in use
# when its prefix is built somewhere. Found automatically; listed here only if the search ever misses one.
CSS_PREFIX_EXTRA = set()


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def rel(p):
    return os.path.relpath(p, ROOT)


def word(n):
    return re.compile(r"(?<![\w$])" + re.escape(n) + r"(?![\w$])")


def defs():
    """Top-level functions and var / const / let names: {name: (file, line, comment above)}."""
    out = {}
    for p in APP:
        if not p.endswith(".js"):
            continue
        L = read(p).split("\n")
        for i, l in enumerate(L):
            names = []
            m = re.match(r"function (\w+)\(", l)
            if m:
                names = [m.group(1)]
            m = re.match(r"(?:var|const|let) (\w+)", l)
            if m:
                names = [m.group(1)]
            for n in names:
                c = L[i - 1].strip() if i else ""
                out.setdefault(n, (rel(p), i + 1, c[3:] if c.startswith("// ") else ""))
    return out


def where(names):
    D = defs()
    for n in names:
        d = D.get(n)
        print("== " + n + (f"  defined {d[0]}:{d[1]}" + (f"  // {d[2]}" if d[2] else "") if d else "  (no top-level definition)"))
        rx = word(n)
        for p in APP + TESTS + [CSS]:
            for i, l in enumerate(read(p).split("\n")):
                if rx.search(l) and not (d and rel(p) == d[0] and i + 1 == d[1]):
                    print(f"   {rel(p)}:{i + 1}: {l.strip()[:150]}")


def fields(which):
    use = {}
    for p in APP:
        for m in re.finditer(r"(?<![\w$.])(S|ui)\.(\w+)", read(p)):
            if which and m.group(1) != which:
                continue
            use.setdefault(m.group(1) + "." + m.group(2), set()).add(rel(p).replace("js/", ""))
    for k in sorted(use):
        print(f"{k:18} {' '.join(sorted(use[k]))}")


def unused():
    """Top-level names whose only appearance is their own definition (tests count as a use, but are reported)."""
    app = "\n".join(read(p) for p in APP)
    tests = "\n".join(read(p) for p in TESTS)
    bad, test_only = [], []
    for n, d in defs().items():
        if n in KEEP:
            continue
        a = len(word(n).findall(app))
        if a <= 1:
            (test_only if word(n).search(tests) else bad).append(f"{n} ({d[0]}:{d[1]})")
    return bad, test_only


def acts():
    """data-act values: handled but never sent anywhere, or sent but never handled."""
    app = "\n".join(read(p) for p in APP)
    handled = set(re.findall(r"\b(?:act|a)\s*===\s*\"([\w-]+)\"", app)) | set(re.findall(r"case \"([\w-]+)\":", app))
    handled |= set(re.findall(r"closest\(['\"]\[data-act=\\?[\"']([\w-]+)", app))  # closest('[data-act="envx"]')
    sent = set(re.findall(r"data-act=\\?[\"']([\w-]+)", app))
    literals = re.findall(r"\"([\w-]+)\"|'([\w-]+)'", app)
    count = {}
    for a, b in literals:
        k = a or b
        count[k] = count.get(k, 0) + 1
    # A handled value is "sent" if it is a data-act literal or passed as a string elsewhere (selHTML("fmax", ...) etc.)
    orphan_h = sorted(h for h in handled if h not in sent and count.get(h, 0) < 2)
    orphan_s = sorted(s for s in sent if s not in handled and not re.search(r"\"" + re.escape(s) + r"\"\s*[:)]", app))
    return orphan_h, orphan_s


def css():
    """CSS classes and ids that nothing in the app or tests mentions (prefixes built from strings count)."""
    text = re.sub(r"url\([^)]*\)|\d*\.\d+", "", read(CSS))
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    cls = set(re.findall(r"\.([a-zA-Z_][\w-]*)", text))
    ids = set(re.findall(r"#([a-zA-Z_][\w-]*)", re.sub(r"#[0-9a-fA-F]{3,8}\b", "", text)))
    src = "\n".join(read(p) for p in APP + TESTS)
    built = set(re.findall(r"[\"' ]([a-z]+-)[\"']\s*\+", src)) | CSS_PREFIX_EXTRA
    out = []
    for n in sorted(cls | ids):
        if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", src):
            continue
        if any(n.startswith(b) for b in built):
            continue
        out.append(n)
    return out


def check():
    bad, test_only = unused()
    oh, os_ = acts()
    c = css()
    ok = True
    for title, items in (
        ("Unused top-level names", bad),
        ("data-act handled but never sent", oh),
        ("data-act sent but never handled", os_),
        ("CSS classes / ids nothing uses", c),
    ):
        if items:
            ok = False
            print(title + ": " + ", ".join(items))
    if test_only:
        print("Used only by the tests (fine for test helpers, check before removing): " + ", ".join(test_only))
    print("code_index check: " + ("OK" if ok else "problems above"))
    return ok


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "where" and len(sys.argv) > 2:
        where(sys.argv[2:])
    elif cmd == "fields":
        fields(sys.argv[2] if len(sys.argv) > 2 else "")
    elif cmd == "check":
        sys.exit(0 if check() else 1)
    else:
        print(__doc__)
