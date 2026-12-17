"""배포 서버에서 데이터 캐시를 '이미 주신 드라이브 소스'로부터 직접 생성한다.
- 로컬에 캐시가 있으면 아무것도 안 함(로컬 개발 그대로).
- 없으면 서비스계정으로: 매출(iqvia/ubist xlsx), 약가(통합 xlsx), 허가/특허/임상(구글시트),
  공단협상(NHIS 공개)에서 파싱하여 saved_data/*.pkl, scout_data/*.parquet 생성.
서비스계정 키: st.secrets["gcp_service_account"](배포) 또는 secrets/service-account.json(로컬).
추가 파일 업로드/파일ID 입력 불필요 — 소스 ID는 아래 상수로 고정.
"""
import io
import os
import threading
import re
import time
import urllib.request
from pathlib import Path
import pandas as pd
import streamlit as st

BASE = Path(__file__).parent
SD = BASE / "scout_data"
SAVED = BASE / "saved_data"

# 이미 공유해주신 드라이브 소스들
IQVIA_ID = "1AfN8A8XXJoulm6PPctjKWRsetGD5MSYt"
UBIST_ID = "1Mfzz4qFjd1xtBGDt30xM2NHaXWvN8Ycv"  # 2023 2분기 포함 새 파일
PRICE_XLSX_ID = "1u9gfxs7NyuQebBn4WEOyBCUQ0zQvYqYf"
# 매월 고시 약가 엑셀을 넣는 드라이브 폴더(HIRA). 파일명에 시행일(예: (2026.9.1.))이 들어감.
HIRA_PRICE_FOLDER_ID = "10LCp9oVtdJPBf34stPbqqzlAm3W1_lPG"
SHEETS = {
    "clinical": "1iFPo8V-JLFQEkFgkfAH2l8-FtUEia0on6Q8OjtPr6sE",
    "patent": "1tj75vy8KcJSmz6-rAqmPpLThNt7ZymuQfi12Vbzz1CE",
    "approval": "1x0lPMvsH0G-9cOdwi1kZy5yTAhAaz9N5BluK36iS8-Q",
}
SCOPES = ["https://www.googleapis.com/auth/drive.readonly",
          "https://www.googleapis.com/auth/spreadsheets.readonly"]

def _creds():
    import base64
    import json
    from google.oauth2 import service_account
    # 0) 가장 견고한 방식: 전체 JSON을 base64로 인코딩한 단일 값.
    #    (여러 줄 PEM 붙여넣기에서 생기는 문자 손상/스마트문장부호 문제를 원천 차단)
    b64 = None
    try:
        b64 = st.secrets.get("gcp_service_account_b64", None)
    except Exception:
        b64 = None
    if b64:
        try:
            info = json.loads(base64.b64decode(str(b64).strip()))
            return service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
        except Exception as e:
            raise RuntimeError(
                "Secrets의 gcp_service_account_b64 처리에 실패했습니다.\n"
                f"원인: {type(e).__name__}: {e}\n"
                "→ base64 값이 잘리지 않고 한 줄로 온전히 들어갔는지 확인하세요."
            ) from e
    # 1) 배포: st.secrets["gcp_service_account"] 테이블 사용
    raw = None
    try:
        raw = st.secrets["gcp_service_account"]
    except Exception:
        raw = None
    if raw is not None:
        info = dict(raw)
        pk = info.get("private_key", "")
        if isinstance(pk, str):
            # 개행이 문자 그대로 "\n"으로 들어온 경우 복구
            if "\\n" in pk and "\n" not in pk:
                pk = pk.replace("\\n", "\n")
            # 붙여넣기 자동변환(스마트 문장부호)로 섞인 비ASCII 문자를 정리.
            # 정상 PEM/base64 키는 전부 ASCII이므로 이 정규화는 안전하다.
            import unicodedata
            out = []
            for ch in pk:
                if ch.isascii():
                    out.append(ch)
                elif unicodedata.category(ch) == "Pd" or ch == "\u2212":
                    out.append("-")              # 각종 유니코드 대시/마이너스 -> 하이픈
                elif ch in "\u2018\u2019\u201a\u201b\u2032":
                    out.append("'")              # 스마트 작은따옴표
                elif ch in "\u201c\u201d\u201e\u201f\u2033":
                    out.append('"')              # 스마트 큰따옴표
                elif ch == "\u00a0":
                    out.append(" ")              # 비분리 공백
                # 그 외 비ASCII(제로폭 공백/BOM 등)는 제거
            info["private_key"] = "".join(out)
        try:
            return service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
        except Exception as e:
            raise RuntimeError(
                "Secrets의 [gcp_service_account]를 읽었지만 인증 정보 생성에 실패했습니다.\n"
                f"원인: {type(e).__name__}: {e}\n"
                f"들어있는 키 목록: {sorted(info.keys())}\n"
                "→ private_key 값(개행 \\n 포함)과 client_email/token_uri가 올바른지 확인하세요."
            ) from e
    # 2) 로컬: 파일 폴백
    path = BASE / "secrets" / "service-account.json"
    if not path.exists():
        raise RuntimeError(
            "서비스계정 자격증명을 찾을 수 없습니다.\n"
            "배포(Streamlit Cloud) 환경이면 Settings→Secrets에 TOML 형식으로 "
            "[gcp_service_account] 섹션을 넣어야 합니다. (JSON 형식이 아니라 key = \"value\" 형식)\n"
            f"로컬 개발이면 파일이 필요합니다: {path}"
        )
    return service_account.Credentials.from_service_account_file(str(path), scopes=SCOPES)

