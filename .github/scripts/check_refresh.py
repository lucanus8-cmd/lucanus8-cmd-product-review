"""'🔄 지금 새로고침'과 새벽 자동 갱신이 임상 자료를 실제로 새로 받는지 시험한다 (사이트에 쓰지 않음).
1) 사이트처럼 자료를 만든다  2) 임상 파일을 '어제 받은 예전 파일'처럼 만든다(줄 줄이고 시각 어제로)
3) 버튼과 같은 refresh_now(force) / 자동 갱신 ensure_one 을 부른다  4) 줄 수가 돌아오는지, 실패를 숨기고 시각만 바꾸는지 본다.
"""
import os
import pathlib
import sys
import time
import traceback

import pandas as pd

sys.path.insert(0, ".")
import bootstrap  # noqa: E402

_orig_touch = pathlib.Path.touch


def touch_spy(self, *a, **k):
    et, ev, tb = sys.exc_info()
    if ev is not None:
        print(f"   !! {self.name} 새로 받기 실패 → 예전 파일 유지하고 시각만 지금으로: {et.__name__}: {str(ev)[:300]}")
        traceback.print_exception(et, ev, tb, limit=6)
    return _orig_touch(self, *a, **k)


pathlib.Path.touch = touch_spy
P = bootstrap._cache_path("clinical")


def rows():
    return len(pd.read_parquet(P, columns=["임상시험일련번호"]))


def wait_bg(t=900):
    t0 = time.time()
    while bootstrap._BG["running"] and time.time() - t0 < t:
        time.sleep(2)
    print("   뒤 작업:", "돌고 있음" if bootstrap._BG["running"] else "끝남", "· 오류:", bootstrap._BG["error"])


print("① 사이트처럼 처음 만들기:", bootstrap._do_build(only={"approval", "patent", "clinical", "price", "nego"}, force=True))
full = rows()
print("   임상 줄:", full)


def make_old():
    d = pd.read_parquet(P)
    bootstrap._save(d.iloc[:-60], P)
    old = time.time() - 86400 * 1.2
    os.utime(P, (old, old))
    print(f"   예전 파일처럼 만듦: {rows()}줄 · 시각 {pd.Timestamp(P.stat().st_mtime, unit='s')}")


print("\n② 버튼 '지금 새로고침' (refresh_now, force)")
make_old()
print("   시작:", bootstrap.refresh_now(include_sales=False))
wait_bg()
print(f"   결과: {rows()}줄 (정상이면 {full}) · 시각 {pd.Timestamp(P.stat().st_mtime, unit='s')}")

print("\n③ 새벽 뒤 첫 방문 자동 갱신 (ensure_one)")
make_old()
bootstrap._ENSURED.clear()
print("   ensure_one:", bootstrap.ensure_one("clinical"))
time.sleep(1)
wait_bg()
print(f"   결과: {rows()}줄 (정상이면 {full})")

print("\n④ 뒤 작업이 이미 돌고 있을 때 임상 자동 갱신이 요청되면")
make_old()
bootstrap._ENSURED.clear()
bootstrap.refresh_now(include_sales=False)   # 다른 갱신이 돌고 있는 상황
time.sleep(1)
print("   그 사이 ensure_one(임상):", bootstrap.ensure_one("clinical"), "· 돌던 작업 끝난 뒤 확인")
wait_bg()
print(f"   결과: {rows()}줄 (정상이면 {full})")
