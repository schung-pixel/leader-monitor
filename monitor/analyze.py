"""지표 계산, 단계 판정, 업종 집계, 전일 비교."""
from __future__ import annotations

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ 기준값
RS_MIN = 80            # 후보 RS 하한
RSL_MIN = 0.95         # RS선이 1년 고점의 95% 이상
VAL_MIN = 30           # 20일 평균 거래대금(억원)
HI_CONFIRM = 0.90      # 확정: 52주 고점의 90% 이상
LEAD_EPS_3M = 0.10     # 이익 선행형: 2027 EPS 3개월 +10% 이상
IND_MIN_N = 6          # 업종 순위 최소 종목 수(백테스트: 6개 이상일 때 상위 업종 성과가 더 안정적)
HOT_R1M = 0.50         # 과열: 1개월 +50% 초과
HOT_GAP50 = 0.30       # 과열: 50일선 괴리 30% 초과
HOT_PENALTY = 15       # 과열 종목 점수 감점
SMALL_CAP = 3000       # 소형 리그 상한(억원)
MID_CAP = 10000        # 중형 리그 상한(억원)


def stock_metrics(bars: dict, idx: dict, uni: pd.DataFrame, asof: str) -> pd.DataFrame:
    ix = {k: v[v.date <= asof].set_index("date")["c"] for k, v in idx.items()}
    trough = {}
    for k, s_ in ix.items():                   # 최근 60거래일 지수 저점과 그 이후 지수 상승률
        tdt = s_.tail(60).idxmin()
        trough[k] = (tdt, s_.iloc[-1] / s_[tdt] - 1)
    rows = []
    u = uni.set_index("code")
    for code, df in bars.items():
        df = df[df.date <= asof].copy()
        df = df.replace(0, np.nan).dropna(subset=["c", "h"]).set_index("date")
        if len(df) < 70 or df.index[-1] != asof:
            continue
        c = df.c
        mk = u.loc[code, "mkt"]
        ixs = ix[mk].reindex(c.index).ffill()

        def ret(n):
            n = min(n, len(c) - 1)
            return c.iloc[-1] / c.iloc[-n - 1] - 1

        h = df.h.tail(250)
        rsl = (c / ixs).tail(250)
        amt = (df.amt if "amt" in df and df.amt.notna().all() else df.c * df.v) / 1e8
        v20 = df.v.tail(20).mean()
        rows.append(dict(
            code=code, name=u.loc[code, "name"], mkt=mk, mcap=u.loc[code, "mcap"],
            close=c.iloc[-1], chg1d=ret(1), r1m=ret(21), r3m=ret(63), r6m=ret(126), r12m=ret(250),
            rs_raw=0.4 * ret(63) + 0.2 * ret(126) + 0.2 * ret(189) + 0.2 * ret(250),
            pct_hi=c.iloc[-1] / h.max(),
            newhi_today=bool(c.iloc[-1] >= c.tail(250).max() * 0.999),      # 종가 기준 신고가
            newhi10=bool(h.tail(10).max() >= h.max() * 0.999),
            rsl_hi=rsl.iloc[-1] / rsl.max(),
            rsl_newhi5=bool(rsl.tail(5).max() >= rsl.max() * 0.999),
            above50=bool(c.iloc[-1] > c.tail(50).mean()),
            gap50=c.iloc[-1] / c.tail(50).mean() - 1,
            st_since=(c.iloc[-1] / c[trough[mk][0]] - 1) if trough[mk][0] in c.index else np.nan,
            ix_since=trough[mk][1],
            val20=amt.tail(20).mean(),
            val_ratio=amt.tail(20).mean() / amt.tail(120).mean(),
            vol_today_ratio=df.v.iloc[-1] / v20 if v20 else np.nan,
        ))
    r = pd.DataFrame(rows)
    r["RS"] = (r.rs_raw.rank(pct=True) * 99).round().clip(1, 99).astype(int)
    r["hot"] = (r.r1m > HOT_R1M) | (r.gap50 > HOT_GAP50)
    r["price_ok"] = (r.pct_hi >= 0.85) | ((r.ix_since > 0.05) & (r.st_since >= 1.5 * r.ix_since))
    r["tier"] = np.select([r.mcap < SMALL_CAP, r.mcap < MID_CAP], ["소형", "중형"], default="대형")
    return r


