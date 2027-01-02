"""
72 Central - Tour schedule (runs once a day in its own workflow, schedule.yml, no Claude, no paid services).

Builds schedule.json: every tournament from this week to about 6 months ahead on the ATP Tour, WTA Tour,
ATP Challenger Tour, WTA 125, ITF men's and women's World Tennis Tour, ITF Juniors and Tennis Europe,
plus which 72 players are entered in the next few weeks (as far ahead as entry lists are published),
and the same for Scouting Corner prospects ("esc"), matched only through the links prospects.py has made,
and for the computerised suggestions ("esg", from suggest.json: ITF id, Tennis Europe profile, ATP/WTA name).

Sources (all free, no key):
  - ATP Tour and Challenger Tour: Wikipedia's yearly "ATP Tour" and "ATP Challenger Tour" pages
    (week, name, city, surface and category). The ATP has no open calendar feed.
  - WTA Tour and WTA 125: the WTA's own feed (api.wtatennis.com), which also has each event's player list.
  - ITF (men, women, juniors): the ITF's calendar and acceptance lists (itftennis.com). Stops at the ITF
    bot check and never tries to get past it.
  - Tennis Europe: its tournament search on te.tournamentsoftware.com, and each event's entry / acceptance list
    (used with permission, internal use only).
72 entries:
  - ITF: the official acceptance list, matched by ITF player id.
  - WTA / WTA 125: the WTA player list, matched by name; Tick Tock Tennis where the WTA has none, and for Slam qualifying.
  - Tennis Europe: each event's entry list (then acceptance list), matched by the junior's Tennis Europe profile id.
  - ATP / Challenger: the ATP's own site blocks GitHub, so three free sites are read: live-tennis.eu, Tick Tock
    Tennis and Spazio Tennis (see atp_entries). A player shows if any one lists him, unless one shows a withdrawal.
    Once the draw is out, data.json and ESPN's published draws show the player as "In the draw".
A part that fails keeps what it had last time and is listed under "errors" (report_gaps.py alerts).
"""
import html, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
from update import ROSTER, ALIASES  # roster id -> (name, "atp" / "wta")
import espn  # ESPN's free scoreboard: published ATP/WTA draws

UK = ZoneInfo("Europe/London")
NOW = datetime.now(timezone.utc)
T = NOW.astimezone(UK).date()
YEAR = T.year
FROM = T - timedelta(days=T.weekday())          # Monday of this week
TO = T + timedelta(weeks=26)                    # rolls forward every day, so it carries on into the next year
ENTRY_DAYS = 28   # entry lists come out about 3-4 weeks before an event, so 72 entries are shown up to 4 weeks ahead
OUT = "schedule.json"
UA = "72CentralSchedule/1.0 (+https://github.com/tlock72/72-central; once a day, one request every few seconds)"
ITF = "https://www.itftennis.com/tennis/api"
WTA = "https://api.wtatennis.com/tennis"
WIKI = "https://en.wikipedia.org/w/api.php"
TE_SITE = "https://te.tournamentsoftware.com"
PAUSE = {"itf": 4, "te": 4, "other": 1}


class Blocked(Exception):
    pass


def get(url, kind="other", data=None, headers=None, opener=None):
    time.sleep(PAUSE[kind])
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept": "application/json,text/html", **(headers or {})})
    with (opener.open(req, timeout=40) if opener else urllib.request.urlopen(req, timeout=40)) as r:
        return r.read().decode("utf-8", "replace")


def get_json(url, kind="other"):
    body = get(url, kind)
    if not body.lstrip().startswith(("{", "[")):
        raise Blocked("answered with a web page instead of data (bot check)")
    return json.loads(body)


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def key(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(sorted(re.findall(r"[a-z]+", s)))


def in_window(start, end):
    """Events whose entry list is normally out: started already but not finished, or starting within ENTRY_DAYS."""
    return end >= T.isoformat() and start <= (T + timedelta(days=ENTRY_DAYS)).isoformat()


# importance, 1 = biggest; the website colours and sizes events by it
def tier(tour, cat):
    c = (cat or "").lower()
    n = int(re.sub(r"\D", "", c) or 0)
    if tour == "jun":  # junior finals and team finals rank with the J500s
        return 5 if n >= 500 or "finals" in c else 6 if n >= 300 else 7 if n >= 200 else 8
    if "grand slam" in c or c.endswith("finals") and "next gen" not in c and "cup" not in c:
        return 1
    if tour in ("atp", "wta"):
        return 2 if n == 1000 else 3 if n == 500 or "cup" in c or "next gen" in c else 4
    if tour == "ch":
        return 5 if n >= 125 else 6 if n >= 75 else 7
    if tour in ("itfm", "itfw"):
        if "125" in c:
            return 5
        return 6 if n >= 75 else 7 if n >= 35 or n == 25 else 8
    if tour == "te":
        return 5 if any(w in c for w in ("super", "masters", "european championship")) else 6 if c.endswith("1") else 7 if c.endswith("2") else 8
    return 8


# ---------------- ATP Tour and Challenger Tour (Wikipedia) ----------------
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def wiki_week(s, year):
    """'5 Jan', 'January 5' or '12 October' -> date in that year."""
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})", s) or None
    if m:
        d, mo = int(m.group(1)), m.group(2)
    else:
        m = re.match(r"([A-Za-z]{3})[A-Za-z]*\s+(\d{1,2})", s)
        if not m:
            return None
        mo, d = m.group(1), int(m.group(2))
    mo = MONTHS.get(mo.lower())
    return date(year, mo, d) if mo else None


def unlink(s):
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\{\{[^}]*\}\}", "", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return html.unescape(re.sub(r"\s+", " ", s)).strip(" ,'")


