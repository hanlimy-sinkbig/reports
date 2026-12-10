# -*- coding: utf-8 -*-
"""
모든 탭의 PDF를 실제 웹페이지를 인쇄해서 만듭니다 (2026-12).

예전에는 각 생성기가 matplotlib로 PDF를 따로 그려서, 웹을 고칠 때마다 PDF가 뒤처졌습니다.
이제 digest.py 가 만든 _site/<이름>/page.html 을 헤드리스 크롬으로 열어 그대로 PDF로 인쇄하고
_site/<이름>/latest.pdf 를 덮어씁니다. 경로가 그대로라 아이패드 단축어는 바꿀 필요가 없습니다.

인쇄용으로만 바꾸는 것 (웹페이지 자체는 그대로):
  - 밝은 화면으로 인쇄, 배경색 포함 (화면은 어두운 화면 고정이라, 처음부터 인쇄 모드로 열어 차트도 밝은 색으로 그리게 함)
  - 접힌 섹션(<details>)은 모두 펼침
  - '10줄만 보이고 목록 안에서 스크롤'하는 긴 목록은 전부 펼침
  - 위에 붙어 다니는 탭·머리글(sticky)은 제자리에 둠

한 탭이 실패해도 그 탭은 지난번 PDF(게시본에 있던 latest.pdf)를 그대로 두고 나머지를 계속합니다.
생성기가 matplotlib로 그리던 예전 PDF 코드는 지웠습니다(2026-12).

사용: python daily_digest/print_pdf.py --site _site [--only daily_ai-news ...]
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import sys
import threading
from pathlib import Path

REPORTS = ["daily_market-brief", "daily_ai-news", "daily_edu-insight",
           "daily_baseball-insight", "daily_meal-plan"]

# A4 폭(210mm)에서 좌우 여백 8mm씩을 뺀 폭(px, 96dpi). 화면 폭을 인쇄 폭과 맞춰야 차트가 잘리지 않습니다.
MARGIN_MM = 8
VIEW_W = round((210 - 2 * MARGIN_MM) / 25.4 * 96)

PRINT_CSS = """
@media print{
  html,body{height:auto!important;overflow:visible!important}
  .s10{max-height:none!important;overflow:visible!important}
  .s10note{display:none!important}
  nav.snav{display:none!important}
  .js-plotly-plot,.plotly,figure,svg,canvas,img,tr{break-inside:avoid}
  h1,h2,h3{break-after:avoid}
}
"""

PREPARE_JS = """
() => {
  document.querySelectorAll('details').forEach(d => d.open = true);
  for (const el of document.querySelectorAll('body *')) {
    const s = getComputedStyle(el);
    if (s.position === 'sticky' || s.position === 'fixed') el.style.setProperty('position', 'static', 'important');
  }
  document.querySelectorAll('.s10').forEach(b => { b.style.maxHeight = 'none'; b.style.overflow = 'visible'; });
  if (window.Plotly) document.querySelectorAll('.js-plotly-plot').forEach(p => { try { Plotly.Plots.resize(p); } catch (e) {} });
}
"""


def log(msg: str) -> None:
    print(f"[print_pdf] {msg}", flush=True)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):  # 접속 로그는 생략
        pass


def serve(root: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    """file:// 로 열면 일부 스크립트(fetch 등)가 막히므로 _site 를 잠깐 로컬 서버로 띄웁니다."""
    handler = functools.partial(_Quiet, directory=str(root))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def print_one(browser, base: str, name: str, out: Path) -> None:
    ctx = browser.new_context(viewport={"width": VIEW_W, "height": 1200}, color_scheme="light",
                              locale="ko-KR", timezone_id="Asia/Seoul", device_scale_factor=2)
    try:
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.emulate_media(media="print", color_scheme="light")   # 열기 전에: 차트가 밝은 색으로 그려지도록
        page.goto(f"{base}/{name}/page.html", wait_until="networkidle", timeout=90_000)
        page.wait_for_timeout(1500)          # 차트·스크립트가 다 그리도록 잠깐 기다림
        # 차트 라이브러리(CDN)를 못 받았거나 스크립트가 멈추면 반쪽짜리 PDF가 되므로 이 탭은 포기
        if page.evaluate("() => !!document.querySelector('script[src*=\"plotly\"]') && !window.Plotly"):
            raise RuntimeError("차트 라이브러리(Plotly)를 불러오지 못함")
        if errors:
            raise RuntimeError("페이지 스크립트 오류: " + errors[0])
        page.evaluate(PREPARE_JS)
        page.add_style_tag(content=PRINT_CSS)
        page.emulate_media(media="print", color_scheme="light")
        page.wait_for_timeout(800)
        tmp = out.with_suffix(".tmp.pdf")
        page.pdf(path=str(tmp), format="A4", print_background=True, prefer_css_page_size=False,
                 margin={k: f"{MARGIN_MM}mm" for k in ("top", "bottom", "left", "right")})
        tmp.replace(out)
    finally:
        ctx.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="웹페이지를 그대로 PDF로 인쇄")
    ap.add_argument("--site", default="_site")
    ap.add_argument("--only", nargs="*", help="이 탭만 (기본: 전체)")
    a = ap.parse_args(argv)

    site = Path(a.site).resolve()
    names = [n for n in (a.only or REPORTS) if (site / n / "page.html").exists()]
    if not names:
        log("인쇄할 페이지가 없습니다")
        return 1

    from playwright.sync_api import sync_playwright

    srv, port = serve(site)
    failed = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for n in names:
                out = site / n / "latest.pdf"
                try:
                    print_one(browser, f"http://127.0.0.1:{port}", n, out)
                    log(f"{n}: {out.stat().st_size // 1024} KB")
                    meta_p = site / n / "latest.json"
                    if meta_p.exists():
                        meta = json.loads(meta_p.read_text(encoding="utf-8"))
                        meta["pdf"], meta["pdf_source"] = True, "web"
                        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
                except Exception as e:  # 이 탭은 지난번 PDF를 그대로 둡니다
                    failed.append(n)
                    log(f"{n}: 실패 ({e}) → 기존 PDF 유지")
            browser.close()
    finally:
        srv.shutdown()

    if failed:
        log("실패한 탭: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
