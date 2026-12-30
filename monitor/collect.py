"""데이터 수집.

- 종목 목록, 시가총액, 일봉(수정주가), 업종, 테마, 지수: 네이버
- 투자자별 순매수(외국인, 기관): 네이버 종목별 매매동향
- EPS 컨센서스 추이: 와이즈리포트(FnGuide 기반)
NH(나무) API는 GitHub 실행 서버에서 연결이 자주 끊겨 2026-12-30에 뺐습니다.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0"}
WISE_H = {**UA, "Referer": "https://navercomp.wisereport.co.kr/", "X-Requested-With": "XMLHttpRequest"}
BARS = 270


def log(*a):
    print("[collect]", *a, flush=True)


def _get(url, params=None, headers=UA, tries=3, timeout=15, as_json=True):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout)
            r.raise_for_status()
            return r.json() if as_json else r.text
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


# ------------------------------------------------------------------ 종목 목록
def universe_naver(min_mcap: float) -> pd.DataFrame:
    rows = []
    for mkt in ("KOSPI", "KOSDAQ"):
        p = 1
        while True:
            j = _get(f"https://m.stock.naver.com/api/stocks/marketValue/{mkt}", {"page": p, "pageSize": 100})
            st = j.get("stocks", [])
            if not st:
                break
            for s in st:
                if s.get("stockEndType") != "stock":
                    continue
                rows.append({"code": s["itemCode"], "name": s["stockName"], "mkt": mkt,
                             "mcap": float(s["marketValue"].replace(",", "")), "stop": "N"})
            p += 1
    return _filter_universe(pd.DataFrame(rows), min_mcap)


def _filter_universe(df, min_mcap):
    df = df.drop_duplicates("code")
    df = df[df.code.str.fullmatch(r"\d{5}0")]                 # 보통주
    df = df[~df.name.str.contains("스팩|리츠|SPAC", regex=True)]
    df = df[df.stop != "Y"]
    df = df[df.mcap >= min_mcap]
    return df.reset_index(drop=True)


# ------------------------------------------------------------------ 일봉
def bars_naver(sym: str, n: int = BARS) -> pd.DataFrame | None:
    t = _get(f"https://fchart.stock.naver.com/sise.nhn",
             {"symbol": sym, "timeframe": "day", "count": n, "requestType": 0}, as_json=False)
    d = re.findall(r'data="([^"]+)"', t)
    if not d:
        return None
    df = pd.DataFrame([x.split("|") for x in d], columns=["date", "o", "h", "l", "c", "v"])
    for c in "ohlcv":
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["amt"] = df.c * df.v
    return df


def _num(x) -> float:
    try:
        return float(str(x).replace(",", "").replace("+", "").replace("%", ""))
    except ValueError:
        return float("nan")


def investor_naver(code: str, asof: str) -> dict:
    """기준일까지 20거래일의 외국인, 기관 순매수(억원, 수량 x 종가 근사). flow_date 는 자료의 마지막 날짜."""
    d = _get(f"https://m.stock.naver.com/api/stock/{code}/trend", {"pageSize": 60})
    rows = sorted((r for r in d if str(r.get("bizdate", "")) <= asof), key=lambda r: r["bizdate"], reverse=True)[:20]
    if len(rows) < 20:                                     # 신규 상장 등 20일이 안 되면 판정하지 않는다
        return {}
    df = pd.DataFrame({"f": [_num(r.get("foreignerPureBuyQuant")) for r in rows],
                       "i": [_num(r.get("organPureBuyQuant")) for r in rows],
                       "px": [_num(r.get("closePrice")) for r in rows],
                       "hr": [_num(r.get("foreignerHoldRatio")) for r in rows]})
    if df[["f", "i", "px"]].isna().any().any():
        return {}
    f, i = df.f * df.px / 1e8, df.i * df.px / 1e8
    return {
        "frgn20": float(f.sum()), "inst20": float(i.sum()),
        "frgn5": float(f.head(5).sum()), "inst5": float(i.head(5).sum()),
        "frgn_days": int((df.f.head(10) > 0).sum()), "inst_days": int((df.i.head(10) > 0).sum()),
        "for_rate": float(df.hr.iloc[0]), "for_rate_chg20": float(df.hr.iloc[0] - df.hr.iloc[-1]),
        "flow_date": rows[0]["bizdate"],
    }


def _pool(fn, codes) -> dict:
    def one(c):
        try:
            return c, fn(c)
        except Exception:
            return c, None

    with ThreadPoolExecutor(8) as ex:
        return dict(ex.map(one, codes))


def collect_bars(codes) -> dict:
    return {c: d for c, d in _pool(bars_naver, codes).items() if d is not None and len(d)}


def collect_flows(codes, asof: str) -> tuple[dict, str]:
    """({종목코드: 수급}, 기준일). 받은 종목이 절반이 안 되면 빈 결과를 돌려준다."""
    inv = {c: v for c, v in _pool(lambda c: investor_naver(c, asof), codes).items() if v}
    log(f"수급 {len(inv)}/{len(codes)}개")
    if len(inv) < len(codes) * 0.5:
        return {}, ""
    day = pd.Series([v["flow_date"] for v in inv.values()]).mode()[0]
    return {c: v for c, v in inv.items() if v["flow_date"] == day}, day   # 종목마다 기준일이 섞이지 않게


def index_bars() -> dict:
    return {k: bars_naver(k) for k in ("KOSPI", "KOSDAQ")}


# ------------------------------------------------------------------ 업종
def industries_naver() -> dict:
    g = _get("https://m.stock.naver.com/api/stocks/industry", {"page": 1, "pageSize": 100})["groups"]
    out = {}

    def one(grp):
        res, p = {}, 1
        while True:
            j = _get(f"https://m.stock.naver.com/api/stocks/industry/{grp['no']}", {"page": p, "pageSize": 100})
            st = j.get("stocks", [])
            for s in st:
                res[s["itemCode"]] = grp["name"]
            if len(st) < 100:
                return res
            p += 1

    with ThreadPoolExecutor(6) as ex:
        for r in ex.map(one, g):
            out.update(r)
    return out


def themes_naver() -> dict:
    """네이버 테마 구성. 반환: {테마명: [종목코드]} (우선주, ETF 등도 포함된 원본 구성)."""
    groups, p = [], 1
    while True:
        j = _get("https://m.stock.naver.com/api/stocks/theme", {"page": p, "pageSize": 100})
        g = j.get("groups", [])
        groups += g
        if len(g) < 100:
            break
        p += 1

    def one(grp):
        codes, q = [], 1
        while True:
            j = _get(f"https://m.stock.naver.com/api/stocks/theme/{grp['no']}", {"page": q, "pageSize": 100})
            st = j.get("stocks", [])
            codes += [x["itemCode"] for x in st]
            if len(st) < 100:
                return grp["name"].strip(), codes
            q += 1

    out = {}
    with ThreadPoolExecutor(6) as ex:
        for name, codes in ex.map(one, groups):
            if codes:
                out[name] = codes
    return out


# ------------------------------------------------------------------ EPS 컨센서스 추이
def consensus(codes, asof: str, years=("2026", "2027")) -> pd.DataFrame:
    base = "https://navercomp.wisereport.co.kr/company/ajax/c1050001_data.aspx"

    def one(code):
        out = {"code": code}
        for yy in years:
            try:
                j = _get(base, dict(flag=4, cmp_cd=code, finGubun="MAIN", frq=0, sDT=asof,
                                    yymm=f"{yy}12", chartType="svg"), headers=WISE_H, tries=2)
            except Exception:
                continue
            d = {x["ACC_NM"]: x for x in j.get("JsonData", [])}
            for k, tag in (("EPS(원)", "eps"), ("영업이익(억원)", "op")):
                if k in d:
                    for v, s in (("VAL1", "now"), ("VAL2", "1w"), ("VAL3", "1m"), ("VAL4", "3m")):
                        out[f"{tag}{yy[2:]}_{s}"] = d[k][v]
        return out

    with ThreadPoolExecutor(8) as ex:
        return pd.DataFrame(list(ex.map(one, codes)))
