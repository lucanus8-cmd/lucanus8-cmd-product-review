"""식약처 임상시험 API가 멈췄을 때, 의약품안전나라 화면에서 최근 승인분을 받아 시트에 덧붙인다.

순서
  1) 목록  : /searchClinic (GET, 단계 조건 없음) → 일련번호(clinicExamSeq)·clinicExamNo
  2) 상세  : /ext/CCAAK02F010/clinicExamPlanReport (POST, 넥사크로 XML) → API와 같은 항목
  3) 시트  : '식약처_임상시험' 파일의 '임상시험' 탭에 '없는 일련번호만' 맨 아래에 덧붙인다.
             기존 줄은 읽기만 하고 고치지 않는다.

안전장치
  - WRITE=1 일 때만 쓴다. 아니면 읽기·대조만 한다(기본).
  - 시트 첫 줄(머리글)이 예상과 다르면 쓰지 않는다.
  - 시트에 이미 있는 승인분 일부로 '같은 값이 나오는지' 먼저 대조하고, 핵심 열 일치율이 낮으면 쓰지 않는다.
  - 한 번에 덧붙이는 줄 수에 상한(MAX_ADD)을 둔다.
  - 시험책임자 이름 등 개인 정보는 넣지 않는다(화면에서도 가려져 있음).
공개 자료(임상시험 승인 정보)만 다룬다.
"""
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date, timedelta
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

sys.path.insert(0, ".github/scripts")
import gsheet  # noqa: E402

BASE = "https://nedrug.mfds.go.kr"
SID = "1iFPo8V-JLFQEkFgkfAH2l8-FtUEia0on6Q8OjtPr6sE"
TAB = "임상시험"
DAYS = int(os.environ.get("DAYS") or "30")          # 새 승인분을 찾을 기간
CHECK_DAYS = int(os.environ.get("CHECK_DAYS") or "60")  # 대조용으로 볼 기간 (시트에 이미 있는 것)
CHECK_N = int(os.environ.get("CHECK_N") or "25")
FILL_DAYS = int(os.environ.get("FILL_DAYS") or "90")  # 목록 값만 넣은 줄을 이 기간 동안 매일 다시 채워 본다       # 대조할 건수
WRITE = os.environ.get("WRITE") == "1"
MAX_ADD = int(os.environ.get("MAX_ADD") or "400")
DUMP = os.environ.get("DUMP") == "1"                # 상세 항목 전부 찍기(처음 맞출 때만)

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"
TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
TD = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TAG = re.compile(r"<[^>]+>")
CMT = re.compile(r"<!--.*?-->", re.S)
NS = "{http://www.nexacroplatform.com/platform/dataset}"
REQ = ('<?xml version="1.0" encoding="UTF-8"?><Root xmlns="http://www.nexacroplatform.com/platform/dataset">'
       '<Parameters><Parameter id="JSESSIONID" />%s</Parameters></Root>')

# 대상질환 분류: 상세는 약어(GI 등)로 준다. 시트(API)는 이름. 시트와 겹치는 건으로 짝을 배워 채운다.
DISS_SEED = {}

# 시트 열(API 코드) ← 상세 항목.  함수면 상세 전체(dict)를 받아 값을 만든다.
KOR = {"임상시험일련번호": "CLNC_TEST_SN", "원개발사": "ORGN_DEV_BSSH_NM", "제품명": "PRDT_NM", "성분명": "GNRL_CD_NM"}


def _date(v):
    v = re.sub(r"\D", "", v or "")
    return f"{v[:4]}-{v[4:6]}-{v[6:8]} 00:00:00" if len(v) >= 8 else ""


def _ymd(v):
    v = re.sub(r"\D", "", v or "")
    return v[:8] if len(v) >= 8 else ""


def _join(lst, key, sep=", ", dedupe=True):
    out = []
    for r in lst:
        x = " ".join(str(r.get(key) or "").split())
        if x and (not dedupe or x not in out):
            out.append(x)
    return sep.join(out)


