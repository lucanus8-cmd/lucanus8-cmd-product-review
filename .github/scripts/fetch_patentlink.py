"""식약처 의약품안전나라 '의약품특허목록' 아래 공개 목록을 전부 받아 CSV 로 저장한다 (DMF 받기와 같은 방식).

  KIND=notice   통지의약품                (https://nedrug.mfds.go.kr/pbp/CCBAM01/getSearchList)
  KIND=priority 우선판매품목허가 의약품    (https://nedrug.mfds.go.kr/pbp/CCBAL01/getSearchList)
  KIND=dataprotect 자료보호의약품·자료인용 품목 · KIND=reexam 재심사 품목현황(공식 종료일)
  KIND=orphan 희귀의약품 지정 · KIND=orphandev 개발단계 희귀의약품

공개 자료만 받는다. 매출 자료는 읽지도 적지도 않는다.
받은 줄 수가 화면에 적힌 '총 N건'보다 많이 모자라면 실패로 끝내고 파일을 쓰지 않는다.

    KIND=notice OUT=out/notice.csv python .github/scripts/fetch_patentlink.py
"""
import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests
from lxml import html

KINDS = {
    "notice": {"url": "https://nedrug.mfds.go.kr/pbp/CCBAM01/getSearchList", "key": "신청일자", "min": 1500,
               "extra": {}},
    "priority": {"url": "https://nedrug.mfds.go.kr/pbp/CCBAL01/getSearchList", "key": "우선판매품목허가일", "min": 400,
                 "extra": {"expYn": "", "expireYn": ""}},
    # 자료보호의약품 및 자료인용 품목현황 (https://nedrug.mfds.go.kr/PPCAC13)
    "dataprotect": {"url": "https://nedrug.mfds.go.kr/pbp/CCBAQ04/getList", "key": "자료보호", "min": 600, "extra": {}},
    # 신약 등의 재심사 — 재심사 품목현황 (https://nedrug.mfds.go.kr/PPBAN02002) — 공식 재심사종료일
    "reexam": {"url": "https://nedrug.mfds.go.kr/pbp/CCBAQ02/getList", "key": "재심사구분", "min": 1800, "extra": {}},
    # 희귀의약품 지정 (https://nedrug.mfds.go.kr/PPCAF01) · 개발단계 희귀의약품 (PPCAF02)
    "orphan": {"url": "https://nedrug.mfds.go.kr/pbp/CCBAB01/getList", "key": "대상질환", "min": 300, "extra": {}},
    "orphandev": {"url": "https://nedrug.mfds.go.kr/pbp/CCBAB02/dev", "key": "대상질환", "min": 40, "extra": {}},
}
KIND = os.environ.get("KIND") or "notice"
CFG = KINDS[KIND]
OUT = os.environ.get("OUT") or f"{KIND}.csv"
META = os.environ.get("META") or os.path.splitext(OUT)[0] + "_meta.json"
LIMIT = int(os.environ.get("LIMIT") or "0")
MAX_PAGES = int(os.environ.get("MAX_PAGES") or "0")
EXTRA = json.loads(os.environ.get("EXTRA") or "null") or CFG["extra"]
KST = timezone(timedelta(hours=9))
HDR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
       "Accept-Language": "ko-KR,ko;q=0.9"}


def get(sess, page, limit, tries=4):
    params = {"page": page, "limit": limit, "searchYn": "true", "sort": "", "sortOrder": "", **EXTRA}
    err = ""
    for i in range(tries):
        try:
            r = sess.get(CFG["url"], params=params, headers=HDR, timeout=90)
            if r.status_code == 200 and "<table" in r.text:
                return r.text
            err = f"HTTP {r.status_code}"
        except Exception as e:
            err = str(e)[:120]
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"{page}쪽 받기 실패: {err}")


def parse(text):
    doc = html.fromstring(text)
    tb = doc.xpath(f"(//table[.//th[contains(normalize-space(.), '{CFG['key']}')]])[1]")
    if not tb:
        return None, [], [], []
    tb = tb[0]
    hdr = [" ".join(th.text_content().split()) for th in tb.xpath("./thead//th")] or \
          [" ".join(th.text_content().split()) for th in tb.xpath(".//tr[1]/th")]
    rows, links = [], []
    for tr in tb.xpath("./tbody/tr"):
        tds = tr.xpath("./td")
        if len(tds) < 3:
            # 한 품목이 두 줄(tr)에 걸친 표(재심사 품목현황: 둘째 줄에 업종·재심사종료일) — 앞 줄에 이어 붙인다
            if tds and rows and len(rows[-1]) + len(tds) <= len(hdr):
                for td in tds:
                    v = " ".join(td.text_content().split())
                    h = hdr[len(rows[-1])]
                    rows[-1].append(v[len(h):].strip() if h and v.startswith(h) else v)   # 좁은 화면용 칸 이름 떼기
            continue
        r = [" ".join(td.text_content().split()) for td in tds]
        for i, h in enumerate(hdr[:len(r)]):          # 좁은 화면용 칸 이름 접두어 떼기
            if h and r[i].startswith(h):
                r[i] = r[i][len(h):].strip()
        rows.append(r)
        a = tr.xpath(".//a/@href | .//*[@onclick]/@onclick")
        links.append(" ".join(a)[:400])
    m = re.search(r"총\s*([\d,]+)\s*건", doc.text_content())
    total = int(m.group(1).replace(",", "")) if m else None
    return total, hdr, rows, links


