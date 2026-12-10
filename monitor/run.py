"""매 거래일 실행. 사용: python -m monitor.run [--asof YYYYMMDD] [--force] [--no-nh]"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import analyze as A
from . import collect as C

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
KST = timezone(timedelta(hours=9))
MIN_MCAP = 1000  # 억원


def pct(x, d=0):
    return "-" if pd.isna(x) else f"{x * 100:+.{d}f}%"


def fmt_rows(df, cols):
    head = "| " + " | ".join(c for c, _ in cols) + " |\n|" + "---|" * len(cols) + "\n"
    body = "".join("| " + " | ".join(f(r) for _, f in cols) + " |\n" for _, r in df.iterrows())
    return head + body


STOCK_COLS = [
    ("종목", lambda r: f"{r['name']}({r.code})" + (" [추격 위험]" if r.get("hot") else "")),
    ("업종", lambda r: r.ind),
    ("시총(억)", lambda r: f"{r.mcap:,.0f}"),
    ("RS", lambda r: str(r.RS)),
    ("1M", lambda r: pct(r.r1m)),
    ("고점대비", lambda r: f"{r.pct_hi * 100:.0f}%"),
    ("RS선", lambda r: ("신고가" if r.rsl_newhi5 else f"{r.rsl_hi * 100:.0f}%") + ("(지수 하락 효과)" if not r.get("price_ok", True) else "")),
    ("거래대금(억,20일)", lambda r: f"{r.val20:,.0f}"),
    ("거래대금증가", lambda r: f"{r.val_ratio:.1f}배"),
    ("EPS27 1M", lambda r: pct(r.eps_1m, 1)),
    ("EPS27 3M", lambda r: pct(r.eps_3m, 1) if r.has_cns else "없음"),
    ("외인20일(억)", lambda r: "-" if pd.isna(r.get("frgn20")) else f"{r.frgn20:+,.0f}"),
    ("기관20일(억)", lambda r: "-" if pd.isna(r.get("inst20")) else f"{r.inst20:+,.0f}"),
]


def contrib_txt(c):
    sh = "-" if c["share"] is None else f"{c['share'] * 100:.0f}%"
    return f"{c['name']}({pct(c['r1m'])}, 기여 {sh})"


def build_report(asof, mk, m, it, dif, src_stat, prev_asof, drivers=None):
    L = [f"# 주도업종 모니터 {asof[:4]}-{asof[4:6]}-{asof[6:]}", ""]
    L.append("## 시장")
    bull = m.regime.iloc[0] == "강세"
    L.append(f"- 국면: {'강세' if bull else '약세'} (코스피 {'50일선 위' if bull else '50일선 아래'}). "
             + ("후보 신호를 그대로 활용할 수 있는 국면입니다." if bull else
                "약세 국면이라 확정 단계를 내지 않으며, 후보는 관찰 목록으로 봅니다(백테스트상 약세 국면 후보는 평균 미달)."))
    for k, v in mk.items():
        L.append(f"- {k} {v['close']:,.2f} ({pct(v['chg1d'], 2)}), 52주 고점 대비 {pct(v['dd_52w'], 1)}, "
                 f"최근 저점({v['trough_date']}) 대비 {pct(v['from_trough'], 1)}, 1개월 {pct(v['r1m'], 1)}, "
                 f"50일선 {'위' if v['above50'] else '아래'}")
    L.append(f"- 대상 {len(m)}개 중 10일 내 52주 신고가 {int(m.newhi10.sum())}개, "
             f"5일 내 RS선 신고가 {int(m.rsl_newhi5.sum())}개")
    L.append(f"- 단계: 확정 {(m.stage == '확정').sum()}, 후보 {(m.stage == '후보').sum()}, "
             f"이익선행 {(m.stage == '이익선행').sum()}")
    L.append("")
    L.append("## 주도 업종 상위 10 (점수순, 괄호는 전일 순위)")
    t = it.head(10).copy()
    rows = []
    for rank, (ind, r) in enumerate(t.iterrows(), 1):
        pr = dif["ind_rank"].get(ind)
        rows.append(f"| {rank} ({pr if pr else '신규' if prev_asof else '-'}) | {ind} | {r.score:.0f} | {int(r.n)} | "
                    f"{int(r.newhi10)} | {int(r.rsl_newhi5)} | {r.RS_med:.0f} | "
                    f"{'-' if pd.isna(r.eps_up) else f'{r.eps_up * 100:.0f}%'} | {r.val_ratio:.2f}배 | "
                    f"{int(r.cand)}/{int(r.conf)} |"
                    + (f" {r.frgn20:+,.0f} / {r.inst20:+,.0f} |" if "frgn20" in r else ""))
    hdr = "| 순위 | 업종 | 점수 | 종목수 | 신고가 | RS선신고가 | RS중앙 | EPS상향비율 | 거래대금증가 | 후보/확정 |"
    if "frgn20" in t:
        hdr += " 외인/기관20일(억) |"
    L += [hdr, "|" + "---|" * (hdr.count("|") - 1)] + rows
    L.append("")

    if drivers:
        L.append("## 업종 내부 분해 (상위 5개, 원인 조사의 출발점)")
        for ind in list(drivers)[:5]:
            d = drivers[ind]
            cs = ", ".join(contrib_txt(c) for c in d["contributors"][:5])
            L.append(f"- {ind}: 시총가중 1개월 {pct(d['cw_r1m'], 1)}, 상승 종목 {d['breadth_up']*100:.0f}%, "
                     f"50일선 위 {d['breadth_50']*100:.0f}%, {d['pattern']}. 기여 상위: {cs}. "
                     f"EPS 상향 {d['eps_up_n']}/{d['cns_n']}개(컨센서스 보유 기준)")
        L.append("")

    def sect(title, df, n):
        L.append(f"## {title} ({len(df)}개)")
        if len(df):
            L.append(fmt_rows(df.head(n), STOCK_COLS))
        else:
            L.append("해당 없음\n")

    sect("확정 (가격, 이익, 업종 동반, 수급 모두 충족)", m[m.stage == "확정"].sort_values("score", ascending=False), 30)
    cand_label = "후보" if (m.regime.iloc[0] == "강세") else "후보(관찰)"
    sect(f"{cand_label}: 중형과 대형 (점수 상위)", m[(m.stage == "후보") & (m.tier != "소형")].sort_values("score", ascending=False), 25)
    sect(f"{cand_label}: 소형 3,000억 미만 (변동성 큼)", m[(m.stage == "후보") & (m.tier == "소형")].sort_values("score", ascending=False), 15)
    sect("이익선행 (EPS 상향, 주가 미반영)", m[m.stage == "이익선행"].sort_values("eps_3m", ascending=False), 15)

    nm = dict(zip(m.code, m.name))
    L.append("## 전일 대비 변화" + (f" (기준 {prev_asof})" if prev_asof else " (첫 실행이라 비교 없음)"))
    st = dict(zip(m.code, m.stage))
    for key, label in (("new", "신규 진입"), ("up", "단계 상승"), ("down", "단계 하락"), ("out", "후보 이탈")):
        items = dif[key]
        txt = ", ".join(f"{nm.get(c, c)}({st.get(c) or '이탈'})" for c in items[:40]) or "없음"
        L.append(f"- {label} {len(items)}개: {txt}")
    L.append("")
    L.append("## 교체 경고")
    if dif["warn"]:
        for w in dif["warn"][:30]:
            L.append(f"- {nm.get(w['code'], w['code'])}({w['code']}): {', '.join(w['why'])}")
    else:
        L.append("- 없음")
    L.append("")
    L.append("## 데이터")
    L.append(f"- 일봉 출처: {src_stat}")
    L.append("- 기준: RS는 3, 6, 9, 12개월 가중 수익률 백분위. 후보 = RS 80 이상, RS선 1년 고점의 95% 이상, "
             "20일 평균 거래대금 30억 이상, 50일선 위. 확정 = 후보 + 52주 고점 90% 이상 + 2027 EPS 3개월 상향 "
             "+ 같은 업종 후보 3개 이상 + 외국인 또는 기관 20일 순매수 + 강세 국면.")
    L.append("- 추격 위험: 1개월 +50% 초과 또는 50일선 괴리 30% 초과(점수 감점). 업종 순위는 종목 6개 이상 업종만. "
             "근거: 2023년 9월~2026년 9월 백테스트(research/backtest_20261209).")
    L.append("- EPS는 와이즈리포트(FnGuide) 2027년 컨센서스, 업종은 네이버 세부 업종 기준.")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-nh", action="store_true")
    a = ap.parse_args()

    today = datetime.now(KST).strftime("%Y%m%d")
    idx = C.index_bars()
    last = idx["KOSPI"].date.max()
    asof = a.asof or last
    if not a.asof and last != today and not a.force:
        print(f"휴장 또는 데이터 미갱신(최근 {last}, 오늘 {today}). 종료.")
        return
    out_dir = DATA / "daily" / asof
    out_dir.mkdir(parents=True, exist_ok=True)

    use_nh = C.nh_available() and not a.no_nh
    try:
        uni = C.universe_nh(MIN_MCAP)
        uni_src = "NH 종목마스터"
    except Exception as e:
        C.log("NH 종목마스터 실패, 네이버로 대체:", e)
        uni, uni_src = C.universe_naver(MIN_MCAP), "네이버"
    C.log(f"대상 {len(uni)}개 ({uni_src}), NH API {'사용' if use_nh else '미사용'}")

    bars, src, inv = C.collect_bars(uni, use_nh)
    try:
        ind = C.industries_naver()
    except Exception as e:
        C.log("네이버 업종 실패:", e)
        ind = C.industries_nh(uni.code) if use_nh else {}

    m = A.stock_metrics(bars, idx, uni, asof)
    m["ind"] = m.code.map(ind).fillna("기타")
    if inv:
        f = pd.DataFrame([{"code": k, **v} for k, v in inv.items() if v])
        if len(f):
            m = m.merge(f, on="code", how="left")
    pool = m[m.val20 >= A.VAL_MIN].code.tolist()
    cns = C.consensus(pool, asof)
    m = A.add_consensus(m, cns)
    bull = bool(idx["KOSPI"][idx["KOSPI"].date <= asof].c.iloc[-1] > idx["KOSPI"][idx["KOSPI"].date <= asof].c.tail(50).mean())
    m = A.stages(m, bull)
    it = A.industry_table(m)
    drivers = A.industry_drivers(m, it)

    state_f = DATA / "state.json"
    prev = json.loads(state_f.read_text()) if state_f.exists() else None
    if prev and prev.get("asof") == asof:          # 같은 날 재실행이면 그 전 상태와 비교
        prev = prev.get("prev")
    dif = A.diff_vs_prev(m, it, prev)
    mk = A.market_state(idx, asof)

    s = pd.Series(src).value_counts().to_dict()
    src_stat = ", ".join(f"{k} {v}" for k, v in s.items()) + f" / 종목목록 {uni_src}"
    rep = build_report(asof, mk, m, it, dif, src_stat, prev.get("asof") if prev else None, drivers)

    m.drop(columns=[c for c in m.columns if c.startswith(("eps26", "op26"))], errors="ignore") \
        .to_csv(out_dir / "stocks.csv.gz", index=False, compression="gzip", float_format="%.4f")
    it.to_csv(out_dir / "industries.csv", float_format="%.4f")
    (out_dir / "industry_drivers.json").write_text(json.dumps(drivers, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "report.md").write_text(rep, encoding="utf-8")
    new_state = {
        "asof": asof,
        "stage": {c: s for c, s in zip(m.code, m.stage) if s},
        "ind_rank": {ind: i + 1 for i, ind in enumerate(it.index[:30])},
        "nh_used": use_nh and any(v == "nh" for v in src.values()),
    }
    new_state["prev"] = {k: v for k, v in (prev or {}).items() if k != "prev"} or None
    state_f.write_text(json.dumps(new_state, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "latest.json").write_text(json.dumps({"asof": asof, "report": f"data/daily/{asof}/report.md",
                                                  "generated_kst": datetime.now(KST).isoformat(timespec="minutes")},
                                                 ensure_ascii=False), encoding="utf-8")
    print(rep)


if __name__ == "__main__":
    main()
