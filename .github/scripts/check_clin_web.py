"""API가 멈춘 동안 의약품안전나라 '임상시험정보검색' 화면에서 최근 승인분을 읽어 본다 (읽기만, 공개 자료).

1) 목록: /searchClinic 를 단계 조건 없이(GET) 쪽마다 읽는다 → 일련번호(clinicExamSeq)·의뢰자·제품명·제목·단계·실시기관·승인일
2) 상세: 넥사크로 화면이라 글자가 화면 그림 속에 있다 → 화면이 내부에서 부르는 주소와 응답 앞부분을 적어
   성분명·원개발사·대상질환을 어디서 받을 수 있는지 본다.
시트에는 아무것도 쓰지 않는다.
"""
import os
import re
import sys
import time
from collections import Counter
from datetime import date
from html import unescape
from urllib.parse import urlencode

import requests

sys.path.insert(0, ".github/scripts")
import gsheet  # noqa: E402

BASE = "https://nedrug.mfds.go.kr"
SID = "1iFPo8V-JLFQEkFgkfAH2l8-FtUEia0on6Q8OjtPr6sE"
SINCE = os.environ.get("SINCE") or "2026-11-25"
END = os.environ.get("END") or date.today().isoformat()
ND = int(os.environ.get("DETAIL") or "2")

sh = gsheet.read_sheet(SID)
sncol = next(c for c in sh.columns if "일련번호" in c)
have = set(sh[sncol].astype(str).str.strip())
print(f"시트: 일련번호 {len(have)}개 · 승인일 최대 {sh['CLST_APRV_DT'].astype(str).str[:10].max()}")

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"
TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
TD = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TAG = re.compile(r"<[^>]+>")
SEQ = re.compile(r"clinicExamSeq=(\d+)")


CMT = re.compile(r"<!--.*?-->", re.S)
LAB = re.compile(r'<span[^>]*class="[^"]*(?:tit|label|th)[^"]*"[^>]*>.*?</span>', re.S)


def clean(x):
    return " ".join(unescape(TAG.sub(" ", CMT.sub("", x))).split())


rows, page, total = [], 1, None
while page <= 60:
    q = {"page": page, "searchYn": "true", "searchType": "ST3", "approvalDtStart": SINCE, "approvalDtEnd": END,
         "localList": "000"}
    r = S.get(BASE + "/searchClinic?" + urlencode(q), timeout=90)
    html = r.text
    if total is None:
        m = re.search(r"총\s*<?[^0-9]*([\d,]+)\s*건", clean(html))
        total = m.group(1) if m else "?"
        print(f"\n목록 {SINCE}~{END} (단계 조건 없음) · HTTP {r.status_code} · 화면 총 {total}건")
    got = 0
    for tr in TR.findall(CMT.sub("", html)):
        m = SEQ.search(tr)
        if not m:
            continue
        tds = [clean(t) for t in TD.findall(tr)]
        rows.append((m.group(1), tds, (re.search(r'href="([^"]*nexacroPageOpen[^"]*)"', tr) or re.search(r'href="([^"]*clinicExamSeq[^"]*)"', tr)).group(1)))
        got += 1
    if not got:
        break
    page += 1
    time.sleep(0.7)

print(f"받은 줄 {len(rows)} · 쪽 {page - 1}")
seqs = [s for s, _, _ in rows]
print("서로 다른 일련번호:", len(set(seqs)), "· 시트에 없는 것:", len(set(seqs) - have), "· 시트에 이미 있는 것:", len(set(seqs) & have))
print("단계별:", dict(Counter(t[5] if len(t) > 5 else "?" for _, t, _ in rows)))
print("승인일별:", dict(sorted(Counter(t[-1][:10] for _, t, _ in rows).items())))
for s, t, _ in rows[:5]:
    print("  예:", s, "|", " | ".join(x[:35] for x in t))

# 시트에 이미 있는 것 하나로 목록 값이 시트와 맞는지 확인
both = [x for x in rows if x[0] in have][:3]
for s, t, _ in both:
    r0 = sh[sh[sncol].astype(str) == s].iloc[0]
    print(f"  대조 {s}: 화면 제품명 '{t[3][:30]}' / 시트 '{str(r0['제품명'])[:30]}' · 화면 승인일 {t[-1]} / 시트 {str(r0['CLST_APRV_DT'])[:10]}")

# 상세: 넥사크로 화면이 내부에서 부르는 주소와 응답
from playwright.sync_api import sync_playwright  # noqa: E402

new = [x for x in rows if x[0] not in have][:ND]
with sync_playwright() as p:
    br = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
    pg = br.new_context(viewport={"width": 1500, "height": 2600}, locale="ko-KR").new_page()
    logs = []

    def on_resp(resp):
        rq = resp.request
        if rq.resource_type not in ("xhr", "fetch", "document"):
            return
        try:
            body = resp.text() if rq.resource_type != "document" else ""
        except Exception as e:  # noqa: BLE001
            body = f"(응답 못 읽음 {e})"
        logs.append((rq.method, rq.resource_type, resp.status, resp.url, (rq.post_data or "")[:800], body))

    pg.on("response", on_resp)
    for s_, t, href in new:
        logs.clear()
        print(f"\n===== 상세 {s_}")
        try:
            pg.goto(BASE + unescape(href), wait_until="networkidle", timeout=120_000)
        except Exception as e:  # noqa: BLE001
            print("  열기 지연:", str(e)[:150])
        time.sleep(8)
        for m, rt, st, u, pd_, body in logs:
            if u.endswith((".js", ".css", ".png", ".gif", ".xfdl.js")):
                continue
            print(f"  [{m} {rt} {st}] {u[:220]}")
            if pd_:
                print("     보낸값:", pd_.replace("\n", " ").replace("\x1e", " ¦ ").replace("\x1f", " · ")[:800])
            if body:
                b = body.replace("\x1e", " ¦ ").replace("\x1f", " · ").replace("\n", " ")
                print("     응답길이", len(body), "앞:", b[:700])
                for key in ["성분", "원개발", "대상질환", "질환", s_]:
                    if key in body:
                        k = b.find(key)
                        print(f"     '{key}' 주변:", b[max(0, k - 200):k + 400])
    br.close()