MAP = {
    "CLNC_TEST_SN": lambda d: d["_seq"],
    "ADDR": lambda d: " ".join((d["r"].get("bossAddr") or "").split()[:2]),   # 시트는 '시·도 시·군·구'까지만
    "ORGN_DEV_BSSH_NM": lambda d: d["r"].get("firstDevEntpName", ""),
    "ORGN_DEV_NATN_CD_NM": lambda d: d["r"].get("firstDevCountryCode", ""),
    "HIST_REG_DT": lambda d: _ymd(d["r"].get("updateTs")),
    "CLST_APRV_DT": lambda d: _date(d["r"].get("approvalDt")),
    "CLNC_TEST_TITLE": lambda d: d["r"].get("clinicExamTitle", ""),
    "CLNC_TEST_ENG_TITLE": lambda d: d["r"].get("clinicExamEngTitle", ""),
    "IVSGT_PURPS": lambda d: d["r"].get("studyPurpose", "") or d["r"].get("clinicExamPurpose", ""),
    "CLST_PRPOS_CD_NM": lambda d: d["r"].get("clinicExamCode", ""),
    "DMINT_DIVS_CD_NM": lambda d: d["r"].get("domesticGbName", ""),
    "CLNC_TEST_DTL_CD_NM": lambda d: d["r"].get("clinicExamDetailCodeName", ""),
    "TRGT_DISS_CD_NM": lambda d: DISS_SEED.get(d["r"].get("targetDiseaseCode", ""), d["r"].get("targetDiseaseCode", "")),
    "TRGT_DISS_NM": lambda d: d["r"].get("targetDisease", ""),
    "PRDT_NM": lambda d: d["r"].get("prductName", ""),
    "GNRL_CD_NM": lambda d: d["r"].get("genName", ""),
    "COMP_DRUG_YN": lambda d: d["r"].get("compDrugYn", ""),
    "FRST_INDV_TRGT_IVSGT_YN": lambda d: d["r"].get("firstPersonTargetStudyYn", ""),
    "PLCB_YN": lambda d: d["r"].get("placeboYn", ""),
    "COMP_DRUG_NM": lambda d: _join(d["ds"].get("compDrugList", []), "commonIem1", ","),
    "SHAPE_CD": lambda d: _join(d["ds"].get("formCodeList", []), "commonIem1Name", ",", dedupe=False),
    "STATUS": lambda d: d.get("_status", ""),
    "CLINIC_STEP_NM": lambda d: d["r"].get("clinicStepName", ""),
    "CLINIC_TYPE_CD_NM": lambda d: d["r"].get("clinicTypeCodeName", ""),
    "CLINICAL_PERIOD": lambda d: d["r"].get("clinicalPeriod", ""),
    "TESTEE_CNT_INFO": lambda d: d["r"].get("testeeCntInfo", ""),
    "RNDM_ASSG_CD_NM": lambda d: d["r"].get("randomAssignCodeName", ""),
    "BLND_CD_NM": lambda d: d["r"].get("blindCodeName", ""),
    "ARBTR_GRP_NUM": lambda d: d["r"].get("midiateClassCnt", ""),
    "PRIM_EVL_VAR": lambda d: d["r"].get("evalt1stVar", ""),
    "SCND_EVL_VAR": lambda d: d["r"].get("evalt2ndVar", ""),
    "DOSAGE_TERM_TS": lambda d: d["r"].get("dosageTermTs", ""),
    "CLST_MTH_INFO": lambda d: d["r"].get("clinicExamMethod", ""),
}
# 목록 화면 칸 이름 (긴 것부터 — '임상시험 제목'이 '임상시험'보다 먼저)
LIST_LABELS = ["임상시험 제목", "임상시험 단계", "진행현황", "의뢰자", "제품명", "개발지역", "실시기관", "승인일", "순번"]


def partial_row(x, codes):
    """식약처 상세가 안 열리는 건: 목록 화면에 보이는 값만 채운다(추측해서 채우지 않음)."""
    f = x["f"]
    ap = re.sub(r"\D", "", f.get("승인일", ""))
    v = {"CLNC_TEST_SN": x["seq"], "CLST_APRV_DT": _date(ap), "PRDT_NM": f.get("제품명", ""),
         "CLNC_TEST_TITLE": f.get("임상시험 제목", ""), "CLINIC_STEP_NM": f.get("임상시험 단계", ""),
         "DMINT_DIVS_CD_NM": f.get("개발지역", ""), "STATUS": f.get("진행현황", "")}
    return [v.get(c, "") for c in codes]


def is_partial(r):
    """로봇이 목록 값만으로 넣은 줄인지 (API·상세에서 온 줄은 이력등록일·원개발사·성분명이 있다)."""
    return not r.get("HIST_REG_DT") and not r.get("ORGN_DEV_BSSH_NM") and not r.get("GNRL_CD_NM")


# 이 열들이 대조에서 맞아야 쓴다 (사이트가 쓰는 핵심)
MUST = ["CLNC_TEST_SN", "CLST_APRV_DT", "PRDT_NM", "GNRL_CD_NM", "CLNC_TEST_TITLE", "CLINIC_STEP_NM",
        "ORGN_DEV_BSSH_NM"]


