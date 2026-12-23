"""메일 본문을 공개 페이지(brief/)로도 저장해 Muse Space 등 외부 앱이 같은 내용을 읽게 합니다(2026-12-23).

monitor.mail 이 논리 중심 형식의 메일을 만들 때 자동으로 실행됩니다(--no-publish 로 끔).
  brief/index.html : 메일과 같은 화면
  brief/latest.txt : 메일과 같은 전문(plain text)
  brief/latest.json: 기준일, 제목, 전문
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


def write(asof: str, subject: str, h: str, t: str, headline: str = "") -> None:
    d = ROOT / "brief"
    d.mkdir(exist_ok=True)
    now = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    (d / "index.html").write_text(
        '<!DOCTYPE html>\n<html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
        f'<title>{html.escape(subject)}</title>'
        '<style>:root{color-scheme:light dark}body{margin:0 auto;max-width:760px}</style></head>\n'
        f'<body>\n{h}\n</body></html>\n', encoding="utf-8")
    (d / "latest.txt").write_text(f"{subject}\n원문: {PAGE}\n\n{t}\n", encoding="utf-8")
    (d / "latest.json").write_text(json.dumps(
        {"asof": f"{asof[:4]}-{asof[4:6]}-{asof[6:]}", "updated_kst": now, "subject": subject, "headline": headline,
         "original_url": PAGE, "text": t}, ensure_ascii=False, indent=1), encoding="utf-8")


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
