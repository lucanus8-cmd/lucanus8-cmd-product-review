"""KIPRIS Plus 오퍼레이션 상세(요청 변수·출력) 읽기 + 통합설명서 화면의 내려받기 링크 (키 안 씀)."""
import re
import time

from playwright.sync_api import sync_playwright

PAGE = "https://plus.kipris.or.kr/portal/data/service/DBII_000000000000001/view.do?menuNo=210000&kppBCode=&kppMCode=&kppSCode=&subTab=SC001&entYn=N&clasKeyword="
OPS = [("ADI_0000000000002944", "getAdvancedSearch"), ("ADI_0000000000015103", "itemCLSearchInfo"),
       ("ADI_0000000000015121", "rightHolerSearchInfo"), ("ADI_0000000000015108", "priorityNumberSearchInfo"),
       ("ADI_0000000000011758", "patentFamilyInfo"), ("ADI_0000000000015124", "patentClaimInfo"),
       ("ADI_0000000000002130", "getBibliographyDetailInfoSearch")]


def clean(t):
    t = re.sub(r"\n\s*\n+", "\n", t)
    t = re.sub(r"\n(1|2|3|DATA|GROUP|레벨|구분)\n", "\n", t)
    return t


with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_context(locale="ko-KR").new_page()
    pg.goto(PAGE, wait_until="networkidle", timeout=120000)
    time.sleep(2)
    for adi, op in OPS:
        try:
            pg.evaluate(f"detailPage('{adi}','SC002')")
            time.sleep(3)
            t = clean(pg.inner_text("body"))
            i = t.find("오퍼레이션 명")
            j = t.find("출력값(샘플)", i)
            print(f"\n######## {op}\n", t[i:j if j > i else i + 4000][:4000])
        except Exception as e:  # noqa: BLE001
            print(f"\n######## {op} 실패: {e}")
    # 통합설명서
    pg.goto("https://plus.kipris.or.kr/portal/main/contents.do?menuNo=210165", wait_until="networkidle", timeout=120000)
    time.sleep(2)
    print("\n######## 통합설명서 화면\n", clean(pg.inner_text("body"))[:2500])
    for t, h in pg.evaluate("() => [...document.querySelectorAll('a')].map(a => [a.innerText.trim().slice(0,80), a.getAttribute('href')||''])"):
        if re.search(r"\.(pdf|xlsx?|hwp|zip|docx?)|download|fileDown|설명서|명세", h + t, re.I):
            print("  링크:", t, "|", h[:200])
    br.close()
