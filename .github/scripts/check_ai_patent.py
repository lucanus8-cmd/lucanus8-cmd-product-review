"""v2 AI 특허·통지·우판권·재심사·진입 시점 도구를 실제 자료로 돌려 본다 (공개 자료만, 사이트에 쓰지 않음)."""
import json, resource, sys, time, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, "v2"); sys.path.insert(0, ".")
import scout_sources as ss
ss._ensure = lambda *a, **k: None
from core import ai_patent as P
from core import ai_tools_v2 as at


def rss():
    for ln in open("/proc/self/status"):
        if ln.startswith("VmRSS"):
            return int(ln.split()[1]) / 1024


ING = ["유파다시티닙", "테고프라잔", "엠파글리플로진", "에독사반", "아픽사반", "미라베그론", "다파글리플로진", "토파시티닙"]
r0 = rss()
pt = ss.load_patent()
r1 = rss()
rj = P._rejdge()                       # 로봇이 만든 작은 파일 (data 가지 pms/)
r2 = rss()
src = "파일" if P._pms_file() is not None and len(rj) >= 1000 else "시트(파일 없음)"
print(f"재심사 품목별 {len(rj):,}줄 ({src}) · 메모리: 시작 {r0:.0f} → 특허 표 {r1:.0f} (+{r1 - r0:.0f}) → 재심사 {r2:.0f} MB (+{r2 - r1:.0f})")
# 파일 = 시트로 바로 정리한 것과 같은지 (시트는 여기서만 읽는다)
sh = P._pms_from_sheet()
a_ = rj.set_index("_n").sort_index(); b_ = sh.set_index("_n").sort_index()
same_idx = a_.index.equals(b_.index)
diff = {}
if same_idx:
    for c in ("품목", "업체", "구분", "시작", "마지막 보고기한", "결과일", "보고 줄 수"):
        x, y = a_[c], b_[c]
        if c in ("시작", "마지막 보고기한", "결과일"):
            ok = ((x == y) | (x.isna() & y.isna()))
        elif c == "보고 줄 수":
            ok = x.astype(int) == y.astype(int)
        else:
            ok = x.astype(str) == y.astype(str)
        diff[c] = int((~ok).sum())
print(f"파일 vs 시트: 품목 {len(a_):,} / {len(b_):,} · 품목 목록 같음 {same_idx} · 칸별 다른 줄 {diff}")
bad = 0 if (same_idx and not any(diff.values())) else 1
ts = []
for ing in ING:
    for name in ("patent_detail", "patent_link", "pms_info", "entry_timing"):
        t = time.time()
        res = P.call(name, {"ingredient": ing})
        ts.append(time.time() - t)
        s = json.dumps(res, ensure_ascii=False, default=str)
        err = "오류" in s[:200] and name != "patent_link"
        bad += err
        print(f"{'❌' if err else '·'} {ing} {name} {ts[-1]:.2f}s {len(s):,}자")
        if name == "entry_timing":
            rr = res.get("결과", {})
            print(f"   ▶ 진입 {rr.get('가장 빠른 진입(제네릭, 규칙 계산)')} ({rr.get('정해진 이유')}) · 재심사 {rr.get('재심사 종료(오리지널 품목)')} · {rr.get('계산에 쓴 특허')}")
            for k in ("막는 특허(물질·물질기타, 이미 끝난 것 포함)", "회피 가능할 수 있는 특허(계산에서 뺌: 염·결정형·용도)"):
                print(f"     {k}: " + "; ".join(f"{x['특허번호']} {x['유형']} {x['만료']} {x['발명의 명칭'][:24]}" for x in rr.get(k, [])[:4]))
            for k in ("다른 성분 특허로 보여 계산에서 뺀 물질특허",):
                if k in rr:
                    print(f"     {k}: " + "; ".join(f"{x['특허번호']} {x['만료']} {x['다른 성분 품목']} {x['발명의 명칭'][:20]}" for x in rr[k][:4]))
            for k in ("재심사 종료 근거", "신약 자료보호 종료(오리지널 품목)", "부분 자료보호(효능·용법 추가 등 — 그 부분만, 계산에서 뺌)",
                      "실제 첫 제네릭 판매(우판권 시작)", "계산과 실제가 다름"):
                if k in rr:
                    print(f"     {k}: {rr[k][:160]}")
            if "우판권 없는 회사의 동일의약품 진입" in rr:
                print("     우판권 없는 회사:", rr["우판권 없는 회사의 동일의약품 진입"])
        elif name == "patent_detail":
            rr = res.get("결과")
            if isinstance(rr, dict):
                print("   유형별 만료:", rr["존속 중 등재특허 최종 만료(유형별)"], "· 특허", rr["특허 수"], "· 존속", rr["존속 중"])
                old = at.patent_expiry(ing)
                print("   (기존 patent_expiry)", json.dumps(old.get("결과"), ensure_ascii=False, default=str)[:300])
                for p in rr["특허 목록(등재·존속·만료 늦은 순)"][:5]:
                    print("     ", p["특허번호"], p["유형(원문)"], "→", p["유형"], p["만료일"], p["등재 구분"], p["특허권자"][:16], "|", p["발명의 명칭"][:40])
            else:
                print("   ", s[:200])
        elif name == "patent_link":
            nt, pr = res.get("통지의약품", {}), res.get("우판권", {})
            print(f"   통지 {nt.get('건수')} (단일 {nt.get('단일제')}) · 우판 품목 {pr.get('품목 수')} 진행·예정 {pr.get('진행 중·예정 품목')} {pr.get('오류', '')}")
            for g in pr.get("묶음(성분·함량·제형·기간)", [])[:2]:
                print("     우판", g["함량"], g["판매금지 기간"], g["상태"], g["품목 수"], g["업체(허가 자료로 이은 것)"][:5])
        else:
            print("   " + s[:300])
t = pt[pt["DOMESTIC_PATENT_NO"].astype(str).str.contains("10-2753815")]["DOMESTIC_INVN_NM"].dropna().astype(str)
print("10-2753815 발명의 명칭:", t.iloc[0] if len(t) else "-")
print(f"메모리 {r0:.0f} → {rss():.0f} MB (+{rss() - r0:.0f}) · 최고 {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB")
print(f"한 번 부르는 시간 평균 {sum(ts) / len(ts):.2f}초 · 최대 {max(ts):.2f}초")
print(f"오류 {bad}")
sys.exit(1 if bad else 0)
