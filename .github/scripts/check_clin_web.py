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

# 상세: 넥사크로 화면이 부르는 주소를 직접 부른다 (POST, 넥사크로 XML)
import xml.etree.ElementTree as ET  # noqa: E402
from urllib.parse import parse_qs, urlsplit  # noqa: E402

NS = "{http://www.nexacroplatform.com/platform/dataset}"
REQ = """<?xml version="1.0" encoding="UTF-8"?>
<Root xmlns="http://www.nexacroplatform.com/platform/dataset"><Parameters>
<Parameter id="JSESSIONID" />%s</Parameters></Root>"""


def nex(path, params):
    body = REQ % "".join(f'<Parameter id="{k}">{v}</Parameter>' for k, v in params.items())
    r = S.post(BASE + path, data=body.encode("utf-8"), timeout=90,
               headers={"Content-Type": "text/xml; charset=UTF-8"})
    return r


def datasets(xml):
    root = ET.fromstring(xml)
    out = {}
    for ds in root.iter(NS + "Dataset"):
        rows = []
        for row in ds.iter(NS + "Row"):
            rows.append({c.get("id"): (c.text or "") for c in row.iter(NS + "Col")})
        cols = [c.get("id") for c in ds.iter(NS + "Column")]
        out[ds.get("id")] = (cols, rows)
    return out


new = [x for x in rows if x[0] not in have][:ND]
for s_, t, href in new:
    qs = {k: v[0] for k, v in parse_qs(urlsplit(unescape(href)).query).items()}
    S.get(BASE + unescape(href), timeout=90)     # 세션 쿠키
    print(f"\n===== 상세 {s_} · clinicExamNo={qs.get('clinicExamNo')}")
    for path, prm in [("/ext/CCAAK02F010/clinicExamPlanReport?_nex_path=CCAAK02F010",
                       {"clinicExamSeq": s_, "clinicExamNo": qs.get("clinicExamNo", "")}),
                      ("/ext/CCAAJ01F010/clinicExamOpenItem?_nex_path=CCAAK02F010",
                       {"clinicExamSeq": s_, "mode": "CCAAK02F010_PLAN"})]:
        r = nex(path, prm)
        print(f"  {path.split('?')[0]}: HTTP {r.status_code} · 길이 {len(r.content)} · 종류 {r.headers.get('Content-Type')}")
        try:
            ds = datasets(r.content)
        except Exception as e:  # noqa: BLE001
            print("   XML 아님:", r.text[:400].replace("\n", " "), e)
            continue
        for name, (cols, rr) in ds.items():
            if not rr:
                continue
            print(f"   [{name}] 열 {len(cols)} · 줄 {len(rr)}")
            for k, v in list(rr[0].items())[:120]:
                v = " ".join(str(v).split())
                if v:
                    print(f"      {k} = {v[:150]}")
    time.sleep(1)
