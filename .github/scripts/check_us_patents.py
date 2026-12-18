"""미국 특허 몇 건의 제목·권리자·우선일·청구항 1항·한국(KR) 패밀리를 구글 특허에서, Orange Book 용도코드 뜻을 FDA 화면에서 읽는다 (공개 자료).
    PATENTS=12180219,12102638 APPL=213006 python .github/scripts/check_us_patents.py
"""
import os
import re
from html import unescape

import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
TAG = re.compile(r"<[^>]+>")


def text(h):
    return " ".join(unescape(TAG.sub(" ", h)).split())


for no in [x.strip() for x in os.environ.get("PATENTS", "").split(",") if x.strip()]:
    html, url = "", ""
    for u in (f"https://patents.google.com/patent/US{no}B2/en", f"https://patents.google.com/patent/US{no}B1/en"):
        r = S.get(u, timeout=60)
        if r.status_code == 200:
            html, url = r.text, u
            break
    print(f"\n######## US {no}  ({url or '못 읽음'})")
    if not html:
        continue
    m = re.search(r'<meta name="DC.title" content="([^"]+)"', html)
    print("제목:", unescape(m.group(1)).strip() if m else "")
    print("권리자:", ", ".join(unescape(x) for x in re.findall(r'<meta name="DC.contributor" content="([^"]+)" scheme="assignee"', html)))
    for lab in ["priority", "filed", "publication", "granted", "expiration"]:
        m = re.search(r'<time itemprop="' + {"priority": "priorityDate", "filed": "filingDate", "publication": "publicationDate",
                                               "granted": "grantDate", "expiration": "expirationDate"}[lab] + r'"[^>]*>([^<]+)</time>', html)
        if m:
            print(f"{lab}: {m.group(1)}")
    m = re.search(r'<div[^>]*class="claim"[^>]*num="0*1"[^>]*>(.*?)</div>\s*</div>', html, re.S) or \
        re.search(r'<claim[^>]*num="0*1"[^>]*>(.*?)</claim>', html, re.S)
    print("청구항 1:", text(m.group(1))[:700] if m else "(못 찾음)")
    kr = sorted(set(re.findall(r"KR\d{8,}[A-Z]\d?", html)))
    wo = sorted(set(re.findall(r"WO\d{4}\d{6}[A-Z]\d?", html)))
    print("한국(KR) 패밀리:", kr[:15] or "없음")
    print("WO:", wo[:6])

appl = os.environ.get("APPL", "").strip()
if appl:
    for prod in ("001", "002"):
        u = f"https://www.accessdata.fda.gov/scripts/cder/ob/patent_info.cfm?Product_No={prod}&Appl_No={appl}&Appl_type=N"
        try:
            r = S.get(u, timeout=60)
        except Exception as e:  # noqa: BLE001
            print("FDA 화면 못 읽음:", e)
            continue
        t = text(r.text)
        codes = sorted(set(re.findall(r"U-\d{3,5}", t)))
        print(f"\n######## Orange Book 용도코드 (신청 {appl} 제품 {prod}) HTTP {r.status_code}: {codes}")
        for c in codes:
            for mm in re.finditer(re.escape(c) + r"\s*[:\-]?\s*(.{0,260})", t):
                print(f"  {c}: {mm.group(1)[:260]}")
                break