def _download(drive, fid):
    from googleapiclient.http import MediaIoBaseDownload
    def _pull(req):
        buf = io.BytesIO(); dl = MediaIoBaseDownload(buf, req, chunksize=10 * 1024 * 1024)
        done = False
        while not done:
            _, done = dl.next_chunk()
        buf.seek(0); return buf
    try:
        return _pull(drive.files().get_media(fileId=fid, supportsAllDrives=True))
    except Exception:
        # 구글 시트(네이티브)로 저장된 경우 xlsx로 내보내기(＜10MB 제한)
        return _pull(drive.files().export_media(
            fileId=fid,
            mimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))

# ── 매출 파서 (app.py 로직 복제) ──────────────────────────────────────────
def _parse_iqvia(buf):
    df = pd.read_excel(buf, sheet_name=0, dtype=str)
    numcols = [c for c in df.columns if re.match(r"(LC-\d{2}Q\d|\d{4}년$|DU-\d{2}Q\d|DU_\d{4}년)", str(c))]
    drop = [c for c in df.columns if re.match(r"(CU|Unit|Price)[-_]", str(c))]
    df = df.drop(columns=drop, errors="ignore")
    for c in numcols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df.copy()

def _parse_ubist(buf):
    raw = pd.read_excel(buf, sheet_name=0, header=None)
    row0, row1 = raw.iloc[0].tolist(), raw.iloc[1].tolist()
    METRICS = ("처방조제액(원)", "처방건수_P", "처방량_P")
    cols = []
    for r0, r1 in zip(row0, row1):
        r0 = str(r0).strip() if pd.notna(r0) else ""
        r1 = str(r1).strip() if pd.notna(r1) else ""
        if r0 in METRICS:
            # 분기 표기 변형 허용: "2023년 4분기", "2023년 4/4분기", "2023 4Q", "2023년4/4" 등
            mq = (re.search(r"(\d{4})\s*년?\s*([1-4])\s*/?\s*4?\s*분기", r1)
                  or re.search(r"(\d{4})\D*?Q\s*([1-4])", r1, re.IGNORECASE)
                  or re.search(r"(\d{4})\D*?([1-4])\s*/\s*4", r1))
            my = re.search(r"(\d{4})", r1)
            cols.append(f"{r0}_{mq.group(1)}Q{mq.group(2)}" if mq else
                        (f"{r0}_{my.group(1)}Q0" if my else f"{r0}_{r1}"))
        else:
            cols.append(r1 if r1 else r0)
    df = raw.iloc[2:].copy(); df.columns = cols
    df = df.rename(columns={"제품": "제품명", "제조사": "제조사명"})
    seen, final = {}, []
    for c in df.columns:
        seen[c] = seen.get(c, -1) + 1
        final.append(c if seen[c] == 0 else f"{c}_{seen[c]}")
    df.columns = final
    for c in [c for c in df.columns if any(m in c for m in ("처방조제액", "처방건수", "처방량"))]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    df = df.dropna(subset=["제품명"]); df = df[df["제품명"].astype(str).str.strip() != ""]
    for metric in METRICS:
        # 연간 합계 = 해당 metric의 그 연도 모든 기간 컬럼 합(Q1~Q4는 물론 분기표기 인식 실패분 Q0,
        # 중복표기 _1 등도 포함) → 특정 분기 헤더가 조금 달라도 연간에서 누락되지 않도록.
        yc = {}
        for c in df.columns:
            if not c.startswith(metric + "_"):
                continue
            if re.search(r"\d{4}년$", c):      # 이미 만든 연간 결과 컬럼은 제외
                continue
            ym = re.search(r"(\d{4})", c)
            if ym:
                yc.setdefault(ym.group(1), []).append(c)
        for yr, cs in yc.items():
            df[f"{metric}_{yr}년"] = df[cs].sum(axis=1)
    if "성분" in df.columns:
        pat = re.compile(r"(\d+\.?\d*\s?(?:mg|mcg|µg|ug|g|ml|mL|L|IU|단위|%|㎎|㎍|㎕|㎖|㏖|㎏|㎗))", re.IGNORECASE)
        df["용량"] = df["성분"].astype(str).apply(lambda s: "/".join(dict.fromkeys(m.replace(" ", "") for m in pat.findall(s))) or "")
    return df.copy()

def _csv_session():
    """구글에 로그인된 상태로 파일을 통째로 받아올 수 있는 연결을 만든다."""
    from google.auth.transport.requests import AuthorizedSession
    return AuthorizedSession(_creds())

def _csv_df(session, sid, gid):
    """시트 한 탭을 CSV로 통째로 받아 표로 읽는다.

    Sheets API 로 한 줄씩(JSON) 받으면 항목 이름이 줄마다 반복돼 전송량이 크고,
    받은 뒤 파이썬이 한 줄씩 표로 조립해야 해서 느리다. CSV 는 한 번에 받아
    pandas 가 바로 읽으므로 훨씬 빠르고 메모리도 적게 쓴다.
    실패하면 None 을 돌려주고, 부르는 쪽에서 기존 방식으로 넘어간다.
    """
    url = f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv&gid={gid}"
    r = session.get(url, timeout=600)
    if r.status_code != 200:
        return None
    body = r.content
    head = body[:200].lstrip().lower()
    if head.startswith(b"<"):            # 로그인 페이지 등 HTML 이 오면 실패로 본다
        return None
    df = pd.read_csv(io.BytesIO(body), dtype=str, keep_default_na=False,
                     na_values=[], low_memory=False)
    df.columns = [str(c).split("\n")[0].strip() for c in df.columns]
    return df

