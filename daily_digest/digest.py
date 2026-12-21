"""데일리 리포트 통합 페이지 만들기

각 리포트 생성기가 _site/<이름>/index.html 을 만든 뒤 이 스크립트를 실행하면
  - _site/<이름>/index.html (오늘 새로 만든 페이지) → _site/<이름>/page.html 로 옮기고
    그 자리에는 통합 페이지의 해당 탭으로 보내는 안내 페이지를 둡니다 (옛 주소 유지).
  - _site/index.html = 상단 탭으로 5개 리포트를 바꿔 보는 통합 페이지
  - _site/digest.json = 탭마다 마지막 갱신 시각·오늘 실행 결과
  - 리서치 저장소로 옮긴 페이지(포트폴리오·고교 진학 가이드)의 옛 주소는 새 주소로 보냅니다.
latest.pdf · latest.json · archive/ 는 그대로 두므로 아이패드 단축어 경로도 바뀌지 않습니다.

사용: python daily_digest/digest.py --site _site
      python daily_digest/digest.py --site _site --shell-only   (상단 모양만 바꿨을 때, 리포트·갱신 시각은 그대로)
  오늘 실행 결과는 환경변수 OUTCOME_<이름 대문자, - 는 _>(success/failure)로 받습니다.
  예: OUTCOME_DAILY_MARKET_BRIEF=failure  (GitHub Actions 의 steps.<id>.outcome)
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
MARK = '<meta name="digest-redirect" content="1">'

# (폴더, 탭 이름, 아이콘, 실행 주기 안내)
REPORTS = [
    ("daily_market-brief", "시장 브리핑", "📈", "평일"),
    ("daily_ai-news", "AI 뉴스", "🤖", "매일"),
    ("daily_edu-insight", "교육·입시", "🎓", "매일"),
    ("daily_baseball-insight", "야구", "⚾", "매일"),
    ("daily_meal-plan", "오늘의 식단", "🍚", "매일"),
]
RESEARCH = "https://hanlimy-sinkbig.github.io/research/"
MOVED = {   # 리서치 저장소로 옮긴 페이지: 옛 폴더 → 새 주소
    "daily_portfolio-dashboard": RESEARCH + "portfolio-dashboard/",
    "research_high-school": RESEARCH + "high-school/",
}


def redirect_tab(name: str) -> str:
    """옛 주소(/reports/<이름>/)로 들어오면 통합 페이지의 그 탭으로.
    통합 페이지 안(iframe)에서 열렸다면(예: 지난 리포트의 '← 최신') 셸을 겹쳐 열지 않고 page.html 로."""
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">{MARK}
<meta name="viewport" content="width=device-width,initial-scale=1"><title>이동 중…</title>
<script>
if (window.top !== window.self) location.replace("page.html" + location.search);
else location.replace("../#{name}");
</script></head><body style="font-family:-apple-system,sans-serif;padding:24px">
<a href="../#{name}">리포트로 이동</a></body></html>
"""


_TOPLINKS = re.compile(r'<span class="toplinks">.*?</span>', re.S)
ARCH_LINKS = '<span class="toplinks"> · <a href="./">지난 리포트</a> · <a href="../">최신</a></span>'
_OLD_LINKS = re.compile(r'<a href="latest\.pdf">PDF</a> · <a href="archive/">(지난 [^<]*)</a>')   # 2026-12-10 전 페이지(span 없음)


def fix_archive_links(d: Path) -> int:
    """지난 리포트(archive/날짜.html)의 제목 아래 'PDF · 지난 리포트' 링크 고치기 (2026-12-21).
    오늘 페이지 기준 상대 주소(latest.pdf·archive/)를 그대로 복사해, 지난 리포트를 따로 열면 두 링크 모두 404 였음.
    → '지난 리포트(목록) · 최신' 으로 바꿈(그날 PDF 는 보관하지 않아 PDF 링크는 뺌). 이미 고친 파일은 건드리지 않음."""
    n = 0
    for p in (d / "archive").glob("*.html"):
        if p.name == "index.html":
            continue
        s = p.read_text(encoding="utf-8")
        t = _TOPLINKS.sub(ARCH_LINKS, s, count=1)
        t = _OLD_LINKS.sub(r'<a href="./">\1</a> · <a href="../">최신</a>', t, count=1)
        if t != s:
            p.write_text(t, encoding="utf-8")
            n += 1
    return n


