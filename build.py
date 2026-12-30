"""수집 결과와 직접 적은 목록을 합쳐 index.html 하나로 만든다."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import yaml

from collect import page_url

ROOT = Path(__file__).parent
TODAY = date.today()
STALE_DAYS = 30  # 상한까지만 읽은 저널에서 이만큼 안 보인 공고는 내린다


def read_yaml(name):
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8")) or []


def read_json(name):
    path = ROOT / "data" / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def live(item, end_field):
    end = item.get(end_field)
    fresh = date.fromisoformat(item["last_seen"]) >= TODAY - timedelta(days=STALE_DAYS)
    return not item["closed"] and fresh and (not end or end >= TODAY.isoformat())


def is_new(item):
    return not item["baseline"] and date.fromisoformat(item["first_seen"]) >= TODAY - timedelta(days=14)


def main():
    cfg = read_yaml("journals.yaml")
    jcr = read_yaml("impact_factors.yaml")
    status = read_json("status.json")
    topic = re.compile(cfg["core_keywords"], re.I)
    journals = {j["name"]: j for j in cfg["journals"]}

    news = []
    for n in read_json("news.json").values():
        j = journals.get(n["source"])
        if j and live(n, "deadline"):
            news.append({"id": n["id"], "journal": n["source"], "group": j["group"], "type": n["type"],
                         "title": n["title"], "url": n["url"], "deadline": n.get("deadline"),
                         "editors": n.get("editors", ""), "mine": not j.get("filter") or bool(topic.search(n["title"])),
                         "isNew": is_new(n), "history": n["history"]})
    for m in read_yaml("manual.yaml"):
        deadline = str(m["deadline"]) if m.get("deadline") else None
        if not deadline or deadline >= TODAY.isoformat():
            news.append({"id": "m-" + m["title"], "journal": m["journal"], "group": m.get("group") or journals[m["journal"]]["group"],
                         "type": m.get("type", "special"), "title": m["title"], "url": m.get("url", ""),
                         "deadline": deadline, "editors": m.get("editors", ""), "mine": True, "isNew": False,
                         "history": [], "manual": True, "note": m.get("note", "")})

    meetings = [{**m, "isNew": is_new(m)} for m in read_json("meetings.json").values() if live(m, "end")]
    conferences = read_yaml("conferences.yaml")
    for c in conferences:
        c["watchState"] = status.get(c["name"], {}).get("state", "unwatched")
        c.pop("watch", None)

    data = {
        "built": TODAY.isoformat(),
        "conferences": conferences,
        "meetings": sorted(meetings, key=lambda m: m["start"] or "9"),
        "news": sorted(news, key=lambda n: (n["deadline"] or "9", n["journal"])),
        "status": [{"name": k, **v} for k, v in status.items()
                   if v["kind"] != "journal" or journals.get(k, {}).get("type", "manual") != "manual"],
        "groups": cfg["groups"],
        "jcrYear": jcr["year"],
        "journals": [{"name": j["name"], "group": j["group"], "auto": j["type"] != "manual", "url": page_url(j), "jcr": jcr["journals"].get(j["name"]),
                      "open": sum(n["journal"] == j["name"] for n in news)} for j in cfg["journals"]],
    }
    blob = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    html = (ROOT / "template.html").read_text(encoding="utf-8").replace("/*DATA*/null", blob)
    (ROOT / "index.html").write_text(html, encoding="utf-8")
    print(f"index.html: 학회 {len(conferences)}, 회의 {len(meetings)}, 저널 소식 {len(news)}")


if __name__ == "__main__":
    main()