def _sheet_df(sheets_api, sid):
    """스프레드시트에서 '데이터가 있는' 주 탭을 읽는다.
    컬럼 수가 많은 탭부터 시도하되, 값이 비어 있는 탭(빈 시트·유지용 등)은 건너뛴다.
    받는 방법은 CSV 통째로 받기를 먼저 쓰고, 안 되면 예전처럼 한 줄씩 받는다."""
    meta = sheets_api.spreadsheets().get(
        spreadsheetId=sid,
        fields="sheets.properties(title,sheetId,gridProperties)").execute()

    def score(s):
        gp = s["properties"].get("gridProperties", {})
        return (gp.get("columnCount", 0), gp.get("rowCount", 0))

    cand = [s for s in meta["sheets"] if not s["properties"]["title"].startswith("_")] or meta["sheets"]
    sess = None
    try:
        sess = _csv_session()
    except Exception:
        pass

    for sh in sorted(cand, key=score, reverse=True):
        props = sh["properties"]
        tab, gid = props["title"], props.get("sheetId")

        if sess is not None and gid is not None:          # ① CSV 로 통째로
            try:
                df = _csv_df(sess, sid, gid)
                if df is not None and len(df) >= 1 and len(df.columns) >= 2:
                    return df.fillna("")
            except Exception:
                pass                                       # 실패하면 아래 방식으로

        vals = (sheets_api.spreadsheets().values()         # ② 예전 방식(한 줄씩)
                .get(spreadsheetId=sid, range=tab, valueRenderOption="FORMATTED_VALUE")
                .execute().get("values", []))
        if len(vals) < 2:          # 헤더+데이터가 없으면 빈 탭 → 다음 후보
            continue
        cols = [str(c).split("\n")[0].strip() for c in vals[0]]
        n = len(cols)
        rows = [(r + [""] * n)[:n] for r in vals[1:]]   # 짧은/긴 행 모두 안전하게
        return pd.DataFrame(rows, columns=cols)
    raise RuntimeError(f"데이터가 있는 탭을 찾지 못했습니다 (스프레드시트 {sid})")

def _nego_df():
    board = "https://www.nhis.or.kr/nhis/together/wbhaec05500m01.do"
    H = {"User-Agent": "Mozilla/5.0", "Referer": board}
    def g(u):
        return urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=90).read()
    html = g(board).decode("utf-8", "ignore")
    art = re.search(r"articleNo=(\d+)", html).group(1)
    view = g(f"{board}?mode=view&articleNo={art}&article.offset=0&articleLimit=10").decode("utf-8", "ignore")
    att = re.search(r"attachNo=(\d+)", view).group(1)
    df = pd.read_excel(io.BytesIO(g(f"{board}?mode=download&articleNo={art}&attachNo={att}")), dtype=str).fillna("")
    df.columns = [str(c).split("\n")[0].strip() for c in df.columns]
    ren = {}
    for c in df.columns:
        if "연도" in c or "완료" in c: ren[c] = "연도"
        elif "제품" in c: ren[c] = "제품명"
        elif "회사" in c or "업체" in c: ren[c] = "회사명"
        elif "결과" in c: ren[c] = "협상결과"
    df = df.rename(columns=ren)
    df["_nm"] = df["제품명"].astype(str).str.replace(r"\s+", "", regex=True)
    df["연도"] = df["연도"].astype(str).str.extract(r"(\d{4})")[0]
    keep = [c for c in ["연도", "제품명", "회사명", "협상결과", "_nm"] if c in df.columns]
    return df[keep]

