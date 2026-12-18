"""KIPRIS Plus 키가 되는지, 어떤 주소·이름 형식이 맞는지 몇 번만 불러 본다 (월 1,000건 중 10건 이하).
키는 출력하지 않는다(주소를 찍을 때 키 자리를 *** 로 바꾼다)."""
import os
import re
import urllib.parse
import urllib.request

KEY = (os.environ.get("KIPRIS_API_KEY") or "").strip()
print("키 있음:", bool(KEY), "· 길이:", len(KEY))
B1 = "http://plus.kipris.or.kr/kipo-api/kipi"
B2 = "https://plus.kipris.or.kr/openapi/rest"
TRY = [
    ("kipo-api 단어검색", f"{B1}/patUtiModInfoSearchSevice/getWordSearch", {"word": "dapagliflozin", "year": "0", "ServiceKey": KEY}),
    ("kipo-api 항목검색", f"{B1}/patUtiModInfoSearchSevice/getAdvancedSearch",
     {"inventionTitle": "다파글리플로진", "patent": "true", "utility": "true", "numOfRows": "3", "pageNo": "1", "ServiceKey": KEY}),
    ("openapi 자유검색", f"{B2}/patUtiModInfoSearchSevice/freeSearchInfo", {"word": "dapagliflozin", "docsStart": "1", "docsCount": "3", "accessKey": KEY}),
    ("openapi 항목검색", f"{B2}/patUtiModInfoSearchSevice/itemSearchInfo",
     {"inventionTitle": "다파글리플로진", "docsStart": "1", "docsCount": "3", "accessKey": KEY}),
]
for name, url, q in TRY:
    full = url + "?" + urllib.parse.urlencode(q)
    shown = full.replace(urllib.parse.quote(KEY, safe=""), "***").replace(KEY, "***") if KEY else full
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
            body = r.read().decode("utf-8", "replace")
            code = r.status
    except urllib.error.HTTPError as e:
        body, code = e.read().decode("utf-8", "replace"), e.code
    except Exception as e:  # noqa: BLE001
        body, code = f"{type(e).__name__}: {e}", "-"
    if KEY:
        body = body.replace(KEY, "***")
    print(f"\n===== {name} · HTTP {code}\n  {shown[:160]}")
    b = re.sub(r"\s+", " ", body)
    print("  응답:", b[:900])
    for tag in ["resultCode", "resultMsg", "totalCount", "TotalSearchCount", "successYN"]:
        m = re.search(rf"<{tag}>(.*?)</{tag}>", body)
        if m:
            print(f"  {tag} = {m.group(1)}")