def add_consensus(r: pd.DataFrame, cns: pd.DataFrame) -> pd.DataFrame:
    m = r.merge(cns, on="code", how="left")

    def chg(a, b):
        if a not in m or b not in m:
            return np.nan
        ok = m[b].notna() & m[a].notna() & (m[b].abs() > 0)
        return np.where(ok, (m[a] - m[b]) / m[b].abs(), np.nan)

    m["eps_1w"] = chg("eps27_now", "eps27_1w")
    m["eps_1m"] = chg("eps27_now", "eps27_1m")
    m["eps_3m"] = chg("eps27_now", "eps27_3m")
    m["op_3m"] = chg("op27_now", "op27_3m")
    m["has_cns"] = m.get("eps27_now", pd.Series(index=m.index, dtype=float)).notna()
    return m


def stages(m: pd.DataFrame, bull: bool = True) -> pd.DataFrame:
    """bull: 코스피가 50일선 위인 강세 국면. 약세 국면에서는 확정을 내지 않는다(백테스트: 약세 국면 후보는 평균 미달)."""
    cand = (m.RS >= RS_MIN) & (m.rsl_hi >= RSL_MIN) & (m.val20 >= VAL_MIN) & m.above50
    ind_cnt = m[cand].groupby("ind").code.transform("size")
    m["ind_peers"] = ind_cnt.reindex(m.index).fillna(0).astype(int)
    flow_ok = (m.get("frgn20", 0).fillna(0) > 0) | (m.get("inst20", 0).fillna(0) > 0) if "frgn20" in m else True
    conf = cand & (m.pct_hi >= HI_CONFIRM) & (m.eps_3m > 0) & (m.ind_peers >= 3) & flow_ok & bull
    lead = (m.eps_3m >= LEAD_EPS_3M) & (m.eps_1m >= 0) & (m.val20 >= VAL_MIN) & (m.RS < RS_MIN)
    m["stage"] = np.select([conf, cand, lead], ["확정", "후보", "이익선행"], default="")
    m["eps_note"] = np.where(m.has_cns, "", "컨센서스 없음")
    m["regime"] = "강세" if bull else "약세"
    sc = (m.RS + m.rsl_newhi5 * 10 + m.newhi10 * 5 + m.val_ratio.clip(0, 3) * 5
          + m.eps_3m.fillna(0).clip(-0.3, 0.5) * 40 - m.hot * HOT_PENALTY)
    m["score"] = sc.round(1)
    return m


def industry_table(m: pd.DataFrame) -> pd.DataFrame:
    g = m.groupby("ind")
    t = pd.DataFrame({
        "n": g.size(),
        "newhi10": g.newhi10.sum(),
        "rsl_newhi5": g.rsl_newhi5.sum(),
        "RS_med": g.RS.median(),
        "r1m_med": g.r1m.median(),
        "cand": g.stage.apply(lambda s: s.isin(["후보", "확정"]).sum()),
        "conf": g.stage.apply(lambda s: (s == "확정").sum()),
        "eps_up": g.apply(lambda x: (x.eps_3m > 0.02).sum() / x.has_cns.sum() if x.has_cns.sum() >= 3 else np.nan,
                          include_groups=False),
        "eps_med": g.eps_3m.median(),
        "val": g.val20.sum(),
        "val_ratio": g.apply(lambda x: x.val20.sum() / (x.val20 / x.val_ratio).sum(), include_groups=False),
    })
    if "frgn20" in m:
        t["frgn20"] = g.frgn20.sum()
        t["inst20"] = g.inst20.sum()
    t = t[t.n >= IND_MIN_N]
    # 업종 점수: 가격 확산(신고가, RS선) + 강도(RS) + 이익(EPS 상향 비율) + 자금(거래대금 증가)
    t["score"] = (
        (t.newhi10 / t.n).rank(pct=True) * 25
        + (t.rsl_newhi5 / t.n).rank(pct=True) * 20
        + t.RS_med.rank(pct=True) * 20
        + t.eps_up.fillna(0).rank(pct=True) * 20
        + t.val_ratio.rank(pct=True) * 15
    ).round(1)
    return t.sort_values("score", ascending=False)