def clean(x):
    return " ".join(unescape(TAG.sub(" ", CMT.sub("", x))).split())


def norm(v):
    return re.sub(r"\s+", "", str(v or "")).lower()


def get(url, **kw):
    last = ""
    for i in range(5):
        try:
            r = S.get(url, timeout=90, **kw)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            last = str(e)[:160]
        print(f"  목록 다시 시도 {i + 1}: {last}")
        time.sleep(20 * (i + 1))
    raise RuntimeError(f"목록 받기 실패 ({last}): " + url[:120])


def list_rows(since, end):
    out, page = [], 1
    while page <= 200:
        q = {"page": page, "searchYn": "true", "searchType": "ST3", "approvalDtStart": since,
             "approvalDtEnd": end, "localList": "000"}
        html = CMT.sub("", get(BASE + "/searchClinic?" + urlencode(q)).text)
        if page == 1:
            m = re.search(r"총\s*([\d,]+)\s*건", clean(html))
            print(f"목록 {since}~{end}: 화면 총 {m.group(1) if m else '?'}건")
        got = 0
        for tr in TR.findall(html):
            m = re.search(r'href="([^"]*nexacroPageOpen[^"]*clinicExamSeq=\d+[^"]*)"', tr)
            if not m:
                continue
            qs = {k: v[0] for k, v in parse_qs(urlsplit(unescape(m.group(1))).query).items()}
            cells = [clean(t) for t in TD.findall(tr)]
            f = {}
            for c in cells:
                for lab in LIST_LABELS:
                    if c.startswith(lab + " ") or c == lab:
                        f[lab] = c[len(lab):].strip()
                        break
            out.append({"seq": qs.get("clinicExamSeq", ""), "no": qs.get("clinicExamNo", ""), "href": unescape(m.group(1)),
                        "cells": cells, "status": f.get("진행현황", ""), "f": f})
            got += 1
        if not got:
            break
        page += 1
        time.sleep(0.8)
    return out


def detail(item):
    body = REQ % "".join(f'<Parameter id="{k}">{v}</Parameter>'
                         for k, v in {"clinicExamSeq": item["seq"], "clinicExamNo": item["no"]}.items())
    last = None
    for i in range(4):
        try:
            S.get(BASE + item["href"], timeout=60)          # 세션 (매번 다시 연다)
            r = S.post(BASE + "/ext/CCAAK02F010/clinicExamPlanReport?_nex_path=CCAAK02F010",
                       data=body.encode("utf-8"), timeout=90, headers={"Content-Type": "text/xml; charset=UTF-8"})
            root = ET.fromstring(r.content)
            ds = {}
            for d in root.iter(NS + "Dataset"):
                ds[d.get("id")] = [{c.get("id"): " ".join((c.text or "").split()) for c in row.iter(NS + "Col")}
                                   for row in d.iter(NS + "Row")]
            rep = (ds.get("clinicExamPlanReport") or [{}])[0]
            if rep.get("approvalDt"):
                return {"_seq": item["seq"], "r": rep, "ds": ds, "_status": item.get("status", "")}
            msg = " ".join(f"{p.get('id')}={p.text}" for p in root.iter(NS + "Parameter"))
            last = f"빈 응답 (HTTP {r.status_code} · {msg[:160]} · 표 {[k for k, v in ds.items() if v]})"
            if "ErrorCode=999" in msg:      # 식약처 화면에서도 상세가 안 나오는 건 — 다시 해도 같다. 다음 날 다시 시도.
                break
        except Exception as e:  # noqa: BLE001
            last = str(e)[:120]
        time.sleep(6 * (i + 1))
    print(f"  상세 실패 {item['seq']}: {last}")
    return None


def header_codes(hdr):
    codes = []
    for h in hdr:
        h0 = str(h).strip()
        m = re.search(r"\(([A-Z0-9_]+)\)", h0)
        if m:
            codes.append(m.group(1))
        elif re.fullmatch(r"[A-Z0-9_]+", h0):
            codes.append(h0)
        else:
            codes.append(KOR.get(h0.split("\n")[0].split("(")[0].strip(), ""))
    return codes


