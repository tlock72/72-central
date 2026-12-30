"""
"""
import html, json, os, re, time, unicodedata, urllib.parse, urllib.request
from http.cookiejar import CookieJar
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

SITE = "https://te.tournamentsoftware.com"
UA = ""
PAUSE = 5
UK = ZoneInfo("Europe/London")
NOW = datetime.now(timezone.utc)
UK_NOW = NOW.astimezone(UK)
T = UK_NOW.date()

# every 72 player born 2010 or later: id -> name as Tennis Europe spells it (alternatives split by |)
PLAYERS = {
    "qi": "Hongjin Qi|Hongjing Qi", "pinera": "Paola Pinera Celorio|Paola Pinera", "fazekas": "Vencel Fazekas",
    "skryp": "Violetta Skryp", "choi": "Fu Wang Choi", "mmakarova": "Mariia Makarova", "vmakarova": "Varvara Makarova",
    "dotsenko": "Ekaterina Dotsenko", "drijver": "Laurens Drijver", "lin": "Yu Jun Lin", "daraban": "Luca Daraban",
    "newman": "Welles Newman", "tarlazzi": "Diego Tarlazzi", "kanabar": "Jensi Kanabar|Jensi Dipakbhai Kanabar",
    "farkxodov": "Saidaslam Farkxodov", "kurylova": "Nicole Kurylova", "iwasa": "Ayaka Iwasa",
    "mateo": "Jorge Mateo Moreno|Jorge Mateo", "davies": "Fletcher Davies", "momot": "Henry Momot", "liu": "Xichen Liu",
    "luchetti": "Giulia Luchetti", "guslinskaia": "Arina Guslinskaia",
    "kiran": "Srishti Kiran",
}
KNOWN = {"momot": "84A53D21-B1AC-4757-BE1B-0896A13174DD", "davies": "6B0C03DA-40B9-4FC3-9768-0FCD24CFEA83",
         "luchetti": "2F65EB7D-F034-4088-A2F5-86292F475429",
         "guslinskaia": "F1F8B97C-5585-4E28-906C-D60DEC860AF9", "kiran": "3AA20B4E-0678-45E7-9F2A-985D2787BF3E"}
ROUNDS = {"round of 128": "R128", "round of 64": "R64", "round of 32": "R32", "round of 16": "R16",
          "quarter final": "QF", "quarter-final": "QF", "semi final": "SF", "semi-final": "SF", "final": "Final"}

jar = CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


class Stop(Exception):
    pass


def fetch(path, data=None):
    time.sleep(PAUSE)
    req = urllib.request.Request(SITE + path, data=data, headers={"User-Agent": UA, "Accept": "text/html"})
    with opener.open(req, timeout=40) as r:
        body = r.read().decode("utf-8", "replace")
        if "/cookiewall" in r.geturl():
            raise Stop("cookie page shown instead of data")
        return body


def consent():
    # the same choice as a visitor: only the essential 'basic functionality' cookies
    data = urllib.parse.urlencode({"ReturnUrl": "/", "SettingsOpen": "true", "CookiePurposes": "1"}).encode()
    fetch("/cookiewall/Save", data)


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().replace("-", " ").split())


def find_profile(names):
    for name in names.split("|"):
        page = fetch("/find/player?q=" + urllib.parse.quote(name))
        hits = {g.upper() for g, n in re.findall(r'player-profile/([0-9A-Fa-f-]{36})"[^>]*>\s*<span class="nav-link__value">([^<]+)', page)
                if norm(html.unescape(n)) == norm(name)}
        if len(hits) == 1:
            return hits.pop()
        if len(hits) > 1:
            print("more than one Tennis Europe profile called", name, "- skipping")
            return None
    return None


def short(full):
    parts = full.split()
    if not parts:
        return ""
    last = " ".join(p.title() if p.isupper() else p for p in parts[1:]) or parts[0]
    return f"{parts[0][0]}. {last}" if len(parts) > 1 else last


def round_label(draw, title):
    t = (title or "").strip()
    r = ROUNDS.get(t.lower())
    if not r:
        m = re.match(r"round (\d+)", t.lower())
        r = f"R{m[1]}" if m else t
    d = (draw or "").strip()
    if d.lower().startswith("group"):
        return f"{d} · {r}"
    if "qualif" in d.lower():
        return "Q-" + r
    if "playoff" in d.lower() or "consolation" in d.lower():
        return "Playoff " + r
    return r


