"""학회·저널 페이지를 수집해 data/*.json에 저장한다. 유료 API는 쓰지 않는다."""
import hashlib
import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).parent
DATA = ROOT / "data"
UA = "meeting-radar/1.0 (personal weekly conference tracker)"
MAX_PAGES = 40
PAUSE = 1.0
TODAY = date.today().isoformat()

GUEST = re.compile(r"guest editors? (wanted|needed|sought)|(call|looking|search) for (new )?guest editors?|propos\w+ (a|for) (special|themed)", re.I)
NEWS = re.compile(r"special issue|themed (issue|collection)|call for papers|guest editor|open for submissions", re.I)

session = requests.Session()
session.headers["User-Agent"] = UA


class Blocked(Exception):
    pass


robots = {}


def allowed(url):
    """robots.txt를 확인하고 (허용 여부, 요청 간격)을 돌려준다."""
    site = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    if site not in robots:
        r = session.get(site + "/robots.txt", timeout=45)
        rules = RobotFileParser()
        if r.status_code in (401, 403):
            rules.disallow_all = True
        else:
            rules.parse(r.text.splitlines() if r.ok else [])
        robots[site] = rules
    return robots[site].can_fetch(UA, url), max(PAUSE, robots[site].crawl_delay(UA) or 0)


def get(url):
    ok, pause = allowed(url)
    if not ok:
        raise Blocked("사이트가 자동 접속을 허용하지 않음")
    r = session.get(url, timeout=45)
    time.sleep(pause)
    if r.status_code in (401, 403) or b"Client Challenge" in r.content[:3000]:
        raise Blocked("사이트가 자동 접속을 막음")
    r.raise_for_status()
    return BeautifulSoup(r.content, "xml" if "/feed" in url else "lxml")


def clean(node):
    return re.sub(r"\s+", " ", node.get_text(" ") if hasattr(node, "get_text") else node or "").strip()


