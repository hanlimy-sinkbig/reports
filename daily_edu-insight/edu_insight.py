#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
교육·입시 인사이트 대시보드 (daily_edu-insight)
================================================
매일 아침, 정리된 입시 정보(edu_data.py)와 최근 7일 교육 뉴스(Google News RSS)를 합쳐
대시보드(HTML)와 PDF를 GitHub Pages 에 게시합니다.

  ① 핵심 요약 · 학생 타임라인        ② 의대 정원·합격선 (차트)
  ③ 반도체 계약학과 정원·합격선  ④ 고교 유형 비교 · 영재고/과학고/자사고  ⑤ 대학: 설카포 · 서성한
  ⑥ 의대 지망 학생 조언 · 선택과목 로드맵   ⑦ 공식 발표(교육부·서울시교육청, 자동)   ⑧ 이번 주 교육 뉴스(자동)
  ※ ① 에 D-day 타임라인(edu_data.EVENTS), 정리 데이터가 STALE_DAYS 보다 오래되면 맨 위 알림

  python edu_insight.py --outdir _site/daily_edu-insight
  python edu_insight.py --demo --outdir out/daily_edu-insight     # 뉴스 없이 레이아웃 확인
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import edu_data as E  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import net_retry as NR  # noqa: E402
import feeds as F  # noqa: E402
import outlets as O  # noqa: E402  (허용 매체·출처 등급)
import scroll10 as S10  # noqa: E402  (긴 목록은 10줄만 보이고 스크롤)
import section_nav as SN  # noqa: E402  (대분류 탭 디자인·스크롤 스파이)

# 교육 전문 매체 (2026-12 출처 확대) — 최근 7일 기사 중 분야 검색어(E.NEWS_QUERIES)에 맞는 제목을 각 분야에 더함
_EDU_Q = " (입시 OR 대입 OR 수능 OR 의대 OR 고교학점제 OR 영재학교 OR 과학고 OR 자사고)"
EDU_FEEDS = [
    # 2026-12 출처 신뢰도 개선: 방송 5사·종합일간지 5곳
    ("방송 5사(KBS·MBC·SBS·JTBC·YTN)", F.gnews(O.site_q(O.BROADCAST) + _EDU_Q, "ko", 7)),
    ("종합일간지 5곳(조선·중앙·동아·한겨레·경향)", F.gnews(O.site_q(O.DAILIES) + _EDU_Q, "ko", 7)),
    ("베리타스알파", "https://www.veritas-a.com/rss/allArticle.xml"),
    ("에듀진", "https://www.edujin.co.kr/rss/allArticle.xml"),
    ("대학저널", F.gnews("site:dhnews.co.kr (입시 OR 대입 OR 전형 OR 의대 OR 수능)", "ko", 7)),      # RSS 주소가 없어져(404) 구글 뉴스로
    ("에듀프레스", "https://www.edupress.kr/rss/allArticle.xml"),
    ("교육플러스", "https://www.newsedu.co.kr/rss/allArticle.xml"),
    ("한국대학신문", "https://news.unn.net/rss/allArticle.xml"),
    ("한국교육신문·에듀동아·조선에듀", F.gnews("(site:hangyo.com OR site:edu.donga.com OR site:edu.chosun.com) "
                                         "(입시 OR 대입 OR 고입 OR 의대 OR 영재 OR 과학고 OR 자사고)", "ko", 7)),
    ("청년의사·메디게이트", F.gnews("(site:docdocdoc.co.kr OR site:medigatenews.com) (의대 정원 OR 의대 입시 OR 지역의사제)", "ko", 7)),
]


def news_with_feeds(news: dict) -> dict:
    """구글 뉴스 분야별 기사 + 교육 매체 피드에서 분야 검색어에 맞는 기사 → 분야마다 최신 10건"""
    got = F.fetch_many(EDU_FEEDS, days=7)
    pool = [dict(x, date=x["date"][:5]) for lst in got.values() for x in O.keep(lst)]   # 허용 매체만
    out = {}
    for lab, q in E.NEWS_QUERIES:
        rx = F.query_regex(q)
        # 최신순으로 합친 뒤 매체마다 1건씩 돌아가며 뽑음(매체당 최대 3건) — 한 매체가 칸을 다 채우지 않게
        out[lab] = F.diverse(F.merge(news.get(lab, []), [x for x in pool if rx.search(x["title"])]), 10, per=3)
    log("교육 매체 피드: " + ", ".join(f"{k} {len(v)}" for k, v in got.items()))
    return out

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

KST = dt.timezone(dt.timedelta(hours=9))
WEEKDAY = "월화수목금토일"


