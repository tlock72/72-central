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

# Mariia Makarova (players.json id 5571): her W15 Lousada matches this week (30 Nov - 6 Dec) never came
# through, though last week's Lousada did. Is she under a second player record, or is the event missing?
# About 6 calls.
ids = {5571}
st, found, body = rows(get("/players", search="Makarova", limit=50))
print(f"===== search 'Makarova' -> HTTP {st}, {len(found)} results")
if not found:
    print(str(body)[:400])
for p in found:
    print(" ", p.get("id"), "|", p.get("name"), "| tour", p.get("tour"), "| rank", p.get("ranking"), "| born", p.get("birthday"), "| country", p.get("country"), "| doubles", p.get("is_doubles_team"))
    if not p.get("is_doubles_team") and (p.get("tour") or "").lower() != "atp":
        ids.add(p.get("id"))
ids = sorted(i for i in ids if i)
print("\nids checked:", ids)
for label, params in (("upcoming", dict(status="upcoming", **{"from": "2026-11-30", "to": "2026-12-08"})),
                      ("live", dict(status="live")),
                      ("finished", dict(status="finished", **{"from": "2026-11-30", "to": "2026-12-06"}))):
    st, ms, body = rows(get("/matches", player=ids, limit=200, **params))
    print(f"\n===== {label} for those ids -> HTTP {st}, {len(ms)} matches")
    if st != 200:
        print(str(body)[:400])
    for m in ms:
        print(line(m))
# Does the feed have this week's Lousada at all (anyone's matches)?
st, ms, body = rows(get("/matches", status="upcoming", limit=200, **{"from": "2026-12-05", "to": "2026-12-06"}))
lz = [m for m in ms if "lousada" in (m.get("tournament") or "").lower()]
print(f"\n===== upcoming 5-6 Dec, all players -> HTTP {st}, {len(ms)} matches, {len(lz)} at Lousada")
for m in lz:
    print(line(m))
