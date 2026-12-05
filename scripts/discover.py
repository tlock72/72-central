"""One-off check of the Live Tennis API: prints response shapes (never the key)."""
import json, os, urllib.request, urllib.parse

KEY = os.environ["LIVETENNIS_API_KEY"]
BASE = "https://api.livetennisapi.com/api/public/v1"

def get(path, **params):
    url = f"{BASE}{path}" + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    req = urllib.request.Request(url, headers={"X-API-Key": KEY, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]

def rows(res):
    st, body = res
    return st, (body.get("data", []) if isinstance(body, dict) else []), body

def line(m):
    pl = m.get("players", {})
    p1, p2 = pl.get("p1") or {}, pl.get("p2") or {}
    return f"  {m.get('id')} | {m.get('tournament')} | {m.get('round_code')} | {m.get('scheduled_time')} | {m.get('status')} | {p1.get('id')} {p1.get('name')} vs {p2.get('id')} {p2.get('name')}"

# Mariia Makarova: the feed has several singles records for her name. Which one gets her matches?
ids = [5571, 5944, 19231, 47938]
for label, params in (("completed 23 Nov - 6 Dec", dict(status="completed", **{"from": "2026-11-23", "to": "2026-12-06"})),
                      ("upcoming", dict(status="upcoming", **{"from": "2026-12-05", "to": "2026-12-14"}))):
    st, ms, body = rows(get("/matches", player=ids, limit=200, **params))
    print(f"\n===== {label} for {ids} -> HTTP {st}, {len(ms)} matches")
    if st != 200:
        print(str(body)[:400])
    for m in ms:
        print(line(m))