def parse(page, rid, names):
    soup = BeautifulSoup(page, "html.parser")
    mine = [set(norm(n).split()) for n in names.split("|")]
    out = []
    tour = start = end = link = event = draw = None
    category = ""
    for el in soup.find_all(["h4", "h5", "div", "small", "span"]):
        cls = el.get("class") or []
        if el.name == "h4" and "media__title" in cls:
            a = el.find("a")
            tour = (a.get("title") if a else el.get_text(strip=True)) or ""
            link = SITE + a["href"] if a and a.get("href", "").startswith("/") else None
            start = end = None; event = draw = None; category = ""
        elif el.name == "small" and "media__subheading--muted" in cls:
            ts = [t.get("datetime", "")[:10] for t in el.find_all("time")]
            if len(ts) == 2:
                start, end = (datetime.strptime(x, "%Y-%m-%d").date() for x in ts)
        elif el.name == "span" and "tag--soft" in cls and tour:
            category = el.get_text(" ", strip=True)
        elif el.name == "h4" and "module-divider" in cls:
            event = el.get_text(" ", strip=True).replace("Event:", "").strip(); draw = None
        elif el.name == "h5" and "module-divider" in cls:
            draw = el.get_text(" ", strip=True)
        elif el.name == "div" and "match" in cls and tour and event:
            if not re.match(r"^[BG]S", event):
                continue  # singles only
            rows = el.select(".match__row")
            if len(rows) != 2:
                continue
            players = [[n.get_text(" ", strip=True) for n in r.select(".match__row-title-value-content .nav-link__value")] for r in rows]
            side = next((i for i, ps in enumerate(players) if any(any(set(norm(p).split()) >= m for m in mine) for p in ps)), None)
            if side is None or not players[1 - side] or players[1 - side][0].lower() == "bye":
                continue
            opp = short(players[1 - side][0])
            foot = [x.get_text(" ", strip=True) for x in el.select(".match__footer-list-item .nav-link__value")]
            dm = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{1,2}:\d{2}))?", " ".join(foot))
            date = datetime(int(dm[3]), int(dm[2]), int(dm[1])).date() if dm else None
            court = next((f for f in foot if not re.search(r"\d{2}/\d{2}/\d{4}", f)), "")
            status = rows[side].select_one(".match__status")
            res = (status.get_text(strip=True).upper() if status else "")
            text = el.get_text(" ", strip=True).lower()
            base = {"matchId": f"te-{rid}-{tour}-{event}-{draw}-{(el.select_one('.match__header-title') or el).get_text(' ', strip=True)}",
                    "source": "te", "tournament": tour, "link": link, "time": "",
                    "category": f"Tennis Europe · U{re.sub(r'[^0-9]', '', event)} · {category}".strip(" ·"),
                    "round": round_label(draw, (el.select_one(".match__header-title") or el).get_text(" ", strip=True))}
            if res in ("W", "L"):
                if not date:
                    continue
                won = res == "W"
                sets = []
                for ul in el.select(".match__result ul.points"):
                    cells = [c.get_text(strip=True) for c in ul.select("li")]
                    if len(cells) == 2 and all(c.isdigit() for c in cells):
                        a, b = (cells[side], cells[1 - side])
                        sets.append(f"{a}-{b}" if won else f"{b}-{a}")
                score = ", ".join(sets)
                if "retired" in text:
                    score += " ret."
                if "walkover" in text:
                    base["round"] += " (walkover)"
                sides = dict(p1="", p1Id=rid, p2=opp, p2Id=None) if won else dict(p1=opp, p1Id=None, p2="", p2Id=rid)
                out.append(dict(base, date=date.isoformat(), status="finished", score=score, winner=1, **sides,
                                **({"court": court} if court else {})))
            else:
                if not date:
                    if start and end and start <= T <= end:
                        date = T
                    elif start and start > T:
                        date = start
                    else:
                        continue
                if date < T:
                    continue  # never got a result: leave it out
                slot = ", ".join(x for x in [court, dm[4] if dm and dm[4] else ""] if x)
                out.append(dict(base, date=date.isoformat(), status="scheduled", score="", winner=None,
                                p1="", p1Id=rid, p2=opp, p2Id=None, slot=slot))
    return out