def iso(text):
    m = re.search(r"(\d{1,2}) ([A-Z][a-z]+) (\d{4})", text or "")
    if not m:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(" ".join(m.groups()), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def paged(url, parse, sep="?"):
    """다음 페이지가 비거나 앞 페이지와 겹칠 때까지 읽는다. (항목, 상한에 걸렸는지)"""
    seen = {}
    for page in range(1, MAX_PAGES + 1):
        rows = parse(get(url if page == 1 else f"{url}{sep}page={page}"), url)
        fresh = [r for r in rows if r["url"] not in seen]
        if not fresh:
            return list(seen.values()), False
        seen.update((r["url"], r) for r in fresh)
    return list(seen.values()), True


# 저널 어댑터: 각 함수는 (읽은 공고 전체, 상한에 걸렸는지)를 돌려준다.
# open=False이거나 마감이 지난 공고는 run()에서 거른다.

def nature(j):
    def parse(soup, base):
        rows = []
        for li in soup.select('ul[data-track-component="collection list"] > li'):
            a = li.select_one("h3 a")
            status = li.select_one('[data-test="open-status"]')
            rows.append({"title": clean(a), "url": urljoin(base, a["href"]),
                         "summary": clean(li.select_one('[itemprop="description"]')),
                         "open": bool(status) and "open" in clean(status).lower()})
        return rows
    return paged(page_url(j), parse)


def keai(j):
    rows = []
    for item in get(page_url(j)).select(".article-listing"):
        a = item.select_one("h3 a")
        if a:
            rows.append({"title": clean(a), "url": urljoin(page_url(j), a["href"]),
                         "deadline": iso(clean(item.select_one(".article-abstract")))})
    return rows, False


def rss(j):
    rows = []
    for item in get(page_url(j)).find_all("item"):
        title = clean(item.title)
        posted = iso(clean(item.pubDate))
        recent = posted and (date.today() - date.fromisoformat(posted)).days <= 365
        rows.append({"title": title, "url": clean(item.link), "summary": f"게시일 {posted}",
                     "open": bool(recent and NEWS.search(title))})
    return rows, False


ADAPTERS = {"nature": nature, "keai": keai, "rss": rss}
PAGES = {
    "nature": "https://www.nature.com/{}/collections",
    "keai": "https://www.keaipublishing.com/en/journals/{}/call-for-papers/",
}


def page_url(j):
    return j.get("url") or PAGES[j["type"]].format(j["code"])


# 회의 목록 어댑터

MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"


def date_range(text):
    m = re.search(rf"({MONTH}) (\d+)\s*[-–]\s*(?:({MONTH}) )?(\d+), (\d{{4}})", text)
    if not m:
        return None, None
    a = datetime.strptime(f"{m[1]} {m[2]} {m[5]}", "%B %d %Y").date()
    b = datetime.strptime(f"{m[3] or m[1]} {m[4]} {m[5]}", "%B %d %Y").date()
    if a > b:
        a = a.replace(year=a.year - 1)
    return a.isoformat(), b.isoformat()


def grc(m):
    def parse(soup, base):
        rows = []
        for r in soup.select("div.result.grc, div.result.grs"):
            a = r.select_one(".meetingTitle a")
            start, end = date_range(clean(r.select_one(".meetingDate")))
            rows.append({"title": clean(a), "url": urljoin(base, a["href"]), "start": start, "end": end,
                         "place": clean(r.select_one(".meetingLocation")), "summary": clean(r.select_one(".meetingSubTitle"))})
        return rows
    return paged(m["url"], parse, "&")


def keystone(m):
    def parse(soup, base):
        rows = []
        for a in soup.find_all("a", href=re.compile(r"/conference-listing/meeting/")):
            if "View meeting" not in clean(a):
                continue
            card = a
            while card.parent and len(card.parent.find_all("a", string=re.compile("View meeting"))) <= 1:
                card = card.parent
            head = card.find(["h2", "h3", "h4"])
            text = clean(card)
            start, end = date_range(text)
            place = re.search(r"\([A-Z]\w{1,3}\)\s+(.*?)\s+(?:In Person|Livestream|On Demand|Scientific focus)", text)
            rows.append({"title": clean(head), "url": urljoin(base, a["href"]), "start": start, "end": end,
                         "place": place[1] if place else "", "summary": ""})
        return rows
    return paged(m["url"], parse)


MEETINGS = {"grc": grc, "keystone": keystone}


# 회의 상세 페이지의 마감일. 형식을 못 알아보면 None, 아직 발표 전이면 [].
# kind=abstract는 발표와 관련된 마감이다. Gordon은 참가 신청 마감만 있어 그것을 쓴다.

def us_date(text):
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def grc_deadlines(text):
    rows = []
    for label, pattern in (("구두 발표 신청", r"oral presentation should submit their application by (\w+ \d+, \d{4})"),
                           ("참가 신청", r"Applications for this meeting must be submitted by (\w+ \d+, \d{4})")):
        m = re.search(pattern, text)
        if m and us_date(m[1]):
            rows.append({"label": label, "date": us_date(m[1]), "kind": "abstract"})
    return rows or None


def keystone_deadlines(text):
    rows, found = [], False
    text = text.partition("Important deadlines")[2]
    for name, label, kind in (("Short Talk Abstract", "구두 발표 초록", "abstract"), ("Poster Abstract", "포스터 초록", "abstract"),
                              ("Scholarship", "장학금", "other"), ("Early Registration", "조기등록", "other")):
        m = re.search(name + r"(?: \(passed\))? (?:(\w+ \d+, \d{4})|Not yet available)", text)
        found = found or bool(m)
        if m and m[1] and us_date(m[1]):
            rows.append({"label": label, "date": us_date(m[1]), "kind": kind})
    return rows if found else None


DEADLINES = {"grc": grc_deadlines, "keystone": keystone_deadlines}


def add_deadlines(rows, spec, store):
    """회의마다 상세 페이지를 읽어 마감일을 붙인다. 못 읽으면 전에 읽은 값을 두고, 못 읽은 수를 돌려준다."""
    old = {m["url"]: m.get("deadlines") for m in store.values()}
    missed = 0
    for r in rows:
        try:
            r["deadlines"] = DEADLINES[spec["type"]](clean(get(r["url"])))
        except (Blocked, requests.RequestException):
            r["deadlines"] = None
        if r["deadlines"] is None:
            missed += 1
            r["deadlines"] = old.get(r["url"])
    return missed


def load(name, default):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(name, obj):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def merge(old, rows, source, capped, first_run):
    """새 항목 추가, 바뀐 마감·날짜는 이력에 남김, 사라진 항목은 closed 처리."""
    found = set()
    for r in rows:
        key = hashlib.sha1(f"{source}|{r['url']}".encode()).hexdigest()[:12]
        found.add(key)
        prev = old.get(key)
        item = {**r, "id": key, "source": source, "last_seen": TODAY, "closed": False,
                "first_seen": prev["first_seen"] if prev else TODAY,
                "baseline": prev.get("baseline", False) if prev else first_run,
                "history": prev.get("history", []) if prev else []}
        for f in ("deadline", "start", "end"):
            if prev and prev.get(f) != r.get(f):
                item["history"].append({"on": TODAY, "field": f, "from": prev.get(f), "to": r.get(f)})
        old[key] = item
    if not capped:
        for key, item in old.items():
            if item["source"] == source and key not in found:
                item["closed"] = True


def run(source, kind, fn, spec, store, status, keep):
    prev = status.get(source, {})
    entry = {"kind": kind, "url": spec["url"] if kind == "meeting" else page_url(spec), "checked": TODAY,
             "last_ok": prev.get("last_ok"), "read": 0, "kept": 0, "state": "ok", "detail": ""}
    try:
        rows, capped = fn(spec)
        if not rows:
            entry.update(state="empty", detail="한 건도 읽지 못함. 공고가 없거나 페이지 구조가 바뀌었을 수 있음")
        else:
            live = [r for r in rows if r.pop("open", True) and (r.get("deadline") or "9") >= TODAY]
            kept = [r for r in live if r["title"] and keep(r)]
            missed = add_deadlines(kept, spec, store) if kind == "meeting" else 0
            merge(store, kept, source, capped, not prev.get("last_ok"))
            entry.update(last_ok=TODAY, read=len(rows), kept=len(kept))
            if capped:
                entry.update(state="partial", detail=f"앞 {MAX_PAGES}페이지까지만 읽음")
            if missed:
                entry.update(state="partial", detail=f"{len(kept)}개 중 {missed}개 회의의 마감일을 읽지 못함")
    except Blocked as e:
        entry.update(state="blocked", detail=str(e))
    except Exception as e:
        entry.update(state="failed", detail=f"{type(e).__name__}: {e}"[:160])
    status[source] = entry
    print(f"{entry['state']:8}{entry['read']:4} -> {entry['kept']:3}  {source}  {entry['detail']}", flush=True)


def check_conference(c, status):
    problems, failed, blocked = [], [], []
    for w in c.get("watch") or []:
        try:
            soup = get(w["url"])
            for t in soup(["script", "style"]):
                t.extract()
            text = clean(soup)
            problems += [f"문구 없음: {x}" for x in w["expect"] if clean(x) not in text]
        except Blocked as e:
            blocked.append(str(e))
        except Exception as e:
            failed.append(f"{type(e).__name__}: {e}"[:120])
    state = "unwatched" if not c.get("watch") else "failed" if failed else "blocked" if blocked else "changed" if problems else "ok"
    prev = status.get(c["name"], {})
    status[c["name"]] = {"kind": "conference", "url": c["url"], "checked": TODAY, "state": state,
                         "last_ok": TODAY if state == "ok" else prev.get("last_ok"), "detail": "; ".join(failed + sorted(set(blocked)) + problems)}
    print(f"{state:10} {c['name']}  {'; '.join(failed + sorted(set(blocked)) + problems)}", flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = yaml.safe_load((ROOT / "journals.yaml").read_text(encoding="utf-8"))
    confs = yaml.safe_load((ROOT / "conferences.yaml").read_text(encoding="utf-8"))
    topic, meeting_topic = re.compile(cfg["keywords"], re.I), re.compile(cfg["meeting_keywords"], re.I)
    news, meetings, status = load("news.json", {}), load("meetings.json", {}), load("status.json", {})

    for c in confs:
        check_conference(c, status)
    for m in cfg["meetings"]:
        run(m["name"], "meeting", MEETINGS[m["type"]], m, meetings, status,
            lambda r: (r["end"] or "9") >= TODAY and meeting_topic.search(r["title"]))
    for j in cfg["journals"]:
        if j["type"] != "manual":
            run(j["name"], "journal", ADAPTERS[j["type"]], j, news, status,
                lambda r, j=j: not j.get("filter") or topic.search(r["title"]))
    for item in news.values():
        item["type"] = "guest" if GUEST.search(item["title"]) else "special"

    save("news.json", news)
    save("meetings.json", meetings)
    save("status.json", status)


if __name__ == "__main__":
    main()