def main():
    sess = requests.Session()
    t0 = time.time()
    tries = [LIMIT] if LIMIT else [1000, 500, 200, 100, 40, 10]
    limit, total, hdr, first, flinks = None, None, None, None, None
    for lim in tries:
        total, hdr, rows, links = parse(get(sess, 1, lim))
        print(f"limit={lim} → 1쪽 {len(rows)}줄 · 화면 총 {total}건")
        if rows and (len(rows) >= min(lim, total or lim) * 0.9):
            limit, first, flinks = lim, rows, links
            break
        if rows and first is None:
            limit, first, flinks = len(rows), rows, links
    if not first:
        print("표를 못 읽었다")
        return 1
    print(f"머리 {len(hdr)}칸: {' | '.join(hdr)}")
    print(f"첫 줄 링크·클릭: {flinks[:2]}")
    pages = -(-(total or len(first)) // limit)
    if MAX_PAGES:
        pages = min(pages, MAX_PAGES)
    print(f"한 쪽 {limit}줄 · {pages}쪽을 받는다")
    rows, all_links = list(first), list(flinks)
    for pg in range(2, pages + 1):
        _, _, r, lk = parse(get(sess, pg, limit))
        if not r:
            print(f"{pg}쪽이 비었다 — 여기서 멈춘다")
            break
        rows.extend(r)
        all_links.extend(lk)
        time.sleep(0.4)

    width = max(len(hdr), max(len(r) for r in rows))
    hdr = (hdr + [f"칸{i + 1}" for i in range(len(hdr), width)])[:width]
    rows = [(r + [""] * width)[:width] for r in rows]
    if hdr and hdr[0] in ("순번", "연번", "번호"):          # 순번은 날마다 바뀌므로 뺀다
        hdr, rows = hdr[1:], [r[1:] for r in rows]
    # 줄 안 링크의 품목기준코드(getItemDetail?itemSeq=…) — 허가 자료와 이어 회사명을 알 수 있다
    if any(re.search(r"itemSeq=(\d+)", x or "") for x in all_links):
        hdr = hdr + ["품목기준코드"]
        rows = [r + [(re.search(r"itemSeq=(\d+)", lk or "") or [None, ""])[1]] for r, lk in zip(rows, all_links)]
    # 통지는 같은 성분·함량·제형·날짜가 여러 건일 수 있다(회사가 달라서) — 중복을 지우지 않는다.
    # 쪽 경계에서 같은 줄이 두 번 나오는지만 본다(받은 줄 수 = 화면 건수 확인으로)
    print(f"받은 줄 {len(rows):,} · 화면 총 {total}건 · {time.time() - t0:.0f}초")
    if not MAX_PAGES and total and abs(len(rows) - total) > max(2, total * 0.02):
        print("[실패] 받은 줄이 화면 건수와 2% 넘게 다르다 — 파일을 쓰지 않는다")
        return 1
    if not MAX_PAGES and len(rows) < CFG["min"]:
        print(f"[실패] {CFG['min']:,}줄보다 적다 — 화면이 바뀌었을 수 있어 파일을 쓰지 않는다")
        return 1
    rows.sort()
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(hdr)
        w.writerows(rows)

    meta = {"kind": KIND, "fetched_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
            "source": CFG["url"], "rows": len(rows), "site_total": total, "columns": hdr}
    for name in hdr:
        if "일자" in name or name.endswith("일"):
            i = hdr.index(name)
            ds = sorted(r[i][:10] for r in rows if re.match(r"\d{4}-\d{2}-\d{2}", r[i] or ""))
            if ds:
                by = {}
                for d in ds:
                    by[d[:4]] = by.get(d[:4], 0) + 1
                meta[f"{name}_범위"] = [ds[0], ds[-1]]
                meta[f"{name}_연도별"] = dict(sorted(by.items())[-6:])
    with open(META, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False))
    print("칸별 빈칸 수: " + " · ".join(f"{h} {sum(1 for r in rows if not r[i])}" for i, h in enumerate(hdr)))
    print("맨 앞 3줄 / 맨 뒤 2줄:")
    for r in rows[:3] + rows[-2:]:
        print("   " + " | ".join(x[:40] for x in r))
    ii = next((i for i, h in enumerate(hdr) if "주성분" in h), None)
    if ii is not None:
        from collections import Counter
        c = Counter(r[ii] for r in rows)
        print(f"성분 수 {len(c):,} · 많은 성분: {c.most_common(8)}")
        up = [r for r in rows if "유파다시티닙" in r[ii]]
        if "품목기준코드" in hdr:
            k = hdr.index("품목기준코드")
            print(f"품목기준코드 있는 줄 {sum(1 for r in rows if r[k]):,} / {len(rows):,}")
        print(f"유파다시티닙 {len(up)}줄: " + " / ".join(" | ".join(x[:30] for x in r) for r in up[:25]))
    print(f"파일 {OUT} · {os.path.getsize(OUT) / 1e3:.0f}KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
