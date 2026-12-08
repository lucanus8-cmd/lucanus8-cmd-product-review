"""v2 제품 제안 ② 국내 오리지널 현황 — ⑦ 재심사·자료보호 필터를 실제 화면에서 바꿔 본다 (사이트에 쓰지 않음, 매출 숫자 안 적음).
사용: python check_v2_sugg_rd.py <코드폴더> <포트>"""
import re, subprocess, sys, time
from playwright.sync_api import sync_playwright

code_dir, port = sys.argv[1], int(sys.argv[2])
errf = open("/tmp/sugg_rd.err", "w+")
srv = subprocess.Popen([sys.executable, "-m", "streamlit", "run", "v2/app.py", "--server.headless", "true",
                        "--server.port", str(port), "--browser.gatherUsageStats", "false"],
                       cwd=code_dir, stdout=subprocess.DEVNULL, stderr=errf, start_new_session=True)
time.sleep(8)


def idle(pg, limit=900):
    t0 = time.time(); time.sleep(2)
    while time.time() - t0 < limit:
        if not pg.locator('[data-testid="stStatusWidget"]').count() and not pg.get_by_text(re.compile("받는 중|처음 준비|불러오는 중|준비 중|집계 중")).count():
            time.sleep(2)
            if not pg.locator('[data-testid="stStatusWidget"]').count():
                return
        time.sleep(1)


def state(pg, lab):
    try:
        pg.get_by_text(re.compile("조건 충족 후보")).first.wait_for(timeout=300000)
    except Exception:
        pass
    body = pg.inner_text("body")
    m = re.search(r"조건 충족 후보 ([\d,]+)개", body)
    ex = pg.locator("[data-testid=stException]").count()
    has = ("재심사 종료" in body, "자료보호 종료" in body, "⑦ 재심사·자료보호" in body)
    print(f"{lab}: 후보 {m.group(1) if m else '?'}개 · 오류 {ex} · (재심사 종료 칸, 자료보호 종료 칸, ⑦ 필터) 보임 {has}", flush=True)
    if ex:
        print("   오류:", pg.locator("[data-testid=stException]").first.inner_text()[:400])
    return ex


bad = 0
with sync_playwright() as pw:
    br = pw.chromium.launch(); pg = br.new_page(viewport={"width": 1600, "height": 1300})
    pg.set_default_timeout(120000)
    pg.goto(f"http://localhost:{port}/sugg?view=orig", timeout=600000); idle(pg)
    bad += state(pg, "① 처음(상관없음)")
    for opt in ("2027", "2030"):
        try:
            pg.get_by_role("combobox", name=re.compile("재심사·자료보호")).first.click(); time.sleep(1)
            pg.get_by_role("option", name=opt, exact=True).first.click(); idle(pg)
            bad += state(pg, f"② {opt}년까지 끝난 것만")
        except Exception as e:
            print(f"② {opt} 고르기 못 함: {type(e).__name__} {str(e)[:120]}"); bad += 1
    pg.get_by_text("성분별", exact=True).first.click(); idle(pg)
    try:
        pg.get_by_text("제품별", exact=True).first.click(); idle(pg)
        bad += state(pg, "③ 제품별로 바꿈")
    except Exception as e:
        print(f"③ 제품별 못 함: {type(e).__name__}"); bad += 1
    br.close()
srv.terminate()
errf.seek(0)
tb = [ln for ln in errf.read().splitlines() if "Traceback" in ln or "Error" in ln]
print(f"서버 오류 줄 {len(tb)}" + ("" if not tb else ": " + " | ".join(tb[:5])))
print("결과:", "통과" if bad == 0 and not tb else "확인 필요")
