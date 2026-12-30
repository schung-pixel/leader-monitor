"""논리 중심 축약 메일(2026-12-23). notes.json 에 "logics" 가 있으면 monitor.mail 이 이 형식을 씁니다.

추가 notes 항목:
  "market": "코스피 ... | 코스닥 ...",
  "bullets": [{"lead": "핵심 한 문장", "body": "근거 1~2문장"}, ...],
  "logics": [{"title": "...", "verdict": "지속형|테마형|판단 보류", "scope": "걸친 테마와 순위",
              "rows": [{"k": "오르는 이유", "v": "..."}, ...],
              "picks": [{"code": "종목코드", "why": "...", "risk": "..."}], "no_pick": "없을 때 이유",
              "links": [{"label": "...", "url": "..."}]}],
  "watch": [{"k": "보안", "v": "..."}]
관심 종목의 지표와 조건 충족 여부는 stocks.csv.gz 로 코드가 계산합니다.
"""
from __future__ import annotations

import pandas as pd

from . import mail as M

PICK_RULE = "과열 아님, EPS와 영업이익 전망 3개월 상향, 외국인 또는 기관 20일 순매수"


def pick_ok(r) -> bool:
    """관심 종목 조건: PICK_RULE."""
    return bool(not r.hot and r.eps_3m > 0.02 and r.op_3m > 0 and (r.frgn20 > 0 or r.inst20 > 0))


def pick_line(r) -> str:
    p = [f"1개월 {M.pct(r.r1m)}"]
    p.append(f"EPS {M.pct(r.eps_3m, 1)}, 영업이익 {M.pct(r.op_3m, 1)}(3개월)" if pd.notna(r.eps_3m) and pd.notna(r.op_3m)
             else "이익 전망 비교 불가")
    if pd.notna(r.frgn20) and pd.notna(r.inst20):
        p.append(f"외인 {r.frgn20:+,.0f}억, 기관 {r.inst20:+,.0f}억(20일)")
    return " | ".join(p)


def changes(rep: str) -> list[tuple[str, str]]:
    """report.md 의 변화와 경고를 성격별로 묶습니다."""
    chg = rep.split("## 전일 대비 변화", 1)[1].split("## 데이터", 1)[0]
    out, warn, in_warn = [], {}, False
    for ln in (x.strip() for x in chg.splitlines()):
        if ln.startswith("## "):
            in_warn = True
        elif ln.startswith("- ") and ": " in ln:
            k, v = ln[2:].split(": ", 1)
            if in_warn:
                warn.setdefault(v, []).append(k.rsplit("(", 1)[0].strip())
            elif v == "없음":
                continue
            elif k.startswith("신규 진입"):
                g = {}
                for s in v.split(", "):
                    n, _, st = s.rpartition("(")
                    g.setdefault(st.rstrip(")") if n else "기타", []).append(n or s)
                out += [(f"신규 {st} {len(ns)}개", ", ".join(ns)) for st, ns in g.items()]
            else:
                out.append((k, v.replace("(이탈)", "")))
    return out + [(f"{k} {len(v)}개", ", ".join(v)) for k, v in warn.items()]