def log(m):
    print(f"[{dt.datetime.now(KST):%H:%M:%S}] {m}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 뉴스
def fetch_news(label: str, q: str, limit: int = 8) -> list[dict]:
    if requests is None:
        return []
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:7d") + "&hl=ko&gl=KR&ceid=KR:ko"
    def once():
        r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        return ET.fromstring(r.content)
    try:
        root = NR.retry(once, f"뉴스·{label}")
    except Exception as e:
        log(f"뉴스 실패 · {label}: {e}")
        NR.fail(f"뉴스·{label}", e)
        return []
    out, seen = [], set()
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src, src_url = F.source_of(it)
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        key = re.sub(r"\W", "", title)[:30]
        if not title or key in seen:
            continue
        tier = O.tier(src, src_url)          # 허용 매체(outlets.py)만 — 목록 밖은 건너뜀
        O.note(bool(tier), src)
        if not tier:
            continue
        seen.add(key)
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
            ps = pub.strftime("%m/%d")
        except Exception:
            pub, ps = None, ""
        out.append({"title": title, "link": it.findtext("link") or "", "source": src, "src_url": src_url, "date": ps,
                    "ts": pub.isoformat() if pub else "", "tier": tier})
        if len(out) >= limit:
            break
    log(f"뉴스 · {label}: {len(out)}건")
    return out


# ---------------------------------------------------------------- 공식 발표 (교육부·서울시교육청)
#  두 곳 모두 RSS가 없어(정책브리핑 RSS는 중단) 목록 페이지를 읽습니다. 첫 쪽만 읽히므로
#  매일 본 것을 press.json(게시본에 함께 보관)에 쌓아 최근 PRESS_KEEP_D일치를 보여 줍니다.
PRESS_SOURCES = [
    ("교육부", "https://www.korea.kr/news/ministryNewsList.do?repCode=A00002",
     r"policyNewsView\.do\?newsId=(\d+)", "https://www.korea.kr/news/policyNewsView.do?newsId={id}"),
    ("서울시교육청", "https://enews.sen.go.kr/news/list.do?step1=3&step2=1",
     r"/news/view\.do\?bbsSn=(\d+)", "https://enews.sen.go.kr/news/view.do?bbsSn={id}&step1=3&step2=1"),
]
PRESS_KEEP_D = 60
_DATE = re.compile(r"(20\d\d)[.\-/]\s?(\d{1,2})[.\-/]\s?(\d{1,2})")


def _segments(fragment: str) -> list[str]:
    parts = re.split(r"<[^>]+>", fragment)
    return [re.sub(r"\s+", " ", html.unescape(p)).strip() for p in parts if p.strip()]


def parse_press(page: str, id_re: str) -> list[dict]:
    """목록 페이지에서 (글 번호, 제목, 날짜)를 뽑는다. 사이트마다 꾸밈이 달라 '글 링크 → 그 안·바로 뒤의 글자'로 찾는다."""
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="[^"]*?' + id_re + r'[^"]*"[^>]*>(.*?)</a>', page, re.S | re.I):
        pid, inner = m.group(1), m.group(2)
        if pid in seen:
            continue
        segs = [x for x in _segments(inner) if not _DATE.fullmatch(x) and not x.isdigit()]
        title = next((x for x in segs if len(x) >= 8), "")
        dm = _DATE.search(inner) or _DATE.search(page[m.end(): m.end() + 400])
        if not title or not dm:
            continue
        seen.add(pid)
        y, mo, d = (int(g) for g in dm.groups())
        out.append({"id": pid, "title": title[:160], "date": f"{y:04d}-{mo:02d}-{d:02d}"})
    return out


def fetch_press(prev: dict, now: dt.datetime) -> dict:
    """prev = 지난 press.json → 오늘 본 것을 더해 돌려준다. {"items":[{src,id,title,date,link,first}], "status":{src: n|오류}}"""
    items = {(x["src"], x["id"]): x for x in prev.get("items", [])}
    status = {}
    for src, url, id_re, link in PRESS_SOURCES:
        def once():
            r = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0 (daily_edu-insight)"})
            r.raise_for_status()
            r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
            return r.text
        try:
            if requests is None:
                raise RuntimeError("requests 없음")
            got = parse_press(NR.retry(once, f"공식 발표·{src}"), id_re)
            if not got:
                raise RuntimeError("목록에서 글을 찾지 못함(사이트 구조 변경?)")
            new = 0
            for g in got:
                k = (src, g["id"])
                if k not in items:
                    new += 1
                    items[k] = dict(g, src=src, link=link.format(id=g["id"]), first=now.strftime("%Y-%m-%d"))
            status[src] = f"{len(got)}건 확인 · 새 글 {new}"
            log(f"공식 발표 · {src}: {len(got)}건 (새 글 {new})")
        except Exception as e:  # noqa: BLE001
            status[src] = "오류"
            log(f"공식 발표 실패 · {src}: {e}")
            NR.fail(f"공식 발표·{src}", e)
    cut = (now - dt.timedelta(days=PRESS_KEEP_D)).strftime("%Y-%m-%d")
    keep = sorted((x for x in items.values() if x["date"] >= cut), key=lambda x: (x["date"], x["id"]), reverse=True)
    return {"items": keep, "status": status}


def press_view(press: dict, now: dt.datetime) -> dict:
    kw = [k.lower() for k in E.PRESS_KEYWORDS]
    rel = [dict(x, hit=[k for k in E.PRESS_KEYWORDS if k.lower() in x["title"].lower()][:3]) for x in press["items"]]
    rel = [x for x in rel if x["hit"]]
    after = [x for x in rel if x["date"] > E.UPDATED]
    return {"items": rel[:40], "status": press.get("status", {}), "total": len(press["items"]),
            "since_updated": len(after), "keep_days": PRESS_KEEP_D}


def demo_press(now: dt.datetime) -> dict:
    t = [("교육부", "[데모] 2028학년도 대입 통합형 수능 세부 시행계획 발표"), ("서울시교육청", "[데모] 2028학년도 서울 고입 전형 기본계획 안내"),
         ("교육부", "[데모] 고교학점제 이수기준 보완 방안"), ("서울시교육청", "[데모] 영재교육원 선발 결과 발표")]
    return {"items": [{"src": s, "id": str(i), "title": x, "date": (now - dt.timedelta(days=i * 3)).strftime("%Y-%m-%d"),
                       "link": "#", "first": ""} for i, (s, x) in enumerate(t)], "status": {"교육부": "데모", "서울시교육청": "데모"}}


def events_view(now: dt.datetime) -> list[dict]:
    today = now.date()
    out = []
    for d, label, grade, kind, basis in E.EVENTS:
        dd = (dt.date.fromisoformat(d) - today).days
        out.append({"date": d, "label": label, "grade": grade, "kind": kind, "basis": basis, "dday": dd,
                    "approx": not basis.startswith("학사") and "확정" not in basis})
    return out


def demo_news():
    return {lab: [{"title": f"[데모] {lab} 관련 가상 헤드라인 {i + 1}", "link": "#", "source": "데모", "date": "", "ts": "",
                   "tier": ("major", "trade", "major")[i]} for i in range(3)] for lab, _ in E.NEWS_QUERIES}


# ---------------------------------------------------------------- HTML
HTML = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>교육·입시 인사이트 · __DATE__</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js" charset="utf-8"></script>
<style>
:root{--surface-0:#f4f3f0;--surface-1:#fcfcfb;--border:#e3e2dd;--text-primary:#0b0b0b;--text-secondary:#52514e;--text-muted:#85847f;
 --grid:#ebeae6;--accent:#2a78d6;--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--s4:#eda100;
 --warn-bg:#fdf1e8;--warn-bd:#f2c7a6;--info-bg:#eaf2fc;--info-bd:#b9d3f3;--good-bg:#e7f6ef;--good-bd:#a9dcc4}
@media (prefers-color-scheme: dark){:root{--surface-0:#121211;--surface-1:#1a1a19;--border:#2e2e2b;--text-primary:#f0efec;--text-secondary:#c3c2b7;
 --text-muted:#8d8c84;--grid:#2a2a27;--accent:#3987e5;--s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;
 --warn-bg:#2e2119;--warn-bd:#5a3a24;--info-bg:#18243a;--info-bd:#2b4468;--good-bg:#15291f;--good-bd:#265a41}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface-0);color:var(--text-primary);line-height:1.6;font-size:15px;
 font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR","Malgun Gothic",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:24px;margin:0 0 4px}.meta{color:var(--text-secondary);font-size:13px}
nav{position:sticky;top:0;z-index:5;background:var(--surface-0);padding:10px 0;margin:8px 0 6px;display:flex;gap:6px;overflow-x:auto;border-bottom:1px solid var(--border)}
nav a{white-space:nowrap;text-decoration:none;color:var(--text-secondary);font-size:13px;padding:6px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface-1)}
section{margin-top:28px} h2{font-size:19px;margin:0 0 12px} h2 .num{color:var(--accent);margin-right:6px} h3{font-size:16px;margin:0 0 8px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:14px;padding:16px}
.grid{display:grid;gap:14px}.g2{grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr))}
.g3{grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr))}
.kp{border-radius:12px;padding:12px 14px;border:1px solid}
.kp.warn{background:var(--warn-bg);border-color:var(--warn-bd)}.kp.info{background:var(--info-bg);border-color:var(--info-bd)}.kp.good{background:var(--good-bg);border-color:var(--good-bd)}
.kp b{display:block;margin-bottom:4px}.kp .tag{font-size:11.5px;font-weight:700;margin-right:6px}
.kp p{margin:0;font-size:14px;color:var(--text-secondary)}
.tl{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px}
.tl > div{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:8px 10px;font-size:13px}
.tl .y{font-weight:700;color:var(--accent)}.tl .g{font-size:12px;color:var(--text-muted)}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th,td{padding:8px;border-bottom:1px solid var(--border);text-align:left;vertical-align:top}
th{color:var(--text-secondary);font-weight:600;font-size:12.5px;white-space:nowrap}
.tbl{overflow-x:auto}
table.num th,table.num td{text-align:right;white-space:nowrap;padding:6px 5px}table.num th:first-child,table.num td:first-child{text-align:left}
table.num td small{color:var(--s2);font-size:11px;margin-left:2px}table.num tr.sum td{font-weight:700;border-top:2px solid var(--border)}
table.num .l{text-align:left}table.num tr.grp td{color:var(--text-muted);font-size:12px;text-align:left;padding-top:10px}
.stars{color:var(--accent);letter-spacing:1px;white-space:nowrap}
.chart{width:100%;height:330px}
ul.tight{margin:0;padding-left:18px} ul.tight li{margin:4px 0}
.pill{display:inline-block;font-size:11.5px;padding:1px 8px;border-radius:999px;border:1px solid var(--border);color:var(--text-secondary);margin-right:4px}
.news li{padding:6px 0;border-bottom:1px solid var(--border);list-style:none}.news{margin:0;padding:0}
.news a{color:var(--text-primary);text-decoration:none}.news a:hover{text-decoration:underline}
.src{color:var(--text-muted);font-size:12px;margin-left:6px}
.muted{color:var(--text-muted);font-size:12.5px}
.note{font-size:12.5px;color:var(--text-secondary);margin:8px 0 0}
footer{margin-top:40px;color:var(--text-muted);font-size:12px}
.stale{background:var(--warn-bg);border:1px solid var(--warn-bd);border-radius:12px;padding:10px 14px;margin:14px 0;font-size:14px}
.stale b{color:var(--s2)}
.dd{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:10px}
.dd>div{background:var(--surface-1);border:1px solid var(--border);border-left:4px solid var(--k);border-radius:12px;padding:10px 12px}
.dd .n{font-size:22px;font-weight:800;letter-spacing:-.02em;color:var(--k);font-variant-numeric:tabular-nums;line-height:1.15}
.dd .l{font-weight:600;font-size:14px;margin-top:2px}.dd .m{font-size:12px;color:var(--text-muted)}
.tlsvg{overflow-x:auto;margin-top:12px}.tlsvg svg{display:block;min-width:720px;width:100%;height:auto}
.klg{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;color:var(--text-secondary);margin:6px 0}
.klg i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:-1px}
table.ev td.d{white-space:nowrap;font-variant-numeric:tabular-nums}table.ev td.dd2{white-space:nowrap;font-weight:700;font-variant-numeric:tabular-nums}
table.ev tr.past td{color:var(--text-muted)}table.ev .ap{font-size:11.5px;color:var(--text-muted)}
.press li{padding:7px 0;border-bottom:1px solid var(--border);list-style:none;display:flex;gap:8px;align-items:baseline}.press{margin:0;padding:0}
.press a{color:var(--text-primary);text-decoration:none;flex:1}.press a:hover{text-decoration:underline}
.press .d{color:var(--text-muted);font-size:12px;white-space:nowrap;font-variant-numeric:tabular-nums}
.press .new{font-size:11px;font-weight:700;color:var(--s2);margin-right:4px}
.press .kw{font-size:11px;color:var(--text-muted);white-space:nowrap}
footer a{color:var(--text-muted)}
.refhead{margin:34px 0 0;font-size:13px;color:var(--text-secondary)}.refhead a{color:var(--text-secondary)}
details.fold>summary{cursor:pointer;padding:12px 16px;background:var(--surface-1);border:1px solid var(--border);border-radius:14px}
details.fold>summary h2{display:inline;font-size:16px;margin:0}details.fold[open]>summary{margin-bottom:14px}
section:has(>details.fold){margin-top:10px}
</style></head><body><div class="wrap">
<header><h1>교육·입시 인사이트</h1>
<div class="meta">생성 __GENERATED__ · 정리 데이터 기준일 __UPDATED__ · 매일 갱신 · <a href="latest.pdf">PDF</a> · <a href="archive/">지난 리포트</a></div></header>
__DEMO__
<div id="stale"></div>
<nav><a href="#s1">① 핵심 요약</a><a href="#s7">② 공식 발표</a><a href="#s8">③ 이번 주 뉴스</a><a href="#s2">④ 의대 정원·합격선</a><a href="#s3">⑤ 반도체 계약학과</a><a href="#s4">⑥ 고교 선택</a><a href="#s5">⑦ 대학</a><a href="#s6">⑧ 진로 조언</a></nav>

