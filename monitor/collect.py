"""데이터 수집.

우선순위
- 종목 목록, 시가총액: NH 종목마스터(m_new_stock, 인증 불필요) → 실패 시 네이버
- 일봉: NH 기간별 시세 → 액면분할 등 가격 단절이 있거나 실패한 종목은 네이버 수정주가로 대체
- 투자자별 순매수: NH 투자자 동향(외국인, 기관). NH를 못 쓰면 생략
- 세부 업종: 네이버 업종(79개 내외). 실패 시 NH 업종명(KRX 업종)
- 지수: 네이버(KOSPI, KOSDAQ)
- EPS 컨센서스 추이: 와이즈리포트(FnGuide 기반)
"""
from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0"}
WISE_H = {**UA, "Referer": "https://navercomp.wisereport.co.kr/", "X-Requested-With": "XMLHttpRequest"}
BARS = 270
NH_WORKERS = int(os.environ.get("NH_WORKERS", "4"))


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
def universe_nh(min_mcap: float) -> pd.DataFrame:
    from nhplug.instruments import load_master

    m = load_master("m_new_stock")
    df = pd.DataFrame({
        "code": m["sCode"].str.strip(),
        "name": m["sKorName"].str.strip().str.lstrip("*#&@^ "),
        "mkt": m["sMarket"].str.strip().map({"1": "KOSPI", "4": "KOSDAQ"}),
        "mcap": pd.to_numeric(m["prdy_avls"], errors="coerce"),  # 억원
        "krx_ind": m["sUpCodeL"].str.strip(),
        "stop": m["eStop"].str.strip(),
    })
    df = df[df.mkt.notna() & (df.krx_ind != "000000") & (df.krx_ind != "")]   # ETF, ETN 제외
    return _filter_universe(df, min_mcap)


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
def nh_available() -> bool:
    return bool(os.environ.get("NHPLUG_APP_KEY") and os.environ.get("NHPLUG_APP_SECRET"))


