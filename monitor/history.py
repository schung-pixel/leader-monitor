"""이전 거래일 결과 읽기(전일 비교용). state.json 대신 날짜 폴더를 기준으로 삼아 재수집에도 순서가 꼬이지 않게 한다."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

DAILY = Path(__file__).resolve().parent.parent / "data" / "daily"


def prev_state(asof: str) -> dict | None:
    if not DAILY.exists():
        return None
    ds = sorted(d.name for d in DAILY.iterdir() if d.name < asof and (d / "stocks.csv.gz").exists())
    if not ds:
        return None
    d = DAILY / ds[-1]
    m = pd.read_csv(d / "stocks.csv.gz", dtype={"code": str}, usecols=["code", "stage"])
    m["stage"] = m.stage.fillna("")
    it = pd.read_csv(d / "industries.csv", index_col=0)
    out = {"asof": ds[-1], "stage": {c: s for c, s in zip(m.code, m.stage) if s},
           "ind_rank": {k: i + 1 for i, k in enumerate(it.index[:30])}, "theme_rank": {}}
    if (d / "themes.csv").exists():
        tt = pd.read_csv(d / "themes.csv", index_col=0)
        out["theme_rank"] = {k: i + 1 for i, k in enumerate(tt.index[:50])}
    return out
