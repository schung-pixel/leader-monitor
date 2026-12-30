"""메일 본문 생성(모바일 Gmail 다크 모드용 HTML + plain text).

사용: python -m monitor.mail --asof YYYYMMDD [--notes notes.json] --out /tmp/mail
notes.json(선택, Claude가 작성):
  {"headline": "한 줄 요약", "bullets": ["해석 1", ...],
   "theme_notes": {"테마명": "한 줄"}, "industry_notes": {"업종명": "한 줄"}, "stock_notes": {"종목코드": "한 줄"},
   "reasons": [{"kind": "업종|종목", "target": "이름", "drivers": ["실적", "정책"],
                "verdict": "지속형|테마형|판단 보류", "text": "1~2문장", "status": "신규 조사|기존 유지",
                "links": [{"label": "출처명", "url": "https://..."}]}],
   "surge_notes": {"묶음ID": "상승 논리 한 줄"},
   "weekly": {"title": "주간 심층", "items": [{"title": "업종명", "verdict": "...", "drivers": [...],
              "body": "단락", "risks": "위험 요인", "links": [...]}]}}
출력: <out>.html, <out>.txt, <out>.subject
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

import pandas as pd

from .history import prev_state
from . import surge as SG

ROOT = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/schung-pixel/leader-monitor"
APP_URL = "https://schung-pixel.github.io/leader-monitor/"

FONT = "font-family:-apple-system,'Apple SD Gothic Neo','Noto Sans KR',sans-serif;"
WRAP = f"{FONT}margin:0;padding:12px 10px;line-height:1.55;font-size:15px;"
H2 = "margin:22px 0 8px;padding:0 0 6px;font-size:17px;font-weight:800;border-bottom:3px solid #8a8a8a;"
ITEM = "margin:0;padding:10px 0;border-bottom:1px solid #8a8a8a55;"
TITLE = "font-size:16px;font-weight:700;margin:0;"
NUM = "font-size:14px;font-weight:600;margin:3px 0 0;color:#4f8fd6;"
DESC = "font-size:14px;margin:3px 0 0;opacity:.85;"
BTN = ("display:inline-block;margin:6px 6px 0 0;padding:8px 14px;border:1.5px solid #4f8fd6;"
       "border-radius:6px;color:#4f8fd6;font-weight:700;font-size:14px;text-decoration:none;")
BADGE_C = {"주도 전 단계": "#9b59b6", "주도 전환": "#2e9e5b", "종료(주도 미전환)": "#8a8a8a", "계기 미확인": "#8a8a8a",
           "추격 위험": "#d1453b", "관찰": "#8a8a8a", "강세": "#2e9e5b", "약세": "#d1453b",
           "지속형": "#2e9e5b", "테마형": "#c98a1b", "판단 보류": "#8a8a8a",
           "확정": "#2e9e5b", "후보": "#4f8fd6", "이익선행": "#c98a1b", "경고": "#d1453b", "조건 충족": "#2e9e5b", "조건 미달": "#8a8a8a",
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


def links_html(links):
    return "".join(f'<a href="{esc(l["url"])}" style="{BTN}padding:5px 10px;font-size:12px;">{esc(l.get("label") or "출처")}</a>'
                   for l in (links or []) if l.get("url"))


def links_txt(links):
    return [f"   출처: {l.get('label') or ''} {l['url']}" for l in (links or []) if l.get("url")]


def build(asof: str, notes: dict):
    d = ROOT / "data" / "daily" / asof
    m = pd.read_csv(d / "stocks.csv.gz", dtype={"code": str})
    m["stage"] = m.stage.fillna("")
    for col, dv in (("hot", False), ("tier", ""), ("regime", "")):
        if col not in m:
            m[col] = dv
    m["hot"] = m.hot.fillna(False).astype(bool)
    regime = m.regime.iloc[0] if len(m) and m.regime.iloc[0] else ""
    cand_tag = "관찰" if regime == "약세" else "후보"
    it = pd.read_csv(d / "industries.csv", index_col=0)
    prev = prev_state(asof) or {}
    prev_rank = prev.get("ind_rank", {})
    prev_trank = prev.get("theme_rank", {})
    prev_stage = prev.get("stage", {})
    tt = pd.read_csv(d / "themes.csv", index_col=0) if (d / "themes.csv").exists() else pd.DataFrame()
    tdrv = json.loads((d / "theme_drivers.json").read_text(encoding="utf-8")) if (d / "theme_drivers.json").exists() else {}
    for col in ("theme", "themes"):
        m[col] = m[col].fillna("") if col in m else ""
    tmem = json.loads((d / "theme_members.json").read_text(encoding="utf-8")) if (d / "theme_members.json").exists() else {}
    tnote = notes.get("theme_notes", {})
    top_name = tt.index[0] if len(tt) else it.index[0]
    nm = dict(zip(m.code, m.name))
    inote = notes.get("industry_notes", {})
    snote = notes.get("stock_notes", {})
    ymd = f"{asof[:4]}-{asof[4:6]}-{asof[6:]}"

    if notes.get("logics"):  # 논리 중심 축약 형식(monitor/mail_brief.py)
        from . import mail_brief
        h, t = mail_brief.build(asof, notes, m, regime, (d / "report.md").read_text(encoding="utf-8"))
        subject = (f"[주도업종] {asof[4:6]}/{asof[6:]} {regime + ', ' if regime else ''}"
                   f"{notes.get('subject') or '1위 ' + top_name}")
        return subject, h, t

    H, T = [], []
    H.append(f'<div style="{WRAP}">')
    H.append(f'<p style="margin:0;font-size:13px;opacity:.7;">주도업종 모니터 | 기준 {ymd} 종가</p>')
    head = notes.get("headline") or f"주도 {'테마' if len(tt) else '업종'} 1위 {top_name}"
    H.append(f'<p style="margin:4px 0 0;font-size:19px;font-weight:800;">{esc(head)}</p>')
    T += [f"주도업종 모니터 | 기준 {ymd} 종가", head]
    if regime:
        rtxt = ("강세 국면(코스피 50일선 위): 후보 신호를 그대로 활용할 수 있는 국면입니다." if regime == "강세" else
                "약세 국면(코스피 50일선 아래): 확정 단계를 내지 않고 후보는 관찰 목록으로 봅니다. 과거 3년 백테스트에서 이 국면의 후보는 평균에 못 미쳤습니다.")
        H.append(f'<p style="{DESC}opacity:1;margin-top:8px;">{badge(regime)} {esc(rtxt.split(": ", 1)[1])}</p>')
        T.append(f"[{regime}] {rtxt.split(': ', 1)[1]}")
    T.append("")

    if notes.get("bullets"):
        H.append(f'<p style="{H2}">오늘의 해석</p>')
        T.append("■ 오늘의 해석")
        for b in notes["bullets"]:
            H.append(f'<p style="{ITEM}{DESC}opacity:1;">{esc(b)}</p>')
            T.append(f"- {b}")
        T.append("")

    if notes.get("reasons"):
        H.append(f'<p style="{H2}">상승 이유</p>')
        T.append("■ 상승 이유")
        for r in notes["reasons"]:
            drv = ", ".join(r.get("drivers") or [])
            meta = f"{r.get('kind', '')} | 동인: {drv or '-'}" + (" | 기존 판단 유지" if r.get("status") == "기존 유지" else "")
            H.append(f'<div style="{ITEM}"><p style="{TITLE}">{esc(r.get("target", ""))}{badge(r.get("verdict") or "판단 보류")}</p>'
                     f'<p style="{NUM}">{esc(meta)}</p><p style="{DESC}opacity:1;">{esc(r.get("text", ""))}</p>'
                     f'{links_html(r.get("links"))}</div>')
            T += [f"- {r.get('target', '')} [{r.get('verdict') or '판단 보류'}]", f"   {meta}", f"   {r.get('text', '')}"]
            T += links_txt(r.get("links"))
        T.append("")

    wk = notes.get("weekly") or {}
    if wk.get("items"):
        H.append(f'<p style="{H2}">{esc(wk.get("title") or "주간 심층")}</p>')
        T.append(f"■ {wk.get('title') or '주간 심층'}")
        for w in wk["items"]:
            drv = ", ".join(w.get("drivers") or [])
            H.append(f'<div style="{ITEM}"><p style="{TITLE}">{esc(w.get("title", ""))}{badge(w.get("verdict") or "판단 보류")}</p>'
                     + (f'<p style="{NUM}">동인: {esc(drv)}</p>' if drv else "")
                     + f'<p style="{DESC}opacity:1;">{esc(w.get("body", ""))}</p>'
                     + (f'<p style="{DESC}"><b>위험 요인</b> {esc(w["risks"])}</p>' if w.get("risks") else "")
                     + f'{links_html(w.get("links"))}</div>')
            T += [f"- {w.get('title', '')} [{w.get('verdict') or '판단 보류'}]"] + ([f"   동인: {drv}"] if drv else [])
            T += [f"   {w.get('body', '')}"] + ([f"   위험 요인: {w['risks']}"] if w.get("risks") else [])
            T += links_txt(w.get("links"))
        T.append("")

    snotes = notes.get("surge_notes", {})
    srows = [r for r in SG.view(asof) if r["hit_today"] or r["status"] != "추적 중" or r["elapsed"] <= SG.TRACK_DAYS]
    if srows:
        H.append(f'<p style="{H2}">급등 묶음 (주도 전 단계)</p>')
        H.append(f'<p style="{DESC}">같은 논리로 묶인 종목이 하루에 여럿 급등한 흐름입니다. 주도 판정과 별개이며, 2~4주 안에 신고가와 후보가 따라오는지 추적합니다.</p>')
        T += ["■ 급등 묶음 (주도 전 단계)", "같은 논리로 묶인 종목이 하루에 여럿 급등한 흐름. 주도 판정과 별개이며 2~4주 추적."]
        for r in srows:
            x = r["today"]
            tag = "신규" if r["new_today"] else (f"D+{r['elapsed']} 재급등" if r["hit_today"] else f"D+{r['elapsed']}")
            st = "주도 전 단계" if r["status"] == "추적 중" else r["status"]
            b = badge(st) + (badge("신규") if r["new_today"] else "")
            if x:
                num = (f"{tag} | {x['n']}개 평균 {pct(x['avg_chg'], 1)} | 거래대금 {x['amt_sum']:,.0f}억 | "
                       f"고점 대비 중앙 {x['med_pct_hi'] * 100:.0f}% | 컨센서스 {x['cns_n']}개 | 추격 위험 {x['hot_n']}개")
                mem = ", ".join(f"{mm['name']} {pct(mm['chg1d'])}" for mm in x["members"][:8])
            else:
                num, mem = tag, ""
            dl = r["last"]
            trk = ("" if r["new_today"] or not dl else
                   f"첫날 이후 평균 {pct(dl['ret'], 1)}, 10일 신고가 {dl['newhi10']}개, RS선 신고가 {dl['rsl_newhi5']}개, 후보 {dl['cand']}개")
            def _cf(g):
                c = g.get("confirmed")
                return "" if c is None else (" (계기 확인)" if c is True else " (계기 미확인)")
            sub = " / ".join(f"{g.get('name')}: {', '.join(g.get('members', []))}{_cf(g)}" for g in r["subgroups"]) if r["subgroups"] else ""
            note = snotes.get(r["id"]) or r["logic"]
            cc = r["catalyst_confirmed"]
            cat = (f"계기: {r['catalyst']}" + ("" if cc is True else " (일부만 확인)" if cc == "일부" else " (확인 안 됨)")) if r["catalyst"] else ""
            descs = [z for z in (note, sub or (f"종목: {mem}" if mem else ""), cat, trk) if z]
            H.append(f'<div style="{ITEM}"><p style="{TITLE}">{esc(r["name"])}{b}</p><p style="{NUM}">{esc(num)}</p>'
                     + "".join(f'<p style="{DESC}{"opacity:1;" if i == 0 else ""}">{esc(z)}</p>' for i, z in enumerate(descs)) + "</div>")
            T += [f"- {r['name']} [{st}]", f"   {num}"] + [f"   {z}" for z in descs]
        T.append("")

    def group_sec(title, table, n, prev_r, has_prev, notes_by, drv, members_of):
        H.append(f'<p style="{H2}">{esc(title)}</p>')
        T.append(f"■ {title}")
        for i, (name, r) in enumerate(table.head(n).iterrows(), 1):
            pr = prev_r.get(name)
            mv = "" if not has_prev else (badge("신규") if not pr else (f" (전일 {pr}위)"))
            eps = "-" if pd.isna(r.eps_up) else f"{r.eps_up * 100:.0f}%"
            line = (f"점수 {r.score:.0f} | 신고가 {int(r.newhi10)}/{int(r.n)} | RS선 신고가 {int(r.rsl_newhi5)} | "
                    f"RS 중앙 {r.RS_med:.0f} | EPS 상향 {eps} | 거래대금 {r.val_ratio:.2f}배")
            if "frgn20" in r and pd.notna(r.frgn20):
                line += f" | 외인 {r.frgn20:+,.0f}억, 기관 {r.inst20:+,.0f}억"
            x = drv.get(name)
            dline = ""
            if x:
                cs = ", ".join(c["name"] + " " + ("-" if c["share"] is None else f"{c['share'] * 100:.0f}%")
                               for c in x["contributors"][:3])
                dline = f"{x['pattern'].split('(')[0]} | 시총가중 1개월 {pct(x['cw_r1m'], 1)}, 상승 종목 {x['breadth_up'] * 100:.0f}% | 상승 기여: {cs}"
            names = members_of(name)
            desc = notes_by.get(name) or (f"후보 이상: {', '.join(names[:6])}" if names else "후보 이상 종목 없음")
            sim = r.get("similar") if "similar" in r else ""
            if isinstance(sim, str) and sim:
                desc += f" (묶인 테마: {sim.replace(' | ', ', ')})"
            H.append(f'<div style="{ITEM}"><p style="{TITLE}">{i}. {esc(name)}{mv if mv.startswith("<") else esc(mv)}</p>'
                     f'<p style="{NUM}">{esc(line)}</p>' + (f'<p style="{DESC}opacity:1;">{esc(dline)}</p>' if dline else "")
                     + f'<p style="{DESC}">{esc(desc)}</p></div>')
            T.extend([f"{i}. {name}{'' if mv.startswith('<') else mv}{' [신규]' if mv.startswith('<') else ''}", f"   {line}"])
            T.extend(([f"   {dline}"] if dline else []) + [f"   {desc}"])
        T.append("")

    cands = m[m.stage.isin(["확정", "후보"])].sort_values("score", ascending=False)
    idrv = json.loads((d / "industry_drivers.json").read_text(encoding="utf-8")) if (d / "industry_drivers.json").exists() else {}
    if len(tt):
        group_sec("주도 테마 상위 5", tt, 5, prev_trank, bool(prev_trank), tnote, tdrv,
                  lambda k: list(cands[cands.code.isin(tmem.get(k, []))].name))
        group_sec("주도 업종 상위 3 (보조)", it, 3, prev_rank, bool(prev), inote, idrv,
                  lambda k: list(cands[cands.ind == k].name))
    else:
        group_sec("주도 업종 상위 5", it, 5, prev_rank, bool(prev), inote, idrv,
                  lambda k: list(cands[cands.ind == k].name))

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
                     f'{esc(r.theme or r.ind)}, 시총 {r.mcap:,.0f}억</span>{badge(tag)}{badge("추격 위험") if r.hot else ""}{extra}</p>'
                     f'<p style="{NUM}">{esc(stock_line(r))}</p>' + (f'<p style="{DESC}">{esc(desc)}</p>' if desc else "") + "</div>")
            T.append(f"- {r['name']}({r.theme or r.ind}, 시총 {r.mcap:,.0f}억) [{tag}]{' [추격 위험]' if r.hot else ''}{' [신규]' if prev and not ps else ''}")
            T.append(f"   {stock_line(r)}")
            if desc:
                T.append(f"   {desc}")
        if len(df) > n:
            H.append(f'<p style="{DESC}">외 {len(df) - n}개는 대시보드 참조</p>')
            T.append(f"외 {len(df) - n}개는 대시보드 참조")
        T.append("")

    stock_sec("확정", m[m.stage == "확정"].sort_values("score", ascending=False), 10, "확정")
    cd = m[m.stage == "후보"].sort_values("score", ascending=False)
    stock_sec(f"{cand_tag} 상위: 중형과 대형", cd[cd.tier != "소형"], 10, cand_tag)
    stock_sec(f"{cand_tag}: 소형 3,000억 미만 (변동성 큼)", cd[cd.tier == "소형"], 5, cand_tag)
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

    src = rep.split("- 일봉 출처: ", 1)[1].split("\n", 1)[0].split(" / NH API")[0] if "- 일봉 출처: " in rep else ""
    url = f"{APP_URL}#d={asof}&t=ov"
    H.append(f'<p style="{H2}">원자료</p>')
    H.append(f'<a href="{url}" style="{BTN}">대시보드</a>'
             f'<a href="{APP_URL}#d={asof}&t=st" style="{BTN}">종목 검색</a>'
             f'<a href="{APP_URL}#d={asof}&t=rs" style="{BTN}">상승 이유 기록</a>')
    H.append(f'<p style="{DESC}font-size:12px;margin-top:10px;">데이터: {esc(src)}. EPS는 와이즈리포트 2027년 컨센서스, '
             f'업종은 네이버 세부 업종. 규칙 기반 신호이며 투자 판단을 대신하지 않습니다.</p></div>')
    T += ["■ 원자료", f"대시보드: {url}", f"데이터: {src}", "규칙 기반 신호이며 투자 판단을 대신하지 않습니다."]

    n_conf = (m.stage == "확정").sum()
    n_cand = (m.stage == "후보").sum()
    subject = (f"[주도업종] {asof[4:6]}/{asof[6:]} {regime + ', ' if regime else ''}1위 {top_name}, "
               f"확정 {n_conf}, {cand_tag} {n_cand}")
    return subject, "\n".join(H), "\n".join(T)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof")
    ap.add_argument("--notes")
    ap.add_argument("--out", default="/tmp/leader_mail")
    ap.add_argument("--no-publish", action="store_true", help="공개 페이지(brief/) 자동 반영을 끔")
    a = ap.parse_args()
    asof = a.asof or json.loads((ROOT / "data" / "latest.json").read_text())["asof"]
    notes = json.loads(Path(a.notes).read_text(encoding="utf-8")) if a.notes else {}
    subj, h, t = build(asof, notes)
    Path(a.out + ".html").write_text(h, encoding="utf-8")
    Path(a.out + ".txt").write_text(t, encoding="utf-8")
    Path(a.out + ".subject").write_text(subj, encoding="utf-8")
    print(subj)
    print(f"{a.out}.html {len(h)}자, {a.out}.txt {len(t)}자")
    if notes.get("logics") and not a.no_publish:
        from . import publish
        print("공개 페이지(brief/) 자동 반영:", publish.run(asof, subj, h, t, notes.get("headline", "")))


if __name__ == "__main__":
    main()