def atp_wiki(page, tour, year):
    w = get(WIKI + "?" + urllib.parse.urlencode({"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": 2}))
    text = json.loads(w)["parse"]["wikitext"]
    out, week, weeks = [], None, 1
    for line in text.split("\n"):
        if not line.startswith("|") or line.startswith(("|-", "|+", "|}")):
            continue
        cells = line[1:].split("||")
        first = re.sub(r'^\s*(?:rowspan="?\d+"?\s*\|)?', "", cells[0]).strip()
        wk = wiki_week(re.sub(r"<br\s*/?>.*", "", first), year)
        if wk:
            if wk.month == 12 and (week is None or week.year < year):
                wk = wk.replace(year=year - 1)  # a season that opens in late December
            week = wk
            last = wiki_week(re.split(r"<br\s*/?>", first)[-1].strip(), year)  # two-week events list both Mondays
            if last and wk.year < year and last.month == 12:
                last = last.replace(year=year - 1)
            weeks = max(1, ((last - wk).days // 7 + 1) if last and last > wk else 1)
            cells = cells[1:]
        if not week or not cells:
            continue
        cell = re.sub(r'^\s*(?:(?:style|rowspan|colspan)="?[^|"]*"?\s*)+\|', "", cells[0]).strip()
        parts = [p for p in re.split(r"<br\s*/?>", cell)]
        if len(parts) < 3:
            continue
        name, place = unlink(parts[0]), unlink(parts[1])
        rest = [unlink(p) for p in parts[2:]]
        cat, surface = None, ""
        for p in rest:
            m = re.search(r"(Grand Slam|Next Gen ATP Finals|ATP Finals|ATP (?:250|500|1000)|Challenger \d+|Davis Cup[^–]*|Laver Cup|United Cup)", p)
            if m and not cat:
                cat = m.group(1).strip()
            if " – " in p and not surface:
                surface = p.split(" – ")[0].strip()
        if tour == "atp" and not cat and "Grand Slam" in line:
            cat = "Grand Slam"
        if not cat and re.search(r"Davis Cup|Laver Cup|United Cup", name):
            cat = re.search(r"Davis Cup|Laver Cup|United Cup", name).group(0) + (" Finals" if "Finals" in name else "")
        if not cat or not name:
            continue
        link = re.match(r"\s*\[\[([^\]|]+)", parts[0])
        out.append({"tour": tour, "cat": cat, "name": name, "place": place, "start": week.isoformat(),
                    "end": (week + timedelta(days=7 * weeks - 1)).isoformat(), "surface": surface, "weekOnly": True,
                    "link": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(link.group(1).replace(" ", "_")) if link else ""})
    return out


def atp_calendar(title, tour):
    """Every season page the window touches ("2026 ATP Tour", "2027 ATP Tour")."""
    out = []
    for year in range(FROM.year, TO.year + 1):
        try:
            out += atp_wiki(f"{year}_{title}", tour, year)
        except Exception as x:
            if year > T.year and T.month < 10:
                print(f"{year} {title}: not published yet ({x})")
                continue
            raise
    return out


# ---------------- WTA Tour and WTA 125 (WTA feed) ----------------
def wta_events():
    out, page = [], 0
    while page < 10:
        j = get_json(f"{WTA}/tournaments/?" + urllib.parse.urlencode({"page": page, "pageSize": 100, "excludeLevels": "ITF",
                                                                      "from": FROM.isoformat(), "to": TO.isoformat()}))
        rows = j.get("content") or []
        for t in rows:
            g = t.get("tournamentGroup") or {}
            lvl = t.get("level") or g.get("level") or ""
            lvl = "WTA Finals" if lvl.lower() == "finals" else lvl
            slug = re.sub(r"[^a-z0-9]+", "-", (g.get("name") or "").lower()).strip("-")
            out.append({"tour": "itfw" if "125" in lvl else "wta", "cat": lvl, "name": (t.get("title") or "").split(" - ")[0],
                        "place": ", ".join(x for x in ((t.get("city") or "").title(), t.get("country") or "") if x),
                        "start": t.get("startDate"), "end": t.get("endDate"), "surface": t.get("surface") or "",
                        "link": f"https://www.wtatennis.com/tournaments/{g.get('id')}/{slug}/{t.get('year')}", "wtaId": g.get("id"), "year": t.get("year")})
        if len(rows) < 100:
            break
        page += 1
    return out


LIST_MIN = 8  # a published entry list has at least this many players; fewer is a placeholder (lists not out yet)


def list_state(ev, n):
    """ev["list"]: "out" once the entry list is published, "none" before that, so the page can tell 'no 72 players on the
    list' from 'list not out yet'. Not set when it couldn't be checked."""
    ev["list"] = "out" if n >= LIST_MIN else "none"


def wta_entries(ev, wta72):
    j = get_json(f"{WTA}/tournaments/{ev['wtaId']}/{ev['year']}/players")
    found, n = [], 0
    for e in j.get("events") or []:
        if e.get("eventTypeCode") != "LS":  # ladies' singles
            continue
        for ep in e.get("eventPlayers") or []:
            for p in ep.get("players") or []:
                n += 1
                rid = wta72.get(key(p.get("fullName") or f"{p.get('firstName', '')} {p.get('lastName', '')}"))
                if rid:
                    found.append({"id": rid, "how": {"Q": "Qualifier", "WC": "Wildcard", "LL": "Lucky loser", "PR": "Protected ranking",
                                                     "SE": "Special exempt", "ALT": "Alternate"}.get(ep.get("entryType") or "", "Entered")})
    list_state(ev, n)
    return found


# ---------------- ITF (men's, women's, juniors) ----------------
def itf_events(circuit, tour):
    out, skip = [], 0
    while True:
        if skip >= 5000:
            raise RuntimeError("the calendar is longer than the script reads")
        j = get_json(f"{ITF}/TournamentApi/GetCalendar?" + urllib.parse.urlencode({
            "circuitCode": circuit, "searchString": "", "skip": skip, "take": 100, "nationCodes": "", "zoneCodes": "",
            "dateFrom": FROM.isoformat(), "dateTo": TO.isoformat(), "indoorOutdoor": "", "categories": "",
            "isOrderAscending": "true", "orderField": "startDate", "surfaceCodes": ""}), "itf")
        items = j.get("items") or []
        for t in items:
            if (t.get("tourStatusCode") or "").upper() in ("C", "X"):  # cancelled
                continue
            cat = {"JM": "Junior Finals", "GC": "Junior team finals"}.get(t.get("category") or "", t.get("category") or "")
            out.append({"tour": tour, "cat": cat, "name": t.get("tournamentName") or t.get("name") or "",
                        "place": ", ".join(x for x in (t.get("location") or t.get("venue"), t.get("hostNation")) if x),
                        "start": (t.get("startDate") or "")[:10], "end": (t.get("endDate") or "")[:10], "surface": t.get("surfaceDesc") or "",
                        "link": "https://www.itftennis.com" + (t.get("tournamentLink") or ""), "itfKey": t.get("tournamentKey"), "circuit": circuit})
        skip += 100
        if skip >= (j.get("totalItems") or 0) or not items:
            break
    return out


ITF_HOW = {"M": "Main draw", "Q": "Qualifying", "A": "Alternate", "JA": "Junior exempt", "SE": "Special exempt",
           "WC": "Wildcard", "LL": "Lucky loser", "JR": "Junior reserved"}


def itf_entries(ev, itf72):
    lists = get_json(f"{ITF}/TournamentApi/GetAcceptanceList?" + urllib.parse.urlencode({"tournamentKey": ev["itfKey"], "circuitCode": ev["circuit"]}), "itf")
    found, n = {}, 0
    for group in lists or []:
        for cl in group.get("entryClassifications") or []:
            raw = (cl.get("entryClassification") or "").strip().lower()
            if "withdraw" in raw:
                continue  # pulled out: not entered any more
            how = next((v for k, v in (("main draw", "Main draw"), ("qualif", "Qualifying"), ("alternate", "Alternate"), ("junior exempt", "Junior exempt"),
                                       ("wild", "Wildcard"), ("special exempt", "Special exempt"), ("lucky", "Lucky loser")) if k in raw), None) \
                or raw.capitalize() or ITF_HOW.get(cl.get("entryClassificationCode") or "", "Entered")
            for e in cl.get("entries") or []:
                n += 1
                for p in e.get("players") or []:
                    rid = itf72.get(p.get("playerId"))
                    if rid and rid not in found:
                        found[rid] = {"id": rid, "how": how}
    list_state(ev, n)
    return list(found.values())


# ---------------- Tennis Europe ----------------
def te_session():
    import te_matches as TE  # same cookie choice as a visitor (only the essential cookies)
    TE.consent()
    return TE


def te_events(TE):
    out, seen, listed = [], set(), set()
    for page in range(1, 250):
        data = urllib.parse.urlencode({"Page": page, "TournamentFilter.StartDate": FROM.isoformat(), "TournamentFilter.EndDate": TO.isoformat(),
                                       "TournamentFilter.DateFilterType": "0", "TournamentFilter.Q": "",
                                       "LoadMoreResults": "true" if page > 1 else "false"}).encode()
        body = get(TE_SITE + "/find/tournament/DoSearch", "te", data=data, opener=TE.opener,
                   headers={"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded"})
        for i in te_items(body):
            if i["teId"] not in seen:
                seen.add(i["teId"])
                out.append(i)
        ids = {x.upper() for x in re.findall(r"/sport/tournament\?id=([0-9A-Fa-f-]+)", body)}
        if not ids - listed:  # every tournament on this page has been seen: the end of the list
            break
        listed |= ids
    else:
        raise RuntimeError("the calendar is longer than the script reads")
    return out


def te_items(body):
    out = []
    for chunk in re.split(r'(?=<h4 class="media__title)', body)[1:]:
        a = re.search(r'href="(/sport/tournament\?id=([0-9A-Fa-f-]+))"[^>]*title="([^"]*)"', chunk)
        times = re.findall(r'<time datetime="(\d{4}-\d{2}-\d{2})', chunk)
        if not a or len(times) < 2:
            continue
        sub = re.search(r'media__subheading">(.*?)</small>', chunk, re.S)
        place = unlink(sub.group(1)) if sub else ""
        place = place.split("|")[-1].strip() if "|" in place else place
        tags = [unlink(t) for t in re.findall(r'<span class="tag[^"]*">(.*?)</span>', chunk, re.S)]
        cat = next((t for t in tags if re.match(r"(Super Category|Category \d|Masters|European Championship|Tennis Europe Festival|Invitational|Small States)", t)), "")
        if not cat:
            continue  # not a Tennis Europe graded event
        ages = [t.replace("&U", "") for t in tags if re.match(r"\d+&U", t)]
        out.append({"tour": "te", "cat": cat, "name": html.unescape(a.group(3)).strip(), "place": place, "start": times[0], "end": times[1],
                    "surface": "", "ages": ages, "status": "Postponed" if "Postponed" in tags else "",
                    "link": TE_SITE + html.unescape(a.group(1)), "teId": a.group(2).upper()})
    return out


TE_SECTION = {"main": "Main draw", "qualifying": "Qualifying", "alternates": "Alternate"}


def te_list_page(page, mine):
    """One age group's entry / acceptance list -> (72 juniors on it, active entries). Rows are matched by the Tennis
    Europe profile link, so no name guessing. Withdrawn players are left out. On the preliminary entry list
    the sections can still change, so a junior there is just "Entered"."""
    final = bool(re.search(r"<h3>\s*\S+\s+Acceptance list", page))
    body = page[page.find("<tbody"):page.find("</table", page.find("<tbody"))] if "<tbody" in page else ""
    found, n, section = [], 0, ""
    for row in re.split(r"<tr[ >]", body)[1:]:
        th = re.match(r"\s*<th[^>]*>([^<]*)</th>", row)
        if th:
            section = th.group(1).strip().lower()
            continue
        pid = re.search(r"/player-profile/([0-9A-Fa-f-]{36})", row)
        if not pid or section == "withdrawn":
            continue
        n += 1
        if pid.group(1).upper() in mine:
            draw = re.search(r"<td[^>]*>([^<]*)</td>", row)
            how = TE_SECTION.get(section, "Entered") if final else "Entered"
            if how == "Main draw" and draw and "(WC)" in draw.group(1):
                how = "Wildcard"
            found.append({"id": mine[pid.group(1).upper()], "how": how})
    return found, n


def te_pick(TE, url, page, field, value):
    """Another age group on the list page: the same form a visitor sends by picking it in the "Select event" box."""
    form = {k: html.unescape(v) for k, v in re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]*)"[^>]*value="([^"]*)"', page)}
    form.update({"__EVENTTARGET": "ClientFunctionHandler", "__EVENTARGUMENT": "selectevent_IndexChanged", field: value})
    return get(url, "te", data=urllib.parse.urlencode(form).encode(), opener=TE.opener,
               headers={"Content-Type": "application/x-www-form-urlencoded"})


def te_lists(TE, events, profiles, prev_e72, extra=None):
    """72 juniors on each Tennis Europe entry / acceptance list (published a few weeks before the event,
    one page per age group, e.g. BS14 / GS14). An event whose lists couldn't all be read keeps yesterday's entries.
    extra: more profile ids to look for (Scouting Corner prospects)."""
    mine = {**(extra or {}), **{pid.upper(): rid for rid, pid in profiles.items() if ":" not in rid and pid}}
    failed = []
    for e in events:
        if e["tour"] != "te" or not e.get("teId") or not in_window(e["start"], e["end"]):
            continue
        url = f"{TE_SITE}/sport/acceptancelist.aspx?id={e['teId']}"
        try:
            first = get(url, "te", opener=TE.opener)
            sel = re.search(r'<select[^>]*name="([^"]*selectevent)".*?</select>', first, re.S)
            groups = re.findall(r'<option[^>]*value="(\d+)"[^>]*>([^<]+)</option>', sel.group(0)) if sel else []
            if not groups:
                raise RuntimeError("no age groups on the list page")
            found, n = [], 0
            for i, (val, code) in enumerate(groups):
                page = first if i == 0 else te_pick(TE, url, first, sel.group(1), val)
                if "is not yet available" in page:
                    continue  # this list isn't public yet
                h3 = re.search(r"<h3>\s*(\S+)\s+(?:Acceptance|Entry) list", page)
                if not h3 or h3.group(1) != code.strip():
                    raise RuntimeError(f"couldn't open the {code} list")
                f, c = te_list_page(page, mine)
                found += [x for x in f if x["id"] not in {y["id"] for y in found}]
                n += c
            e["e72"] = found
            list_state(e, n)
        except Exception as x:
            print("Tennis Europe list failed", e["name"], x)
            failed.append(e["name"])
            e["e72"] = prev_e72.get((e.get("src"), e["name"], e["start"])) or []
    return failed


# ---------------- ATP / Challenger: 72 entries before the draw (two free sites that must agree) ----------------
LT_URL = "https://live-tennis.eu/en/atp-schedule"   # top ~1,000 men, each with the tournaments entered in the next 3 weeks
TT_URL = "https://www.ticktocktennis.com/data-{}.js"  # every ATP / WTA entry list for the next few weeks ("atp" or "wta")
SP_API = "https://www.spaziotennis.com/wp-json/wp/v2"  # Spazio Tennis (Italian): each event's official acceptance list, posted weeks ahead
IT_CITY = {"pechino": "beijing", "basilea": "basel", "firenze": "florence", "lisbona": "lisbon", "siviglia": "seville", "ginevra": "geneva",
           "parigi": "paris", "londra": "london", "bruxelles": "brussels", "anversa": "antwerp", "stoccolma": "stockholm", "marsiglia": "marseille",
           "lione": "lyon", "amburgo": "hamburg", "monaco di baviera": "munich", "praga": "prague", "atene": "athens", "canton": "guangzhou",
           "citta del messico": "mexico", "nuova delhi": "delhi", "san pietroburgo": "petersburg", "varsavia": "warsaw", "cracovia": "krakow",
           "salonicco": "thessaloniki", "mosca": "moscow", "il cairo": "cairo", "colonia": "cologne", "tenerife": "tenerife"}
TT_HOW = {"main": "Main draw", "wc": "Wildcard", "qual": "Qualifying", "alt": "Alternate", "next": "Alternate",
          "qnext": "Qualifying alternate", "qualAlt": "Qualifying alternate"}
PLAIN = {"challenger", "open", "tennis", "cup", "international", "masters", "championships", "trophy", "tournament", "atp",
         "hardcourt", "clay", "grass", "carpet", "indoor", "outdoor", "qual"}


def pkey(s):
    """Player name key that copes with accents, umlauts written as 'ae', and any word order."""
    s = (s or "").lower().replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"(?<=[a-z])(ae|oe|ue)", lambda m: m.group(1)[0], s)
    return " ".join(sorted(re.findall(r"[a-z]+", s)))


def place_words(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z]{3,}", s) if w not in PLAIN}


def find_event(name, monday, events, tours=("atp", "ch")):
    """The one event (ATP / Challenger unless `tours` says otherwise) played in the week of `monday` whose name or city matches `name` ('Olbia', 'Guangzhou 2').
    An event that runs over two weeks (Shanghai, Indian Wells...) matches in either week."""
    want = place_words(re.sub(r"\(.*?\)|\s-\s.*$", "", name))
    if not want:
        return None
    hits = [e for e in events if e["tour"] in tours and e["start"] <= monday.isoformat() <= max(e["start"], e["end"])
            and want <= place_words(e["name"]) | place_words(e["place"])]
    if len(hits) > 1:  # "United Cup" also fits every event in the United Kingdom / United States: an exact name wins
        hits = [e for e in hits if place_words(e["name"]) == want]
    return hits[0] if len(hits) == 1 else None


def slam_qual(name, monday, events, tours=("atp", "ch")):
    """Grand Slam qualifying is played the week before the main draw, so it is listed a week before the event starts:
    the Grand Slam of that name starting the week after `monday`, or None."""
    ev = find_event(re.sub(r"\bQualifying\b", "", name), monday + timedelta(weeks=1), events, tours)
    return ev if ev and ev["cat"] == "Grand Slam" else None


def best_weeks(cols, events, offsets, need):
    """Which week each column is: the offset (in weeks from this Monday) under which most names match a real event.
    The sites roll their weeks over at their own time, so this is checked every run instead of assumed."""
    score = {}
    for off in offsets:
        score[off] = sum(1 for i, names in enumerate(cols) for n in names if find_event(n, FROM + timedelta(weeks=i + off), events))
    best = max(score, key=score.get)
    if score[best] < need or any(v * 2 > score[best] for k, v in score.items() if k != best):
        raise RuntimeError(f"couldn't tell which week is which (matches per offset: {score})")
    return best


def lt_entries(events, men, need):
    """live-tennis.eu: {(roster id, event key): qualifying?} for 72 men, {event key: every player listed}, and the
    week (from this Monday) of its first column: events starting before that aren't covered."""
    body = get(LT_URL)
    rows = re.findall(r"(?s)<tr[^>]*>\s*<td class=\"?rk\"?>.*?</tr>", body)
    if len(rows) < 800:
        raise RuntimeError(f"the player table has only {len(rows)} rows")
    parsed = []
    for r in rows:
        name = re.search(r"<td class=\"?pn\"?>(.*?)</td>", r)
        cells = re.split(r"<td", r.split("</td>", 5)[-1])[1:]  # the week columns after rank, flag, name, age and country
        weeks = []
        for c in cells:
            attrs, _, inner = c.partition(">")
            span = int((re.search(r"colspan=(\d+)", attrs) or [0, 1])[1])
            parts = [p.strip() for p in re.split(r"[\n,]", html.unescape(re.sub(r"<[^>]+>", "\n", inner)))]
            weeks += [[p for p in parts if p]] + [[] for _ in range(span - 1)]
        parsed.append((html.unescape(re.sub(r"<[^>]+>", "", name.group(1))) if name else "", weeks))
    unq = lambda n: n.replace("Qual.", "").strip()
    cols = [[unq(n) for _, w in parsed if i < len(w) for n in w[i]] for i in range(max(len(w) for _, w in parsed))]
    off = best_weeks(cols, events, (0, 1), need)
    out, everyone = {}, {}
    for name, weeks in parsed:
        rid = men.get(pkey(name))
        for i, names in enumerate(weeks):
            for n in names:
                monday = FROM + timedelta(weeks=i + off)
                ev = find_event(unq(n), monday, events) or (slam_qual(unq(n), monday, events) if n.startswith("Qual.") else None)
                if ev:
                    everyone.setdefault(ev_key(ev), set()).add(pkey(name))
                    if rid:
                        out[(rid, ev_key(ev))] = n.startswith("Qual.")
    return out, everyone, off


def tt_entries(events, players, everyone, tour="atp", tours=("atp", "ch")):
    """Tick Tock Tennis: {(roster id, event key): list it is on} for `players` {pkey: roster id}. Its data file holds
    one block of lists per week, each with its Monday's date."""
    body = get(TT_URL.format(tour))
    at = body.find('{"tour"')
    if at < 0:
        raise RuntimeError("no entry lists found in the data file")
    data = json.JSONDecoder().raw_decode(body, at)[0]
    upd = date.fromisoformat(data["updated"][:10])
    if data["tour"] != tour or (T - upd).days > 6:
        raise RuntimeError(f"the entry lists haven't been updated since {upd}")
    out, seen, matched = {}, 0, 0
    for w in data["weeks"]:
        monday = date.fromisoformat(w["date"])
        for level, rows in w["tiers"].items():
            for t in rows if level != "itf" else ():  # ITF events come from the ITF itself
                lists = {}
                for part in TT_HOW:
                    for x in t.get(part) or []:  # [rank, name, country, tags...]
                        lists[pkey(x[1])] = "withdrawn" if "W" in x[3:] else part
                if not lists:
                    continue  # not out yet
                seen += 1
                name = t["name"].split(" - ")[0]
                ev = (slam_qual if "Qualifying" in name else find_event)(name, monday, events, tours)
                if not ev:
                    continue
                matched += 1
                for k, part in lists.items():
                    if part != "withdrawn":
                        everyone.setdefault(ev_key(ev), set()).add(k)  # helps recognise Spazio's lists
                    # Slam qualifying and main draw are two lists for one event: the main draw wins
                    if k in players and (part != "qual" or (players[k], ev_key(ev)) not in out):
                        out[(players[k], ev_key(ev))] = part
    if matched * 2 < seen or not seen:
        raise RuntimeError(f"only {matched} of {seen} entry lists could be matched to an event")
    return out


def wta_extra(events, women, unread):
    """Women's entries the WTA feed doesn't give, from Tick Tock Tennis: events whose list the feed couldn't serve
    (`unread`, their ev_keys) or hasn't published (the Australian Open 2027 was a 404 weeks after its list came out),
    and Grand Slam qualifying. Where the WTA has a list, the WTA's wording stays."""
    everyone, tours = {}, ("wta", "itfw")
    pool = [e for e in events if e.get("wtaId") and in_window(e["start"], e["end"])]
    found = tt_entries(pool, women, everyone, "wta", tours)
    for e in pool:
        k = ev_key(e)
        if len(everyone.get(k, ())) < LIST_MIN:
            continue
        ours = [{"id": rid, "how": TT_HOW[part]} for (rid, ek), part in found.items() if ek == k and part != "withdrawn"]
        if k in unread or e.get("list") != "out":
            e["e72"], e["list"] = ours, "out"
            unread.discard(k)
        elif e["cat"] == "Grand Slam":
            have = {p["id"] for p in e.get("e72") or []}
            e["e72"] = (e.get("e72") or []) + [p for p in ours if p["id"] not in have and p["how"] == "Qualifying"]


def sp_entries(events, men, everyone, listed=None):
    """Spazio Tennis: {(roster id, event key): "main" or "alt"} for 72 men. Each list is matched to the coming event in
    the city its heading names (Italian names like 'Firenze' translated), and only used if most of its players are
    also down for that event on live-tennis.eu or Tick Tock, so an old edition's list is never used.
    When neither of the other sites covers that event (live-tennis.eu only looks 3 weeks ahead, and both move on once an
    event has started) the list is used on its own, but only if it is this year's (the year is in its title or heading),
    it was posted in the 10 weeks before the event, the event hasn't started, and only one coming event is in that city."""
    cat = json.loads(get(f"{SP_API}/categories?slug=ent&_fields=id"))
    if not cat:
        raise RuntimeError("the 'Entry List' category is missing")
    after = (FROM - timedelta(days=70)).isoformat() + "T00:00:00"
    posts = json.loads(get(f"{SP_API}/posts?categories={cat[0]['id']}&per_page=100&after={after}&_fields=id,date,title,content"))
    window = [ev_key(e) for e in events if e["tour"] in ("atp", "ch") and e["end"] >= FROM.isoformat() and e["start"] <= (FROM + timedelta(weeks=5)).isoformat()]
    byk = {ev_key(e): e for e in events}
    out, lists = {}, 0
    for post in posts:
        body = (post.get("content") or {}).get("rendered") or ""
        title, posted = html.unescape((post.get("title") or {}).get("rendered") or ""), (post.get("date") or "")[:10]
        for sec in re.split(r"<h[23][^>]*>", body)[1:]:
            end = re.search(r"</h[23]>", sec)
            head, rest = (sec[:end.start()], sec[end.end():]) if end else (sec, "")
            head = html.unescape(re.sub(r"<[^>]+>", " ", head))
            if not re.search(r"ENTRY LIST", head, re.I) or re.search(r"QUALI|WTA", head, re.I):
                continue
            main, alt, out_, part = set(), set(), set(), "main"
            for raw in re.split(r"<br\s*/?>|</p>", rest):
                line = html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()
                if re.match(r"ALTERNATE", line, re.I):
                    part = "alt"
                    continue
                m = re.match(r"^(?:\+|PR\b|OUT\b|IN\b|\d+|\s)*([^,\d()]+),([^\d()]+?)\s*(?:\(\d+\))?\s*(?:[A-Z]{3}\b)?[A-Z ]*\d+$", line)
                if not m:
                    continue
                k = pkey(m.group(2) + " " + m.group(1))
                if "<del" in raw or line.startswith("OUT"):  # Spazio strikes through withdrawals
                    out_.add(k)
                elif part == "main" or line.startswith("IN"):  # "IN": an alternate who has got into the main draw
                    main.add(k)
                else:
                    alt.add(k)
            if len(main) < 8:
                continue
            city = unicodedata.normalize("NFKD", head).encode("ascii", "ignore").decode().lower()
            city = re.sub(r"entry list|\batp\b|challenger|masters|\d+", " ", city)
            for it, en in IT_CITY.items():
                city = re.sub(rf"\b{it}\b", en, city)
            want = place_words(city)
            same = [k for k in window if want and want <= place_words(byk[k]["name"]) | place_words(byk[k]["place"])]
            score = sorted(((len(main & everyone.get(k, set())), k) for k in same), reverse=True)
            alone = (len(same) == 1 and not everyone.get(same[0]) and byk[same[0]]["start"][:4] in f"{title} {head}" and posted
                     and (date.fromisoformat(byk[same[0]]["start"]) - timedelta(days=70)).isoformat() <= posted <= byk[same[0]]["start"]
                     and T.isoformat() < byk[same[0]]["start"])  # once an event has started, its draw is the better source
            if alone:
                score = [(len(main), same[0])]  # no other site covers it: this year's list, posted shortly before the event
            elif not score or score[0][0] < max(4, len(main) * 0.4) or (len(score) > 1 and score[1][0] * 2 > score[0][0]):
                continue  # not a coming event in that city, or an old edition's list (too few of the same players)
            lists += 1
            if listed is not None:
                listed.add(score[0][1])
            for k in main | alt | out_:
                if k in men:
                    out[(men[k], score[0][1])] = "withdrawn" if k in out_ else "main" if k in main else "alt"
    if not lists:
        raise RuntimeError("no entry list could be matched to a coming event")
    return out


def ev_key(e):
    return (e.get("src"), e.get("name"), e.get("start"))


def atp_entries(events, errors, extra=None):
    """72 men entered in ATP / Challenger events. A player is shown if any one of live-tennis.eu, Tick Tock Tennis or
    Spazio Tennis lists him for the event, unless any of them marks him as withdrawn. Each site can fail on its own;
    only if all three fail are yesterday's entries kept."""
    soon = sum(1 for e in events if e["tour"] in ("atp", "ch") and FROM.isoformat() <= e["start"] <= (FROM + timedelta(weeks=4)).isoformat())
    if not soon:
        return {}  # off-season: no ATP or Challenger events in the next few weeks
    need = min(15, soon)  # names that must match the calendar before the week columns are trusted
    men = {**(extra or {}), **{pkey(n): rid for rid, (n, t) in ROSTER.items() if t == "atp"}}
    everyone, got, sp_listed = {}, {}, set()

    def lt():
        out, ev, _ = lt_entries(events, men, need)
        for k, v in ev.items():
            everyone.setdefault(k, set()).update(v)
        return out
    for name, fn in (("live-tennis", lt), ("tick tock", lambda: tt_entries(events, men, everyone)),
                     ("spazio", lambda: sp_entries(events, men, everyone, sp_listed))):
        try:
            got[name] = fn()
        except Exception as x:
            print(f"ATP entries: {name} failed, carrying on with the others:", x)
            errors[f"atp-entries-{name.replace(' ', '').replace('-', '')}"] = {"at": NOW.isoformat(timespec="seconds"), "msg": str(x)[:200]}
    if not got:
        raise RuntimeError("none of live-tennis.eu, Tick Tock Tennis or Spazio Tennis could be read")
    lv, tt, sp = got.get("live-tennis", {}), got.get("tick tock", {}), got.get("spazio", {})
    found = {}
    for (rid, k) in sorted(lv.keys() | tt.keys() | sp.keys()):
        q, t, p = lv.get((rid, k)), tt.get((rid, k)), sp.get((rid, k))
        if "withdrawn" in (t, p):
            print("ATP entry left out (withdrawn):", rid, k[1])
            continue
        hows = {TT_HOW[t]} if t else set()
        if p:
            hows.add({"main": "Main draw", "alt": "Alternate"}[p])
        if q is not None and (q or not hows):
            hows.add("Qualifying" if q else "Entered")
        # the sites agree, or only one lists him: use its wording; if they disagree, just "Entered"
        how = hows.pop() if len(hows) == 1 else "Wildcard" if hows == {"Main draw", "Wildcard"} else "Entered"
        found.setdefault(k, []).append({"id": rid, "how": how})
    missing_top(events, found, everyone)
    # which events' lists are out (only said to be "not out" when all three sites could be read)
    for e in events:
        k = ev_key(e)
        if e["tour"] in ("atp", "ch") and in_window(e["start"], e["end"]):
            if k in sp_listed or len(everyone.get(k, ())) >= LIST_MIN:
                e["list"] = "out"
            elif len(got) == 3:
                e["list"] = "none"
    return found


CHECKS = []  # things to look at by hand, alerted once each by report_gaps.py (no times in the text)


def missing_top(events, found, everyone):
    """A Grand Slam or Masters 1000 entry list is out (30+ names on live-tennis.eu or Tick Tock) but one of our top-40 men
    isn't on it, or on any other event that week. Usually an injury or a skipped event, but it could be a missed entry."""
    ranks = (load("data.json", {}).get("rankings") or {})
    top = [rid for rid, (n, t) in ROSTER.items() if t == "atp" and ((ranks.get(rid) or {}).get("rank") or 999) <= 40]
    for e in events:
        k = ev_key(e)
        if e["tour"] != "atp" or e["tier"] > 2 or e["start"] <= T.isoformat() or not in_window(e["start"], e["end"]) or len(everyone.get(k, ())) < 30:
            continue
        same_week = [ev_key(x) for x in events if x["tour"] in ("atp", "ch") and x["start"] <= e["start"] <= max(x["start"], x["end"])]
        for rid in top:
            if not any(p["id"] == rid for w in same_week for p in found.get(w, [])):
                CHECKS.append(f"{e['name']}: the entry list is out but {ROSTER[rid][0]} isn't on it (nor on any other event that week). "
                              "Probably injured or skipping it, but worth a check.")


# ---------------- ATP / Challenger: 72 players in a draw (data.json) ----------------
def draw_entries(events):
    d = load("data.json", {})
    words = lambda s: set(re.findall(r"[a-z]{4,}", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()))
    for m in d.get("matches") or []:
        cat = (m.get("category") or "").lower()
        tour = "ch" if cat.startswith("challenger") else "atp" if cat.startswith("atp") else None
        if not tour or not m.get("date"):
            continue
        rid = next((m.get(k) for k in ("p1Id", "p2Id") if m.get(k) in ROSTER and ROSTER[m.get(k)][1] == "atp"), None)
        if not rid:
            continue
        tw = words(m.get("tournament"))
        hits = [e for e in events if e["tour"] == tour and e["start"] <= m["date"] <= (date.fromisoformat(e["start"]) + timedelta(days=13)).isoformat()
                and tw & (words(e["name"]) | words(e["place"]))]
        if len(hits) == 1 and in_window(hits[0]["start"], hits[0]["end"]):
            e72 = hits[0].setdefault("e72", [])
            e72[:] = [x for x in e72 if x["id"] != rid] + [{"id": rid, "how": "In the draw"}]


def espn_draws(events, extra=None):
    """ATP / WTA / WTA 125 events whose draw ESPN has published: every 72 player placed in it is shown, including
    those whose first opponent isn't known yet (a bye, or a qualifier to come). Qualifying-only players say so.
    extra: more players to look for, {roster-style id: (name, tour)} (Scouting Corner prospects)."""
    names = {(t, " ".join(sorted(espn.fold(n)))): rid for rid, (n, t) in {**(extra or {}), **ROSTER}.items()}
    names.update({(ROSTER[rid][1], " ".join(sorted(espn.fold(a)))): rid for rid, al in ALIASES.items() if rid in ROSTER for a in al})
    found = 0
    for league in ("atp", "wta"):
        for d in (0, 6):
            js = json.loads(get(f"{espn.SITE}/{league}/scoreboard?dates={(T + timedelta(days=d)).strftime('%Y%m%d')}"))
            for ev in js.get("events") or []:
                for g in ev.get("groupings") or []:
                    slug = (g.get("grouping") or {}).get("slug") or ""
                    if slug not in ("mens-singles", "womens-singles"):
                        continue
                    women, ours = slug.startswith("womens"), {}
                    city = ""
                    for c in g.get("competitions") or []:
                        city = city or ((c.get("venue") or {}).get("fullName") or "").split(",")[0]
                        qual = "qualif" in ((c.get("round") or {}).get("displayName") or "").lower()
                        for p in c.get("competitors") or []:
                            rid = names.get(("wta" if women else "atp", " ".join(sorted(espn.fold((p.get("athlete") or {}).get("displayName"))))))
                            if rid:
                                ours[rid] = ours.get(rid, True) and qual  # True only while every match is in qualifying
                    start = (ev.get("date") or "")[:10]
                    want = set(espn.fold(city))
                    hits = [e for e in events if (e["tour"] == ("wta" if women else "atp") or (women and e["tour"] == "itfw" and "125" in e["cat"]))
                            and want and want <= set(espn.fold(f'{e["place"]} {e["name"]}'))
                            and (date.fromisoformat(e["start"]) - timedelta(days=4)).isoformat() <= start <= (date.fromisoformat(e["end"]) + timedelta(days=3)).isoformat()]
                    if len(hits) != 1 or not in_window(hits[0]["start"], hits[0]["end"]):
                        continue
                    e72 = hits[0].setdefault("e72", [])
                    e72[:] = [x for x in e72 if not x.get("carried")]  # the draw is out: it replaces entries kept from before
                    for rid, qual in ours.items():
                        e72[:] = [x for x in e72 if x["id"] != rid] + [{"id": rid, "how": "Qualifying draw" if qual else "In the draw"}]
                        found += 1
    print(f"ESPN draws: {found} places for 72 players and prospects")


# ---------------- Scouting Corner prospects ----------------
SC = "sc:"  # prospects go through the same lists as the 72 players as "sc:<corner.json key>", then move to "esc"


def prospects():
    """Scouting Corner prospects from corner.json (prospects.py) with only the stages it has linked: ITF id, Tennis
    Europe profile id and ATP/WTA name. Unsure or missing links are never used, so nobody is guessed onto a list."""
    c = load("corner.json", {})
    gone = set(c.get("removed") or [])
    out = {}
    for k, p in (c.get("players") or {}).items():
        links = p.get("links") or {}
        ok = lambda s: links.get(s) if (links.get(s) or {}).get("status") == "linked" else {}
        if k in gone:
            continue
        pro = ok("pro")
        out[SC + k] = {"itf": ok("itf").get("id"), "te": ok("te").get("id"),
                       "pro": (pro.get("name"), pro.get("tour")) if pro.get("name") and pro.get("tour") in ("atp", "wta") else None}
    return out


SG = "sg:"  # computerised suggestions, the same way as "sg:<suggest.json key>", then moved to "esg"


def suggestions():
    """The computerised suggestions picked in the last few days (suggest.json, by suggest_results.py): the ITF id it found
    by name + nationality (never a guess), the ATP/WTA name from the official list, or the Tennis Europe profile linked
    in terank.json. Matched like the prospects, so a suggested player shows on the acceptance lists they're on."""
    te = {}
    for cat, rows in ((c, (load("terank.json", {}).get(c) or {}).get("players") or []) for c in ("b14", "g14")):
        for r in rows:
            m = re.search(r"player-profile/([0-9A-Fa-f-]{36})", (r[7] if len(r) > 7 else "") or "")
            if m:
                te[cat + ":" + " ".join(sorted(re.sub(r"[^a-z ]", "", unicodedata.normalize("NFKD", r[1] or "").encode("ascii", "ignore")
                                                         .decode().lower().replace("-", " ")).split()))] = m[1].upper()
    out, since = {}, (T - timedelta(days=2)).isoformat()
    for k, r in (load("suggest.json", {}).get("players") or {}).items():
        tour = k.split(":")[0]
        if (r.get("day") or "") < since or not r.get("name"):
            continue  # not on the lists any more
        out[SG + k] = {"itf": r.get("itf") if tour in ("atp", "wta") else None, "te": te.get(k) if tour in ("b14", "g14") else None,
                       "pro": (r["name"], tour) if tour in ("atp", "wta") else None}
    return out


def main():
    prev = load(OUT, {})
    old = {}
    for e in prev.get("events") or []:
        old.setdefault(e["tour"], []).append(e)
    errors, events, done = {}, [], {}

    def part(name, tours, fn):
        try:
            got = fn()
            if not got:
                raise RuntimeError("no events found")
            events.extend(got)
            done[name] = NOW.isoformat(timespec="seconds")
            print(f"{name}: {len(got)} events")
        except Exception as e:
            print(f"{name} failed, keeping the previous list:", e)
            errors[name] = {"at": NOW.isoformat(timespec="seconds"), "msg": str(e)[:200]}
            for t in tours:
                events.extend(x for x in old.get(t, []) if x.get("src") == name)
            if name in (prev.get("done") or {}):
                done[name] = prev["done"][name]

    def tag(src, fn):
        return lambda: [dict(e, src=src) for e in fn()]

    part("atp", ["atp"], tag("atp", lambda: atp_calendar("ATP_Tour", "atp")))
    part("challenger", ["ch"], tag("challenger", lambda: atp_calendar("ATP_Challenger_Tour", "ch")))
    part("wta", ["wta", "itfw"], tag("wta", wta_events))
    itf_ok = True
    for circuit, tour, name in (("MT", "itfm", "itf-men"), ("WT", "itfw", "itf-women"), ("JT", "jun", "itf-juniors")):
        if itf_ok:
            part(name, [tour], tag(name, lambda c=circuit, t=tour: itf_events(c, t)))
            itf_ok = name not in errors or "bot check" not in errors[name]["msg"]
        else:
            errors[name] = {"at": NOW.isoformat(timespec="seconds"), "msg": "skipped: the ITF bot check was shown"}
            events.extend(x for x in old.get(tour, []) if x.get("src") == name)
    TE = None

    def te_all():
        nonlocal TE
        TE = te_session()
        return te_events(TE)
    part("te", ["te"], tag("te", te_all))

    events = [e for e in events if e.get("start") and e.get("end") and e["end"] >= FROM.isoformat() and e["start"] <= TO.isoformat()]
    for e in events:
        e["tier"] = tier(e["tour"], e["cat"])
        e.pop("e72", None)
        e.pop("list", None)

    # ---- 72 entries, only for events whose entry lists are out ----
    prev_e72 = {(e.get("src"), e.get("name"), e.get("start")): (e.get("e72") or []) + [dict(p, id=SC + p["id"]) for p in e.get("esc") or []]
                + [dict(p, id=SG + p["id"]) for p in e.get("esg") or []]
                for e in prev.get("events") or [] if e.get("e72") or e.get("esc") or e.get("esg")}
    # Scouting Corner: matched the same way as the 72 players; a 72 player always wins a clash, then a watch list prospect
    sc = {**suggestions(), **prospects()}
    pro_sc = {rid: p["pro"] for rid, p in sc.items() if p["pro"]}
    wta72 = {**{key(n): rid for rid, (n, t) in pro_sc.items() if t == "wta"}, **{key(n): rid for rid, (n, t) in ROSTER.items() if t == "wta"}}
    ids = {**(load("titles.json", {}).get("ids") or {})}
    for rid, p in (load("itf.json", {}).get("players") or {}).items():
        if p.get("itfId"):
            ids[rid] = p["itfId"]
    itf72 = {**{int(p["itf"]): rid for rid, p in sc.items() if p["itf"]}, **{int(v): rid for rid, v in ids.items() if v}}
    itf_blocked, wta_unread = not itf_ok, set()
    for e in sorted(events, key=lambda e: e["start"]):
        if not in_window(e["start"], e["end"]):
            continue
        try:
            if e.get("wtaId"):
                e["e72"] = wta_entries(e, wta72)
            elif e.get("itfKey") and not itf_blocked:
                e["e72"] = itf_entries(e, itf72)
            elif e.get("itfKey"):
                e["e72"] = prev_e72.get((e.get("src"), e["name"], e["start"])) or []
        except Blocked as x:
            print("ITF bot check on acceptance lists, keeping the previous ones:", x)
            itf_blocked = True
            errors["itf-entries"] = {"at": NOW.isoformat(timespec="seconds"), "msg": "the ITF bot check was shown"}
            e["e72"] = prev_e72.get((e.get("src"), e["name"], e["start"])) or []
        except Exception as x:
            print("entry list failed", e["name"], x)
            if e.get("wtaId"):
                wta_unread.add(ev_key(e))
            e["e72"] = prev_e72.get((e.get("src"), e["name"], e["start"])) or []
    try:
        women = {**{pkey(n): rid for rid, (n, t) in pro_sc.items() if t == "wta"}, **{pkey(n): rid for rid, (n, t) in ROSTER.items() if t == "wta"}}
        wta_extra(events, women, wta_unread)
    except Exception as x:
        print("WTA entries: tick tock failed, the WTA's own lists still count:", x)
        errors["wta-entries-ticktock"] = {"at": NOW.isoformat(timespec="seconds"), "msg": str(x)[:200]}
    if wta_unread:
        errors["wta-entries"] = {"at": NOW.isoformat(timespec="seconds"),
                                 "msg": "couldn't be read anywhere: " + ", ".join(sorted(k[1] for k in wta_unread))}
    if TE:
        failed = te_lists(TE, events, load("te.json", {}).get("profiles") or {}, prev_e72,
                          {str(p["te"]).upper(): rid for rid, p in sc.items() if p["te"]})
        if failed:
            errors["te-entries"] = {"at": NOW.isoformat(timespec="seconds"),
                                    "msg": f"{len(failed)} Tennis Europe entry list(s) couldn't be read, e.g. {failed[0]}"}
    atp_window = [e for e in events if e["tour"] in ("atp", "ch") and in_window(e["start"], e["end"])]
    try:
        byev = atp_entries(events, errors, {pkey(n): rid for rid, (n, t) in pro_sc.items() if t == "atp"})
        for e in atp_window:
            e["e72"] = byev.get(ev_key(e), [])
            if not e["e72"] and e["start"] <= T.isoformat():
                # the event has started and the sites have moved on to the coming weeks: keep yesterday's entries
                # (marked, so ESPN's draw replaces them once it is out)
                e["e72"] = [dict(p, carried=True) for p in prev_e72.get(ev_key(e)) or []]
    except Exception as x:
        print("ATP / Challenger entries failed, keeping the previous ones:", x)
        errors["atp-entries"] = {"at": NOW.isoformat(timespec="seconds"), "msg": str(x)[:200]}
        for e in atp_window:
            e["e72"] = [p for p in prev_e72.get(ev_key(e)) or [] if p["how"] != "In the draw"]
    draw_entries(events)
    try:
        espn_draws(events, pro_sc)
    except Exception as x:
        print("ESPN draws failed (entries from the other sources still show):", x)
        errors["espn-draws"] = {"at": NOW.isoformat(timespec="seconds"), "msg": str(x)[:200]}

    for e in events:
        for k in ("wtaId", "year", "itfKey", "circuit", "teId"):
            e.pop(k, None)
        for p in e.get("e72") or []:
            p.pop("carried", None)
        for f, pre in (("esc", SC), ("esg", SG)):
            e[f] = [dict(p, id=p["id"][len(pre):]) for p in e.get("e72") or [] if p["id"].startswith(pre)]
            if not e[f]:
                e.pop(f)
        e["e72"] = [p for p in e.get("e72") or [] if not p["id"].startswith((SC, SG))]
        if e.get("list") == "none" and e["start"] <= T.isoformat():
            e.pop("list")
        if not e.get("e72"):
            e.pop("e72", None)
    events.sort(key=lambda e: (e["start"], e["tier"], e["name"]))
    data = {"updated": NOW.isoformat(timespec="seconds"), "from": FROM.isoformat(), "to": TO.isoformat(),
            "entriesTo": (T + timedelta(days=ENTRY_DAYS)).isoformat(),
            "sgFrom": sum(1 for k in sc if k.startswith(SG)), "done": done, "errors": errors, "checks": CHECKS, "events": events}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"schedule.json: {len(events)} events, {sum(1 for e in events if e.get('e72'))} with 72 players entered, "
          f"{sum(1 for e in events if e.get('esc'))} with prospects entered, {sum(1 for e in events if e.get('esg'))} with suggestions entered, errors: {list(errors)}")


if __name__ == "__main__":
    main()