def bars_nh(code: str) -> tuple[pd.DataFrame | None, str]:
    """NH 기간별 시세. (DataFrame, 상태). 가격 단절이 있으면 None과 사유를 돌려준다."""
    from nhplug import paginate

    rows = []
    inp = {"market_cd": "KRX", "iem_cd": code, "gubun": "1", "array_cnt": "300", "view_main_yn": "Y"}
    for page in paginate("/krstock/quote/v1/period", inp, max_pages=3):
        rows += page.get("Output_1") or []
        if len(rows) >= BARS:
            break
    if not rows:
        return None, "empty"
    df = pd.DataFrame(rows)
    for c in ("stck_oprc", "stck_hgpr", "stck_lwpr", "stck_prpr", "vol", "tr_pbmn"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.rename(columns={"bsop_date": "date", "stck_oprc": "o", "stck_hgpr": "h", "stck_lwpr": "l",
                            "stck_prpr": "c", "vol": "v", "tr_pbmn": "amt"})
    df = df.sort_values("date").drop_duplicates("date").tail(BARS)
    # 액면분할, 병합, 감자 등은 수정주가가 아니면 수익률이 왜곡되므로 네이버로 넘긴다
    if "fcam_mod_cls_code" in df and (df["fcam_mod_cls_code"].fillna("00").astype(str).str.strip()
                                      .isin(["", "0", "00"]) == False).any():
        return None, "split"
    if "flng_cls_code" in df:
        lk = df["flng_cls_code"].fillna("0").astype(str).str.strip()
        rate = pd.to_numeric(df.get("prtt_rate"), errors="coerce").fillna(0).abs()
        if ((~lk.isin(["", "0", "00", "2", "02"])) & (rate >= 5)).any():   # 배당락 외 큰 락
            return None, "lock"
    return df[["date", "o", "h", "l", "c", "v", "amt"]].reset_index(drop=True), "nh"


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


def investor_nh(code: str, asof: str | None = None) -> dict:
    from nhplug import call

    d = call("/krstock/quote/v1/currentInvestor", {"market_cd": "KRX", "iem_cd": code, "array_cnt": "25"})
    rows = d.get("Output_0") or []
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    if asof and "bsop_date1" in df:                       # 기준일 이후(장중 포함) 행 제외
        dt = df["bsop_date1"].astype(str).str.strip()
        if dt.str.fullmatch(r"\d{8}").all():
            df = df[dt <= asof]
    df = df.head(20).reset_index(drop=True)
    if df.empty:
        return {}
    for c in ("stck_prpr", "frgn_ntby_qty", "gigwan", "for_rate"):
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    px = df.stck_prpr
    return {
        "frgn20": float((df.frgn_ntby_qty * px).sum() / 1e8),     # 억원(종가 근사)
        "inst20": float((df.gigwan * px).sum() / 1e8),
        "frgn5": float((df.frgn_ntby_qty.head(5) * px.head(5)).sum() / 1e8),
        "inst5": float((df.gigwan.head(5) * px.head(5)).sum() / 1e8),
        "frgn_days": int((df.frgn_ntby_qty.head(10) > 0).sum()),
        "inst_days": int((df.gigwan.head(10) > 0).sum()),
        "for_rate": float(df.for_rate.iloc[0]) if df.for_rate.notna().any() else None,
        "for_rate_chg20": float(df.for_rate.iloc[0] - df.for_rate.iloc[-1]) if df.for_rate.notna().all() else None,
    }


def collect_bars(uni: pd.DataFrame, use_nh: bool, asof: str | None = None) -> tuple[dict, dict, dict]:
    bars, src, inv = {}, {}, {}
    codes = list(uni.code)
    if use_nh:
        from nhplug import NhplugError

        t0 = time.time()
        ok_nh = True
        try:                                   # 토큰을 한 번만 발급받도록 먼저 1건 순차 호출
            df, why = bars_nh(codes[0])
        except NhplugError as e:
            log("NH API 사용 불가:", e.category, e.message)
            ok_nh = False

        def one(code):
            try:
                df, why = bars_nh(code)
                iv = investor_nh(code, asof)
                return code, df, why, iv, None
            except NhplugError as e:
                return code, None, f"err:{e.category}", {}, e
            except Exception as e:             # 응답 형식 이상 등
                return code, None, "err:parse", {}, e

        if ok_nh:
            fail = 0
            with ThreadPoolExecutor(NH_WORKERS) as ex:   # SDK 스로틀(초당 4회)은 스레드 간 공유
                for i, (code, df, why, iv, err) in enumerate(ex.map(one, codes)):
                    if df is not None:
                        bars[code], src[code] = df, "nh"
                    else:
                        src[code] = why
                    if iv:
                        inv[code] = iv
                    if err is not None:
                        fail += 1
                    if i % 200 == 0:
                        log(f"NH {i}/{len(codes)} 실패 {fail} 경과 {time.time() - t0:.0f}초")
            log(f"NH 완료 {time.time() - t0:.0f}초, 실패 {fail}")
    rest = [c for c in codes if c not in bars]
    log(f"NH 일봉 {len(bars)}개, 네이버 대체 {len(rest)}개")

    def nv(c):
        try:
            return c, bars_naver(c)
        except Exception:
            return c, None

    with ThreadPoolExecutor(8) as ex:
        for c, df in ex.map(nv, rest):
            if df is not None and len(df):
                bars[c] = df
                src[c] = "naver" if not src.get(c) or src[c].startswith("err") else f"naver({src[c]})"
    return bars, src, inv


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


def industries_nh(codes) -> dict:
    """네이버 업종을 못 받을 때만 사용. 종목당 1회 호출."""
    from nhplug import call

    out = {}
    for c in codes:
        try:
            d = call("/krstock/quote/v1/period",
                     {"market_cd": "KRX", "iem_cd": c, "gubun": "1", "array_cnt": "1", "view_main_yn": "Y"})
            o = d.get("Output_0") or {}
            if isinstance(o, list):
                o = o[0] if o else {}
            out[c] = (o.get("bstp_kor_isnm") or "").strip() or "기타"
        except Exception:
            pass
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
