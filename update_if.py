"""JCR 엑셀에서 journals.yaml에 있는 저널만 뽑아 impact_factors.yaml을 만든다.
JCR이 새로 나오거나 저널을 추가했을 때 실행한다.

python update_if.py <JCR 엑셀 경로> <JIF 연도>
"""
import re
import sys
from pathlib import Path

import openpyxl
import yaml

ROOT = Path(__file__).parent
ALIAS = {
    "AJRCCM": "American Journal of Respiratory and Critical Care Medicine",
    "AJRCMB": "American Journal of Respiratory Cell and Molecular Biology",
    "AJP-Lung": "American Journal of Physiology-Lung Cellular and Molecular Physiology",
}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", str(s)).lower().replace("&", "and"))


def num(v):
    return None if v in (None, "N/A") else float(v)


def sheet(book, name):
    rows = book[name].iter_rows(values_only=True)
    head = next(rows)
    index = {}
    for r in rows:
        r = dict(zip(head, r))
        index.setdefault(norm(r["Journal name"]), []).append(r)
    return index


def main(path, year):
    sys.stdout.reconfigure(encoding="utf-8")
    book = openpyxl.load_workbook(path, read_only=True)
    journals, cats = sheet(book, "Journals"), sheet(book, "Category_Quartiles")
    out = {}
    for j in yaml.safe_load((ROOT / "journals.yaml").read_text(encoding="utf-8"))["journals"]:
        key = norm(ALIAS.get(j["name"], j["name"]))
        hits = journals.get(key, [])
        if len(hits) != 1:
            print("이름이 겹침:" if hits else "JCR에 없음:", j["name"])
            continue
        r = hits[0]
        out[j["name"]] = {"jif": num(r[f"{year} JIF"]), "jif5": num(r["5-year JIF"]), "quartile": r["JIF quartile"], "rank": r["JIF rank"],
                          "category": next(c["Category"] for c in cats[key] if c["JIF rank"] == r["JIF rank"])}
    body = yaml.safe_dump({"year": int(year), "journals": out}, allow_unicode=True, sort_keys=False, default_flow_style=None, width=200)
    (ROOT / "impact_factors.yaml").write_text("# Clarivate JCR 값. update_if.py가 만들며 직접 고치지 않는다.\n" + body, encoding="utf-8")
    print(f"impact_factors.yaml: {len(out)}개")


if __name__ == "__main__":
    main(*sys.argv[1:])
