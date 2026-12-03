"""성분키 2판을 사이트 코드에 붙였을 때(패치 적용본) — 로봇 완성본(예전 키) 파일을 받은 상황을 흉내 내
bootstrap.rekey 가 키를 제대로 다시 매기는지 본다. 읽기만(사이트·시트에 쓰지 않음)."""
import shutil, sys, time, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
sys.path.insert(0, ".")
import pandas as pd
import scout_sources as ss
import bootstrap as b

SD = ss.SD
ok_all = True
for n, col in ss.REKEY_COL.items():
    p = SD / f"{n}.parquet"
    if not p.exists():
        print(f"{n}: 파일 없음"); ok_all = False; continue
    want = pd.read_parquet(p)                    # 지금 코드로 막 만든 것 (정답)
    if "_key" not in want.columns:              # 임상은 만들 때 키가 없다 → rekey 가 붙인다
        b.rekey(n); want = pd.read_parquet(p)
    shutil.copy(p, p.with_suffix(".want"))
    old = want.drop(columns=[c for c in ("_keyv",) if c in want.columns]).copy()
    old["_key"] = old[col].astype(str).str.extract(r"([A-Za-z]{3,})", expand=False).fillna("").str.upper()  # 1판 키
    old.to_parquet(p, index=False)               # 예전 규칙 완성본 흉내
    (SD / "keymap.parquet").unlink(missing_ok=True)
    b._REKEYED.pop(n, None)
    t = time.time(); b.rekey(n); dt = time.time() - t
    got = pd.read_parquet(p)
    same = (got["_key"].astype(str).values == want["_key"].astype(str).values)
    diff = int((~same).sum())
    print(f"{n:<9} {len(got):>7,}줄 · 다시 매김 {dt:5.1f}초 · _keyv {sorted(set(got['_keyv']))} · 정답과 다른 줄 {diff}"
          + (f" 예: {list(zip(got.loc[~same, col].astype(str).head(5), got.loc[~same, '_key'].head(5), want.loc[~same, '_key'].head(5)))}" if diff else ""))
    ok_all &= diff == 0 and set(got["_keyv"]) == {ss.KEY_VERSION}
    t = time.time(); b.rekey(n); print(f"          두 번째 확인 {time.time() - t:.2f}초 (건너뛰어야 함)")
print("결과:", "통과" if ok_all else "확인 필요")