def _parse_price_date(name):
    """파일명에서 시행일 추출. 예: '..._(2026.9.1.)_...' → Timestamp('2026-09-01').
    (2026.9.) 처럼 일이 없으면 1일로. 없으면 None."""
    s = str(name)
    m = re.search(r"\(?\s*(\d{4})[.\-/]\s*(\d{1,2})(?:[.\-/]\s*(\d{1,2}))?", s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    try:
        return pd.Timestamp(year=y, month=mo, day=d)
    except Exception:
        return None

def _price_from_folder(drive):
    """HIRA 폴더의 월별 고시 약가 엑셀들을 표준 스키마로 읽어 하나의 DF로.
    약가 파일 식별: '제품코드'와 '상한금액' 컬럼이 있는 파일. 실패는 조용히 건너뜀."""
    def _find(cols, cands):
        for cand in cands:
            for c in cols:
                if cand in str(c):
                    return c
        return None
    try:
        res = drive.files().list(
            q=f"'{HIRA_PRICE_FOLDER_ID}' in parents and trashed=false",
            fields="files(id,name)", pageSize=500,
            supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        files = res.get("files", [])
    except Exception:
        return None
    frames = []
    for f in files:
        d = _parse_price_date(f.get("name", ""))
        if d is None:
            continue
        try:
            raw = pd.read_excel(_download(drive, f["id"]), dtype=str, header=None)
        except Exception:
            continue
        # 심평원 고시 파일은 맨 윗줄이 제목('2026년10월1일_(22,062)_공개용…')이고
        # 머리글이 그 아래에 있다. '제품코드'가 들어간 줄을 머리글로 잡는다.
        hdr = None
        for _i in range(min(10, len(raw))):
            if any("제품코드" in str(x) for x in raw.iloc[_i].tolist()):
                hdr = _i
                break
        if hdr is None:
            continue  # 약가 파일이 아님
        df = raw.iloc[hdr + 1:].copy().fillna("")
        # 머리글의 줄바꿈·공백 제거(' 상한금액표 금액 ' 처럼 띄어쓰기가 섞여 있다)
        df.columns = [re.sub(r"\s+", "", str(c)) for c in raw.iloc[hdr].tolist()]
        code_c = _find(df.columns, ["제품코드"])
        amt_c = _find(df.columns, ["상한금액표금액", "상한금액", "금액"])
        if not code_c or not amt_c:
            continue  # 약가 파일이 아님
        name_c = _find(df.columns, ["제품명"])
        ing_c = _find(df.columns, ["주성분명"])
        # 고시 파일에만 있는 열들. 특히 '주성분코드_동일제형'은 성분·함량·제형을
        # 하나로 묶은 공식 코드라, 같은 제제를 글자 파싱 없이 정확히 묶을 수 있다.
        grp_c = _find(df.columns, ["주성분코드_동일제형", "주성분코드동일제형"])
        cnt_c = _find(df.columns, ["주성분개수", "주성분 개수"])
        spec_c = _find(df.columns, ["규격"])
        unit_c = _find(df.columns, ["단위"])
        note_c = _find(df.columns, ["비고"])      # 약가유연계약·집행정지 등 특이사항
        _col = lambda c: df[c].astype(str).str.strip() if c else ""
        out = pd.DataFrame({
            "제품코드": df[code_c].astype(str).str.strip(),
            "제품명": df[name_c].astype(str) if name_c else "",
            "주성분명": df[ing_c].astype(str) if ing_c else "",
            "금액": df[amt_c].astype(str).str.replace(r"[^0-9.]", "", regex=True),
            "적용일자": d.strftime("%Y-%m-%d"),
            "급여구분": "급여",
            "제제코드": _col(grp_c),      # 주성분코드_동일제형 (예: 429030ASY)
            "성분수": _col(cnt_c),        # 1이면 단일제, 2 이상이면 복합제
            "규격": _col(spec_c),
            "단위": _col(unit_c),
            "비고": _col(note_c),
        })
        out = out[out["제품코드"] != ""]
        frames.append(out)
    if not frames:
        return None
    return pd.concat(frames, ignore_index=True)

def _compress_price(df):
    """제품코드별로 금액이 바뀐 시점만 남겨 이력을 압축(메모리 절약)."""
    df = df.copy()
    df["_amt"] = pd.to_numeric(df["금액"], errors="coerce")
    df["_dt"] = pd.to_datetime(df["적용일자"], errors="coerce")
    df = df.dropna(subset=["_amt"]).sort_values(["제품코드", "_dt"])
    # 같은 (제품코드,적용일자) 중복 제거 후, 직전과 금액 같으면 제거
    df = df.drop_duplicates(subset=["제품코드", "적용일자", "_amt"])
    prev = df.groupby("제품코드")["_amt"].shift()
    changed = df[prev.isna() | (prev != df["_amt"])]
    return changed.drop(columns=["_amt", "_dt"])

# ── 자동 새로고침 기준 ──────────────────────────────────────────────────────
# 하루 한 번, '새벽 기준시각'을 넘긴 자료만 다시 만든다. 아무 때나 24시간이 지나서
# 다시 만드는 방식은 쓰는 도중에 1~2분씩 멈추게 되므로 쓰지 않는다.
REFRESH_HOUR_KST = 5            # 새벽 5시(한국시간) 기준
KST = 9 * 3600                  # 한국시간 = UTC+9
# 매출(IQVIA·UBIST)은 사람이 직접 올리는 자료라 매일 바뀌지 않는다 → 주 1회만 본다.
WEEKLY = {"iqvia", "ubist"}

def _save(df, path, kind="parquet"):
    """임시 파일에 다 쓴 뒤 한 번에 바꿔치기한다.
    쓰는 도중에 누가 그 화면을 열어도 반쯤 쓰인 파일을 읽지 않게 하려는 것이다."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    if kind == "pickle":
        df.to_pickle(tmp)
    else:
        df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


def _cache_path(name):
    return (SAVED / f"{name}.pkl") if name in ("iqvia", "ubist") else (SD / f"{name}.parquet")


# ── 받기 성공·실패 기록 (상태 화면에 보여 주려고) ─────────────────────────────
# 새로 받기가 실패하면 예전 파일을 그대로 두고 시각만 바꾼다(매시간 재시도 방지).
# 그래서 파일 시각만 보면 성공한 것처럼 보인다 → 성공 시각은 옆 파일(이름.ok)에 따로 적고,
# 실패는 이유와 함께 기억해 상태 화면에 '새로 받기 실패 — 예전 자료 사용 중'으로 보여 준다.
_FAIL = {}      # 이름 → (실패 시각, 이유)  · 이 서버가 켜진 뒤 마지막 실패


def _ok_path(name):
    return _cache_path(name).with_name(f"{name}.ok")


def _mark_ok(name):
    _FAIL.pop(name, None)
    try:
        _ok_path(name).write_text(str(time.time()))
    except Exception:
        pass


def _mark_fail(name, e):
    try:
        _FAIL[name] = (time.time(), f"{type(e).__name__}: {str(e)[:200]}")
    except Exception:
        pass


def fail_info(name):
    """(실패 시각, 이유) 또는 None."""
    return _FAIL.get(name)


def last_ok(name):
    """마지막으로 새로 받기에 성공한 시각(UTC 타임스탬프). 모르면 None."""
    try:
        return float(_ok_path(name).read_text().strip())
    except Exception:
        return None


def _fail_note(since):
    """since 뒤에 실패한 자료를 한 줄로 (없으면 빈 글자)."""
    try:
        bad = [(n, v[1]) for n, v in list(_FAIL.items()) if v[0] >= since]
    except Exception:
        return ""
    if not bad:
        return ""
    lab = {"approval": "허가", "patent": "특허", "clinical": "임상", "price": "약가", "nego": "공단협상",
           "iqvia": "매출 IQVIA", "ubist": "매출 UBIST"}
    return "일부 자료를 새로 받지 못해 예전 자료를 그대로 씁니다 — " + " · ".join(
        f"{lab.get(n, n)}({why[:80]})" for n, why in bad)

def _last_refresh_deadline(weekly=False):
    """가장 최근에 지나간 '새벽 기준시각'의 UTC 타임스탬프."""
    now = time.time()
    k = now + KST                                   # 한국시간 기준으로 계산
    day = int(k // 86400)
    dl = day * 86400 + REFRESH_HOUR_KST * 3600      # 오늘 새벽 기준시각(한국시간)
    if k < dl:                                      # 아직 오늘 새벽 전이면 어제 기준
        dl -= 86400
    if weekly:
        dl -= 6 * 86400                             # 주 1회 자료는 6일 더 여유
    return dl - KST                                 # 다시 UTC로

def has_cache(name):
    """이 자료가 이미 서버에 준비돼 있는지(받아오기를 기다릴 필요가 없는지)."""
    try:
        return _cache_path(name).exists()
    except Exception:
        return False

def _stale(name):
    """파일이 없거나, 마지막 '새벽 기준시각' 이전에 만들어졌으면 True(=다시 만들기)."""
    p = _cache_path(name)
    if not p.exists():
        return True
    try:
        return p.stat().st_mtime < _last_refresh_deadline(name in WEEKLY)
    except Exception:
        return True


# ── 로봇이 만든 완성본 받기 ───────────────────────────────────────────────────
# 원본(엑셀·시트)을 받아 표로 만드는 일은 메모리를 수백 MB 쓴다(매출 IQVIA 는 +700 MB).
# GitHub 로봇이 같은 코드로 미리 만들어 둔 완성본이 있으면 사이트는 그 파일을 받아 저장만 한다.
# 내용은 사이트가 직접 만든 것과 같다(로봇 시험에서 바이트 단위로 같음을 확인).
# 완성본이 없거나, 기준시각보다 오래됐거나, 못 받으면 예전처럼 직접 만든다.
#   · Streamlit Secrets 의 [prebuilt] 표: 자료이름 = "구글 드라이브 파일 ID" (비공개 파일, 서비스계정에 공유)
#   · 환경변수 PREBUILT_DIR: 로봇 시험용 폴더(사이트에서는 쓰지 않음)
PREBUILT_EXTRA = {"patent": ["keymap"]}      # 특허를 받을 때 같이 받는 작은 파일


def _prebuilt_path(name):
    return SD / "keymap.parquet" if name == "keymap" else _cache_path(name)


def _prebuilt_ids():
    try:
        t = st.secrets.get("prebuilt", None)
        return {str(k): str(v).strip() for k, v in dict(t).items() if str(v).strip()} if t else {}
    except Exception:
        return {}


def _looks_ok(path, data):
    """받은 파일이 온전한지 가볍게 본다(내용 전체를 펼치지 않음)."""
    if not data or len(data) < 16:
        return False
    if str(path).endswith(".parquet"):
        return data[:4] == b"PAR1" and data[-4:] == b"PAR1"
    return data[:1] == b"\x80"            # pickle


def _put(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _fetch_prebuilt(name, drive=None):
    """완성본을 받아 저장했으면 True. 없거나 오래됐거나 이상하면 False(→ 직접 만든다)."""
    path = _prebuilt_path(name)
    deadline = _last_refresh_deadline(name in WEEKLY)
    d = os.environ.get("PREBUILT_DIR")
    if d:
        src = Path(d) / path.name
        try:
            if src.exists() and src.stat().st_mtime >= deadline:
                data = src.read_bytes()
                if _looks_ok(path, data):
                    _put(path, data)
                    return True
        except Exception:
            pass
        return False
    fid = _prebuilt_ids().get(name)
    if not (fid and drive is not None):
        return False
    try:
        import datetime as _dt
        m = drive.files().get(fileId=fid, fields="modifiedTime,size", supportsAllDrives=True).execute()
        mt = _dt.datetime.fromisoformat(m["modifiedTime"].replace("Z", "+00:00")).timestamp()
        if mt < deadline or int(m.get("size") or 0) < 16:
            return False
        data = drive.files().get_media(fileId=fid, supportsAllDrives=True).execute()
        if _looks_ok(path, data):
            _put(path, data)
            return True
    except Exception:
        pass
    return False


def _take_prebuilt(want, need, drive, rebuilt):
    """필요한 자료 중 완성본이 있는 것은 받아 두고 need 에서 뺀다."""
    for n in want:
        if need.get(n) and _fetch_prebuilt(n, drive):
            need[n] = False
            rebuilt.append(n)
            _mark_ok(n)
            for x in PREBUILT_EXTRA.get(n, []):
                _fetch_prebuilt(x, drive)

def _do_build(include_sales=False, force=False, only=None):
    """실제 생성 작업. 화면(st.*)을 쓰지 않으므로 백그라운드 스레드에서도 돌릴 수 있다.
    only={"patent"} 처럼 주면 그 자료만 만든다(필요한 화면의 자료만 받기 위함)."""
    SD.mkdir(exist_ok=True); SAVED.mkdir(exist_ok=True)
    # 자가복구: 이전 버전이 '투여' 등 컬럼을 누락한 채 저장한 price.parquet면 삭제해 재생성 유도
    _pp = SD / "price.parquet"
    if _pp.exists():
        try:
            pd.read_parquet(_pp, columns=["투여"])
        except Exception:
            try:
                _pp.unlink()
            except Exception:
                pass
    SCOUT = ["approval", "patent", "clinical", "price", "nego"]
    # 매출(IQVIA·UBIST)은 엑셀이 커서 받는 데 오래 걸린다. 앱이 처음 뜰 때 같이 받으면
    # 매출을 안 보는 화면까지 전부 기다리게 되므로, 기본은 빼고 필요할 때 받는다
    # (scouting 의 매출 로더가 ensure_one 으로 그때 요청한다).
    WANT = SCOUT + (["iqvia", "ubist"] if include_sales else [])
    if only:
        WANT = [n for n in WANT if n in only]
    need = {n: ((force or _stale(n)) and (not only or n in only))
            for n in SCOUT + ["iqvia", "ubist"]}
    if not any(need[n] for n in WANT):
        return "local"

    rebuilt = []
    _take_prebuilt(WANT, need, None, rebuilt)          # 로봇 시험 폴더(있을 때만)
    if not any(need[n] for n in WANT):
        return "built"

    have_all = all(_cache_path(n).exists() for n in WANT)
    try:
        from googleapiclient.discovery import build
        creds = _creds()
        drive = build("drive", "v3", credentials=creds, cache_discovery=False)
        sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    except Exception:
        if have_all:
            return "local"      # 로컬/자격증명 없음 → 기존 데이터 그대로 사용
        raise

    _take_prebuilt(WANT, need, drive, rebuilt)         # 드라이브의 완성본(Secrets 에 적어 둔 것만)
    if not any(need[n] for n in WANT):
        return "built"

    def _try(name, fn):
        """갱신 시도. 실패해도 기존 파일이 있으면 유지하고, 다음 주기까지 재시도를 미룬다."""
        try:
            fn()
            rebuilt.append(name)
            _mark_ok(name)
        except Exception as e:
            _mark_fail(name, e)
            p = _cache_path(name)
            if not p.exists():
                raise           # 최초 생성 실패는 알려야 함
            try:
                p.touch()       # 기존 데이터 유지 + 매 시간 재시도 방지
            except Exception:
                pass

    # 허가/특허/임상 (구글시트)
    # 성분 조인키·코어 같은 파생열은 여기서 한 번 만들어 함께 저장한다.
    # (앱이 뜰 때마다 10만 행을 다시 계산하지 않도록 — 로더는 열이 있으면 그대로 쓴다)
    # 허가 시트는 열이 수십 개인데 화면에서 쓰는 건 아래 10개뿐이다.
    # 나머지를 버리면 저장 용량·메모리·여는 시간이 모두 줄어든다.
    APPROVAL_KEEP = ["품목기준코드", "품목명", "업체명", "허가일자", "전문/일반",
                     "주성분", "주성분(영문)", "신약구분", "상태", "보험코드(EDI)"]

    def _build_sheet(n):
        import scout_sources as _ss
        df = _sheet_df(sheets, SHEETS[n])
        if n == "approval":
            keep = [c for c in APPROVAL_KEEP if c in df.columns]
            if len(keep) >= 8:          # 핵심 열이 다 보일 때만 줄인다(이름이 바뀌면 그대로 둔다)
                df = df[keep].copy()
        elif n == "patent":
            # 특허 시트는 18칸인데 화면이 쓰는 건 11칸뿐(scout_sources._PATENT_COLS).
            # 11칸이 모두 보일 때만 줄인다 — 하나라도 이름이 다르면 예전처럼 전부 둔다.
            import scout_sources as _ss0
            keep = [c for c in _ss0._PATENT_COLS if c in df.columns]
            if len(keep) == len(_ss0._PATENT_COLS):
                df = df[keep].copy()
        try:
            if n == "approval":
                _ss.enrich_approval(df)
            elif n == "clinical":
                _ss.enrich_clinical(df)
            elif n == "patent":
                # 빈 영문 성분명을 채울 한글→영문 맵은 지금 받은 표 + 허가 표로 만든다
                pairs = [(df.get("INGR_NAME"), df.get("INGR_ENG_NAME"))]
                try:
                    ap = pd.read_parquet(SD / "approval.parquet")
                    pairs.append((ap.get("주성분"), ap.get("주성분(영문)")))
                except Exception:
                    pass
                _km = _ss.build_kor_core_key_map(pairs)
                _ss.enrich_patent(df, kor_map=_km)
                _ss.save_kor_core_key_map(_km)   # 앱 시작마다 다시 만들지 않도록 저장
        except Exception:
            pass        # 파생열 실패는 치명적이지 않음(로더가 그때 계산한다)
        _save(df, SD / f"{n}.parquet")

    for name in ["approval", "patent", "clinical"]:
        if need[name]:
            _try(name, lambda n=name: _build_sheet(n))

    # 약가: 기존 이력 엑셀 + HIRA 폴더의 월별 고시 엑셀을 합쳐 이력 생성
    if need["price"]:
        def _build_price():
            base = pd.read_excel(_download(drive, PRICE_XLSX_ID),
                                 sheet_name="가격이력(변동)", dtype=str).fillna("")
            merged = base
            try:
                folder = _price_from_folder(drive)   # 월별 고시(없으면 None)
                if folder is not None and not folder.empty:
                    fc = _compress_price(folder)     # 폴더(월별 스냅샷)만 변동점으로 압축
                    # 기존(base)은 컬럼·행 그대로 보존하고, base에 없는 (제품코드,적용일자)만 추가
                    if {"제품코드", "적용일자"}.issubset(base.columns):
                        have = set(zip(base["제품코드"].astype(str), base["적용일자"].astype(str)))
                        keep = [not ((str(a), str(b)) in have)
                                for a, b in zip(fc["제품코드"], fc["적용일자"])]
                        fc = fc[keep]
                    merged = pd.concat([base, fc], ignore_index=True)
            except Exception:
                merged = base   # 폴더 처리 실패 시 기존 이력만 사용(안전)
            # 예전 가격이력에는 제제코드 등이 없다. 제품코드 하나는 제제코드 하나에
            # 대응하므로(성분·함량은 바뀌지 않는다), 고시에서 만든 대응표를 과거 행에도 붙인다.
            try:
                if folder is not None and not folder.empty and "제제코드" in folder.columns:
                    ref = (folder[folder["제제코드"].astype(str) != ""]
                           .sort_values("적용일자")
                           .drop_duplicates("제품코드", keep="last")
                           .set_index("제품코드")[["제제코드", "성분수", "규격", "단위"]])
                    key = merged["제품코드"].astype(str)
                    for c in ("제제코드", "성분수", "규격", "단위"):
                        got = key.map(ref[c])
                        merged[c] = (merged[c].astype(str).replace({"nan": ""}).where(
                            lambda s: s.str.len() > 0, got) if c in merged.columns else got)
                        merged[c] = merged[c].fillna("")
                    # 비고는 과거 이력에 없던 열이라 concat 뒤 결측이 남는다. 결측이
                    # 섞이면 특이사항을 모을 때 깨지므로 빈 문자열로 맞춘다.
                    if "비고" in merged.columns:
                        merged["비고"] = merged["비고"].fillna("")
            except Exception:
                pass            # 대응표 실패해도 기존 동작은 그대로
            try:
                import scout_sources as _ss
                _ss.enrich_price(merged)
            except Exception:
                pass
            _save(merged, SD / "price.parquet")
        _try("price", _build_price)

    # 공단협상(NHIS 공개자료)
    if need["nego"]:
        def _build_nego():
            try:
                _save(_nego_df(), SD / "nego.parquet")
            except Exception:
                p = SD / "nego.parquet"
                if p.exists():
                    p.touch()   # 스크래핑 실패 → 기존 유지
                    raise       # 실패 이유를 남긴다(_try 가 기존 파일을 그대로 두고 기록만 한다)
                else:
                    _save(pd.DataFrame(columns=["연도", "제품명", "회사명", "협상결과", "_nm"]), p)
        _try("nego", _build_nego)

    # 매출(대용량) — include_sales=True 일 때만
    if include_sales and need["iqvia"]:
        _try("iqvia", lambda: _save(_parse_iqvia(_download(drive, IQVIA_ID)), SAVED / "iqvia.pkl", "pickle"))
    if include_sales and need["ubist"]:
        _try("ubist", lambda: _save(_parse_ubist(_download(drive, UBIST_ID)), SAVED / "ubist.pkl", "pickle"))

    for _n in _REKEY_NAMES:          # 받은·만든 파일의 성분키 판 맞추기
        if _n in WANT:
            rekey(_n)
    return "built" if rebuilt else "local"


# 예전 이름(로봇 시험 스크립트용)
def _do_build_here(include_sales=False, force=False, only=None):
    return _do_build(include_sales=include_sales, force=force, only=only)

# ── 갱신 진입점 ────────────────────────────────────────────────────────────
# 자료가 이미 있으면 화면을 멈추지 않는다. 오래된 자료는 뒤에서 조용히 새로 만들고,
# 화면에는 지금 있는 자료를 그대로 보여준다(다음에 열 때 새 자료가 보인다).
_BG = {"running": False, "done": None, "error": None}
_BG_LOCK = threading.Lock()

def _refresh_in_background(include_sales=False, force=False, only=None):
    with _BG_LOCK:
        if _BG["running"]:
            return False
        _BG["running"] = True

    def _run():
        t0 = time.time()
        try:
            _do_build(include_sales=include_sales, force=force, only=only)
            _BG["done"] = time.time(); _BG["error"] = (_fail_note(t0) or None)
        except Exception as e:
            _BG["error"] = f"{type(e).__name__}: {e}"
        finally:
            _BG["running"] = False

    threading.Thread(target=_run, daemon=True).start()
    return True

# ── 자료 파일만 미리 만들기 (깨우기 로봇용) ─────────────────────────────────
# 화면을 열지 않고 파일만 만들어 둔다. 메모리에는 올리지 않는다(사람이 그 화면을 열 때 올라감).
PREP_ORDER = ["approval", "patent", "clinical", "price", "nego", "iqvia", "ubist"]
PREP_LABEL = {"approval": "허가", "patent": "특허", "clinical": "임상", "price": "약가",
              "nego": "공단 협상", "iqvia": "매출 IQVIA", "ubist": "매출 UBIST"}


def prepare_needed():
    """없거나 오래된 자료 (기준은 화면과 같음: 하루 자료는 새벽 5시, 매출은 주 1회)."""
    return [n for n in PREP_ORDER if _stale(n)]


def prepare_all():
    """필요한 것만 뒤에서 차례로 만든다. 이미 다른 작업이 돌고 있으면 시작하지 않는다(False)."""
    names = prepare_needed()
    if not names:
        return False
    return build_later(names, delay=0)


def prepare_status():
    """[(이름, 한글 이름, 상태)] — 상태는 '준비됨' / '만드는 중' / '기다림'."""
    run = _BG["running"]
    out = []
    for n in PREP_ORDER:
        if _cache_path(n).exists() and not _stale(n):
            stt = "준비됨"
        else:
            stt = "만드는 중" if run else "기다림"
        out.append((n, PREP_LABEL[n], stt))
    return out


def background_status():
    """(갱신중?, 마지막 완료시각, 마지막 오류)"""
    return _BG["running"], _BG["done"], _BG["error"]

@st.cache_resource(ttl=1800, show_spinner=False)
def ensure_data(include_sales=False):
    """앱을 켤 때는 아무 자료도 받지 않는다(폴더만 준비).
    각 자료는 그 자료를 쓰는 화면에서 ensure_one() 으로 그때 확보한다."""
    SD.mkdir(exist_ok=True); SAVED.mkdir(exist_ok=True)
    return "local"

# 화면이 실제로 쓰는 자료만 그때 받는다. 앱을 켤 때 전부 받지 않으므로
# 홈·상태처럼 자료가 필요 없는 화면은 기다리지 않는다.
_ENSURED = {}

# ── 성분키 판 맞추기 ─────────────────────────────────────────────────────────
# 로봇 완성본은 예전 키 규칙으로 만든 것일 수 있다. 파일을 확보할 때마다 키 판(_keyv)을 보고
# 다르면 따로 띄운 작업에서 키 칸만 다시 매긴다(표를 펼치는 메모리를 사이트 본체가 붙잡지 않게).
_REKEY_NAMES = ("approval", "patent", "price", "clinical")
_REKEYED = {}
_REKEY_LOCK = threading.Lock()


def _keyv_ok(p):
    try:
        import pyarrow.parquet as _pq
        import key_rules as _KR
        pf = _pq.ParquetFile(p)
        if "_keyv" not in pf.schema_arrow.names:
            return False
        col = pf.read_row_group(0, columns=["_keyv"]).column(0)
        return len(col) == 0 or col[0].as_py() == _KR.KEY_VERSION
    except Exception:
        return False


def rekey(name):
    """그 자료 파일의 성분키가 지금 규칙이 아니면 다시 매긴다. 실패해도 예전 키로 계속 돈다."""
    if name not in _REKEY_NAMES:
        return
    p = _cache_path(name)
    if not p.exists():
        return
    with _REKEY_LOCK:
        try:
            mt = p.stat().st_mtime
            if _REKEYED.get(name) == mt:
                return
            if not _keyv_ok(p):
                import subprocess
                import sys as _sys
                root = str(Path(__file__).resolve().parent)
                subprocess.run([_sys.executable, "-c",
                                "import sys; sys.path.insert(0, sys.argv[1]); import scout_sources as s; s.rekey_file(sys.argv[2])",
                                root, name], cwd=root, timeout=900, capture_output=True)
            _REKEYED[name] = p.stat().st_mtime
        except Exception:
            pass


def ensure_one(name, ttl=1800):
    """자료 하나를 확보한다. 없으면 만들고(기다림), 오래됐으면 뒤에서 갱신한다."""
    p = _cache_path(name)
    if not p.exists():
        try:
            r = _do_build(include_sales=(name in WEEKLY), only={name})
        except Exception:
            return "error"
        rekey(name)
        return r
    rekey(name)
    now = time.time()
    if now - _ENSURED.get(name, 0) < ttl:      # 최근에 확인했으면 파일시각 검사도 생략
        return "local"
    _ENSURED[name] = now
    if _stale(name):
        _refresh_in_background(include_sales=(name in WEEKLY), only={name})
    return "local"

# 화면이 당장 쓰지 않는 자료(매출·공단협상 등)도 뒤에서 미리 받아 둔다.
# 화면을 멈추지 않으므로, 쓰려고 들어갔을 때는 대개 이미 준비돼 있다.
_FILL = {"last": 0.0}

def ensure_rest_in_background(retry_sec=600):
    """아직 없거나 오래된 자료를 뒤에서 채운다.

    매출(IQVIA·UBIST)은 일부러 뺀다. 파일이 커서 무료 플랜의 CPU·메모리를
    몇 분씩 잡아먹고, 그동안 새로 들어온 사람은 화면 조각(js)을 못 받아
    빈 화면이나 깨진 위젯을 보게 된다. 매출은 '불러오기'를 눌렀을 때만 받는다.
    """
    now = time.time()
    if now - _FILL["last"] < retry_sec:
        return False
    names = [n for n in ("approval", "patent", "clinical", "price", "nego")
             if (not _cache_path(n).exists()) or _stale(n)]
    if not names:
        _FILL["last"] = now
        return False
    if _refresh_in_background(include_sales=False, only=set(names)):
        _FILL["last"] = now
        return True
    return False

def build_later(names, delay=3.0):
    """자료를 뒤에서 만든다. delay 초 뒤에 시작한다.

    바로 시작하지 않는 이유: 무료 플랜은 CPU가 1개라, 받아오기/가공이 돌면
    브라우저가 요청한 화면 조각(js)에 서버가 제때 응답하지 못한다.
    그러면 위젯이 'Failed to fetch dynamically imported module' 로 깨진다.
    먼저 화면을 다 내려보내고 나서 일을 시작한다.
    """
    names = set(names)
    if not names:
        return False
    with _BG_LOCK:
        if _BG["running"]:
            return False
        _BG["running"] = True

    def _run():
        t0 = time.time()
        try:
            if delay:
                time.sleep(delay)
            _do_build(include_sales=bool(names & WEEKLY), only=names)
            _BG["done"] = time.time(); _BG["error"] = (_fail_note(t0) or None)
        except Exception as e:
            _BG["error"] = f"{type(e).__name__}: {e}"
        finally:
            _BG["running"] = False

    threading.Thread(target=_run, daemon=True).start()
    return True

def refresh_now(include_sales=False):
    """'지금 새로고침' 버튼용. 새벽 기준과 상관없이 다시 만든다(뒤에서 진행)."""
    return _refresh_in_background(include_sales=include_sales, force=True)

def fetch_sales():
    """매출 자료(IQVIA·UBIST)를 지금 받아온다(기다림). → (성공여부, 오류메시지)
    '불러오기' 버튼처럼 사용자가 직접 요청했을 때 쓴다."""
    try:
        _do_build(include_sales=True, only={"iqvia", "ubist"})
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    ok = _cache_path("iqvia").exists() or _cache_path("ubist").exists()
    return ok, (None if ok else "파일이 만들어지지 않았습니다. 원본 엑셀 공유 설정을 확인해 주세요.")

def ensure_sales():
    """매출 자료를 확보한다. 없으면 받아오고, 있으면 아무 일도 하지 않는다."""
    try:
        ensure_one("iqvia")
        ensure_one("ubist")
        return "ok"
    except Exception:
        return "error"