<section id="s1"><h2><span class="num">①</span>핵심 요약 — 2031학년도 대입 학생 기준</h2>
 <div class="grid g3" id="kp"></div>
 <h3 style="margin-top:18px">다가오는 일정 (2026년 중2 → 2031학년도 입학)</h3>
 <div class="dd" id="dd"></div>
 <div class="tlsvg" id="tlsvg"></div>
 <div class="klg"><span><i style="background:var(--s1)"></i>고입</span><span><i style="background:var(--s2)"></i>대입</span><span><i style="background:var(--s3)"></i>학교생활</span><span>· 점선 테두리 = 작년 일정으로 잡은 예상 날짜</span></div>
 <details><summary class="muted" style="cursor:pointer">전체 일정·학년별 할 일 보기</summary>
  <div class="tbl"><table class="ev" id="evtbl"></table></div>
  <div class="tl" id="tl" style="margin-top:10px"></div></details>
 <p class="note">2031학년도 대입은 2028 대입 개편 체제(내신 5등급·통합형 수능)를 따릅니다. 대학별 세부 요강은 2029년경 확정되므로 그 전까지는 2028학년도 계획을 기준으로 봅니다.</p>
</section>

<section id="s7"><h2><span class="num">②</span>공식 발표 — 교육부·서울시교육청 (입시 관련, 자동 수집)</h2>
 <div class="card"><ul class="press" id="press"></ul><p class="note" id="press-note"></p></div></section>

<section id="s8"><h2><span class="num">③</span>이번 주 교육 뉴스 (최근 7일 · 자동 수집)</h2><div class="grid g2" id="news"></div></section>

<p class="refhead"><b>기준 자료</b> — 정리 데이터 기준일 __UPDATED__ · 매일 바뀌지 않아 접어 두었습니다. 제목을 누르면 펼쳐집니다 ·
 <a href="https://hanlimy-sinkbig.github.io/research/high-school/" target="_blank" rel="noopener">고교 진학 가이드(리서치)</a></p>

<section id="s2"><h2><span class="num">④</span>의대 정원과 합격선</h2>
 <div class="grid g2">
  <div class="card"><h3>의대 정원 계획 (명)</h3><div id="quota" class="chart"></div><p class="note" id="quota-note"></p>
   <h3 style="margin-top:16px">권역별 의대 정원 (명)</h3><div class="tbl"><table class="num" id="quota-region"></table></div>
   <h3 style="margin-top:16px">주요 대학 의대 정원 (명)</h3><div class="tbl"><table class="num" id="quota-univ"></table></div>
   <p class="note" id="quota-tbl-note"></p></div>
  <div class="card"><h3>2026학년도 정시 합격선 (국수탐 백분위 평균, 70%컷)</h3><div id="cuts" class="chart"></div>
   <p class="note"><span style="color:var(--s1)">■</span> 의대 &nbsp;<span style="color:var(--s2)">■</span> 반도체 계약학과 &nbsp;<span style="color:var(--s3)">■</span> 서울대 자연계 · 출처: 종로학원 분석(어디가 공개 자료)</p></div>
 </div>
</section>

<section id="s3"><h2><span class="num">⑤</span>반도체 계약학과 정원과 합격선</h2>
 <div class="grid g2">
  <div class="card"><h3>2027학년도 모집인원 (수시·정시, 명)</h3><div id="semi-quota" class="chart" style="height:360px"></div>
   <p class="note"><span style="color:var(--s1)">■</span> 수시 &nbsp;<span style="color:var(--s2)">■</span> 정시 · 학과명 앞 [삼]=삼성전자, [SK]=SK하이닉스</p></div>
  <div class="card"><h3>정시 합격선 추이 (국수탐 백분위 평균, 70%컷)</h3><div id="semi-trend" class="chart" style="height:360px"></div>
   <p class="note">2025학년도는 대학들이 비공개. 반도체 평균은 연세·고려·성균관·한양·서강 5개교 기준 · 출처: 종로학원 분석</p></div>
 </div>
 <div class="card tbl" style="margin-top:14px"><h3>학과별 모집인원·합격선</h3><table class="num" id="semi-tbl"></table>
  <p class="note" id="semi-note"></p></div>
 <div class="card tbl" style="margin-top:14px"><h3>수시 합격선·경쟁률</h3><table id="semi-susi"></table></div>
</section>

<section id="s4"><h2><span class="num">⑥</span>고교 선택 — 의대 지망 기준 비교</h2>
 <div class="card tbl"><table><thead><tr><th>유형</th><th>원서 시기</th><th>경쟁률</th><th>의대 적합도</th><th>내신</th><th>장점</th><th>유의점</th></tr></thead><tbody id="types"></tbody></table>
  <p class="note">의대 적합도(★5)는 의·약학 진학 제재, 5등급제 내신 확보 난도, 서울대 지역균형 지원 가능 여부를 종합한 정리입니다. 학생의 성향·성적에 따라 달라질 수 있습니다.</p></div>
 <div class="grid g3" style="margin-top:14px">
  <div class="card"><h3>영재학교 경쟁률 추이</h3><div id="gifted" class="chart" style="height:240px"></div>
   <table id="gifted-tbl"></table></div>
  <div class="card"><h3>서울 과학고</h3><table id="sci"></table><p class="note" id="sci-note"></p></div>
  <div class="card"><h3>자사고 경쟁률 (2026학년도)</h3><table id="jsg"></table>
   <p class="note">5등급제에서 내신 1등급(상위 10%) 확보가 어렵다는 인식으로 학군지 자사고 지원이 줄고, 대형 일반고·외고·국제고로 분산되는 흐름입니다.</p></div>
 </div>