def industry_drivers(m: pd.DataFrame, it: pd.DataFrame, top: int = 10) -> dict:
    """업종 내부 분해: 무엇이 업종을 끌어올렸는지 코드로 먼저 계산한다(원인 조사의 출발점).
    - 기여: 1개월 전 시총 비중 x 1개월 수익률. 업종 시총가중 1개월 수익률에 대한 종목별 기여
    - 확산도: 1개월 상승 종목 비율, 50일선 위 종목 비율
    - 기여 상위 5개 종목의 수급과 EPS 상향 수
    """
    out = {}
    for ind in it.index[:top]:
        g = m[m.ind == ind].copy()
        if g.empty:
            continue
        w0 = g.mcap / (1 + g.r1m)                       # 1개월 전 시총 근사
        g["w0"] = w0 / w0.sum()
        g["contrib"] = g.w0 * g.r1m
        total = g.contrib.sum()
        pos = g[g.contrib > 0].contrib.sum()
        topc = g.sort_values("contrib", ascending=False).head(5)
        out[ind] = {
            "n": int(len(g)),
            "cw_r1m": round(float(total), 4),                       # 업종 시총가중 1개월 수익률
            "eq_r1m": round(float(g.r1m.median()), 4),
            "breadth_up": round(float((g.r1m > 0).mean()), 3),       # 1개월 상승 종목 비율
            "breadth_50": round(float(g.above50.mean()), 3),        # 50일선 위 비율
            "top1_share": round(float(topc.contrib.iloc[0] / pos), 3) if pos > 0 else None,  # 상승 기여 중 1위 종목 몫
            "top3_share": round(float(topc.contrib.head(3).sum() / pos), 3) if pos > 0 else None,
            "eps_up_n": int((g.eps_3m > 0.02).sum()), "cns_n": int(g.has_cns.sum()),
            "contributors": [{
                "code": r.code, "name": r["name"], "tier": r.tier, "r1m": round(float(r.r1m), 4),
                "share": round(float(r.contrib / pos), 3) if pos > 0 else None,
                "stage": r.stage, "hot": bool(r.hot),
                "eps_3m": None if pd.isna(r.eps_3m) else round(float(r.eps_3m), 4),
                "frgn20": None if pd.isna(r.get("frgn20")) else round(float(r.frgn20), 1),
                "inst20": None if pd.isna(r.get("inst20")) else round(float(r.inst20), 1),
            } for _, r in topc.iterrows()],
        }
        sh = out[ind]["top3_share"]
        out[ind]["pattern"] = ("개별 종목 효과(상위 3개가 상승 기여의 80% 이상)" if sh is not None and sh >= 0.8
                               else "업종 확산(상승 종목 60% 이상)" if out[ind]["breadth_up"] >= 0.6 else "부분 확산")
    return out


def diff_vs_prev(m: pd.DataFrame, it: pd.DataFrame, prev: dict | None) -> dict:
    """전일 상태와 비교해 변화를 정리한다."""
    out = {"new": [], "up": [], "down": [], "out": [], "warn": [], "ind_rank": {}}
    cur_stage = dict(zip(m.code, m.stage))
    if prev:
        ps = prev.get("stage", {})
        order = {"": 0, "이익선행": 1, "후보": 2, "확정": 3}
        for code, s in cur_stage.items():
            p = ps.get(code, "")
            if s and not p:
                out["new"].append(code)
            elif s and p and order[s] > order[p]:
                out["up"].append(code)
            elif s and p and order[s] < order[p]:
                out["down"].append(code)
        out["out"] = [c for c, p in ps.items() if p in ("후보", "확정") and not cur_stage.get(c)]
        pr = prev.get("ind_rank", {})
        out["ind_rank"] = {ind: pr.get(ind) for ind in it.index[:10]}
    # 교체 경고: 후보 이상 종목 중 EPS 하향 전환, RS선 이탈, 거래량 없는 신고가
    held = m[m.stage.isin(["후보", "확정"]) | m.code.isin(out["out"])]
    for _, x in held.iterrows():
        why = []
        if pd.notna(x.eps_1m) and x.eps_1m < -0.02:
            why.append("EPS 1개월 하향")
        if x.rsl_hi < 0.90:
            why.append("RS선 고점 대비 10% 이상 이탈")
        if x.newhi_today and pd.notna(x.vol_today_ratio) and x.vol_today_ratio < 1:
            why.append("거래량 없는 신고가")
        if why:
            out["warn"].append({"code": x.code, "why": why})
    return out


def market_state(idx: dict, asof: str) -> dict:
    res = {}
    for k, v in idx.items():
        s = v[v.date <= asof].set_index("date")["c"]
        hi = s.tail(250).max()
        pk = s.tail(60).idxmax()
        tr = s.loc[pk:].idxmin()
        res[k] = {
            "close": float(s.iloc[-1]), "chg1d": float(s.iloc[-1] / s.iloc[-2] - 1),
            "dd_52w": float(s.iloc[-1] / hi - 1),
            "from_trough": float(s.iloc[-1] / s[tr] - 1), "trough_date": tr,
            "r1m": float(s.iloc[-1] / s.iloc[-22] - 1),
            "above50": bool(s.iloc[-1] > s.tail(50).mean()),
            "ma50": float(s.tail(50).mean()),
        }
    return res
