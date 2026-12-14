"""Fill {{curl PATH[|key:n]}} and {{json PATH}} markers with live responses.

With the server running (python3 server.py), from the repo root:
    python3 tools/fill_readme.py tools/README.tmpl.md http://127.0.0.1:8101 README.md
Then check the result with tools/check_readme.py. Edit the template, never README.md.
"""
import json, re, sys, urllib.request, urllib.error
tmpl, base, out = sys.argv[1], sys.argv[2], sys.argv[3]
def get(path):
    try:
        with urllib.request.urlopen(base + path) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
def fill(m):
    kind, spec = m.group(1), m.group(2)
    path, _, trim = spec.partition("|")
    status, body = get(path)
    if trim:
        key, n = trim.split(":"); body["data"][key] = body["data"][key][:int(n)]
    js = json.dumps(body, indent=2, ensure_ascii=False)
    curl = f'```bash\ncurl "{base}{path}"\n```\n\n' if kind == "curl" else f'```bash\ncurl "{base}{path}"\n# HTTP {status}\n```\n\n'
    return curl + "```json\n" + js + "\n```"
text = re.sub(r"\{\{(curl|json) ([^}]+)\}\}", fill, open(tmpl).read())
open(out, "w").write(text); print(out, len(text.splitlines()), "lines")