</section>

<section id="s5"><h2><span class="num">⑦</span>대학 — 설카포 · 서성한</h2>
 <div class="card tbl"><table><thead><tr><th>대학</th><th>의대</th><th>반도체 계약학과</th><th>입시 포인트</th><th>참고 합격선·실적</th></tr></thead><tbody id="univ"></tbody></table></div>
</section>

<section id="s6"><h2><span class="num">⑧</span>의대·반도체 지망 학생을 위한 조언 (서울 학군지·2028년 고1 입학 기준)</h2>
 <div class="grid g2" id="advice"></div>
 <div class="card" style="margin-top:14px"><h3>선택과목 로드맵 (2022 개정 교육과정 · 의예과 지망)</h3>
  <div class="tbl"><table><thead><tr><th>학년</th><th>영역</th><th>과목</th><th>왜</th></tr></thead><tbody id="subj"></tbody></table></div></div>
 <p class="note">이 조언은 공개 자료를 바탕으로 한 일반적 정리입니다. 고교 선택과 과목 편성은 목표 학교의 교육과정 편성표, 대학별 최신 요강, 학교 진학 상담으로 꼭 확인하세요.</p>
</section>

<footer><b>출처</b><ul class="tight" id="sources"></ul>
 기사 본문은 싣지 않고 제목과 원문 링크만 제공합니다. 수치는 보도 기준이며 최종 판단은 공식 요강을 확인하세요. · edu_insight.py</footer>
</div>
<script>
const D=__DATA__;
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const C={text:css('--text-primary'),sub:css('--text-secondary'),muted:css('--text-muted'),grid:css('--grid'),surf:css('--surface-1'),
 s1:css('--s1'),s2:css('--s2'),s3:css('--s3'),s4:css('--s4')};
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cfg={displayModeBar:false,responsive:true};
const L=(x={})=>Object.assign({paper_bgcolor:'rgba(0,0,0,0)',plot_bgcolor:'rgba(0,0,0,0)',
 font:{family:getComputedStyle(document.body).fontFamily,color:C.sub,size:12},margin:{l:50,r:20,t:8,b:30},showlegend:false,
 hoverlabel:{bgcolor:C.surf,bordercolor:C.grid,font:{color:C.text}},xaxis:{gridcolor:'rgba(0,0,0,0)'},yaxis:{gridcolor:C.grid,zeroline:false}},x);
const tag={warn:'주의',info:'제도',good:'기회'};
document.getElementById('kp').innerHTML=D.key_points.map(([t,b,k])=>`<div class="kp ${k}"><b><span class="tag">${tag[k]}</span>${esc(t)}</b><p>${esc(b)}</p></div>`).join('');
// 정리 데이터가 오래되면 알림
if(D.stale_days>D.stale_limit)document.getElementById('stale').innerHTML=`<div class="stale"><b>⚠ 정리 데이터가 ${D.stale_days}일 전(${esc(D.updated)}) 기준입니다.</b> 정원·합격선·제도 설명이 최신이 아닐 수 있어요. `+
 (D.press.since_updated?`기준일 이후 입시 관련 공식 발표가 <a href="#s7">${D.press.since_updated}건</a> 나왔습니다. `:'')+`<span class="muted">edu_data.py 를 고치고 UPDATED 날짜를 바꾸면 사라집니다.</span></div>`;
// D-day
const KC={hs:C.s1,univ:C.s2,school:C.s3}, KN={hs:'고입',univ:'대입',school:'학교'};
const EV=D.events, fut=EV.filter(e=>e.dday>=0);
const ddtxt=n=>n===0?'D-day':'D-'+n.toLocaleString();
const fmt=s=>{const [y,m,d]=s.split('-');return `${y}.${+m}.${+d}`};
document.getElementById('dd').innerHTML=fut.slice(0,4).map(e=>`<div style="--k:${KC[e.kind]}"><div class="n">${ddtxt(e.dday)}</div><div class="l">${esc(e.label)}</div>
 <div class="m">${fmt(e.date)} · ${esc(e.grade)}${e.approx?' · '+esc(e.basis):''}</div></div>`).join('');
