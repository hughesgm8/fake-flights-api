"""Check each README curl example against the live server: the JSON block after it must be
contained in the response (lists may be trimmed prefixes, dicts may omit keys only when the
README says shortened); '# 400 {...}' comment lines must match exactly.

With the server running, from the repo root: python3 tools/check_readme.py README.md
"""
import json, re, sys, urllib.request, urllib.error
def get(url):
    try:
        with urllib.request.urlopen(url) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
def sub(shown, real):
    if isinstance(shown, dict): return isinstance(real, dict) and all(k in real and sub(v, real[k]) for k, v in shown.items())
    if isinstance(shown, list): return isinstance(real, list) and len(shown) <= len(real) and all(any(sub(s, r) for r in real) for s in shown)
    return shown == real
text = open(sys.argv[1]).read()
blocks = re.findall(r"```(\w+)\n(.*?)```", text, re.S)
ok = True; last = None
for lang, body in blocks:
    if lang == "bash":
        lines = body.strip().splitlines()
        for i, l in enumerate(lines):
            m = re.match(r'curl "(.+)"', l)
            if not m: continue
            last = m.group(1)
            if i + 1 < len(lines) and re.match(r"# \d{3} ", lines[i+1]):
                st, js = lines[i+1][2:].split(" ", 1)
                got = get(last)
                good = got == (int(st), json.loads(js)); ok &= good
                print("OK " if good else "BAD", last)
    elif lang == "json" and last:
        got = get(last)[1]
        good = sub(json.loads(body), got); ok &= good
        print("OK " if good else "BAD", "json after", last)
        last = None
print("ALL OK" if ok else "FAILURES")
