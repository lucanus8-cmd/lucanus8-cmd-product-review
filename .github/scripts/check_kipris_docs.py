"""KIPRIS Plus 포털의 서비스 상세(OpenAPI 명세) 화면 글자를 읽어 요청 주소·오퍼레이션·요청 변수를 찾는다 (키 안 씀)."""
import re
import sys
import time

from playwright.sync_api import sync_playwright

START = "https://plus.kipris.or.kr/portal/data/service/DBII_000000000000001/view.do?menuNo=210000&kppBCode=&kppMCode=&kppSCode=&subTab=SC001&entYn=N&clasKeyword="
WANT = ["공개·등록공보", "패밀리", "등록사항", "법적 상태", "존속기간", "심판사항", "대표 출원인", "출원인 명칭"]
with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_context(locale="ko-KR").new_page()
    pg.goto(START, wait_until="networkidle", timeout=120000)
    time.sleep(3)
    txt = pg.inner_text("body")
    print("== 첫 화면 글자 (앞 3000자)\n", re.sub(r"\n\s*\n+", "\n", txt)[:3000])
    links = pg.evaluate("""() => [...document.querySelectorAll('a')].map(a => [a.innerText.trim().slice(0,60), a.getAttribute('href')||'', a.getAttribute('onclick')||''])""")
    print("\n== 링크 (DBII·서비스·명세)")
    for t, h, o in links:
        if re.search(r"DBII|service|Service|명세|OpenAPI|오퍼레이션|상세", h + o + t):
            print("  ", t, "|", h[:120], "|", o[:120])
    # 탭: OpenAPI/명세 관련 버튼 눌러 보기
    for lab in ["OpenAPI", "API 명세", "명세", "상세기능", "요청변수"]:
        el = pg.query_selector(f"text={lab}")
        if el:
            try:
                el.click(); time.sleep(3)
                t2 = pg.inner_text("body")
                print(f"\n== '{lab}' 누른 뒤 (앞 5000자)\n", re.sub(r"\n\s*\n+", "\n", t2)[:5000])
                break
            except Exception as e:  # noqa: BLE001
                print("누르기 실패", lab, e)
    br.close()