def main():
    api = gsheet.svc()
    vals = gsheet._call(api.spreadsheets().values().get(spreadsheetId=SID, range=f"'{TAB}'",
                                                         valueRenderOption="FORMATTED_VALUE")).get("values", [])
    hdr = vals[0]
    codes = header_codes(hdr)
    print(f"시트 '{TAB}': {len(vals) - 1}줄 · 열 {len(hdr)}")
    unknown = [h for h, c in zip(hdr, codes) if not c]
    if unknown or "CLNC_TEST_SN" not in codes or "CLST_APRV_DT" not in codes:
        print("머리글을 알아볼 수 없음 → 멈춤:", unknown[:10])
        return 1
    isn = codes.index("CLNC_TEST_SN")
    sheet, rowno = {}, {}
    for i, r in enumerate(vals[1:], start=2):
        r = r + [""] * (len(hdr) - len(r))
        if str(r[isn]).strip():
            sheet[str(r[isn]).strip()] = dict(zip(codes, r))
            rowno[str(r[isn]).strip()] = i
    partial = {k for k, r in sheet.items() if is_partial(r)}
    print(f"목록 값만 들어간 줄(상세 채우기 대기): {len(partial)}건")
    have = set(sheet)
    iap = codes.index("CLST_APRV_DT")
    last_ap = max(str(r[iap])[:10] for r in vals[1:] if len(r) > iap and r[iap])
    print(f"일련번호 {len(have)}개 · 마지막 승인일 {last_ap}")

    end = date.today()
    lst = list_rows((end - timedelta(days=max(DAYS, CHECK_DAYS, FILL_DAYS))).isoformat(), end.isoformat())
    print(f"화면 목록 {len(lst)}건")
    if not lst:
        print("화면 목록이 비어 있음 → 멈춤")
        return 1
    cut = (end - timedelta(days=DAYS)).isoformat()
    new = [x for x in lst if x["seq"] not in have and (x["cells"][-1].split()[-1] if x["cells"] else "") >= cut]
    old = [x for x in lst if x["seq"] in have and x["seq"] not in partial]
    fill = [x for x in lst if x["seq"] in partial]
    print(f"시트에 없는 것(최근 {DAYS}일) {len(new)}건 · 시트에 있는 것 {len(old)}건 (대조용 {min(CHECK_N, len(old))}건)")

    # ── 대조: 시트에 이미 있는 것으로 항목이 같게 나오는지
    step = max(1, len(old) // max(1, CHECK_N))
    chk = []
    for x in old[::step][:CHECK_N]:
        d = detail(x)
        if d:
            chk.append(d)
        time.sleep(1.5)
    pairs = defaultdict(Counter)
    for d in chk:
        pairs[d["r"].get("targetDiseaseCode", "")][sheet[d["_seq"]].get("TRGT_DISS_CD_NM", "")] += 1
    for k, c in pairs.items():
        if k:
            DISS_SEED[k] = c.most_common(1)[0][0]
    print("대상질환 약어 → 이름 (겹치는 건에서 배움):", DISS_SEED)
    rate = {}
    print(f"\n대조 {len(chk)}건 — 열별 일치율")
    for c in codes:
        if c not in MAP or not chk:
            continue
        ok, tot, bad = 0, 0, []
        for d in chk:
            sv, mv = sheet[d["_seq"]].get(c, ""), MAP[c](d)
            if c in ("CLST_APRV_DT", "HIST_REG_DT"):
                same = re.sub(r"\D", "", sv)[:8] == re.sub(r"\D", "", mv)[:8]
            else:
                same = norm(sv) == norm(mv)
            if not sv and not mv:
                continue
            tot += 1
            ok += same
            if not same and len(bad) < 2:
                bad.append(f"시트 '{str(sv)[:50]}' / 화면 '{str(mv)[:50]}'")
        rate[c] = ok / tot if tot else 1.0
        print(f"  {c:24s} {ok:3d}/{tot:3d}  {'' if not bad else ' · '.join(bad)}")
    no_map = [c for c in codes if c not in MAP]
    print("화면에 없어 비워 두는 열:", no_map)

    if DUMP and chk:
        d = chk[0]
        print("\n[상세 항목 전부 — 첫 대조 건]", d["_seq"])
        for k, v in d["r"].items():
            print(f"   {k} = {v[:100]}")
        for name, rows in d["ds"].items():
            if name != "clinicExamPlanReport" and rows:
                print(f"   [{name}] {len(rows)}줄 · 첫 줄 {dict(list(rows[0].items())[:6])}")
        s = sheet[d["_seq"]]
        for c in no_map:
            print(f"   시트 {c} = {str(s.get(c, ''))[:100]}")

    bad = [c for c in MUST if rate.get(c, 0) < 0.9]
    if bad:
        print("\n핵심 열 일치율이 90% 미만 → 쓰지 않음:", bad)
        return 1 if WRITE else 0

    # ── 새 승인분 상세
    rows, npart = [], 0
    for x in sorted(new, key=lambda x: x["seq"])[:MAX_ADD]:
        d = detail(x)
        if d:
            rows.append([MAP[c](d) if c in MAP else "" for c in codes])
        else:
            pr = partial_row(x, codes)
            if not pr[codes.index("CLST_APRV_DT")] or not pr[codes.index("PRDT_NM")]:
                print(f"  목록 값도 부족해 건너뜀 {x['seq']}: {x['f']}")
                continue
            rows.append(pr)
            npart += 1
        time.sleep(1.5)
    print(f"\n덧붙일 줄 {len(rows)}건 (그중 상세가 안 열려 목록 값만 넣는 것 {npart}건)")

    # ── 목록 값만 넣었던 줄: 상세가 열리면 그 줄을 채운다
    upd = []
    for x in fill:
        d = detail(x)
        if d:
            upd.append((x["seq"], [MAP[c](d) if c in MAP else "" for c in codes]))
        time.sleep(1.5)
    print(f"상세 채우기: 대기 {len(partial)}건 중 목록에 보이는 {len(fill)}건 · 이번에 채울 수 있는 것 {len(upd)}건")
    for r in rows[:8]:
        rr = dict(zip(codes, r))
        print(f"  {rr['CLNC_TEST_SN']} | {rr['CLST_APRV_DT'][:10]} | {rr['CLINIC_STEP_NM']} | {rr['PRDT_NM'][:25]} | "
              f"{rr['GNRL_CD_NM'][:25]} | {rr['TRGT_DISS_CD_NM']}")
    print("승인일별:", dict(sorted(Counter(r[codes.index('CLST_APRV_DT')][:10] for r in rows).items())))
    if not WRITE:
        print("\n읽기만 함 (WRITE=1 일 때만 시트에 씀)")
        return 0
    if upd:
        fill_rows(api, codes, isn, rowno, upd)
    if not rows:
        print("덧붙일 것 없음")
        return 0

    # ── 쓰기: 쓰기 직전에 일련번호를 다시 확인해 중복을 막는다
    cur = gsheet._call(api.spreadsheets().values().get(spreadsheetId=SID, range=f"'{TAB}'!{_col(isn)}:{_col(isn)}")).get("values", [])
    now_have = {str(v[0]).strip() for v in cur[1:] if v}
    rows = [r for r in rows if r[isn] not in now_have]
    if not rows:
        print("그사이 다른 수집이 넣어서 덧붙일 것 없음")
        return 0
    safe = [[("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in r] for r in rows]
    print("쓰는 계정:", gsheet.account_email())
    try:
        res = _append(api, safe)
    except Exception as e:  # noqa: BLE001
        if "403" in str(e):
            print("시트 편집 권한이 없음 → 위 계정을 '식약처_임상시험' 시트의 편집자로 추가해야 함. 시트는 그대로.")
            return 1
        raise
    print("시트에 덧붙임:", res.get("updates", {}).get("updatedRange"), "·", res.get("updates", {}).get("updatedRows"), "줄")
    return 0


def fill_rows(api, codes, isn, rowno, upd):
    """목록 값만 있던 줄을 상세 값으로 채운다. 쓰기 직전에 그 줄의 일련번호가 그대로인지 확인한다."""
    last = _col(len(codes) - 1)
    done = 0
    for seq, row in upd:
        n = rowno.get(seq)
        if not n:
            continue
        cur = gsheet._call(api.spreadsheets().values().get(
            spreadsheetId=SID, range=f"'{TAB}'!A{n}:{last}{n}")).get("values", [[]])
        cur = (cur[0] if cur else []) + [""] * len(codes)
        if str(cur[isn]).strip() != seq or not is_partial(dict(zip(codes, cur))):
            print(f"  채우기 건너뜀 {seq}: {n}번째 줄이 바뀜")
            continue
        safe = [("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in row]
        gsheet._call(api.spreadsheets().values().update(
            spreadsheetId=SID, range=f"'{TAB}'!A{n}:{last}{n}", valueInputOption="USER_ENTERED",
            body={"values": [safe]}), tries=1)
        done += 1
    print(f"상세로 채운 줄: {done}건")


def _append(api, safe):
    return gsheet._call(api.spreadsheets().values().append(
        spreadsheetId=SID, range=f"'{TAB}'!A1", valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
        body={"values": safe}), tries=1)   # 다시 보내면 두 번 붙을 수 있어 한 번만


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


if __name__ == "__main__":
    sys.exit(main())
