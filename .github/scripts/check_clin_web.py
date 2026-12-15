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

# 상세: getItem 주소(서버가 그려 주는 화면)로 받아 본다
from urllib.parse import parse_qs, urlsplit  # noqa: E402

TH = re.compile(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", re.S)
DT = re.compile(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", re.S)
new = [x for x in rows if x[0] not in have][:ND]
for s_, t, href in new:
    qs = {k: v[0] for k, v in parse_qs(urlsplit(unescape(href)).query).items()}
    keep = {k: qs[k] for k in ("clinicExamSeq", "clinicExamNo", "receiptNo", "approvalDt") if k in qs}
    print(f"\n===== 상세 {s_} · 원래 링크 {unescape(href)[:150]}")
    for path in ("/pbp/CCBBC01/getItem", "/pbp/CCBBC01/getItemDetail"):
        try:
            r = S.get(BASE + path + "?" + urlencode(keep), timeout=90)
        except Exception as e:  # noqa: BLE001
            print(f"  {path}: 실패 {e}")
            continue
        h = CMT.sub("", r.text)
        pairs = [(clean(a), clean(b)) for a, b in TH.findall(h)] + [(clean(a), clean(b)) for a, b in DT.findall(h)]
        print(f"  {path}: HTTP {r.status_code} · 길이 {len(h)} · 항목 {len(pairs)}")
        for a, b in pairs[:80]:
            print(f"     {a[:30]} = {b[:140]}")
        if not pairs:
            body = clean(h)
            k = body.find("성분")
            print("     본문 일부:", body[max(0, k - 300):k + 900] if k >= 0 else body[:900])
        if pairs:
            break
    time.sleep(1)
