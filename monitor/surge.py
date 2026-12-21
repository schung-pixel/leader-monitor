"""급등 묶음(주도 전 단계) 감지와 추적.

같은 논리로 묶인 종목이 하루에 여럿 급등하고 거래대금이 터지는 흐름을 잡는다.
주도주 판정(신고가, RS선, EPS)과는 따로 다루며, 2~4주 뒤 주도 테마로 이어지는지 추적한다.

파일
- data/daily/{asof}/surges.json : 그날 감지한 묶음(코드가 씀)
- data/surges/track.json        : 묶음별 추적 기록(코드만 씀)
- data/surges/names.json        : 묶음 이름과 상승 논리(아침 작업의 Claude만 씀)
- data/surges/baskets.json      : 반복된 묶음을 고정한 바구니(Claude가 씀, 코드는 읽기만)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SDIR = ROOT / "data" / "surges"

UP_MIN = 0.10          # 당일 +10% 이상
VOLX_MIN = 2.5         # 당일 거래량이 20일 평균의 2.5배 이상(상한가는 거래가 말라 배수가 낮게 나올 수 있음)
AMT_MIN = 10.0         # 당일 거래대금 10억원 이상(억원)
CLUSTER_MIN = 5        # 묶음 최소 종목 수
LINK_GROUP_MAX = 80    # 이보다 큰 테마는 연결에 쓰지 않음(너무 넓은 테마가 전부를 묶지 않게)
MATCH_OVERLAP = 0.4    # 기존 묶음과 종목이 이만큼 겹치면 같은 묶음으로 봄
TRACK_DAYS = 20        # 추적 거래일 수
PROMOTE_CAND = 3       # 구성 종목 중 후보 이상이 이만큼 나오면 주도 전환


def _load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def surge_stocks(m: pd.DataFrame) -> pd.DataFrame:
    amt_today = m.val20 * m.vol_today_ratio            # 당일 거래대금 근사(억원)
    s = m[(m.chg1d >= UP_MIN) & (m.vol_today_ratio >= VOLX_MIN) & (amt_today >= AMT_MIN)].copy()
    s["amt_today"] = amt_today[s.index]
    return s


def detect(m: pd.DataFrame, themes: dict[str, list[str]]) -> list[dict]:
    """당일 급등 종목을 업종 또는 겹치는 테마로 연결해 묶음을 만든다."""
    s = surge_stocks(m)
    if len(s) < CLUSTER_MIN:
        return []
    codes = list(s.code)
    cs = set(codes)
    groups: dict[str, set[str]] = {}
    for ind, g in s.groupby("ind"):
        if ind and ind != "기타" and len(g) >= 2:
            groups[f"업종:{ind}"] = set(g.code)
    for t, mem in themes.items():
        if len(mem) > LINK_GROUP_MAX:
            continue
        hit = cs.intersection(mem)
        if len(hit) >= 2:
            groups[f"테마:{t}"] = hit
    parent = {c: c for c in codes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for mem in groups.values():
        mem = list(mem)
        for c in mem[1:]:
            parent[find(c)] = find(mem[0])
    comp: dict[str, list[str]] = {}
    for c in codes:
        comp.setdefault(find(c), []).append(c)

    out = []
    for mem in comp.values():
        if len(mem) < CLUSTER_MIN:
            continue
        g = s[s.code.isin(mem)].sort_values("amt_today", ascending=False)
        ms = set(mem)
        top = sorted(((k, len(v & ms)) for k, v in groups.items() if v & ms), key=lambda x: -x[1])[:6]
        out.append({
            "members": [{"code": r.code, "name": r["name"], "chg1d": round(float(r.chg1d), 4),
                         "amt": round(float(r.amt_today), 1), "pct_hi": round(float(r.pct_hi), 3),
                         "mcap": float(r.mcap), "ind": r.ind, "has_cns": bool(r.get("has_cns", False)),
                         "hot": bool(r.hot), "close": float(r.close)} for _, r in g.iterrows()],
            "n": len(mem),
            "groups": [{"key": k, "n": n} for k, n in top],
            "avg_chg": round(float(g.chg1d.mean()), 4),
            "med_pct_hi": round(float(g.pct_hi.median()), 3),
            "amt_sum": round(float(g.amt_today.sum()), 1),
            "cns_n": int(g.get("has_cns", pd.Series(False, index=g.index)).fillna(False).astype(bool).sum()),
            "hot_n": int(g.hot.sum()),
        })
    return sorted(out, key=lambda x: -x["amt_sum"])


def _overlap(a: set, b: set) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def update(asof: str, m: pd.DataFrame, found: list[dict], trade_dates: list[str]) -> dict:
    """새 묶음을 추적 기록에 붙이고, 열려 있는 묶음의 진행 상황을 갱신한다."""
    SDIR.mkdir(parents=True, exist_ok=True)
    tf = SDIR / "track.json"
    track = _load(tf, {})
    baskets = _load(SDIR / "baskets.json", {})
    mi = m.set_index("code")

    for x in found:
        codes = {r["code"] for r in x["members"]}
        sid = None
        for k, t in track.items():
            if t["status"] == "추적 중" and _overlap(codes, set(t["codes"])) >= MATCH_OVERLAP:
                sid = k
                break
        basket = next((b for b, v in baskets.items() if _overlap(codes, set(v.get("codes", []))) >= 0.5), None)
        if sid is None:
            n = sum(1 for k in track if k.startswith(f"S{asof}"))
            sid = f"S{asof}-{n + 1}"
            track[sid] = {"first": asof, "codes": sorted(codes), "base": {r["code"]: r["close"] / (1 + r["chg1d"])
                                                                           for r in x["members"]},
                          "status": "추적 중", "basket": basket, "hits": [], "days": []}
        t = track[sid]
        t["codes"] = sorted(set(t["codes"]) | codes)
        for r in x["members"]:
            t["base"].setdefault(r["code"], r["close"] / (1 + r["chg1d"]))
        if asof not in t["hits"]:
            t["hits"].append(asof)
        t["basket"] = t.get("basket") or basket
        x["id"] = sid

    for sid, t in track.items():
        if t["status"] != "추적 중" or asof < t["first"]:
            continue
        cs = [c for c in t["codes"] if c in mi.index]
        if not cs:
            continue
        g = mi.loc[cs]
        ret = [(g.close[c] / t["base"][c] - 1) for c in cs if t["base"].get(c)]
        day = {"date": asof, "ret": round(float(np.mean(ret)), 4) if ret else None,
               "newhi10": int(g.newhi10.sum()), "rsl_newhi5": int(g.rsl_newhi5.sum()),
               "cand": int(g.stage.isin(["후보", "확정"]).sum()), "med_pct_hi": round(float(g.pct_hi.median()), 3)}
        t["days"] = [d for d in t["days"] if d["date"] != asof] + [day]
        t["days"].sort(key=lambda d: d["date"])
        elapsed = sum(1 for d in trade_dates if t["first"] < d <= asof)
        t["elapsed"] = elapsed
        first_cand = t["days"][0]["cand"] if t["days"] else 0
        if elapsed >= 1 and day["cand"] >= PROMOTE_CAND and day["cand"] > first_cand:
            t["status"], t["closed"] = "주도 전환", asof
        elif elapsed >= TRACK_DAYS:
            t["status"], t["closed"] = "종료(주도 미전환)", asof
    tf.write_text(json.dumps(track, ensure_ascii=False, indent=1), encoding="utf-8")
    return track


def view(asof: str, found: list[dict] | None = None) -> list[dict]:
    """보고서, 메일, 대시보드에 쓸 목록: 오늘 감지한 묶음 + 추적 중인 묶음(최근 변화 포함)."""
    track = _load(SDIR / "track.json", {})
    names = _load(SDIR / "names.json", {})
    baskets = _load(SDIR / "baskets.json", {})
    if found is None:
        found = _load(ROOT / "data" / "daily" / asof / "surges.json", [])
    today = {x.get("id"): x for x in found}
    rows = []
    for sid, t in track.items():
        if t["first"] > asof:
            continue
        active = t["status"] == "추적 중" or t.get("closed") == asof
        if not active and sid not in today:
            continue
        nm = names.get(sid, {})
        name = nm.get("name") or (t.get("basket") or "")
        if not name:
            x = today.get(sid)
            g = (x or {}).get("groups") or []
            name = "미명명: " + ", ".join(k.split(":", 1)[1] for k, _ in [(d["key"], d["n"]) for d in g[:2]]) if g else "미명명"
        last = t["days"][-1] if t["days"] else {}
        rows.append({"id": sid, "name": name, "named": bool(nm.get("name") or t.get("basket")),
                     "logic": nm.get("logic") or (baskets.get(t.get("basket") or "", {}).get("logic", "")),
                     "subgroups": nm.get("subgroups", []), "catalyst": nm.get("catalyst", ""),
                     "catalyst_confirmed": nm.get("catalyst_confirmed"),
                     "first": t["first"], "status": t["status"], "elapsed": t.get("elapsed", 0),
                     "new_today": sid in today and t["first"] == asof, "hit_today": sid in today,
                     "today": today.get(sid), "last": last, "n_codes": len(t["codes"])})
    rows.sort(key=lambda r: (not r["hit_today"], r["first"]), reverse=False)
    return rows


def report_lines(rows: list[dict]) -> list[str]:
    L = ["## 급등 묶음 (주도 전 단계, 주도 판정과 별개)"]
    if not rows:
        L.append("- 없음 (당일 +10% 이상, 거래량 3배 이상 종목이 같은 업종이나 테마로 5개 이상 묶인 경우만 표시)")
        return L
    for r in rows:
        x = r["today"]
        tag = "신규" if r["new_today"] else (f"D+{r['elapsed']} 재급등" if r["hit_today"] else f"D+{r['elapsed']}")
        L.append(f"- [{r['id']}] {r['name']} ({tag}, {r['status']})")
        if x:
            mem = ", ".join(f"{m['name']}({m['chg1d']:+.0%})" for m in x["members"][:8])
            grp = ", ".join(f"{g['key'].split(':', 1)[1]} {g['n']}" for g in x["groups"][:4])
            L.append(f"  - 오늘: {x['n']}개, 평균 {x['avg_chg']:+.1%}, 거래대금 {x['amt_sum']:,.0f}억, "
                     f"고점 대비 중앙 {x['med_pct_hi']:.0%}, 컨센서스 있는 종목 {x['cns_n']}개, 추격 위험 {x['hot_n']}개")
            L.append(f"  - 종목: {mem}")
            L.append(f"  - 연결 근거: {grp}")
        d = r["last"]
        if d and not r["new_today"]:
            L.append(f"  - 첫날 이후 바구니 평균 {d['ret']:+.1%}, 10일 신고가 {d['newhi10']}개, "
                     f"RS선 신고가 {d['rsl_newhi5']}개, 후보 {d['cand']}개 (주도 전환 기준 후보 {PROMOTE_CAND}개)")
        if r["catalyst"]:
            cc = r["catalyst_confirmed"]
            L.append(f"  - 계기: {r['catalyst']}" + ("" if cc is True else " (일부만 확인)" if cc == "일부" else " (확인 안 됨)"))
    return L