def redirect_url(url: str, label: str) -> str:
    u = html.escape(url)
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">{MARK}
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{label} · 주소 이동</title>
<meta http-equiv="refresh" content="0; url={u}"><link rel="canonical" href="{u}">
<script>location.replace({json.dumps(url)} + location.search + location.hash);</script></head>
<body style="font-family:-apple-system,sans-serif;padding:24px">
<p>{label} 페이지는 리서치 저장소로 옮겼습니다.</p><p><a href="{u}">{u}</a></p></body></html>
"""


def generated_at(d: Path):
    """리포트가 latest.json 에 남긴 생성 시각 ('2026-12-05 07:41 KST' 또는 날짜만)"""
    try:
        lj = json.loads((d / "latest.json").read_text(encoding="utf-8"))
        g = str(lj.get("generated") or lj["date"]).replace(" KST", "").strip()
        return dt.datetime.fromisoformat(g).replace(tzinfo=KST).isoformat()
    except Exception:
        return None


def is_redirect(p: Path) -> bool:
    try:
        return MARK in p.read_text(encoding="utf-8", errors="ignore")[:600]
    except FileNotFoundError:
        return False


def shell(meta: dict) -> str:
    tabs = []
    for name, label, icon, cycle in REPORTS:
        tabs.append({"id": name, "label": label, "icon": icon, "cycle": cycle, **meta.get(name, {})})
    data = json.dumps(tabs, ensure_ascii=False)
    built = meta.get("_built", "")
    return """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>리포트</title>
<style>
/* 어두운 화면 고정 (2026-12, 리서치 사이트·각 탭과 같게) */
:root{color-scheme:dark;--bg:#111318;--fg:#e8eaee;--sub:#9aa1ad;--line:#2a2f38;--card:#191c22;--acc:#7aa2ff;--warn:#f0b45a}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--fg);
  font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR",sans-serif}
body{display:flex;flex-direction:column;height:100dvh;overflow:hidden}
header{flex:none;background:var(--card);border-bottom:1px solid var(--line);padding:env(safe-area-inset-top) 0 0}
.top{display:flex;align-items:baseline;gap:10px;padding:10px 16px 4px}
.top h1{font-size:17px;margin:0;font-weight:700;white-space:nowrap}
/* 사이트 전환 "리포트 | 리서치 | 업무_공개" (리서치 저장소 index.html 과 같은 모양) */
.site{display:flex;align-items:baseline;gap:8px}
.site .cur{color:var(--fg)}
.top .site a{color:var(--sub);font-size:17px;font-weight:600;padding:6px 0;margin:-6px 0}
.top .site a:hover,.top .site a:active{color:var(--fg)}
.site .bar{color:var(--line);font-weight:400}
/* 상단(사이트 전환·탭 줄)은 글자 선택·드래그 안 되게, 커서는 기본 화살표 (링크·버튼만 손가락) (2026-12) */
header{-webkit-user-select:none;user-select:none;cursor:default}
.top a,nav button{cursor:pointer;-webkit-user-drag:none}
/* 🌿 커밋 기록 버튼 — 사이트 전환 옆, 리서치 사이트 #git-history/reports 로 이동 (리서치 index.html 과 같은 모양, 2026-12) */
.top .gh{align-self:center;display:inline-flex;align-items:center;justify-content:center;min-width:32px;height:28px;padding:0 6px;margin:-4px 0;
  border:1px solid var(--line);border-radius:8px;font-size:15px;line-height:1;color:var(--sub);text-decoration:none}
.top .gh:hover,.top .gh:active{border-color:var(--sub)}
.top .gh.on{border-color:var(--acc);background:rgba(122,162,255,.15)}
@media print{.site,.top .gh{display:none}}
/* 최종 갱신 시각 — 세 사이트(리포트·리서치·업무_공개) 같은 모양. 폰에서는 "갱신"·요일을 빼고 날짜/시각 두 줄로, 사이트 이름도 조금 작게 (2026-12) */
.top .upd{align-self:center;color:var(--sub);font-size:13px;white-space:nowrap}
.top .upd .l{margin-right:4px}
.top .upd .hm{margin-left:4px}
@media (max-width:520px){.top{gap:8px}.top .site{gap:6px}.top h1,.top .site a{font-size:16px}
  .top .upd{font-size:10.5px;line-height:1.15;text-align:center}.top .upd .l,.top .upd .wd{display:none}.top .upd .hm{display:block;margin:0}.top .xs{display:none}}
@media print{.top .upd{display:none}}
.top .sp{flex:1}
.top a{color:var(--acc);font-size:13px;text-decoration:none;white-space:nowrap}
nav{display:flex;gap:4px;overflow-x:auto;padding:4px 10px 0;scrollbar-width:none}
nav::-webkit-scrollbar{display:none}
nav button{flex:none;border:0;background:none;color:var(--sub);font:inherit;cursor:pointer;
  padding:8px 12px 9px;border-bottom:3px solid transparent;text-align:left;line-height:1.2}
nav button b{display:block;font-size:15px;font-weight:600}
nav button small{display:block;font-size:11px;margin-top:2px;opacity:.85}
nav button.on{color:var(--fg);border-bottom-color:var(--acc)}
nav button.on b{color:var(--acc)}
nav button .w{color:var(--warn)}
main{flex:1;position:relative;min-height:0}
/* display 대신 visibility 로 숨김: 아이폰·아이패드 사파리에서 display 전환 시 이전 탭 화면이 남아 보이는 문제 방지 */
iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:var(--bg);visibility:hidden;z-index:0}
iframe.on{visibility:visible;z-index:1}
.empty{padding:40px 20px;color:var(--sub);text-align:center}
</style></head>
<body>
<header>
  <div class="top"><h1 class="site"><span class="cur" aria-current="page">리포트</span><span class="bar" aria-hidden="true">|</span><a href="__RESEARCH__">리서치</a><span class="bar" aria-hidden="true">|</span><a href="https://hanlimy-sinkbig.github.io/work_public/">업무_공개</a></h1>
    <a class="gh" href="__RESEARCH__#git-history/reports" title="커밋 기록 (reports)" aria-label="커밋 기록">🌿</a><span class="upd" id="upd" title="마지막으로 새 리포트를 만든 시각"></span><span class="sp"></span>
    <a href="#" id="pdf" target="_blank" rel="noopener">PDF</a>
    <a href="#" id="arch" target="_blank" rel="noopener">지난<span class="xs"> 리포트</span></a></div>
  <nav id="tabs"></nav>