def build(asof: str, notes: dict, m: pd.DataFrame, regime: str, rep: str):
    e = M.esc
    D = M.DESC + "opacity:1;"
    H, T = [f'<div style="{M.WRAP}">'], []
    ymd = f"{asof[:4]}-{asof[4:6]}-{asof[6:]}"
    head = notes.get("headline", "")
    cnt = " | ".join(f"{s} {(m.stage == s).sum()}" for s in ("확정", "후보", "이익선행"))
    H += [f'<p style="margin:0;font-size:13px;">주도업종 모니터 | 기준 {ymd} 종가</p>',
          f'<p style="margin:4px 0 0;font-size:19px;font-weight:800;">{e(head)}</p>',
          f'<p style="{D}">{M.badge(regime) if regime else ""} {e(notes.get("market", ""))}<br>{e(cnt)}</p>']
    T += [f"주도업종 모니터 | 기준 {ymd} 종가", head, f"[{regime}] {notes.get('market', '')}", cnt, ""]

    def h2(t):
        H.append(f'<p style="{M.H2}">{e(t)}</p>')
        T.append(f"■ {t}")

    def kv(k, v, style=D, ind=""):
        H.append(f'<p style="{style}"><b>{e(k)}</b> {e(v)}</p>')
        T.append(f"{ind}{k} {v}".rstrip())

    if notes.get("bullets"):
        h2("오늘의 해석")
        for b in notes["bullets"]:
            b = b if isinstance(b, dict) else {"lead": b}
            kv(b["lead"], b.get("body", ""), f"{M.ITEM}{D}padding:10px 0;")
        T.append("")

    by = m.set_index("code")
    h2("왜 오르는가")
    for i, x in enumerate(notes["logics"], 1):
        v = x.get("verdict") or "판단 보류"
        H.append(f'<div style="{M.ITEM}"><p style="{M.TITLE}">{i}. {e(x["title"])}{M.badge(v)}</p>'
                 f'<p style="{M.NUM}">{e(x.get("scope", ""))}</p>')
        T += [f"{i}. {x['title']} [{v}]", f"   {x.get('scope', '')}"]
        for r in x.get("rows", []):
            kv(r["k"], r["v"], D + "margin-top:7px;", "   ")
        picks = [p for p in x.get("picks", []) if p["code"] in by.index]
        for p in picks:
            r = by.loc[p["code"]]
            tags = ["조건 충족" if pick_ok(r) else "조건 미달"] + (["추격 위험"] if r.hot else [])
            H.append(f'<p style="{D}margin-top:9px;"><b>관심 종목: {e(r["name"])}</b>{"".join(M.badge(t) for t in tags)}</p>'
                     f'<p style="{M.NUM}font-size:13px;">{e(pick_line(r))}</p>')
            T += [f"   관심 종목: {r['name']} [{', '.join(tags)}]", f"      {pick_line(r)}"]
            kv("근거", p.get("why", ""), D, "      ")
            kv("위험", p.get("risk", ""), D, "      ")
        if not picks and x.get("no_pick"):
            kv("관심 종목 없음", x["no_pick"], D + "margin-top:9px;", "   ")
        H.append(M.links_html(x.get("links")) + "</div>")
        T += M.links_txt(x.get("links"))
    note = f"관심 종목 조건: {PICK_RULE}. 조건에 맞는 종목을 고른 것이며 매수 권유가 아닙니다."
    H.append(f'<p style="{D}font-size:12px;">{e(note)}</p>')
    T += [note, ""]

    wk = notes.get("weekly") or {}
    if wk.get("items"):
        h2(wk.get("title") or "주간 심층")
        for w in wk["items"]:
            v = w.get("verdict") or "판단 보류"
            H.append(f'<div style="{M.ITEM}"><p style="{M.TITLE}">{e(w.get("title", ""))}{M.badge(v)}</p>')
            T.append(f"- {w.get('title', '')} [{v}]")
            if w.get("drivers"):
                kv("동인", ", ".join(w["drivers"]), M.NUM, "   ")
            H.append(f'<p style="{D}">{e(w.get("body", ""))}</p>')
            T.append(f"   {w.get('body', '')}")
            if w.get("risks"):
                kv("위험 요인", w["risks"], D, "   ")
            H.append(M.links_html(w.get("links")) + "</div>")
            T += M.links_txt(w.get("links"))
        T.append("")

    if notes.get("watch"):
        h2("다음에 확인할 것")
        for w in notes["watch"]:
            kv(w["k"] + ":", w["v"])
        T.append("")
    h2("변화와 경고")
    for k, v in changes(rep):
        kv(k + ":", v, f"{M.ITEM}{D}padding:8px 0;")
    T.append("")
    url = f"{M.APP_URL}#d={asof}&t="
    H.append('<div style="margin-top:14px;">' + "".join(
        f'<a href="{e(url + t)}" style="{M.BTN}">{n}</a>' for t, n in (("ov", "대시보드"), ("st", "종목 검색"), ("rs", "상승 이유 기록"))) + "</div>")
    src = rep.split("- 일봉 출처: ", 1)[1].split("\n", 1)[0].split(" / NH API")[0] if "- 일봉 출처: " in rep else ""
    foot = f"전체 후보와 종목별 지표는 대시보드에서 볼 수 있습니다. 데이터: {src}. EPS와 영업이익은 와이즈리포트 2027년 컨센서스. 규칙 기반 신호이며 투자 판단을 대신하지 않습니다."
    H.append(f'<p style="{D}font-size:12px;margin-top:10px;">{e(foot)}</p></div>')
    T += [f"대시보드: {url}ov", foot]
    return "\n".join(H), "\n".join(T)
