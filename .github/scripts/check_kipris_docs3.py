"""KIPRIS Plus 서비스 목록에서 '법적 상태 이력'·'심판사항'·'행정처리 이력'·'존속기간 연장' 서비스를 찾아 오퍼레이션·요청 변수·출력을 읽는다 (키 안 씀)."""
import re
import time

from playwright.sync_api import sync_playwright

WANT = ["법적 상태", "심판사항", "행정처리 이력", "존속기간 연장"]


def clean(t):
    t = re.sub(r"\n\s*\n+", "\n", t)
    return re.sub(r"\n(1|2|3|4|DATA|GROUP|레벨|구분)\n", "\n", t)


with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_context(locale="ko-KR").new_page()
    found = {}
    for page in range(1, 8):
        pg.goto(f"https://plus.kipris.or.kr/portal/data/service/List.do?subTab=SC001&entYn=N&menuNo=200100&pageIndex={page}",
                wait_until="networkidle", timeout=120000)
        time.sleep(1.5)
        for t, h, o in pg.evaluate("() => [...document.querySelectorAll('a')].map(a => [a.innerText.trim(), a.getAttribute('href')||'', a.getAttribute('onclick')||''])"):
            m = re.search(r"(DBII_\d+)", h + o)
            if m and t:
                found.setdefault(m.group(1), t.split("\n")[0][:60])
    if not found:
        pg.goto("https://plus.kipris.or.kr/portal/data/service/List.do?subTab=SC001&entYn=N&menuNo=200100", wait_until="networkidle", timeout=120000)
        time.sleep(2)
        els = pg.evaluate("() => [...document.querySelectorAll('a,button,li,div[onclick],tr[onclick]')].map(a => [a.tagName, (a.innerText||'').trim().slice(0,50), a.getAttribute('href')||'', a.getAttribute('onclick')||''])")
        for e in els:
            if ("특허" in e[1] or "심판" in e[1] or "법적" in e[1]) and (e[2] or e[3]):
                print("  요소:", e)
        html = pg.content()
        for m in re.finditer(r".{0,120}(법적 상태|심판사항|행정처리 이력|존속기간).{0,200}", html):
            print("  HTML:", re.sub(r"\s+", " ", m.group(0))[:320])
        for m in re.finditer(r"(DBII_\d+)", html):
            found.setdefault(m.group(1), "")
        ids = re.findall(r"[A-Z]{2,5}_\d{9,}", html)
        print("  ID 모양:", sorted(set(ids))[:40])
    print("서비스 목록:", len(found))
    for k, v in found.items():
        print("  ", k, v)
    # 분류별 목록(행정 > 특허·실용 / 심판 / 공통)에서도 서비스 ID 를 모은다
    for code in ["KPP010206", "KPP010209", "KPP010210", "KPP010211", "KPP010212", "KPP010207", "KPP010208"]:
        try:
            pg.goto(f"https://plus.kipris.or.kr/portal/data/clas/List.do?kppBCode=KPP010000&kppMCode=KPP010200&kppSCode={code}&entYn=N&menuNo=210039",
                    wait_until="networkidle", timeout=60000)
            time.sleep(1.5)
            html = pg.content()
            for m in re.finditer(r'"serviceNm":"([^"]+)"[^{}]{0,400}?"(?:dbiiId|svcId|serviceId|dbId)":"(DBII_\d+)"|"(?:dbiiId|svcId|serviceId|dbId)":"(DBII_\d+)"[^{}]{0,400}?"serviceNm":"([^"]+)"', html):
                nm, i1, i2, nm2 = m.groups()
                found[i1 or i2] = nm or nm2
            for i in re.findall(r"(DBII_\d+)", html):
                found.setdefault(i, "")
        except Exception as e:  # noqa: BLE001
            print("분류 목록 실패", code, e)
    # 이름 모르는 ID 는 상세 화면 제목으로 채운다
    for dbii in list(found):
        if found[dbii]:
            continue
        try:
            pg.goto(f"https://plus.kipris.or.kr/portal/data/service/{dbii}/view.do?menuNo=210000&subTab=SC001&entYn=N", wait_until="networkidle", timeout=60000)
            time.sleep(1)
            t = pg.inner_text("body")
            i = t.find("1. 개요")
            head = [x.strip() for x in t[max(0, i - 200):i].split("\n") if x.strip()]
            found[dbii] = head[-1] if head else ""
        except Exception:  # noqa: BLE001
            pass
    print("이름 채운 뒤:")
    for k, v in found.items():
        print("  ", k, v)
    targets = [(k, v) for k, v in found.items() if any(w.replace(" ", "") in v.replace(" ", "") for w in WANT)]
    for dbii, name in targets:
        url = f"https://plus.kipris.or.kr/portal/data/service/{dbii}/view.do?menuNo=210000&kppBCode=&kppMCode=&kppSCode=&subTab=SC001&entYn=N&clasKeyword="
        pg.goto(url, wait_until="networkidle", timeout=120000)
        time.sleep(2)
        ops = pg.evaluate("""() => [...document.querySelectorAll('a')].map(a => a.getAttribute('onclick')||'').filter(o => o.includes('detailPage'))""")
        print(f"\n################ {name} ({dbii}) 오퍼레이션 {len(ops)}")
        for o in ops[:6]:
            m = re.search(r"detailPage\('([^']+)','([^']+)'\);setServiceNm\('([^']+)','([^']+)'\)", o)
            if not m:
                continue
            adi, sc, svc, op = m.groups()
            try:
                pg.evaluate(f"detailPage('{adi}','{sc}')")
                time.sleep(2.5)
                t = clean(pg.inner_text("body"))
                i = t.find("오퍼레이션 명")
                j = t.find("출력값(샘플)", i)
                body = t[i:j if j > i else i + 3000]
                print(f"\n==== {svc}/{op}\n" + " | ".join(l.strip() for l in body.split("\n") if l.strip())[:2500])
            except Exception as e:  # noqa: BLE001
                print("실패", op, e)
    br.close()
