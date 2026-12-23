"""메일 본문을 공개 페이지(brief/)로도 저장해 Muse Space 등 외부 앱이 같은 내용을 읽게 합니다(2026-12-23).

monitor.mail 이 논리 중심 형식의 메일을 만들 때 자동으로 실행됩니다(--no-publish 로 끔).
  brief/index.html : 메일과 같은 화면
  brief/latest.txt : 메일과 같은 전문(plain text)
  brief/latest.json: 기준일, 제목, 전문
  brief/archive/   : 지난 호. YYYYMMDD.html, YYYYMMDD.txt, 목록(index.html, list.json). 20261222 호부터 쌓습니다.
실패해도 메일 생성에는 영향을 주지 않습니다.
"""
from __future__ import annotations

import html
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = "https://schung-pixel.github.io/leader-monitor/brief/"


WD = "월화수목금토일"
NAV = ('<div style="font-family:-apple-system,\'Apple SD Gothic Neo\',\'Noto Sans KR\',sans-serif;padding:12px 10px 0;">{}</div>')
BTN = ('<a href="{}" style="display:inline-block;margin:0 6px 6px 0;padding:8px 14px;border:1.5px solid #4f8fd6;'
       'border-radius:6px;color:#4f8fd6;font-weight:700;font-size:14px;text-decoration:none;">{}</a>')


def nav(*links) -> str:
    return NAV.format("".join(BTN.format(u, n) for u, n in links if u))


def page(title: str, body: str) -> str:
    return ('<!DOCTYPE html>\n<html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            f'<title>{html.escape(title)}</title>'
            '<style>:root{color-scheme:light dark}body{margin:0 auto;max-width:760px}</style></head>\n'
            f'<body>\n{body}\n</body></html>\n')


def day(asof: str) -> str:
    return f"{asof[:4]}-{asof[4:6]}-{asof[6:]}({WD[datetime.strptime(asof, '%Y%m%d').weekday()]})"


def write(asof: str, subject: str, h: str, t: str, headline: str = "") -> None:
    d = ROOT / "brief"
    ar = d / "archive"
    ar.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    (d / "index.html").write_text(page(subject, nav(("archive/", "지난 호")) + h), encoding="utf-8")
    (d / "latest.txt").write_text(f"{subject}\n원문: {PAGE}\n지난 호: {PAGE}archive/\n\n{t}\n", encoding="utf-8")
    (d / "latest.json").write_text(json.dumps(
        {"asof": f"{asof[:4]}-{asof[4:6]}-{asof[6:]}", "updated_kst": now, "subject": subject, "headline": headline,
         "original_url": PAGE, "archive_url": PAGE + "archive/", "text": t}, ensure_ascii=False, indent=1), encoding="utf-8")

    # 지난 호: 본문은 body 파일로 두고, 이전 호와 다음 호 버튼이 맞도록 앞뒤 화면을 다시 만듭니다.
    (ar / f"{asof}.body.html").write_text(h, encoding="utf-8")
    (ar / f"{asof}.txt").write_text(t, encoding="utf-8")
    lf = ar / "list.json"
    items = {x["asof"]: x for x in (json.loads(lf.read_text(encoding="utf-8")) if lf.exists() else [])}
    items[asof] = {"asof": asof, "subject": subject, "headline": headline, "weekly": "■ 주간 심층" in t,
                   "url": f"{PAGE}archive/{asof}.html", "text_url": f"{PAGE}archive/{asof}.txt"}
    ks = sorted(items)
    i = ks.index(asof)
    for j in range(max(0, i - 1), min(len(ks), i + 2)):
        k = ks[j]
        links = nav(("./", "목록"), (f"{ks[j - 1]}.html" if j else "", "이전 호"),
                    (f"{ks[j + 1]}.html" if j + 1 < len(ks) else "", "다음 호"))
        (ar / f"{k}.html").write_text(
            page(items[k]["subject"], links + (ar / f"{k}.body.html").read_text(encoding="utf-8")), encoding="utf-8")
    lf.write_text(json.dumps([items[k] for k in reversed(ks)], ensure_ascii=False, indent=1), encoding="utf-8")
    font = "font-family:-apple-system,'Apple SD Gothic Neo','Noto Sans KR',sans-serif;"
    rows, ym = [], ""
    for k in reversed(ks):
        if k[:6] != ym:
            ym = k[:6]
            rows.append('<p style="margin:22px 0 4px;padding:0 0 6px;font-size:17px;font-weight:800;border-bottom:3px solid #8a8a8a;">'
                        f'{ym[:4]}년 {int(ym[4:])}월</p>')
        x = items[k]
        rows.append(f'<a href="{k}.html" style="display:block;padding:12px 0;border-bottom:1px solid #8a8a8a55;color:inherit;text-decoration:none;">'
                    f'<span style="font-size:13px;font-weight:700;color:#4f8fd6;">{day(k)}{" 주간 심층" if x["weekly"] else ""}</span><br>'
                    f'<span style="font-size:15px;font-weight:600;">{html.escape(x["headline"] or x["subject"])}</span></a>')
    (ar / "index.html").write_text(page("주도업종 브리핑 지난 호", nav(("../", "최신 호"))
        + f'<div style="{font}padding:0 10px 24px;line-height:1.55;"><p style="margin:6px 0 0;font-size:19px;font-weight:800;">'
        f'주도업종 브리핑 지난 호</p><p style="margin:3px 0 0;font-size:13px;">총 {len(ks)}호, 날짜는 종가 기준일입니다.</p>'
        + "".join(rows) + "</div>"), encoding="utf-8")


def push(asof: str) -> str:
    def git(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, timeout=90)
    git("add", "brief")
    if git("diff", "--cached", "--quiet", "--", "brief").returncode == 0:
        return "변경 없음"
    c = git("commit", "-q", "-m", f"brief: {asof}", "--", "brief")
    if c.returncode:
        return "커밋 실패: " + c.stderr.strip()[:200]
    for _ in range(2):
        git("pull", "-q", "--rebase", "--autostash")
        r = git("push", "-q", "origin", "HEAD:main")
        if r.returncode == 0:
            return "반영 완료"
    return "푸시 실패: " + r.stderr.strip()[:200]


def run(asof: str, subject: str, h: str, t: str, headline: str = "") -> str:
    try:
        if json.loads((ROOT / "data" / "latest.json").read_text())["asof"] != asof:
            return "최신 기준일이 아니어서 건너뜀"
        write(asof, subject, h, t, headline)
        return push(asof)
    except Exception as e:  # 메일 발송을 막지 않습니다
        return f"실패: {e}"
