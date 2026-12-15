"""API가 멈춘 동안 의약품안전나라 '임상시험정보검색' 화면에서 최근 승인분을 읽어 본다 (읽기만, 공개 자료).

- 시트(식약처_임상시험)에 있는 일련번호와 비교해 '시트에 없는 것'이 몇 건인지 센다.
- 상세 화면 몇 건을 열어 어떤 항목이 있는지, 시트 열과 어떻게 맞출지 본다.
- 화면이 내부에서 부르는 주소(목록·상세)를 적어 둔다.
시트에는 아무것도 쓰지 않는다.
    SINCE=2026-11-25 DETAIL=4 python .github/scripts/check_clin_web.py
"""
import os
import re
import sys
import time
from datetime import date

from playwright.sync_api import sync_playwright

sys.path.insert(0, ".github/scripts")
import gsheet  # noqa: E402

BASE = "https://nedrug.mfds.go.kr"
SID = "1iFPo8V-JLFQEkFgkfAH2l8-FtUEia0on6Q8OjtPr6sE"
SINCE = os.environ.get("SINCE") or "2026-11-25"
END = os.environ.get("END") or date.today().isoformat()
ND = int(os.environ.get("DETAIL") or "4")

# ── 1. 시트에 있는 일련번호
sh = gsheet.read_sheet(SID)
sncol = next(c for c in sh.columns if "일련번호" in c or "CLNC_TEST_SN" in c)
have = set(sh[sncol].astype(str).str.strip())
apcol = next((c for c in sh.columns if "CLST_APRV_DT" in c), None)
print(f"시트: {len(sh)}줄 · 일련번호 {len(have)}개 · 승인일 최대 {sh[apcol].astype(str).str[:10].max() if apcol else '?'}")
print("시트 열:", list(sh.columns))

SUBMIT_JS = """
([s, e, pgno]) => {
  const f = [...document.querySelectorAll('form')].find(x => x.querySelector("input[name='clinicStepCode']"));
  if (!f) return 'noform';
  f.querySelectorAll("input[name='clinicStepCode']").forEach(c => { c.checked = true; });
  const set = (n, v) => { const el = f.querySelector(`[name='${n}']`); if (el) el.value = v; };
  set('approvalDtStart', s); set('approvalDtEnd', e); set('page', String(pgno)); set('searchYn', 'true');
  f.submit(); return f.getAttribute('action') + ' ' + (f.getAttribute('method') || 'get');
}"""


def rows_of(pg):
    tb = pg.query_selector("table")
    if not tb:
        return [], []
    hdr = [" ".join(th.inner_text().split()) for th in tb.query_selector_all("thead th")]
    out = []
    for tr in tb.query_selector_all("tbody tr"):
        tds = tr.query_selector_all("td")
        if len(tds) < 4:
            continue
        cells = [" ".join(td.inner_text().split()) for td in tds]
        cells = [c[len(h):].strip() if h and c.startswith(h) else c for c, h in zip(cells, hdr + [""] * 30)]
        links = [(a.get_attribute("href") or "") + " | " + (a.get_attribute("onclick") or "") for a in tr.query_selector_all("a")]
        out.append((cells, links))
    return hdr, out


with sync_playwright() as p:
    br = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
    pg = br.new_context(viewport={"width": 1500, "height": 2600}, locale="ko-KR").new_page()
    seen_req = []
    pg.on("request", lambda r: seen_req.append(f"{r.method} {r.resource_type} {r.url[:200]}")
          if "nedrug" in r.url and r.resource_type in ("document", "xhr", "fetch") else None)

    hdr, allrows, page = [], [], 1
    while page <= 40:
        if page == 1:
            pg.goto(BASE + "/PPBAB13", wait_until="domcontentloaded", timeout=120_000)
            time.sleep(3)
        with pg.expect_navigation(timeout=120_000):
            how = pg.evaluate(SUBMIT_JS, [SINCE, END, page])
        time.sleep(2.5)
        if page == 1:
            m = re.search(r"총\s*([\d,]+)\s*건", pg.inner_text("body"))
            print(f"\n화면 검색 {SINCE} ~ {END} · 전체 단계 · 화면 총 {m.group(1) if m else '?'}건 · 제출 {how}")
            print("주소:", pg.url[:250])
        h, r = rows_of(pg)
        if h:
            hdr = h
        r = [x for x in r if "조회 결과가 없습니다" not in " ".join(x[0])]
        if not r:
            break
        allrows.extend(r)
        page += 1
    print(f"받은 줄 {len(allrows)} · 칸: {' | '.join(hdr)}")
    for cells, links in allrows[:3]:
        print("  예:", " | ".join(c[:40] for c in cells), "\n     링크:", links[:2])

    # 날짜별 건수
    ia = next((i for i, x in enumerate(hdr) if "승인" in x and "일" in x), None)
    if ia is not None:
        from collections import Counter
        cnt = Counter(c[ia][:10] for c, _ in allrows)
        print("승인일별:", dict(sorted(cnt.items())))

    # ── 2. 상세 화면: 일련번호와 항목
    details = []
    for k in range(min(ND, len(allrows))):
        pg.goto(BASE + "/PPBAB13", wait_until="domcontentloaded", timeout=120_000)
        time.sleep(2)
        with pg.expect_navigation(timeout=120_000):
            pg.evaluate(SUBMIT_JS, [SINCE, END, 1])
        time.sleep(2.5)
        links = pg.query_selector_all("table tbody tr a")
        if k >= len(links):
            break
        try:
            with pg.expect_navigation(timeout=60_000):
                links[k].click()
        except Exception:
            pass
        time.sleep(3)
        print(f"\n----- 상세 {k + 1} · 주소 {pg.url[:250]}")
        txt = pg.inner_text("body")
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        st = next((i for i, l in enumerate(lines) if "의뢰자" in l or "임상시험 제목" in l or "일련번호" in l), 0)
        for l in lines[max(0, st - 3):st + 90]:
            print("   " + l[:160])
        # 상세의 표(th → td) 짝
        pairs = pg.evaluate("""() => [...document.querySelectorAll('th')].map(th => {
            const td = th.nextElementSibling; return [th.innerText.trim(), td ? td.innerText.trim().slice(0, 80) : ''];})""")
        print("   [th→td 짝]", len(pairs))
        for a, b in pairs[:70]:
            print(f"     {a[:30]} = {b}")
        details.append(txt)

    # ── 3. 시트에 없는 것 세기 (상세 주소나 목록에 일련번호가 보이면)
    sn_re = re.compile(r"\b(20\d{7})\b")
    found = set()
    for cells, links in allrows:
        for s in sn_re.findall(" ".join(cells) + " " + " ".join(links)):
            found.add(s)
    for t in details:
        found.update(sn_re.findall(t))
    print(f"\n목록·상세에서 보인 9자리 일련번호 {len(found)}개 · 그중 시트에 없는 것 {len(found - have)}개")
    print("  시트에 없는 예:", sorted(found - have)[:20])

    print("\n화면이 부른 주소(문서·XHR) 마지막 25개:")
    for u in seen_req[-25:]:
        print("  ", u)
    br.close()