</header>
<main id="main"></main>
<script>
const TABS = __DATA__;
const BUILT = "__BUILT__";
const W = ["일","월","화","수","목","금","토"];
// 최종 갱신: 탭들 중 가장 최근에 새로 만든 리포트 시각 (없으면 통합 페이지를 만든 시각)
(() => {
  const last = TABS.map(t => t.updated).filter(Boolean).sort().pop() || BUILT;
  if (!last) return;
  const t = new Date(last), p = n => String(n).padStart(2, "0");
  const hm = `${p(t.getHours())}:${p(t.getMinutes())}`;
  document.getElementById("upd").innerHTML =
    `<span class="l">갱신</span>${t.getMonth()+1}/${t.getDate()}<span class="wd">(${W[t.getDay()]})</span>${hm === "00:00" ? "" : `<span class="hm">${hm}</span>`}`;
})();

function when(iso) {
  if (!iso) return "기록 없음";
  const t = new Date(iso), now = new Date();
  const hm = `${String(t.getHours()).padStart(2,"0")}:${String(t.getMinutes()).padStart(2,"0")}`;
  const tm = hm === "00:00" ? "" : " " + hm;          // 시각 기록이 없는 경우(날짜만)
  if (t.toDateString() === now.toDateString()) return `오늘${tm}`;
  return `${t.getMonth()+1}/${t.getDate()}(${W[t.getDay()]})${tm}`;
}
function note(t) {
  if (t.status === "failure") return '<span class="w">⚠ 오늘 실패 · ' + when(t.updated) + '</span>';
  if (t.status === "skipped") return '휴장 · ' + when(t.updated);
  return when(t.updated);
}

