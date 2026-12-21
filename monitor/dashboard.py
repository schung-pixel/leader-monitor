"""웹앱용 요약 데이터 생성: data/dashboard/index.json

날짜별 종목 표(stocks.csv.gz)와 업종 표(industries.csv)는 웹앱이 직접 읽으므로,
여기서는 여러 날을 가로지르는 정보만 만든다.
- dates: 기준일 목록
- market: 날짜별 시장 요약 줄
- ind_hist: 업종별 날짜별 순위와 점수(상위 30위까지)
- stage_hist: 한 번이라도 단계가 붙은 종목의 날짜별 단계
사용: python -m monitor.dashboard
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import surge as SG

ROOT = Path(__file__).resolve().parent.parent
DAILY = ROOT / "data" / "daily"
OUT = ROOT / "data" / "dashboard"


def market_lines(d: Path) -> list[str]:
    rep = (d / "report.md").read_text(encoding="utf-8")
    sec = rep.split("## 시장", 1)[1].split("\n## ", 1)[0]
    return [ln[2:].strip() for ln in sec.splitlines() if ln.startswith("- ")]


def main():
    dates = sorted(p.name for p in DAILY.iterdir() if (p / "stocks.csv.gz").exists())
    market, ind_rank, ind_score, stage_hist, names = {}, {}, {}, {}, {}
    th_rank, th_score, meta = {}, {}, {}
    for i, dt in enumerate(dates):
        d = DAILY / dt
        try:
            market[dt] = market_lines(d)
        except Exception:
            market[dt] = []
        it = pd.read_csv(d / "industries.csv", index_col=0)
        for r, (ind, row) in enumerate(it.head(30).iterrows(), 1):
            ind_rank.setdefault(ind, [None] * len(dates))[i] = r
            ind_score.setdefault(ind, [None] * len(dates))[i] = round(float(row.score), 1)
        if (d / "themes.csv").exists():
            tt = pd.read_csv(d / "themes.csv", index_col=0)
            for r, (name, row) in enumerate(tt.head(40).iterrows(), 1):
                th_rank.setdefault(name, [None] * len(dates))[i] = r
                th_score.setdefault(name, [None] * len(dates))[i] = round(float(row.score), 1)
        if (d / "meta.json").exists():
            meta[dt] = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        m = pd.read_csv(d / "stocks.csv.gz", dtype={"code": str}, usecols=["code", "name", "ind", "stage"])
        m["stage"] = m.stage.fillna("")
        for code, nm, ind, st in m[m.stage != ""].itertuples(index=False):
            names[code] = [nm, ind]
            stage_hist.setdefault(code, {})[dt] = st
    for k in ind_rank:            # 길이 맞추기(새 업종이 늦게 들어온 경우)
        ind_rank[k] += [None] * (len(dates) - len(ind_rank[k]))
        ind_score[k] += [None] * (len(dates) - len(ind_score[k]))
    for k in th_rank:
        th_rank[k] += [None] * (len(dates) - len(th_rank[k]))
        th_score[k] += [None] * (len(dates) - len(th_score[k]))
    out = {
        "dates": dates,
        "latest": dates[-1] if dates else None,
        "market": market,
        "ind_hist": {"rank": ind_rank, "score": ind_score},
        "theme_hist": {"rank": th_rank, "score": th_score},
        "meta": meta,
        "surges": SG.view(dates[-1]) if dates else [],
        "stage_hist": {c: {"name": names[c][0], "ind": names[c][1], "days": v} for c, v in stage_hist.items()},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "index.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"dashboard: {len(dates)}일, 업종 {len(ind_rank)}개, 단계 이력 {len(stage_hist)}개 종목")


if __name__ == "__main__":
    main()
