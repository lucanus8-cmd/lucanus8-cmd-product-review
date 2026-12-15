"""식약처_임상시험 시트에 지금 몇 줄이 있는지, 연도별·중복을 센다 (읽기만, 공개 자료).

새 API(03 버전)는 7,024건이라, 시트를 그 결과로 통째로 바꾸면 무엇이 빠지는지 미리 본다.
"""
import sys

sys.path.insert(0, ".github/scripts")
import gsheet  # noqa: E402

SID = "1iFPo8V-JLFQEkFgkfAH2l8-FtUEia0on6Q8OjtPr6sE"
api = gsheet.svc()
meta = gsheet._call(api.spreadsheets().get(spreadsheetId=SID, fields="sheets.properties(title,gridProperties)"))
for s in meta["sheets"]:
    g = s["properties"].get("gridProperties", {})
    print("탭", s["properties"]["title"], "행", g.get("rowCount"), "열", g.get("columnCount"))

d = gsheet.read_sheet(SID)
print("\n가장 큰 탭 읽음:", d.shape)
print("열:", list(d.columns))


def col(code):
    for c in d.columns:
        if code in c:
            return c
    return None


sn = col("CLNC_TEST_SN") or col("임상시험일련번호")
ap = col("CLST_APRV_DT") or col("승인일자")
hist = col("HIST_REG_DT")
d = d[d[sn].astype(str).str.strip() != ""]
print("\n일련번호 열:", sn, "| 승인일 열:", ap, "| 이력등록일 열:", hist)
print("줄 수:", len(d), "| 서로 다른 일련번호:", d[sn].nunique())
dup = d[d.duplicated(sn, keep=False)]
print("일련번호가 2줄 이상인 것:", dup[sn].nunique(), "개 번호 /", len(dup), "줄")
print("\n일련번호 앞 4자리(연도)별 줄 수 / 서로 다른 번호 수:")
y = d[sn].astype(str).str[:4]
t = d.assign(_y=y).groupby("_y")[sn].agg(["size", "nunique"])
print(t.to_string())
if ap:
    a = d[ap].astype(str).str[:10]
    print("\n승인일 범위:", a[a != ""].min(), "~", a[a != ""].max())
    print("승인일 2026-12 이후 줄:", int((a >= "2026-12").sum()))
if hist:
    h = d[hist].astype(str)
    print("이력등록일 범위:", h[h != ""].min(), "~", h[h != ""].max())
if len(dup):
    ex = dup.sort_values(sn).head(6)
    keep = [c for c in [sn, ap, hist, col("CLNC_TEST_TITLE")] if c]
    print("\n중복 예시:")
    print(ex[keep].to_string(max_colwidth=40))

print("\n=== 항목별 줄 수 (새 API에서 빠진 1,300건이 어느 종류인지 보려고) ===")
for code in ["CLINIC_STEP_NM", "CLST_PRPOS_CD_NM", "DMINT_DIVS_CD_NM", "CLNC_TEST_DTL_CD_NM", "STATUS", "CLINIC_TYPE_CD_NM"]:
    c = col(code)
    if c:
        print(f"\n[{code}]")
        print(d[c].astype(str).str.strip().replace("", "(빈칸)").value_counts().head(15).to_string())
t = d[col("CLNC_TEST_TITLE")].astype(str)
print("\n제목에 '생물학적 동등성'·'생동' 포함:", int(t.str.contains("생물학적 ?동등성|생동", regex=True).sum()))
print("제목에 '비교용출'·'가교' 포함:", int(t.str.contains("가교", regex=True).sum()))
