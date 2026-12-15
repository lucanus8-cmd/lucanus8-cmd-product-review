"""임상시험 상세가 ErrorCode=999 로 오는 건을 화면(브라우저)으로 열어, 어떤 내부 주소·값을 쓰는지 본다 (읽기만).
    SEQS=202601016,202600964 python .github/scripts/check_clin_fail.py
"""
import os
import re
import sys
import time
from html import unescape

sys.path.insert(0, ".github/scripts")
import fetch_clin_web as F  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SEQS = [s.strip() for s in (os.environ.get("SEQS") or "202601016,202600964").split(",") if s.strip()]
lst = F.list_rows("2026-10-16", "2026-12-15")
pick = [x for x in lst if x["seq"] in SEQS]
ok = [x for x in lst if x["seq"] == "202601015"]
for x in pick + ok:
    print(x["seq"], "|", " | ".join(c[:30] for c in x["cells"]))
    print("   링크:", x["href"])
with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_context(locale="ko-KR").new_page()
    logs = []

    def on_resp(resp):
        rq = resp.request
        if rq.method == "POST" or rq.resource_type == "document":
            try:
                b = resp.text() if rq.method == "POST" else ""
            except Exception:  # noqa: BLE001
                b = "(못 읽음)"
            logs.append((rq.method, resp.url, (rq.post_data or ""), b))

    pg.on("response", on_resp)
    for x in pick + ok:
        logs.clear()
        print(f"\n===== {x['seq']}")
        try:
            pg.goto(F.BASE + x["href"], wait_until="networkidle", timeout=90_000)
        except Exception as e:  # noqa: BLE001
            print("  지연:", str(e)[:100])
        time.sleep(8)
        for m, u, pd_, b in logs:
            if "/cmn/get" in u:
                continue
            print(f"  [{m}] {u[:200]}")
            if pd_:
                print("     보낸값:", " ".join(re.findall(r'<Parameter id="([^"]+)">([^<]*)<', pd_).__repr__().split())[:400])
            if b:
                print("     응답:", re.sub(r"\s+", " ", b)[:300])
        time.sleep(3)
    br.close()
