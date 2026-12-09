"""메일 본문 생성(모바일 Gmail 다크 모드용 HTML + plain text).

사용: python -m monitor.mail --asof YYYYMMDD [--notes notes.json] --out /tmp/mail
notes.json(선택, Claude가 작성):
  {"headline": "한 줄 요약", "bullets": ["해석 1", ...],
   "industry_notes": {"업종명": "한 줄"}, "stock_notes": {"종목코드": "한 줄"}}
출력: <out>.html, <out>.txt, <out>.subject
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/schung-pixel/leader-monitor"

FONT = "font-family:-apple-system,'Apple SD Gothic Neo','Noto Sans KR',sans-serif;"
WRAP = f"{FONT}margin:0;padding:12px 10px;line-height:1.55;font-size:15px;"
H2 = "margin:22px 0 8px;padding:0 0 6px;font-size:17px;font-weight:800;border-bottom:3px solid #8a8a8a;"
ITEM = "margin:0;padding:10px 0;border-bottom:1px solid #8a8a8a55;"
TITLE = "font-size:16px;font-weight:700;margin:0;"
NUM = "font-size:14px;font-weight:600;margin:3px 0 0;color:#4f8fd6;"
DESC = "font-size:14px;margin:3px 0 0;opacity:.85;"
BTN = ("display:inline-block;margin:6px 6px 0 0;padding:8px 14px;border:1.5px solid #4f8fd6;"
       "border-radius:6px;color:#4f8fd6;font-weight:700;font-size:14px;text-decoration:none;")
BADGE_C = {"확정": "#2e9e5b", "후보": "#4f8fd6", "이익선행": "#c98a1b", "경고": "#d1453b",
           "신규": "#8a63d2", "상승": "#2e9e5b", "하락": "#d1453b"}


def esc(x):
    return html.escape(str(x))


def badge(t):
    c = BADGE_C.get(t, "#8a8a8a")
    return (f'<span style="display:inline-block;margin-left:6px;padding:1px 7px;border:1.5px solid {c};'
            f'border-radius:10px;color:{c};font-size:12px;font-weight:700;vertical-align:2px;">{esc(t)}</span>')


def pct(x, d=0):
    return "-" if pd.isna(x) else f"{x * 100:+.{d}f}%"


def stock_line(r):
    p = [f"RS {int(r.RS)}", f"1M {pct(r.r1m)}", f"고점 {r.pct_hi * 100:.0f}%",
         "RS선 신고가" if r.rsl_newhi5 else f"RS선 {r.rsl_hi * 100:.0f}%",
         f"거래대금 {r.val20:,.0f}억({r.val_ratio:.1f}배)",
         f"EPS27 3M {pct(r.eps_3m, 1)}" if r.has_cns else "컨센서스 없음"]
    if "frgn20" in r and pd.notna(r.get("frgn20")):
        p.append(f"외인 {r.frgn20:+,.0f}억, 기관 {r.inst20:+,.0f}억(20일)")
    return " | ".join(p)


def build(asof: str, notes: dict):
    d = ROOT / "data" / "daily" / asof
    m = pd.read_csv(d / "stocks.csv.gz", dtype={"code": str})
    m["stage"] = m.stage.fillna("")
    it = pd.read_csv(d / "industries.csv", index_col=0)
    st = json.loads((ROOT / "data" / "state.json").read_text())
    prev = st.get("prev") or {}
    prev_rank = prev.get("ind_rank", {})
    prev_stage = prev.get("stage", {})
    nm = dict(zip(m.code, m.name))
    inote = notes.get("industry_notes", {})
    snote = notes.get("stock_notes", {})
    ymd = f"{asof[:4]}-{asof[4:6]}-{asof[6:]}"

    H, T = [], []
    H.append(f'<div style="{WRAP}">')
    H.append(f'<p style="margin:0;font-size:13px;opacity:.7;">주도업종 모니터 | 기준 {ymd} 종가</p>')
    head = notes.get("headline") or f"주도 업종 1위 {it.index[0]}"
    H.append(f'<p style="margin:4px 0 0;font-size:19px;font-weight:800;">{esc(head)}</p>')
    T += [f"주도업종 모니터 | 기준 {ymd} 종가", head, ""]

    if notes.get("bullets"):
        H.append(f'<p style="{H2}">오늘의 해석</p>')
        T.append("■ 오늘의 해석")
        for b in notes["bullets"]:
            H.append(f'<p style="{ITEM}{DESC}opacity:1;">{esc(b)}</p>')
            T.append(f"- {b}")
        T.append("")

    # 업종
    H.append(f'<p style="{H2}">주도 업종 상위 5</p>')
    T.append("■ 주도 업종 상위 5")
    cand_by_ind = m[m.stage.isin(["확정", "후보"])].sort_values("score", ascending=False).groupby("ind").name.apply(list)
    for i, (ind, r) in enumerate(it.head(5).iterrows(), 1):
        pr = prev_rank.get(ind)
        mv = "" if not prev else (badge("신규") if not pr else (f" (전일 {pr}위)"))
        eps = "-" if pd.isna(r.eps_up) else f"{r.eps_up * 100:.0f}%"
        line = (f"점수 {r.score:.0f} | 신고가 {int(r.newhi10)}/{int(r.n)} | RS선 신고가 {int(r.rsl_newhi5)} | "
                f"RS 중앙 {r.RS_med:.0f} | EPS 상향 {eps} | 거래대금 {r.val_ratio:.2f}배")
        if "frgn20" in r and pd.notna(r.frgn20):
            line += f" | 외인 {r.frgn20:+,.0f}억, 기관 {r.inst20:+,.0f}억"
        names = cand_by_ind.get(ind, [])
        desc = inote.get(ind) or (f"후보 이상: {', '.join(names[:6])}" if names else "후보 이상 종목 없음")
        H.append(f'<div style="{ITEM}"><p style="{TITLE}">{i}. {esc(ind)}{mv if mv.startswith("<") else esc(mv)}</p>'
                 f'<p style="{NUM}">{esc(line)}</p><p style="{DESC}">{esc(desc)}</p></div>')
        T += [f"{i}. {ind}{'' if mv.startswith('<') else mv}{' [신규]' if mv.startswith('<') else ''}", f"   {line}", f"   {desc}"]
    T.append("")

    def stock_sec(title, df, n, tag):
        H.append(f'<p style="{H2}">{esc(title)} ({len(df)}개)</p>')
        T.append(f"■ {title} ({len(df)}개)")
        if not len(df):
            H.append(f'<p style="{DESC}">해당 없음</p>')
            T.extend(["해당 없음", ""])
            return
        for _, r in df.head(n).iterrows():
            ps = prev_stage.get(r.code, "")
            extra = ""
            if prev and not ps:
                extra = badge("신규")
            elif prev and ps and ps != r.stage:
                extra = badge("상승" if (ps, r.stage) in (("후보", "확정"), ("이익선행", "후보"), ("이익선행", "확정")) else "하락")
            desc = snote.get(r.code, "")
            H.append(f'<div style="{ITEM}"><p style="{TITLE}">{esc(r["name"])} <span style="font-weight:400;font-size:13px;opacity:.7;">'
                     f'{esc(r.ind)}, 시총 {r.mcap:,.0f}억</span>{badge(tag)}{extra}</p>'
                     f'<p style="{NUM}">{esc(stock_line(r))}</p>' + (f'<p style="{DESC}">{esc(desc)}</p>' if desc else "") + "</div>")
            T.append(f"- {r['name']}({r.ind}, 시총 {r.mcap:,.0f}억) [{tag}]{' [신규]' if prev and not ps else ''}")
            T.append(f"   {stock_line(r)}")
            if desc:
                T.append(f"   {desc}")
        if len(df) > n:
            H.append(f'<p style="{DESC}">외 {len(df) - n}개는 전체 보고서 참조</p>')
            T.append(f"외 {len(df) - n}개는 전체 보고서 참조")
        T.append("")

    stock_sec("확정", m[m.stage == "확정"].sort_values("score", ascending=False), 10, "확정")
    stock_sec("후보 상위", m[m.stage == "후보"].sort_values("score", ascending=False), 10, "후보")
    stock_sec("이익선행 상위", m[m.stage == "이익선행"].sort_values("eps_3m", ascending=False), 5, "이익선행")

    # 변화와 경고
    H.append(f'<p style="{H2}">변화와 경고</p>')
    T.append("■ 변화와 경고")
    rep = (d / "report.md").read_text(encoding="utf-8")
    chg = rep.split("## 전일 대비 변화", 1)[1].split("## 데이터", 1)[0]
    for ln in chg.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("("):
            continue
        if ln.startswith("## "):
            H.append(f'<p style="{TITLE}margin-top:10px;">{esc(ln[3:])}{badge("경고")}</p>')
            T.append(ln[3:])
            continue
        if ln.startswith("- "):
            H.append(f'<p style="{DESC}opacity:1;">{esc(ln[2:])}</p>')
            T.append(ln)
    T.append("")

    src = rep.split("- 일봉 출처: ", 1)[1].split("\n", 1)[0] if "- 일봉 출처: " in rep else ""
    url = f"{REPO_URL}/blob/main/data/daily/{asof}/report.md"
    H.append(f'<p style="{H2}">원자료</p>')
    H.append(f'<a href="{url}" style="{BTN}">전체 보고서</a>'
             f'<a href="{REPO_URL}/tree/main/data/daily/{asof}" style="{BTN}">종목별 지표</a>')
    H.append(f'<p style="{DESC}font-size:12px;margin-top:10px;">데이터: {esc(src)}. EPS는 와이즈리포트 2027년 컨센서스, '
             f'업종은 네이버 세부 업종. 규칙 기반 신호이며 투자 판단을 대신하지 않습니다.</p></div>')
    T += ["■ 원자료", f"전체 보고서: {url}", f"데이터: {src}", "규칙 기반 신호이며 투자 판단을 대신하지 않습니다."]

    n_conf = (m.stage == "확정").sum()
    n_cand = (m.stage == "후보").sum()
    subject = f"[주도업종] {asof[4:6]}/{asof[6:]} 1위 {it.index[0]}, 확정 {n_conf}, 후보 {n_cand}"
    return subject, "\n".join(H), "\n".join(T)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof")
    ap.add_argument("--notes")
    ap.add_argument("--out", default="/tmp/leader_mail")
    a = ap.parse_args()
    asof = a.asof or json.loads((ROOT / "data" / "latest.json").read_text())["asof"]
    notes = json.loads(Path(a.notes).read_text(encoding="utf-8")) if a.notes else {}
    subj, h, t = build(asof, notes)
    Path(a.out + ".html").write_text(h, encoding="utf-8")
    Path(a.out + ".txt").write_text(t, encoding="utf-8")
    Path(a.out + ".subject").write_text(subj, encoding="utf-8")
    print(subj)
    print(f"{a.out}.html {len(h)}자, {a.out}.txt {len(t)}자")


if __name__ == "__main__":
    main()