def ranking(pid):
    """The Tennis Europe Ranking table on the profile (not the Race to Monte-Carlo table below it).
    Also returns the link to the player's own page in that ranking (used for past weeks), or None."""
    page = fetch(f"/player-profile/{pid}/ranking")
    soup = BeautifulSoup(page, "html.parser")
    links = sorted(set(re.findall(r'href="/ranking/player\.aspx\?id=(\d+)&(?:amp;)?player=(\d+)"', page)))
    week = None
    for tbl in soup.find_all("table"):
        trs = tbl.find_all("tr")
        cells = [[c.get_text(" ", strip=True).lower() for c in tr.find_all(["th", "td"])] for tr in trs]
        hi = next((i for i, c in enumerate(cells) if "rank" in c), None)
        if hi is None:
            continue
        # the table's own title: a heading inside it, or the rows above the column names, else the heading before it
        inner = tbl.find(["caption", "h2", "h3", "h4", "h5"])
        title = (inner.get_text(" ", strip=True) if inner else "") or " ".join(" ".join(c) for c in cells[:hi])
        if not title:
            prev = tbl.find_previous(["h2", "h3", "h4", "h5", "caption"])
            title = prev.get_text(" ", strip=True) if prev else ""
        if "tennis europe ranking" not in title.lower() or "race" in title.lower():
            continue
        heads = cells[hi]
        wk = re.search(r"\b(\d{1,2})-(\d{4})\b", title)
        if wk:
            week = date.fromisocalendar(int(wk[2]), int(wk[1]), 1).isoformat()
        rows = []
        for tr in trs[hi + 1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if len(cells) != len(heads):
                continue
            row = dict(zip(heads, cells))

            def num(k):
                m = re.match(r"\d+", row.get(k) or "")
                return int(m[0]) if m else None
            best = re.match(r"(\d+)\s+(\d{1,2})-(\d{4})", row.get("best") or "")
            rows.append({"cat": row.get("category") or cells[0], "rank": num("rank"), "week": week,
                         "high": int(best[1]) if best else num("best"),
                         "highWeek": date.fromisocalendar(int(best[3]), int(best[2]), 1).isoformat() if best else None,
                         "pts": num("total points") or num("points")})
        return [r for r in rows if r["rank"]], links
    return [], links


def running(kind, day):
    """Tennis Europe events in the Tour Schedule running on `day` with someone of ours entered: [(event, {ids})]."""
    try:
        events = json.load(open("schedule.json")).get("events") or []
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    return [(e, {p["id"] for p in e[kind]}) for e in events
            if e.get("tour") == "te" and e.get(kind) and e.get("start", "9") <= day.isoformat() <= e.get("end", "")]


def entered(kind):
    """Ids entered in a Tennis Europe event running today or tomorrow. kind: "e72" or "esc"."""
    return {i for d in (T, T + timedelta(days=1)) for _, ids in running(kind, d) for i in ids}


def parse_order(page, event, day, players, ids):
    """Our juniors' singles still to be played, from one day of a tournament's matches page.
    Strict: a card is used only if the singles event, the round, our junior and one opponent can all be read.
    Returns (matches, ids already shown as played, number of match cards on the page)."""
    soup = BeautifulSoup(page, "html.parser")
    mine = {rid: [set(norm(n).split()) for n in players[rid].split("|")] for rid in ids if rid in players}
    out, played, cards, start = [], set(), 0, ""
    for el in soup.find_all(["h3", "h4", "h5", "div"]):
        cls = el.get("class") or []
        if el.name != "div" or "match" not in cls:
            head = el.get_text(" ", strip=True)
            if re.fullmatch(r"\d{1,2}:\d{2}", head):
                start = head   # matches are grouped under their start time
            elif any("divider" in c or "group__header" in c for c in cls):
                start = ""
            continue
        cards += 1
        header = el.select_one(".match__header")
        rows = el.select(".match__row")
        if not header or len(rows) != 2:
            continue
        head = header.get_text(" ", strip=True)
        ev = re.search(r"\b([BG])S\s*(\d{2})\b", head)
        low = head.lower()
        rnd = next((ROUNDS[k] for k in sorted(ROUNDS, key=len, reverse=True) if re.search(rf"\b{k}\b", low)), None)
        if not ev or not rnd:
            continue
        names = [[n.get_text(" ", strip=True) for n in r.select(".match__row-title-value-content .nav-link__value")] for r in rows]
        found = [(rid, i) for rid, wanted in mine.items() for i, ps in enumerate(names)
                 if len(ps) == 1 and any(set(norm(ps[0]).split()) >= w for w in wanted)]
        if len(found) != 1:
            continue
        rid, side = found[0]
        opp = names[1 - side]
        if len(opp) != 1 or opp[0].lower() == "bye":
            continue
        if any(el.select_one(s) for s in (".match__status", ".match__result ul.points li")):
            played.add(rid)
            continue
        foot = [x.get_text(" ", strip=True) for x in el.select(".match__footer-list-item .nav-link__value")]
        when = re.search(r"(\d{2})/(\d{2})/(\d{4})", " ".join(foot))
        if when and f"{when[3]}-{when[2]}-{when[1]}" != day.isoformat():
            continue   # the page is showing another day
        court = next((f for f in foot if not re.search(r"\d{2}/\d{2}/\d{4}|^\d{1,2}:\d{2}$", f)), "")
        court = court.rsplit(" - ", 1)[-1]
        out.append({"matchId": f"te-oop-{rid}-{day.isoformat()}-{rnd}", "source": "te", "tournament": event["name"],
                    "link": event.get("link"), "time": "",
                    "category": f"Tennis Europe · U{ev[2]} · {event.get('cat') or ''}".strip(" ·"),
                    "round": rnd, "date": day.isoformat(), "status": "scheduled", "score": "", "winner": None,
                    "p1": "", "p1Id": rid, "p2": short(opp[0]), "p2Id": None,
                    "slot": ", ".join(x for x in (court, start) if x)})
    return out, played, cards


def order_of_play(kind, players):
    """Today's and tomorrow's matches from the tournament's own pages, as a junior's profile only lists what has
    been played. Returns (matches, ids to keep as they were: page not read or card now played, a log of each page)."""
    matches, keep, log = [], set(), []
    for day in (T, T + timedelta(days=1)):
        for event, ids in running(kind, day):
            gid = re.search(r"id=([0-9A-Fa-f-]{36})", event.get("link") or "")
            if not gid:
                continue
            row = {"event": event["name"], "date": day.isoformat()}
            log.append(row)
            try:
                page = fetch(f"/tournament/{gid[1]}/Matches/{day.strftime('%Y%m%d')}")
                got, played, row["cards"] = parse_order(page, event, day, players, ids)
                row["ours"] = len(got) + len(played)
                matches += got
                keep |= played
            except Stop:
                raise
            except Exception as e:
                print("order of play failed", event["name"], day, e)
                row["error"] = str(e)[:100]
                keep |= ids
    # the same pairing on both days means the page ignored the date: trust neither
    seen = [(m["p1Id"], m["p2"], m["round"]) for m in matches]
    return [m for m, k in zip(matches, seen) if seen.count(k) == 1], keep, log


def watch_people():
    """Scouting Corner watch list juniors linked to a Tennis Europe profile by prospects.py: ({corner.json key: names},
    {key: profile id}). Their matches go to te_sc.json for the watch list's "Scores & results", never to the 72 pages."""
    try:
        corner = json.load(open("corner.json"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}, {}
    names, ids = {}, {}
    for k, p in (corner.get("players") or {}).items():
        lt = (p.get("links") or {}).get("te") or {}
        if lt.get("status") == "linked" and lt.get("id") and p.get("name"):
            names[k] = "|".join(dict.fromkeys([p["name"], p.get("typed") or p["name"]]))
            ids[k] = lt["id"]
    return names, ids


def main(path="te.json", players=None, known=None, ranks=True):
    players = PLAYERS if players is None else players
    known = KNOWN if known is None else known
    try:
        data = json.load(open(path))
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    previous = {m["matchId"]: m for m in data.get("matches") or []}
    # a full check once a day, from 07:30 UK. In between, a quick check every hour (until 22:00 UK) re-reads only
    # juniors entered in an event running today, or with a match yesterday or later, as matches are often
    # listed after the morning check (first round, Junior Masters round robin).
    only = None
    if (UK_NOW.hour, UK_NOW.minute) < (7, 30):
        print("Tennis Europe: before 07:30 UK"); return
    if data.get("day") == T.isoformat():
        busy = {m.get("p1Id") or m.get("p2Id") for m in previous.values() if m["date"] >= (T - timedelta(days=1)).isoformat()}
        busy |= entered("e72" if path == "te.json" else "esc") & set(players)
        quick = data.get("quick")
        due = not quick or NOW - datetime.fromisoformat(quick.replace("Z", "+00:00")) >= timedelta(minutes=55)
        if not busy or not due or UK_NOW.hour >= 22:
            print("Tennis Europe already checked today - next check later"); return
        only = busy
        data["quick"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
        print("Tennis Europe quick check for", ", ".join(sorted(busy)))
    data["day"] = T.isoformat()
    profiles = data.setdefault("profiles", {})
    found = {}
    keep = set()
    try:
        consent()
        for rid, names in players.items():
            if only is not None and rid not in only:
                continue
            pid = known.get(rid) if path != "te.json" else (profiles.get(rid) or known.get(rid))
            if not pid:
                if profiles.get(rid + ":none") and T.day > 7:
                    continue  # no Tennis Europe profile; looked again on the first days of each month
                pid = find_profile(names)
                if not pid:
                    profiles[rid + ":none"] = T.isoformat(); continue
                profiles[rid] = pid
                profiles.pop(rid + ":none", None)
            profiles[rid] = pid  # also the ids in KNOWN, so te_rank_list.py and schedule.py can match them
            try:
                # early January: a tournament that began in December is still on last year's page
                pages = [""] + ([f"/{T.year - 1}"] if T.month == 1 and T.day <= 10 else [])
                for m in [m for y in pages for m in parse(fetch(f"/player-profile/{pid}/tournaments{y}"), rid, names)]:
                    if m["date"] >= (T - timedelta(days=7)).isoformat() and m["date"] <= (T + timedelta(days=3)).isoformat():
                        found[m["matchId"]] = m
            except Stop:
                raise
            except Exception as e:
                print("failed", rid, e)
            if only is None and ranks:
                # rank and career high per category (profile page); kept as it was if the page can't be read
                try:
                    rows, _ = ranking(pid)
                    if rows:
                        data.setdefault("ranks", {})[rid] = rows
                except Stop:
                    raise
                except Exception as e:
                    print("ranking failed", rid, e)
        upcoming, keep, data["oop"] = order_of_play("e72" if path == "te.json" else "esc", players)
        for row in data["oop"]:
            print("order of play", row)
        for m in upcoming:
            # the junior's own profile wins if it already has that day's match
            if not any(x["date"] == m["date"] and m["p1Id"] in (x.get("p1Id"), x.get("p2Id")) for x in found.values()):
                found[m["matchId"]] = m
    except Stop as e:
        print(e, "- keeping yesterday's data")
        with open(path, "w") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        return "stopped"
    keep_from = (T - timedelta(days=7)).isoformat()
    for mid, m in previous.items():
        if only is not None and (m.get("p1Id") or m.get("p2Id")) not in only and m["date"] >= keep_from:
            found.setdefault(mid, m)   # quick check: everyone else's matches stay as they were
        elif m.get("manual"):
            # added by hand: stays until Tennis Europe lists that junior's match that day, or the day passes
            pid = m.get("p1Id") or m.get("p2Id")
            listed = any(x["date"] == m["date"] and pid in (x.get("p1Id"), x.get("p2Id")) for x in found.values())
            if not listed and (m["date"] >= T.isoformat() or (m["status"] == "finished" and m["date"] >= keep_from)):
                found[mid] = m
        elif mid.startswith("te-oop-"):
            # kept only if its page couldn't be read, or now shows it played before the profile does
            pid = m.get("p1Id")
            if pid in keep and m["date"] >= T.isoformat() and not any(
                    x["date"] == m["date"] and pid in (x.get("p1Id"), x.get("p2Id")) for x in found.values()):
                found[mid] = m
        elif mid not in found and m["status"] == "finished" and m["date"] >= keep_from:
            found[mid] = m
    data["matches"] = sorted(found.values(), key=lambda m: (m["date"], m["tournament"]))
    data["checked"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"done: {len(data['matches'])} Tennis Europe matches ({path}); profiles {sum(1 for k in profiles if ':' not in k)}")


if __name__ == "__main__":
    # the 72 juniors first, then (unless Tennis Europe stopped us) the watch list juniors with a linked profile
    if main() != "stopped":
        names, ids = watch_people()
        if names:
            print("Watch list juniors:", ", ".join(sorted(names)))
            main("te_sc.json", names, ids, ranks=False)