(function(){ // 가로 타임라인 (SVG)
 const W=1000,H=170,P=24, t=s=>new Date(s+'T00:00:00').getTime();
 const today=t(D.today), x0=Math.min(today,t(EV[0].date))-45*864e5, x1=t(EV.at(-1).date)+90*864e5;
 const X=v=>P+(v-x0)/(x1-x0)*(W-2*P), base=118;
 let g='';
 D.grades.forEach(([s,lab],i)=>{const a=Math.max(X(t(s)),P), b=i+1<D.grades.length?X(t(D.grades[i+1][0])):W-P; if(b<=P)return;
  g+=`<rect x="${a}" y="18" width="${b-a}" height="${H-40}" fill="${i%2?C.grid:'transparent'}" opacity=".6"/>
  <text x="${(a+b)/2}" y="14" text-anchor="middle" font-size="12" font-weight="700" fill="${C.sub}">${lab}</text>`;});
 for(let y=new Date(x0).getFullYear()+1;t(y+'-01-01')<x1;y++){const xx=X(t(y+'-01-01'));
  g+=`<line x1="${xx}" y1="${base}" x2="${xx}" y2="${base+6}" stroke="${C.muted}"/><text x="${xx}" y="${base+20}" text-anchor="middle" font-size="11" fill="${C.muted}">${y}</text>`;}
 g+=`<line x1="${P}" y1="${base}" x2="${W-P}" y2="${base}" stroke="${C.muted}" stroke-width="1.5"/>`;
 const xt=X(today);
 g+=`<line x1="${xt}" y1="22" x2="${xt}" y2="${base}" stroke="${C.text}" stroke-dasharray="3 3"/><text x="${xt}" y="${H-6}" text-anchor="middle" font-size="11" font-weight="700" fill="${C.text}">오늘</text>`;
 let lastX=-99, lvl=0;
 EV.forEach((e,i)=>{const xx=X(t(e.date)); lvl=(xx-lastX<20)?lvl+1:0; lastX=xx; const yy=base-14-lvl*20;
  const past=e.dday<0;
  g+=`<g opacity="${past?.4:1}"><title>${esc(fmt(e.date)+' '+e.label+' ('+e.basis+')')}</title>
  ${lvl?`<line x1="${xx}" y1="${yy+9}" x2="${xx}" y2="${base}" stroke="${KC[e.kind]}" stroke-width="1"/>`:''}
  <circle cx="${xx}" cy="${yy}" r="9" fill="${KC[e.kind]}" ${e.approx?`stroke="${C.surf}" stroke-width="2" stroke-dasharray="2 2"`:''}/>
  <text x="${xx}" y="${yy+4}" text-anchor="middle" font-size="10" font-weight="700" fill="#fff">${i+1}</text></g>`;});
 document.getElementById('tlsvg').innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="입시 일정 타임라인">${g}</svg>`;
})();
document.getElementById('evtbl').innerHTML='<tr><th>#</th><th>날짜</th><th>D-day</th><th>일정</th><th>학년</th><th>근거</th></tr>'+
 EV.map((e,i)=>`<tr class="${e.dday<0?'past':''}"><td>${i+1}</td><td class="d">${fmt(e.date)}</td><td class="dd2" style="color:${e.dday<0?'':KC[e.kind]}">${e.dday<0?'지남':ddtxt(e.dday)}</td>
 <td><span class="pill">${KN[e.kind]}</span>${esc(e.label)}</td><td>${esc(e.grade)}</td><td class="ap">${esc(e.basis)}</td></tr>`).join('');
// 공식 발표
const PR=D.press, todayS=D.today;
document.getElementById('press').innerHTML=PR.items.length?PR.items.map(x=>`<li><span class="pill">${esc(x.src)}</span><a href="${esc(x.link)}" target="_blank" rel="noopener">${x.first===todayS?'<span class="new">NEW</span>':''}${esc(x.title)}</a>
 <span class="kw">${esc(x.hit.join('·'))}</span><span class="d">${esc(x.date.slice(5).replace('-','/'))}</span></li>`).join(''):'<li class="muted">아직 모인 입시 관련 발표가 없습니다. 매일 쌓입니다.</li>';
document.getElementById('press-note').textContent=`최근 ${PR.keep_days}일 공식 발표 ${PR.total}건 중 입시 관련 단어가 든 글만 표시 · 오늘 수집: `+
 Object.entries(PR.status).map(([k,v])=>k+' '+v).join(', ')+' · 두 곳 모두 목록 첫 쪽만 읽혀 매일 모아 둡니다.';
document.getElementById('tl').innerHTML=D.timeline.map(([y,g,t])=>`<div><div class="y">${esc(y)}</div><div class="g">${esc(g)}</div>${esc(t)}</div>`).join('');

// 정원 (2단 누적: 기존 + 지역의사 증원)
const Q=D.quota;
Plotly.newPlot('quota',[
 {type:'bar',x:Q.x,y:Q.base,name:'기존 정원',marker:{color:C.s1,line:{color:C.surf,width:2}},hovertemplate:'기존 %{y:,}명<extra></extra>'},
 {type:'bar',x:Q.x,y:Q.regional,name:'지역의사 증원',marker:{color:C.s2,line:{color:C.surf,width:2}},
  text:Q.regional.map(v=>v?'+'+v:''),textposition:'outside',cliponaxis:false,textfont:{color:C.sub},hovertemplate:'지역의사 +%{y:,}명<extra></extra>'}],
 L({barmode:'stack',showlegend:true,legend:{orientation:'h',y:1.12,x:0},yaxis:{gridcolor:C.grid,range:[0,4300],tickformat:','}}),cfg);
document.getElementById('quota-note').textContent=D.quota_note;
const MT=D.med_table, yh='<tr><th></th>'+MT.years.map(y=>`<th>${y}</th>`).join('')+'</tr>';
const cell=(v,inc)=>`<td>${v.toLocaleString()}${inc?`<small>+${inc}</small>`:''}</td>`;
document.getElementById('quota-region').innerHTML=yh+MT.regions.map(r=>`<tr class="${r.sum?'sum':''}"><td>${esc(r.name)}</td>${r.vals.map((v,i)=>cell(v,r.inc[i])).join('')}</tr>`).join('');
let lastG='';document.getElementById('quota-univ').innerHTML=yh+MT.univs.map(u=>{const g=u.group!==lastG?`<tr class="grp"><td colspan="${MT.years.length+1}">${esc(u.group)}</td></tr>`:'';lastG=u.group;
 return g+`<tr><td>${esc(u.name)}</td>${u.vals.map((v,i)=>cell(v,u.inc[i])).join('')}</tr>`}).join('');
document.getElementById('quota-tbl-note').textContent=MT.note;

// 합격선
const cuts=[...D.cuts].sort((a,b)=>a[1]-b[1]);
const col={med:C.s1,semi:C.s2,eng:C.s3};
Plotly.newPlot('cuts',[{type:'bar',orientation:'h',y:cuts.map(c=>c[0]),x:cuts.map(c=>c[1]),marker:{color:cuts.map(c=>col[c[2]])},width:0.6,
 text:cuts.map(c=>c[1].toFixed(1)),textposition:'outside',cliponaxis:false,textfont:{color:C.sub,size:11},hovertemplate:'%{y}: %{x:.1f}<extra></extra>'}],
 L({margin:{l:150,r:36,t:8,b:30},xaxis:{range:[93,100],gridcolor:C.grid},yaxis:{gridcolor:'rgba(0,0,0,0)',automargin:true}}),cfg);

// 반도체 계약학과
const SM=D.semi, tagc=c=>c==='삼성전자'?'[삼]':'[SK]';
const sm=[...SM].sort((a,b)=>a.m27-b.m27);
Plotly.newPlot('semi-quota',[
 {type:'bar',orientation:'h',y:sm.map(r=>tagc(r.corp)+' '+r.short),x:sm.map(r=>r.m27-r.j27),name:'수시',marker:{color:C.s1,line:{color:C.surf,width:1}},hovertemplate:'수시 %{x}명<extra></extra>'},
 {type:'bar',orientation:'h',y:sm.map(r=>tagc(r.corp)+' '+r.short),x:sm.map(r=>r.j27),name:'정시',marker:{color:C.s2,line:{color:C.surf,width:1}},
  text:sm.map(r=>r.m27+'명'),textposition:'outside',cliponaxis:false,textfont:{color:C.sub,size:11},hovertemplate:'정시 %{x}명<extra></extra>'}],
 L({barmode:'stack',margin:{l:96,r:44,t:8,b:30},xaxis:{gridcolor:C.grid,range:[0,115]},yaxis:{gridcolor:'rgba(0,0,0,0)',automargin:true}}),cfg);
const T=D.semi_trend;
Plotly.newPlot('semi-trend',[
 {type:'scatter',mode:'lines+markers+text',x:T.x,y:T.med_local,name:'지방권 의대 평균',connectgaps:true,line:{color:C.s1,width:2},marker:{size:7},
  text:T.med_local.map(v=>v??''),textposition:'top center',textfont:{color:C.sub,size:11},hovertemplate:'지방권 의대 %{y}<extra></extra>'},
 {type:'scatter',mode:'lines+markers+text',x:T.x,y:T.semi,name:'반도체 계약학과 5개교 평균',connectgaps:true,line:{color:C.s2,width:2},marker:{size:7},
  text:T.semi.map(v=>v??''),textposition:'bottom center',textfont:{color:C.sub,size:11},hovertemplate:'반도체 평균 %{y}<extra></extra>'},
 {type:'scatter',mode:'lines+markers',x:T.x,y:T.korea,name:'고려대 반도체공',connectgaps:false,line:{color:C.s3,width:2,dash:'dot'},marker:{size:6},hovertemplate:'고려대 %{y}<extra></extra>'}],
 L({showlegend:true,legend:{orientation:'h',y:1.14,x:0},yaxis:{gridcolor:C.grid,range:[93.5,99]},xaxis:{type:'category',gridcolor:'rgba(0,0,0,0)'}}),cfg);
document.getElementById('semi-tbl').innerHTML='<tr><th>학과</th><th class="l">협약 기업</th><th>2026</th><th>2027</th><th>2027 정시</th><th>2026 정시 70%컷</th><th>2027 수시 경쟁률</th><th class="l">2028 계획</th></tr>'+
 SM.map(r=>`<tr><td><b>${esc(r.name)}</b></td><td class="l">${esc(r.corp)}</td><td>${r.m26}</td><td>${r.m27}${r.m27!==r.m26?`<small>${r.m27-r.m26}</small>`:''}</td><td>${r.j27||'없음'}</td><td>${r.cut26??'비공개'}</td><td>${esc(r.rate27)}</td><td class="l">${esc(r.y28)}</td></tr>`).join('')+
 `<tr class="sum"><td>합계 (10개 학과)</td><td></td><td>${SM.reduce((a,r)=>a+r.m26,0)}</td><td>${SM.reduce((a,r)=>a+r.m27,0)}</td><td>${SM.reduce((a,r)=>a+r.j27,0)}</td><td>96.2 (5개교)</td><td>28.5:1 (5개교)</td><td></td></tr>`;
document.getElementById('semi-note').textContent=D.semi_note;
document.getElementById('semi-susi').innerHTML='<tr><th>구분</th><th>합격선</th><th>비고</th></tr>'+D.semi_susi.map(([a,b,c])=>`<tr><td><b>${esc(a)}</b></td><td>${esc(b)}</td><td>${esc(c)}</td></tr>`).join('');

// 고교 유형
const star=n=>'★'.repeat(n)+'<span style="opacity:.25">'+'★'.repeat(5-n)+'</span>';
document.getElementById('types').innerHTML=D.school_types.map(s=>`<tr><td><b>${esc(s.type)}</b></td><td>${esc(s.when)}</td><td>${esc(s.rate)}</td>
 <td class="stars">${star(s.fit)}</td><td>${esc(s.naesin)}</td><td>${esc(s.pros)}</td><td>${esc(s.cons)}</td></tr>`).join('');
const G=D.gifted_rate;
Plotly.newPlot('gifted',[{type:'bar',x:G.x,y:G.y,marker:{color:C.s1},width:0.55,text:G.y.map(v=>v.toFixed(2)),textposition:'outside',
 cliponaxis:false,textfont:{color:C.sub},hovertemplate:'%{x}학년도 %{y:.2f}:1<extra></extra>'}],L({yaxis:{gridcolor:C.grid,range:[0,7]}}),cfg);
document.getElementById('gifted-tbl').innerHTML='<tr><th>영재학교 (2027 모집)</th><th>인원</th></tr>'+D.gifted.map(([n,c])=>`<tr><td>${esc(n)}</td><td>${c}명</td></tr>`).join('');
document.getElementById('sci').innerHTML=D.science_seoul.map(([n,t])=>`<tr><td><b>${esc(n)}</b></td><td>${esc(t)}</td></tr>`).join('');
document.getElementById('sci-note').textContent=D.science_note;
document.getElementById('jsg').innerHTML=D.jasago.map(([n,t])=>`<tr><td><b>${esc(n)}</b></td><td>${esc(t)}</td></tr>`).join('');

// 대학
document.getElementById('univ').innerHTML=D.univs.map(u=>`<tr><td><b>${esc(u.name)}</b><br><span class="pill">${esc(u.group)}</span></td>
 <td>${esc(u.med)}</td><td>${esc(u.semi)}</td><td>${esc(u.points)}</td><td>${esc(u.result)}</td></tr>`).join('');

// 조언
document.getElementById('advice').innerHTML=D.advice.map(([t,items])=>`<div class="card"><h3>${esc(t)}</h3><ul class="tight">${items.map(i=>`<li>${esc(i)}</li>`).join('')}</ul></div>`).join('');
document.getElementById('subj').innerHTML=D.subjects.map(r=>`<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td><b>${esc(r[2])}</b></td><td>${esc(r[3])}</td></tr>`).join('');

// 뉴스
document.getElementById('news').innerHTML=Object.entries(D.news).map(([lab,items])=>`<div class="card"><h3>${esc(lab)} <span class="muted">${items.length}건</span></h3>
 ${items.length?`<ul class="news">${items.map(n=>`<li><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><span class="src">${tierB(n)}${esc(n.source)} ${esc(n.date)}</span></li>`).join('')}</ul>`:(D.fails||[]).includes('뉴스·'+lab)?'<p class="muted"><b>데이터 없음</b> — 다시 시도했지만 가져오지 못했습니다. 다음 실행 때 다시 받아 옵니다.</p>':'<p class="muted">이번 주 기사가 없습니다.</p>'}</div>`).join('');
document.getElementById('sources').innerHTML=D.sources.map(([t,u])=>`<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a></li>`).join('');
// 기준 자료(④~⑧)는 접어 둠 — 그래프를 다 그린 뒤 접고, 펼칠 때 크기를 다시 맞춤. 위 탭을 누르면 그 구역이 펼쳐짐 (2026-12)
['s2','s3','s4','s5','s6'].forEach(id=>{const s=document.getElementById(id);if(!s)return;const h=s.querySelector('h2'),d=document.createElement('details'),sm=document.createElement('summary');
 d.className='fold';sm.appendChild(h);d.appendChild(sm);while(s.firstChild)d.appendChild(s.firstChild);s.appendChild(d);});
document.addEventListener('toggle',e=>{if(e.target.open&&window.Plotly)e.target.querySelectorAll('.js-plotly-plot').forEach(p=>Plotly.Plots.resize(p));},true);
document.querySelectorAll('nav a').forEach(a=>a.addEventListener('click',()=>{const d=document.querySelector(a.getAttribute('href')+'>details.fold');if(d)d.open=true;}));
</script></body></html>
"""


def med_table() -> dict:
    """대학별 정원(edu_data.MED_SCHOOLS)에서 2026~2031 권역·주요 대학 표를 만든다."""
    years = E.QUOTA["x"]

    def series(base, i27, i28):
        inc = [0 if y == "2026" else (i27 if y == "2027" else i28) for y in years]
        return [base + i for i in inc], inc

    regions = []
    for key, label in (("서울", "서울권"), ("경인", "경인권"), ("지방", "지방권")):
        rows = [v for v in E.MED_SCHOOLS.values() if v[0] == key]
        vals, inc = series(sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows))
        regions.append({"name": f"{label} ({len(rows)}개교)", "vals": vals, "inc": inc})
    new = [E.NEW_MED_2030 if int(y) >= 2030 else 0 for y in years]
    regions.append({"name": "공공·신설 의대", "vals": new, "inc": [0] * len(years)})
    tot = [sum(r["vals"][i] for r in regions) for i in range(len(years))]
    regions.append({"name": "전국 합계", "vals": tot, "inc": [t - tot[0] for t in tot], "sum": True})

    grp = {"서울": "서울권", "경인": "경인권", "지방": "지방권"}
    univs = []
    for n in sorted(E.MED_FEATURED, key=lambda n: ["서울", "경인", "지방"].index(E.MED_SCHOOLS[n][0])):
        reg, b, i27, i28 = E.MED_SCHOOLS[n]
        vals, inc = series(b, i27, i28)
        univs.append({"name": n, "group": grp[reg], "vals": vals, "inc": inc})
    return {"years": years, "regions": regions, "univs": univs, "note": E.MED_TABLE_NOTE}


def build_data(news: dict, press: dict, now: dt.datetime) -> dict:
    return {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "today": now.strftime("%Y-%m-%d"), "updated": E.UPDATED,
        "key_points": E.KEY_POINTS, "timeline": E.TIMELINE, "quota": E.QUOTA, "quota_note": E.QUOTA_NOTE, "med_table": med_table(), "semi": E.SEMI, "semi_trend": E.SEMI_TREND, "semi_note": E.SEMI_NOTE, "semi_susi": E.SEMI_SUSI,
        "cuts": E.CUTS, "school_types": E.SCHOOL_TYPES, "gifted": E.GIFTED, "gifted_rate": E.GIFTED_RATE,
        "science_seoul": E.SCIENCE_SEOUL, "science_note": E.SCIENCE_NOTE, "jasago": E.JASAGO_NOTE,
        "univs": E.UNIVS, "advice": E.ADVICE, "subjects": E.SUBJECTS, "sources": E.SOURCES, "news": news,
        "events": events_view(now), "grades": E.GRADES, "press": press_view(press, now),
        "stale_days": (now.date() - dt.date.fromisoformat(E.UPDATED)).days, "stale_limit": E.STALE_DAYS,
    }


def render_html(d: dict, demo: bool) -> str:
    banner = ('<div style="background:#fff4d6;color:#5a4300;border:1px solid #f0d27a;padding:10px 14px;border-radius:10px;'
              'margin:14px 0;font-size:14px"><b>데모 모드</b> — 뉴스는 가상 데이터입니다.</div>') if demo else ""
    return (HTML.replace("__DATA__", json.dumps(d, ensure_ascii=False).replace("</", "<\\/")).replace("__DEMO__", banner)
            .replace("__DATE__", d["today"]).replace("__GENERATED__", html.escape(d["generated"]))
            .replace("__UPDATED__", d["updated"]))


# ---------------------------------------------------------------- PDF
def render_pdf(d: dict, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.backends.backend_pdf import PdfPages

    have = {f.name for f in font_manager.fontManager.ttflist}
    for nm in ("Apple SD Gothic Neo", "AppleGothic", "Malgun Gothic", "Noto Sans CJK KR", "NanumGothic"):
        if nm in have:
            plt.rcParams["font.family"] = nm
            break
    plt.rcParams.update({"axes.unicode_minus": False, "font.size": 8.5, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.edgecolor": "#e6e5e0"})
    TEXT, SUB, MUTED, S1, S2, S3 = "#0b0b0b", "#52514e", "#85847f", "#2a78d6", "#eb6834", "#1baf7a"
    KC = {"warn": S2, "info": S1, "good": S3}

    def wrap(t, w):
        out, cur, n = [], "", 0
        for ch in t:
            cw = 2 if ord(ch) > 0x2000 else 1
            if n + cw > w and cur:
                out.append(cur); cur, n = "", 0
            cur += ch; n += cw
        return out + ([cur] if cur else [])

    class Page:
        def __init__(s, pdf, title, pno):
            s.pdf, s.fig, s.y = pdf, plt.figure(figsize=(8.27, 11.69)), 0.905
            s.fig.text(0.06, 0.965, title, fontsize=15, fontweight="bold", color=TEXT, va="top")
            s.fig.text(0.06, 0.94, f"생성 {d['generated']} · 정리 기준일 {d['updated']} · 수치는 보도 기준, 공식 요강으로 확인",
                       fontsize=7.5, color=SUB, va="top")
            s.fig.text(0.94, 0.02, str(pno), fontsize=7, color=MUTED, ha="right")
            s.fig.text(0.06, 0.02, "daily_edu-insight · 일반 정보 정리이며 개별 진학 상담을 대신하지 않습니다", fontsize=6.5, color=MUTED)

        def t(s, txt, size=8.5, color=TEXT, bold=False, ind=0.0, lh=0.0155, w=104, url=None):
            for k, part in enumerate(wrap(txt, w)):
                o = s.fig.text(0.06 + ind, s.y, part, fontsize=size, color=color, va="top", fontweight="bold" if bold else "normal")
                if url:
                    o.set_url(url)
                s.y -= lh

        def close(s):
            s.pdf.savefig(s.fig); plt.close(s.fig)

    with PdfPages(path) as pdf:
        pno = 1
        pg = Page(pdf, f"교육·입시 인사이트 · {d['today']}", pno)
        if d.get("fails"):
            pg.t("※ 데이터 없음(3번 재시도 후 실패): " + ", ".join(d["fails"]), 8, "#a15c00", bold=True)
            pg.y -= 0.006
        pg.t("① 핵심 요약 — 2031학년도 대입 학생 기준", 10.5, bold=True)
        for title, body, k in d["key_points"]:
            pg.t("■ " + title, 9, KC[k], bold=True)
            pg.t(body, 8, SUB, ind=0.02, lh=0.0145, w=100)
            pg.y -= 0.004
        pg.y -= 0.006
        if d["stale_days"] > d["stale_limit"]:
            pg.t(f"※ 정리 데이터가 {d['stale_days']}일 전({d['updated']}) 기준 — 기준일 이후 입시 관련 공식 발표 {d['press']['since_updated']}건", 8, "#a15c00", bold=True)
        pg.t("다가오는 일정 (D-day)", 10, bold=True)
        KCOL = {"hs": S1, "univ": S2, "school": S3}
        for e in [e for e in d["events"] if e["dday"] >= 0][:7]:
            dd = "D-day" if e["dday"] == 0 else f"D-{e['dday']:,}"
            pg.t(f"{dd:>8}  {e['date']} ({e['grade']})  {e['label']}" + (f"  · {e['basis']}" if e["approx"] else ""),
                 8.2, KCOL[e["kind"]], ind=0.01, lh=0.0148)
        pg.y -= 0.01
        h = 0.2
        ax = pg.fig.add_axes([0.08, pg.y - h, 0.38, h - 0.03])
        Q = d["quota"]
        ax.bar(Q["x"], Q["base"], color=S1, label="기존 정원", edgecolor="white", linewidth=1.5)
        ax.bar(Q["x"], Q["regional"], bottom=Q["base"], color=S2, label="지역의사 증원", edgecolor="white", linewidth=1.5)
        for x, b, r in zip(Q["x"], Q["base"], Q["regional"]):
            if r:
                ax.text(x, b + r + 40, f"+{r}", ha="center", fontsize=7, color=SUB)
        ax.set_ylim(0, 4300); ax.set_title("의대 정원 계획(명)", loc="left", fontsize=9)
        ax.legend(fontsize=6.5, frameon=False, loc="upper left", ncol=2); ax.tick_params(labelsize=7)
        ax2 = pg.fig.add_axes([0.66, pg.y - h, 0.29, h - 0.03])
        cuts = sorted(d["cuts"], key=lambda c: c[1])
        ax2.barh([c[0] for c in cuts], [c[1] for c in cuts], color=[{"med": S1, "semi": S2, "eng": S3}[c[2]] for c in cuts], height=0.6)
        ax2.set_xlim(93, 100); ax2.set_title("2026 정시 70%컷(백분위)", loc="left", fontsize=9); ax2.tick_params(labelsize=6.5)
        pg.close()

        pno += 1
        pg = Page(pdf, "② 의대 정원 — 권역·주요 대학 (2026~2031학년도)", pno)
        MT = d["med_table"]
        cols = [0.27 + i * 0.115 for i in range(len(MT["years"]))]

        def row(name, vals, inc, bold=False, color=TEXT):
            pg.fig.text(0.06, pg.y, name, fontsize=8.2, color=color, weight="bold" if bold else "normal", va="top")
            for x, v, i in zip(cols, vals, inc):
                pg.fig.text(x + 0.07, pg.y, f"{v:,}" + (f" (+{i})" if i else ""), fontsize=8.2, color=color,
                            weight="bold" if bold else "normal", va="top", ha="right")
            pg.y -= 0.019

        for title, rows in (("권역별 의대 정원(명)", MT["regions"]), ("주요 대학 의대 정원(명)", MT["univs"])):
            pg.t(title, 10, bold=True)
            for x, y in zip(cols, MT["years"]):
                pg.fig.text(x + 0.07, pg.y, y, fontsize=8, color=SUB, va="top", ha="right", weight="bold")
            pg.y -= 0.019
            last = ""
            for r in rows:
                if r.get("group") and r["group"] != last:
                    pg.t(r["group"], 7.8, MUTED, bold=True); last = r["group"]
                row(r["name"], r["vals"], r["inc"], bold=r.get("sum", False))
            pg.y -= 0.012
        pg.t(MT["note"], 7.6, SUB, lh=0.0138, w=110)
        pg.close()

        pno += 1
        pg = Page(pdf, "③ 반도체 계약학과 — 정원과 합격선", pno)
        SM = d["semi"]; T = d["semi_trend"]
        h = 0.24
        ax = pg.fig.add_axes([0.17, pg.y - h, 0.3, h - 0.02])
        sm = sorted(SM, key=lambda r: r["m27"])
        lab = [("[삼] " if r["corp"] == "삼성전자" else "[SK] ") + r["short"] for r in sm]
        ax.barh(lab, [r["m27"] - r["j27"] for r in sm], color=S1, label="수시", height=0.6)
        ax.barh(lab, [r["j27"] for r in sm], left=[r["m27"] - r["j27"] for r in sm], color=S2, label="정시", height=0.6)
        for i, r in enumerate(sm):
            ax.text(r["m27"] + 2, i, f"{r['m27']}", va="center", fontsize=6.5, color=SUB)
        ax.set_xlim(0, 115); ax.set_title("2027 모집인원(명)", loc="left", fontsize=9); ax.tick_params(labelsize=6.5)
        ax.legend(fontsize=6.5, frameon=False, loc="lower right")
        ax2 = pg.fig.add_axes([0.6, pg.y - h, 0.35, h - 0.02])
        for key, lb, col, ls in (("med_local", "지방권 의대 평균", S1, "-"), ("semi", "반도체 5개교 평균", S2, "-"), ("korea", "고려대 반도체공", S3, ":")):
            pts = [(i, v) for i, v in enumerate(T[key]) if v is not None]
            ax2.plot([p[0] for p in pts], [p[1] for p in pts], ls, color=col, marker="o", ms=3, label=lb)
        ax2.set_xticks(range(len(T["x"]))); ax2.set_xticklabels(T["x"])
        ax2.set_ylim(93.5, 99); ax2.set_title("정시 70%컷 추이(백분위 평균)", loc="left", fontsize=9)
        ax2.tick_params(labelsize=6.5); ax2.legend(fontsize=6, frameon=False, loc="lower right")
        pg.y -= h + 0.035
        pg.t("학과별 (2026 → 2027 모집 · 2027 정시 · 2026 정시 70%컷 · 2027 수시 경쟁률 · 2028 계획)", 9.5, bold=True)
        for r in SM:
            pg.t(f"{r['name']} [{r['corp']}]  {r['m26']}→{r['m27']}명 · 정시 {r['j27'] or '없음'} · 70%컷 {r['cut26'] or '비공개'} · 수시 {r['rate27']} · 2028: {r['y28']}",
                 7.8, ind=0.01, lh=0.0145, w=118)
        pg.y -= 0.006
        pg.t("수시 합격선·경쟁률", 9.5, bold=True)
        for a, b, c in d["semi_susi"]:
            pg.t(f"{a}: {b} ({c})", 7.8, SUB, ind=0.01, lh=0.0145)
        pg.y -= 0.006
        pg.t(d["semi_note"], 7.6, SUB, lh=0.0138, w=110)
        pg.close()

        pno += 1
        pg = Page(pdf, "④ 고교 선택 · ⑤ 대학", pno)
        pg.t("고교 유형 비교 (의대 지망 기준, 적합도 ★5)", 10.5, bold=True)
        for s in d["school_types"]:
            pg.t(f"{s['type']}  {'★' * s['fit']}{'☆' * (5 - s['fit'])}  · {s['when']} · {s['rate']}", 8.8, bold=True)
            pg.t("장점: " + s["pros"], 7.8, SUB, ind=0.02, lh=0.014, w=102)
            pg.t("유의: " + s["cons"], 7.8, SUB, ind=0.02, lh=0.014, w=102)
            pg.y -= 0.004
        pg.t("영재학교 2027 모집: " + ", ".join(f"{n} {c}" for n, c in d["gifted"]) + f" · 경쟁률 {d['gifted_rate']['y'][-1]}:1", 7.8, ind=0.0, w=110)
        pg.t("서울 과학고: " + " / ".join(f"{n} {t}" for n, t in d["science_seoul"]) + " · " + d["science_note"], 7.8, w=110)
        pg.t("자사고(2026): " + " / ".join(f"{n} {t}" for n, t in d["jasago"]), 7.8, w=110)
        pg.y -= 0.012
        pg.t("대학 — 설카포 · 서성한", 10.5, bold=True)
        for u in d["univs"]:
            pg.t(f"{u['name']} ({u['group']}) · {u['med']}", 8.8, bold=True)
            pg.t("반도체 계약학과: " + u["semi"], 7.8, SUB, ind=0.02, lh=0.014, w=102)
            pg.t(u["points"], 7.8, SUB, ind=0.02, lh=0.014, w=102)
            pg.t(u["result"], 7.8, MUTED, ind=0.02, lh=0.014, w=102)
            pg.y -= 0.003
        pg.close()

        pno += 1
        pg = Page(pdf, "⑥ 의대·반도체 지망 학생 조언 · 선택과목", pno)
        for title, items in d["advice"]:
            pg.t("■ " + title, 9.5, S1, bold=True)
            for i in items:
                pg.t("• " + i, 8, SUB, ind=0.015, lh=0.0145, w=102)
            pg.y -= 0.006
        pg.t("선택과목 로드맵 (2022 개정, 의예 지망)", 9.5, S1, bold=True)
        for g, area, subj, why in d["subjects"]:
            pg.t(f"{g} · {area}: {subj}", 8.3, bold=True, ind=0.01)
            pg.t(why, 7.6, MUTED, ind=0.03, lh=0.0138, w=100)
        pg.close()

        pno += 1
        pg = Page(pdf, "⑦ 공식 발표 · ⑧ 이번 주 교육 뉴스", pno)
        pg.t("■ 공식 발표 (교육부·서울시교육청, 입시 관련)", 9.5, S1, bold=True)
        for x in d["press"]["items"][:10] or [{"title": "아직 모인 발표 없음", "src": "", "date": "", "link": ""}]:
            pg.t(f"· [{x['src']}] {x['title']}  {x['date'][5:]}", 8, ind=0.01, lh=0.0145, w=104, url=x["link"] or None)
        pg.y -= 0.01
        for lab, items in d["news"].items():
            if pg.y < 0.12:
                pg.close(); pno += 1; pg = Page(pdf, "⑧ 이번 주 교육 뉴스 (계속)", pno)
            pg.t(f"■ {lab}", 9.5, S1, bold=True)
            for n in items[:6] or [{"title": "이번 주 기사 없음", "link": "", "source": "", "date": ""}]:
                pg.t(f"· {n['title']}  ({n['source']} {n['date']})", 8, ind=0.01, lh=0.0145, w=104, url=n["link"] or None)
            pg.y -= 0.006
        pg.y -= 0.01
        pg.t("출처", 9, bold=True)
        for t, u in d["sources"]:
            if pg.y < 0.05:
                break
            pg.t("· " + t, 7.2, SUB, lh=0.0125, url=u)
        pg.close()
    return path


# ---------------------------------------------------------------- 저장
def write_indexes(site: Path, sub: str) -> None:
    head = ('<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<body style="font-family:-apple-system,sans-serif;padding:20px;line-height:1.8">')
    arch = site / sub / "archive"
    links = sorted((p for p in arch.glob("*.html") if p.name != "index.html"), reverse=True)
    items = "".join(f'<li><a href="{p.name}">{p.stem}</a></li>' for p in links)
    (arch / "index.html").write_text(f'{head}<title>{sub} 지난 리포트</title><h2>{sub} · 지난 리포트</h2>'
                                     f'<p><a href="../">← 최신</a></p><ul>{items}</ul>', encoding="utf-8")
    subs = sorted(x.name for x in site.iterdir() if x.is_dir() and (x / "index.html").exists())
    items = "".join(f'<li><a href="{x}/">{x}</a> · <a href="{x}/archive/">지난 리포트</a></li>' for x in subs)
    (site / "index.html").write_text(f'{head}<title>reports</title><h2>reports</h2><ul>{items}</ul>', encoding="utf-8")
    (site / ".nojekyll").touch()


def main(argv=None):
    ap = argparse.ArgumentParser(description="교육·입시 인사이트 대시보드")
    ap.add_argument("--outdir", default="_site/daily_edu-insight")
    ap.add_argument("--keep-days", type=int, default=365)
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args(argv)

    now = dt.datetime.now(KST)
    out = Path(os.path.expanduser(a.outdir))
    (out / "archive").mkdir(parents=True, exist_ok=True)
    news = demo_news() if a.demo else news_with_feeds({lab: fetch_news(lab, q) for lab, q in E.NEWS_QUERIES})
    press_path = out / "press.json"
    try:
        prev = json.loads(press_path.read_text(encoding="utf-8"))
    except Exception:
        prev = {}
    press = demo_press(now) if a.demo else fetch_press(prev, now)
    if not a.demo:
        press_path.write_text(json.dumps(press, ensure_ascii=False, indent=0), encoding="utf-8")
    d = build_data(news, press, now)
    d["fails"] = list(NR.FAILS)
    wd = WEEKDAY[now.weekday()]
    sfx = "_demo" if a.demo else ""
    page = O.decorate(NR.inject_banner(render_html(d, a.demo), state_dir=out))
    # 10줄만 보이고 나머지는 스크롤: 공식 발표, 입시 일정 표, 대학별 의대 정원 표, 분야별 뉴스, 맨 아래 출처 목록
    page = S10.inject(page, [("#press", "li"), ("#evtbl", "tr"), ("#quota-univ", "tr"), ("#news .news", "li"), ("#sources", "li")])
    page = SN.inject(page)
    (out / "index.html").write_text(page, encoding="utf-8")
    dated = out / "archive" / f"{now:%Y-%m-%d}_{wd}{sfx}.html"
    dated.write_text(page, encoding="utf-8")
    meta = {"date": now.strftime("%Y-%m-%d"), "weekday": wd, "month": now.strftime("%Y-%m"),
            "pdf_name": f"{now:%m%d}_{wd}{sfx}.pdf", "html_name": dated.name, "generated": d["generated"], "pdf": False}
    if not a.no_pdf:
        try:
            render_pdf(d, out / "latest.pdf"); meta["pdf"] = True
        except Exception as e:
            log(f"PDF 실패: {e}")
    (out / "latest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    cut = (now - dt.timedelta(days=a.keep_days)).strftime("%Y-%m-%d")
    for p in (out / "archive").glob("*.html"):
        if p.name != "index.html" and p.name[:10] < cut:
            p.unlink()
    write_indexes(out.parent, out.name)
    log(f"완료: {dated}")


if __name__ == "__main__":
    main()