const nav = document.getElementById("tabs"), main = document.getElementById("main");
const frames = {};
TABS.forEach(t => {
  const b = document.createElement("button");
  b.dataset.id = t.id;
  b.innerHTML = `<b>${t.icon} ${t.label}</b><small>${note(t)}</small>`;
  b.title = t.status === "failure" ? "오늘 생성에 실패해 마지막으로 만든 리포트를 보여줍니다" : "";
  b.onclick = () => show(t.id, true);
  nav.appendChild(b);
});

function store(k, v) { try { v === undefined ? (v = localStorage.getItem(k)) : localStorage.setItem(k, v); } catch (e) { v = null; } return v; }

function show(id, push) {
  const t = TABS.find(x => x.id === id) || TABS[0];
  id = t.id;
  if (!frames[id]) {
    const f = document.createElement("iframe");
    f.src = `${id}/page.html?v=${encodeURIComponent(t.updated || BUILT)}`;
    f.title = t.label;
    main.appendChild(f);
    frames[id] = f;
  }
  for (const k in frames) frames[k].classList.toggle("on", k === id);
  nav.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.id === id));
  nav.querySelector(`button[data-id="${id}"]`).scrollIntoView({block: "nearest", inline: "nearest"});
  document.getElementById("pdf").href = `${id}/latest.pdf`;
  document.getElementById("arch").href = `${id}/archive/`;
  document.title = `${t.label} · 리포트`;
  if (push && location.hash !== "#" + id) history.replaceState(null, "", "#" + id);
  store("digest-tab", id);
}
window.addEventListener("hashchange", () => show(location.hash.slice(1)));
show(location.hash.slice(1) || store("digest-tab") || TABS[0].id);
</script>
</body></html>
""".replace("__DATA__", data).replace("__BUILT__", built).replace("__RESEARCH__", RESEARCH)


def main(argv=None):
    ap = argparse.ArgumentParser(description="리포트 통합 페이지")
    ap.add_argument("--site", default="_site")
    ap.add_argument("--shell-only", action="store_true",
                    help="리포트는 그대로 두고 통합 페이지(index.html)만 다시 만듦 (digest_shell.yml)")
    args = ap.parse_args(argv)
    site = Path(args.site)
    now = dt.datetime.now(KST).replace(microsecond=0)

    meta_path = site / "digest.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        meta = {}

    if args.shell_only:
        (site / "index.html").write_text(shell(meta), encoding="utf-8")
        print("통합 페이지만 다시 만듦:", site / "index.html")
        return

    for name, label, _, _ in REPORTS:
        d = site / name
        idx, page = d / "index.html", d / "page.html"
        outcome = os.environ.get("OUTCOME_" + name.replace("-", "_").upper(), "")
        fresh = idx.exists() and not is_redirect(idx)
        m = meta.get(name, {})
        if fresh:
            shutil.move(idx, page)
            m["updated"] = generated_at(d) or now.isoformat()
        if not page.exists():
            d.mkdir(parents=True, exist_ok=True)
            page.write_text(f'<!DOCTYPE html><meta charset="utf-8"><body style="font-family:sans-serif;'
                            f'padding:40px;color:#888;text-align:center">{label} 리포트가 아직 없습니다.',
                            encoding="utf-8")
        if outcome == "failure":
            m["status"] = "failure"
        elif outcome == "success" and not fresh:
            m["status"] = "skipped"            # 시장 브리핑: 주말·한미 동시 휴장
        elif outcome or fresh:
            m["status"] = "success"
        meta[name] = m
        idx.write_text(redirect_tab(name), encoding="utf-8")
        fixed = fix_archive_links(d)
        print(f"{name:24s} {'새 페이지' if fresh else '이전 페이지 유지':10s} {outcome or '-'}"
              + (f" · 지난 리포트 링크 {fixed}개 고침" if fixed else ""))

    for old, url in MOVED.items():
        d = site / old
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        label = "포트폴리오 대시보드" if "portfolio" in old else "고등학교 진학 가이드"
        page = redirect_url(url, label)
        (d / "index.html").write_text(page, encoding="utf-8")
        print(f"{old:24s} → {url}")
    for gone in ("weekly_edu-insight",):
        shutil.rmtree(site / gone, ignore_errors=True)

    meta["_built"] = now.isoformat()
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    (site / "index.html").write_text(shell(meta), encoding="utf-8")
    (site / ".nojekyll").touch()
    print("통합 페이지:", site / "index.html")


if __name__ == "__main__":
    main()
