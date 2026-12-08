#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
이번달 식단 추천 (daily_meal-plan)
=================================
매일 아침 이번달(+다음달) 식단 달력과 오늘의 음식 뉴스 10개를 웹페이지·PDF 로 GitHub Pages 에 게시합니다.

  ① 큰 테마(🍽️ 전체 · 🍳 요리 · 📦 조리 · 🛵 배달) → 누르면 아래에 작은 테마(#고기 #국물 …)가 뜸
     · 요리 = 레시피, 조리 = 밀키트·냉동·즉석식품의 대략적인 종류, 배달 = 치킨·냉면처럼 음식 종류만(가게 이름 없음)
  ② 달력: 하루 3가지 → 메뉴를 누르면 레시피 / 조리 방법·쇼핑 검색 / 배달앱 검색어
  ③ 오늘의 음식 뉴스 10개 (제목만, Google News RSS)

메뉴·레시피·테마, 조리(READY)·배달(DLV) 종류는 meal_data.py 에서 고칩니다.
같은 달·같은 테마는 매일 다시 만들어도 같은 식단이 나옵니다(메뉴 목록을 바꾸면 새로 짜임).

  python meal_plan.py --outdir _site/daily_meal-plan
  python meal_plan.py --demo --outdir out/daily_meal-plan      # 네트워크 없이 확인
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import html
import json
import os
import random
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import meal_data as M  # noqa: E402
import meal_log as L  # noqa: E402
import meal_price as P  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import net_retry as NR  # noqa: E402
import feeds as F  # noqa: E402
import outlets as O  # noqa: E402  (허용 매체·출처 등급)
import section_nav as SN  # noqa: E402  (대분류 탭 디자인·스크롤 스파이)

# 식품 전문 매체 (2026-12 출처 확대). 한 곳이 목록을 채우지 않게 매체마다 최대 FOOD_PER_SRC건
_FOOD_Q = " (식품 OR 먹거리 OR 외식 OR 물가 OR 제철 OR 레시피 OR 밀키트 OR 배달)"
FOOD_FEEDS = [
    # 2026-12 출처 신뢰도 개선: 방송 5사·종합일간지 5곳
    ("방송 5사(KBS·MBC·SBS·JTBC·YTN)", F.gnews(O.site_q(O.BROADCAST) + _FOOD_Q, "ko", 2)),
    ("종합일간지 5곳(조선·중앙·동아·한겨레·경향)", F.gnews(O.site_q(O.DAILIES) + _FOOD_Q, "ko", 2)),
    ("식품음료신문", "https://www.thinkfood.co.kr/rss/allArticle.xml"),
    ("식품저널", "https://www.foodnews.co.kr/rss/allArticle.xml"),
    ("식품외식경제", "https://www.foodbank.co.kr/rss/allArticle.xml"),
    ("푸드투데이", F.gnews("site:foodtoday.or.kr", "ko", 2)),      # RSS 주소가 없어져(404) 구글 뉴스로
    ("농민신문", F.gnews("site:nongmin.com (농산물 OR 식품 OR 먹거리 OR 제철 OR 가격)", "ko", 2)),
]
FOOD_PER_SRC = 3
# 큰 테마별 뉴스 (2026-12): (큰 테마, 구글 뉴스 검색어, 제목에서 찾을 말) — 큰 테마를 누르면 그 테마 기사만 보여 줌.
# 검색으로 받은 기사는 그 테마로, 나머지 피드 기사는 제목에 든 말로 나눕니다(한 기사가 여러 테마에 들 수 있음).
NEWS_CATS = [
    ("요리", "레시피 OR 집밥 OR 제철 음식 OR 식재료 OR 반찬 OR 김장",
     r"레시피|집밥|요리|만드는 법|제철|식재료|반찬|김장|손질|장보기"),
    ("조리", "밀키트 OR 간편식 OR 냉동식품 OR HMR OR 즉석식품 OR 편의점 도시락 OR 라면 신제품",
     r"밀키트|간편식|HMR|냉동|즉석|레토르트|컵밥|도시락|라면|편의점|에어프라이어"),
    ("배달", "배달앱 OR 배달의민족 OR 쿠팡이츠 OR 요기요 OR 배달비 OR 배달 음식 OR 치킨 프랜차이즈",
     r"배달|배민|쿠팡이츠|요기요|땡겨요|프랜차이즈|가맹|외식|치킨|피자|버거"),
]
NEWS_ALL, NEWS_PER_CAT = 40, 25      # '전체'에 보일 기사 수, 큰 테마마다 보일 기사 수 (화면엔 10줄씩, 나머지는 스크롤)

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

KST = dt.timezone(dt.timedelta(hours=9))
WEEKDAY = "월화수목금토일"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
NEWS_QUERY = "음식 OR 식품 OR 외식 OR 맛집 OR 레시피 OR 밀키트 OR 식재료"
HOME, KIT, DLV = 0, 1, 2      # 달력 칸 종류: 0=요리(M.DISHES) 1=조리(M.READY) 2=배달(M.DLV)


def log(m):
    print(f"[{dt.datetime.now(KST):%H:%M:%S}] {m}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 식단 짜기
def in_pool(d: dict, theme: str, month: int) -> bool:
    if theme in ("전체", "요리"):
        return True
    if theme == "제철":
        return month in d["season"]
    return theme in d["tags"]


LEVEL_W = {"쉬움": 1.0, "보통": 0.6, "어려움": 0.3}   # 쉬운 메뉴가 더 자주 나오게


def weight(d: dict, month: int) -> float:
    w = LEVEL_W.get(d["lv"], 1.0)
    if not d["season"]:
        return w
    return w * (3.0 if month in d["season"] else 0.1)


HIST = L.History()          # 식사 기록 (main 에서 채움). 비어 있으면 기록 반영 없이 짠다.


def pick(rng: random.Random, cands: list[int], month: int, avoid: set[int], mult: dict | None = None) -> int | None:
    pool = [i for i in cands if i not in avoid]
    if not pool:
        return None
    mult = mult or {}
    ws = [weight(M.DISHES[i], month) * mult.get(i, 1.0) for i in pool]
    return rng.choices(pool, weights=ws, k=1)[0]


def pick_other(rng: random.Random, items: list[dict], month: int, avoid: set[int]) -> int | None:
    """조리·배달 종류 하나 고르기 (제철이면 자주, 철 지난 건 드물게)"""
    fresh = [i for i in range(len(items)) if not items[i]["season"] or month in items[i]["season"]]   # 철 지난 건 빼고
    pool = [i for i in fresh if i not in avoid] or fresh
    ws = [(3.0 if month in items[i]["season"] else 0.1) if items[i]["season"] else 1.0 for i in pool]
    return rng.choices(pool, weights=ws, k=1)[0] if pool else None


def plan_month(year: int, month: int, theme: str, variant: int = 0) -> list[list[list[int]]]:
    """하루마다 [[번호, 종류], ...] 3개. 종류 0=요리(DISHES) 1=조리(READY) 2=배달(DLV).
    theme: "전체"(요리 2 + 셋째 칸은 가끔 조리·배달) · "요리"(요리만) · 요리 작은 테마."""
    dishes = M.DISHES
    idx = [i for i, d in enumerate(dishes) if in_pool(d, theme, month)]
    if not idx:
        return []
    rng = random.Random(f"meal|{year}-{month:02d}|{theme}|{len(dishes)}|{len(M.READY)}|{len(M.DLV)}" + (f"|v{variant}" if variant else ""))
    per = min(3, len(idx))
    keep_days = max(0, min(3, len(idx) // per - 1))       # 메뉴가 적은 테마는 반복 허용
    recent: list[list[int]] = []
    other_recent = {KIT: [], DLV: []}                       # 조리·배달은 최근 5일 안 겹치게
    ndays = calendar.monthrange(year, month)[1]
    out = []
    soup = [i for i in idx if "국물" in dishes[i]["tags"]]
    main = [i for i in idx if i not in soup and ({"고기", "해산물"} & set(dishes[i]["tags"]))]
    for day in range(1, ndays + 1):
        date = dt.date(year, month, day)
        wd = date.weekday()
        ate, mult = HIST.context(date)                      # 최근 7일에 먹은 메뉴·좋아한/별로인 메뉴·많이 먹은 종류
        if PRICE_BOOST and PRICE_FROM <= date < PRICE_TO:   # 이번 주 싼 재료가 든 메뉴를 더 자주
            mult = dict(mult)
            for i, f in PRICE_BOOST.items():
                mult[i] = mult.get(i, 1.0) * f
        avoid = {i for r in recent for i in r} | ate
        third = HOME
        if theme == "전체":                                 # 금·토와 가끔은 배달, 평일 가끔은 조리
            r = rng.random()
            third = DLV if (wd in (4, 5) or r < 0.12) else KIT if r < 0.40 else HOME
        picks: list[int] = []
        if theme in ("전체", "요리"):
            # 국·찌개 1 + 고기·생선 메인 1 + 별미 1
            for cands in (soup, main):
                p = pick(rng, cands, month, avoid | set(picks), mult)
                if p is not None:
                    picks.append(p)
            if third == HOME:
                p = pick(rng, [i for i in idx if i not in soup], month, avoid | set(picks), mult)
                if p is not None:
                    picks.append(p)
        want = per - (third != HOME)
        while len(picks) < want:
            p = pick(rng, idx, month, avoid | set(picks), mult)
            if p is None:                                  # 최근 메뉴를 빼면 모자랄 때만 반복 허용
                p = pick(rng, idx, month, set(picks), mult)
            if p is None:
                break
            picks.append(p)
        row = [[i, HOME] for i in picks]
        if third != HOME:
            items = M.READY if third == KIT else M.DLV
            o = pick_other(rng, items, month, set(other_recent[third]))
            if o is not None:
                row.append([o, third])
                other_recent[third] = (other_recent[third] + [o])[-5:]
        out.append(row)
        recent.append(picks)
        if len(recent) > keep_days:
            recent.pop(0)
    return out


LOG_STATE = "off"            # off: 파일 ID 없음 · ok: 읽음 · fail: 못 읽음
PRICES: dict | None = None   # meal_price.analyze 결과
PRICE_STATE = "off"          # off: 키 없음 · ok · fail
PRICE_BOOST: dict[int, float] = {}
PRICE_FROM = PRICE_TO = dt.date(2000, 1, 1)


def get_json(url, params):
    def once():
        r = requests.get(url, params=params, timeout=30, headers=UA)
        if r.status_code >= 400:   # 공공데이터포털은 오류 이유를 본문에 담아 줌
            raise RuntimeError(f"HTTP {r.status_code} {re.sub(r'\s+', ' ', r.text)[:200]}")
        try:
            return r.json()
        except ValueError:
            raise RuntimeError("JSON 이 아닌 응답: " + r.text[:160].replace("\n", " "))
    return NR.retry(once, "농산물 가격(KAMIS)")


def load_prices(now: dt.datetime, out: Path, demo: bool) -> None:
    global PRICES, PRICE_STATE, PRICE_BOOST, PRICE_FROM, PRICE_TO
    try:
        if demo:
            PRICES = P.demo(M.DISHES)
        else:
            k = P.key()
            if not k or requests is None:
                log("농산물 가격: KAMIS_SERVICE_KEY 없음 → 가격 없이 추천")
                return
            rows = P.fetch(get_json, k)
            (out / "prices_sample.json").write_text(json.dumps({"keys": list(rows[0]), "rows": rows[:3], "n": len(rows)},
                                                               ensure_ascii=False, indent=1), encoding="utf-8")
            PRICES = P.analyze(rows, M.DISHES)
        PRICE_STATE = "ok"
        PRICE_BOOST = P.boost(PRICES)
        PRICE_FROM = now.date()
        PRICE_TO = now.date() + dt.timedelta(days=P.BOOST_DAYS)
        log(f"농산물 가격: 품목 {PRICES['n_items']}개 · 싼 재료 {len(PRICES['cheap'])}개 · 가중 메뉴 {len(PRICE_BOOST)}개")
    except Exception as e:  # noqa: BLE001
        PRICE_STATE = "fail"
        log(f"농산물 가격 실패: {e}")
        NR.fail("농산물 가격(KAMIS)", e)


def week_mix(today: dt.date, weeks: int = 6) -> list[dict]:
    """식사 기록 → 주별 고기·생선·채소·기타 개수 (월요일 시작, 이번 주 포함)"""
    if not HIST.days:
        return []
    mon = today - dt.timedelta(days=today.weekday())
    out = []
    for w in range(weeks - 1, -1, -1):
        st = mon - dt.timedelta(days=7 * w)
        c = {"meat": 0, "fish": 0, "veg": 0, "etc": 0, "unk": 0}
        for d, rec in HIST.days.items():
            if not (st <= d < st + dt.timedelta(days=7)) or d >= today:
                continue
            for m in rec["meals"]:
                if m["i"] is None:
                    c["unk"] += 1
                    continue
                tg = set(M.DISHES[m["i"]]["tags"])
                c["meat" if "고기" in tg else "fish" if "해산물" in tg else "veg" if tg & {"야채", "채식"} else "etc"] += 1
        out.append({"start": st.isoformat(), **c, "n": sum(c.values()) - c["unk"]})
    return out


def load_history() -> None:
    global HIST, LOG_STATE
    fid = L.log_file_id()
    if not fid or requests is None:
        log("식사 기록: MEAL_LOG_ID 없음 → 기록 없이 추천")
        return
    try:
        HIST = L.History.fetch(get, fid)
        LOG_STATE = "ok"
        log(f"식사 기록: {len(HIST.days)}일치")
    except Exception as e:
        LOG_STATE = "fail"
        log(f"식사 기록 실패: {e}")
        NR.fail("식사 기록(구글 드라이브)", e)


def months_to_show(now: dt.datetime) -> list[tuple[int, int]]:
    y, m = now.year, now.month
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return [(y, m), (ny, nm)]


VARIANTS = 6                 # '추천 다시 받기' 버튼으로 돌아가며 보는 추천 세트 수 (0번 = 기본, PDF 기준)


def encode(days: list) -> list:
    """[[메뉴, 방법], ...] → [메뉴*3+방법, ...] (페이지 크기 줄이기)"""
    return [[i * 3 + m for i, m in day] for day in days]


def decode(days: list) -> list:
    return [[[x // 3, x % 3] for x in day] for day in days]


def build_plans(now: dt.datetime) -> dict:
    """plans[YYYY-MM][테마] = [세트0, 세트1, …] — 전체(섞은 기본)·요리·요리 작은 테마. 조리·배달 식단은 페이지에서 짭니다."""
    themes = ["전체", "요리"] + [k for k, _ in M.THEMES]
    plans = {}
    for y, m in months_to_show(now):
        plans[f"{y}-{m:02d}"] = {t: [encode(plan_month(y, m, t, v)) for v in range(VARIANTS)] for t in themes}
    return plans


def build_ctx(now: dt.datetime) -> dict:
    """테마 여러 개(AND) 식단을 페이지에서 짤 때 쓰는 날짜별 기록 반영값: {날짜: [뺄 메뉴, {메뉴: 배수}]}"""
    out = {}
    if not HIST.days:
        return out
    for y, m in months_to_show(now):
        for day in range(1, calendar.monthrange(y, m)[1] + 1):
            date = dt.date(y, m, day)
            ate, mult = HIST.context(date)
            if ate or mult:
                out[date.isoformat()] = [sorted(ate), {str(i): round(f, 3) for i, f in mult.items()}]
    return out


# ---------------------------------------------------------------- 뉴스
def get(url):
    def once():
        r = requests.get(url, timeout=25, headers=UA)
        r.raise_for_status()
        return r
    return NR.retry(once, url[:80])


def pack_news(pool: list[dict]) -> dict:
    """기사 묶음(c=큰 테마 목록 포함, 최신순) → {"items": 기사들, "n_all": 앞에서 몇 건이 '전체' 목록인지, "by": {큰 테마: [기사 번호]}}
    목록마다 매체가 고루 나오게 뽑습니다(매체당 최대 FOOD_PER_SRC건)."""
    lists = {"": F.diverse(pool, NEWS_ALL, per=FOOD_PER_SRC)}
    for c, _, _ in NEWS_CATS:
        lists[c] = F.diverse([x for x in pool if c in x["c"]], NEWS_PER_CAT, per=FOOD_PER_SRC)
    items, pos = [], {}
    for lst in lists.values():
        for x in lst:
            if id(x) not in pos:
                pos[id(x)] = len(items)
                items.append({"title": x["title"], "link": x["link"], "ts": x.get("ts", ""), "source": x.get("source") or "구글 뉴스",
                              "tier": x.get("tier"), "c": x["c"]})
    return {"items": items, "n_all": len(lists[""]), "by": {c: [pos[id(x)] for x in lists[c]] for c, _, _ in NEWS_CATS}}


def fetch_news() -> dict:
    if requests is None:
        NR.fail("오늘의 음식 뉴스", "requests 없음")
        return pack_news([])
    cat_feeds = [(f"구글 뉴스 · {c}", F.gnews(q, "ko", 3)) for c, q, _ in NEWS_CATS]
    feeds = [("구글 뉴스 · 음식", F.gnews(NEWS_QUERY, "ko", 2))] + cat_feeds + FOOD_FEEDS
    got = {n: O.keep(v) for n, v in F.fetch_many(feeds, days=3).items()}       # 허용 매체만
    log("음식 뉴스 피드: " + ", ".join(f"{k} {len(v)}" for k, v in got.items()))
    by_query: dict[str, set] = {}                                             # 테마 검색으로 받은 기사 제목 → 테마
    for (c, _, _), (n, _) in zip(NEWS_CATS, cat_feeds):
        for x in got[n]:
            by_query.setdefault(F.norm(x["title"]), set()).add(c)
    pool = F.merge(*got.values())
    for x in pool:
        x["c"] = [c for c, _, rx in NEWS_CATS if c in by_query.get(F.norm(x["title"]), ()) or re.search(rx, x["title"])]
    if not pool:
        NR.fail("오늘의 음식 뉴스", "기사 0건")
    news = pack_news(pool)
    log(f"뉴스: 전체 {news['n_all']}건 · " + " · ".join(f"{c} {len(v)}건" for c, v in news["by"].items()))
    return news


def demo_news() -> dict:
    pool = [{"title": f"[데모] {c or '음식·식품'} 뉴스 헤드라인 {i + 1}", "link": "#", "ts": "", "source": f"데모매체{(i + k) % 7 + 1}",
             "tier": ("major", "trade")[i % 2], "c": [c] if c else []}
            for k, c in enumerate(["", "요리", "조리", "배달"]) for i in range(14)]
    return pack_news(pool)


# ---------------------------------------------------------------- 데이터 조립
def build_data(now: dt.datetime, news: dict) -> dict:
    dishes = [{"n": d["name"], "t": d["tags"], "time": d["time"], "lv": d["lv"], "ing": d["ing"],
               "steps": d["steps"], "kit": d["kit"], "s": d["season"]} for d in M.DISHES]
    ready = [{"n": x["name"], "t": x["tags"], "time": x["time"], "how": x["how"], "kw": x["kw"], "s": x["season"]} for x in M.READY]
    dlv = [{"n": x["name"], "t": x["tags"], "desc": x["desc"], "kw": x["kw"], "s": x["season"]} for x in M.DLV]
    return {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "today": now.strftime("%Y-%m-%d"), "area": M.AREA,
        "updated": M.UPDATED, "dishes": dishes, "ready": ready, "dlv": dlv,
        "big": [{"k": k, "e": e, "d": t} for k, e, t in M.BIG],
        "themes": {"요리": [{"k": k, "e": e} for k, e in M.THEMES], "조리": [{"k": k, "e": e} for k, e in M.READY_THEMES],
                   "배달": [{"k": k, "e": e} for k, e in M.DLV_THEMES]},
        "plans": build_plans(now), "news": news["items"], "newsall": news["n_all"], "newsby": news["by"],
        "iconorder": {b: M.ICON_ORDER[b] + [k for k, _ in th if k not in M.ICON_ORDER[b] and k != "제철"]
                      for b, th in (("요리", M.THEMES), ("조리", M.READY_THEMES), ("배달", M.DLV_THEMES))},
        "ctx": build_ctx(now),
        "log": HIST.by_date(), "logsum": HIST.summary(now.date()) if HIST.days else None, "logon": LOG_STATE,
        "prices": PRICES, "pricestate": PRICE_STATE, "boostdays": P.BOOST_DAYS, "mix": week_mix(now.date()),
    }


# ---------------------------------------------------------------- HTML
HTML = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>이번달 식단 추천 · __DATE__</title>
<style>
:root{--surface-0:#f6f4ef;--surface-1:#fffdf9;--border:#e6e1d6;--text-primary:#1b1a17;--text-secondary:#56534c;--text-muted:#8a867c;
 --accent:#d9622b;--accent-soft:#fbe9df;--home:#2f8f5b;--kit:#2a78d6;--dlv:#c2410c;--today:#fff3c4;--sun:#d1352b;--sat:#2a6fd6}
@media (prefers-color-scheme: dark){:root{--surface-0:#131211;--surface-1:#1c1b19;--border:#302e2a;--text-primary:#f1efe9;--text-secondary:#c7c3b8;
 --text-muted:#8f8b81;--accent:#ef7a43;--accent-soft:#3a2418;--home:#4cb37c;--kit:#4b93ea;--dlv:#f0774a;--today:#3b3415;--sun:#ff6b5e;--sat:#6aa2ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface-0);color:var(--text-primary);line-height:1.55;font-size:15px;
 font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR","Malgun Gothic",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:20px 14px 60px}
h1{font-size:24px;margin:0 0 4px}.meta{color:var(--text-secondary);font-size:13px}.meta a{color:var(--text-secondary)}
section{margin-top:24px}h2{font-size:19px;margin:0 0 12px}h2 .num{color:var(--accent);margin-right:6px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:14px;padding:14px}
.bigs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-bottom:12px}
.big{display:flex;flex-direction:column;align-items:center;gap:1px;border:1.5px solid var(--border);background:var(--surface-0);color:var(--text-primary);
 border-radius:14px;padding:10px 6px;cursor:pointer;font-family:inherit;text-align:center}
.big .be{font-size:24px;line-height:1.2}.big b{font-size:15.5px}.big b small{font-weight:400;color:var(--text-muted);font-size:11.5px}
.big .bd{font-size:11.5px;color:var(--text-secondary);line-height:1.3}
.big.on{border-color:var(--accent);background:var(--accent-soft);box-shadow:0 0 0 1px var(--accent) inset}
@media (max-width:520px){.big .bd{display:none}.big{padding:8px 4px}}
.themes{display:flex;flex-wrap:wrap;gap:7px;border-top:1px dashed var(--border);padding-top:12px}
.th{border:1px solid var(--border);background:var(--surface-1);color:var(--text-primary);border-radius:999px;padding:7px 12px;font-size:14px;cursor:pointer;font-family:inherit}
.th small{color:var(--text-muted);margin-left:3px;font-size:11.5px}
.th:disabled{opacity:.35;cursor:default}
.allh{display:flex;align-items:center}.allh .muted{font-weight:400;margin-left:8px}
.allcard{padding:0;overflow:hidden}
.alltog{display:block;width:100%;border:none;background:none;color:var(--accent);font-size:15px;font-weight:600;padding:11px 14px;cursor:pointer;font-family:inherit;text-align:center}
.alltog:hover{background:var(--accent-soft)}
#allbody{padding:4px 14px 14px;border-top:1px solid var(--border)}
#allbody .allopt{margin-top:10px}
#alllist{overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;border-bottom:1px solid var(--border)}
.allmore{font-size:12px;color:var(--text-muted);text-align:center;padding-top:6px}
.allopt{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:0 0 8px;font-size:13.5px;color:var(--text-secondary)}
.allopt select{font-family:inherit;font-size:13.5px;padding:4px 6px;border-radius:8px;border:1px solid var(--border);background:var(--surface-1);color:var(--text-primary)}
.allhead,.row{display:grid;grid-template-columns:minmax(120px,1.3fr) 54px 44px 62px 92px minmax(0,3fr);gap:8px;align-items:center}
.allhead{font-size:11.5px;color:var(--text-muted);padding:4px 8px;border-bottom:1px solid var(--border)}
.row{width:100%;text-align:left;border:none;border-bottom:1px solid var(--border);background:none;color:var(--text-primary);padding:7px 8px;font-size:13.5px;font-family:inherit;cursor:pointer}
.row:hover{background:var(--accent-soft)}
.row .rn{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row .rt,.row .rs{font-size:12px;color:var(--text-secondary);white-space:nowrap}
.row .rg{font-size:12px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row .lv{margin-left:0;justify-self:start}
@media (max-width:720px){.allhead{display:none}.row{grid-template-columns:minmax(0,1fr) 44px 40px 54px;gap:6px}.row .rs,.row .rg{display:none}}
.th.on{background:var(--accent);border-color:var(--accent);color:#fff}.th.on small{color:#ffe6d9}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap}
.regen{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.regen #regen{border:none;background:var(--accent);color:#fff;font-size:15px;font-weight:600;padding:10px 16px;border-radius:12px;cursor:pointer;font-family:inherit}
.regen #regen:active{transform:scale(.97)}
.regen .vl{font-size:12.5px;color:var(--text-secondary)}
.regen #vreset{border:none;background:none;color:var(--text-secondary);text-decoration:underline;font-size:12.5px;cursor:pointer;font-family:inherit;padding:0}
.flash{animation:fl .5s}@keyframes fl{from{background:var(--accent-soft)}to{background:transparent}}
.calhead{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px}
.mnav{display:flex;align-items:center;gap:8px}.mnav b{font-size:18px;min-width:120px;text-align:center}
.mnav button{border:1px solid var(--border);background:var(--surface-1);color:var(--text-primary);border-radius:10px;width:36px;height:34px;font-size:18px;cursor:pointer}
.mnav button:disabled{opacity:.3;cursor:default}
.legend{font-size:12.5px;color:var(--text-secondary);display:flex;gap:10px;flex-wrap:wrap}
.cur{font-size:13px;color:var(--text-secondary);margin:0 0 10px}.cur b{color:var(--accent)}
.todaybox{background:var(--accent-soft);border-radius:12px;padding:10px 12px;margin-bottom:12px;font-size:14px}
.todaybox .dish{display:inline-flex;margin:3px 4px 0 0}
details.morepr>summary{cursor:pointer;font-size:13px;color:var(--text-secondary);padding:8px 0}
.cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px}
.wd{text-align:center;font-size:12.5px;color:var(--text-secondary);font-weight:600;padding:4px 0}
.wd.sun{color:var(--sun)}.wd.sat{color:var(--sat)}
.day{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:5px 4px 6px;min-height:118px;display:flex;flex-direction:column;gap:3px}
.day.blank{background:transparent;border:none}
.day.past .dish{opacity:.5}.day .dish.ate{opacity:1;background:var(--accent-soft);border-color:transparent;border-left:3px solid var(--text-secondary)}
.ate-s{display:block;font-size:12px;line-height:1.3;padding:3px 5px;border-radius:7px;background:var(--accent-soft);color:var(--text-secondary);border-left:3px solid var(--text-secondary)}
.atel{font-size:11px;color:var(--text-muted);padding:0 3px}
.logbox{font-size:13px;line-height:1.7;background:var(--surface-0);border:1px dashed var(--border);border-radius:12px;padding:8px 12px;margin-bottom:12px;color:var(--text-secondary)}
.logbox b{color:var(--text-primary)}.day.today{background:var(--today);border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset;opacity:1}
.dn{font-size:12.5px;font-weight:700;padding:0 3px}.dn.sun{color:var(--sun)}.dn.sat{color:var(--sat)}.dn .w{display:none}
.dish{display:flex;align-items:flex-start;gap:3px;width:100%;text-align:left;border:1px solid var(--border);background:var(--surface-0);color:var(--text-primary);
 border-radius:7px;padding:3px 5px;font-size:12px;line-height:1.3;cursor:pointer;font-family:inherit;word-break:keep-all}
.dish:hover{border-color:var(--accent)}
.dish .m{flex:none}.dish .nm{flex:1;min-width:0}
.lv{flex:none;margin-left:auto;font-size:10.5px;font-weight:600;line-height:1;padding:3px 5px;border-radius:999px;white-space:nowrap;align-self:center}
.lv0{background:#e3f4ea;color:#1f7a49}.lv1{background:#fdf0d5;color:#9a6200}.lv2{background:#fde2df;color:#b3261e}
@media (prefers-color-scheme: dark){.lv0{background:#1d3a2a;color:#7fd3a4}.lv1{background:#3d2f12;color:#f0c46a}.lv2{background:#45201d;color:#ff9b91}}
.dish{align-items:center}.dish.m0{border-left:3px solid var(--home)}.dish.m1{border-left:3px solid var(--kit)}.dish.m2{border-left:3px solid var(--dlv)}
.empty{font-size:12px;color:var(--text-muted);padding:4px}
@media (max-width:720px){
 .cal{grid-template-columns:1fr;gap:6px}.wd,.day.blank{display:none}
 .day{min-height:0;flex-direction:row;flex-wrap:wrap;align-items:center;padding:8px}
 .dn{width:100%;font-size:13.5px}.dn .w{display:inline}
 .dish{width:auto;font-size:13.5px;padding:5px 8px}}
.lgb{display:inline-block;width:4px;height:14px;border-radius:2px;margin-right:5px;vertical-align:-2px}
.news{margin:0;padding-left:30px;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}.news li{padding:5px 0;border-bottom:1px solid var(--border)}
.news a{color:var(--text-primary);text-decoration:none}.news a:hover{text-decoration:underline}
.muted{color:var(--text-muted);font-size:12.5px}
footer{margin-top:40px;color:var(--text-muted);font-size:12px}
dialog{border:none;border-radius:16px;padding:0;max-width:560px;width:calc(100% - 24px);max-height:86vh;background:var(--surface-1);color:var(--text-primary)}
dialog::backdrop{background:rgba(0,0,0,.45)}
.mh{position:sticky;top:0;background:var(--surface-1);padding:14px 16px 10px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;gap:10px}
.mh h3{margin:0;font-size:19px}.mh .x{border:none;background:none;font-size:24px;line-height:1;cursor:pointer;color:var(--text-secondary)}
.mb{padding:12px 16px 18px;overflow:auto}
.tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px}.tags span{font-size:11.5px;border:1px solid var(--border);border-radius:999px;padding:0 7px;color:var(--text-secondary)}
.blk{border:1px solid var(--border);border-radius:12px;padding:12px;margin-top:12px}
.blk h4{margin:0 0 8px;font-size:15.5px}.blk.main{border-color:var(--accent);background:var(--accent-soft)}
.blk ol{margin:6px 0 0;padding-left:20px}.blk li{margin:3px 0}
.ing{font-size:13.5px;color:var(--text-secondary)}
.btns{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.btns a{text-decoration:none;font-size:13.5px;border:1px solid var(--border);background:var(--surface-1);color:var(--text-primary);border-radius:999px;padding:6px 12px}
.other{font-size:13px;color:var(--text-muted);margin:16px 0 0}
.grid2{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));align-items:start}
.card h3{font-size:16px;margin:0 0 10px}
.pr{display:grid;grid-template-columns:minmax(64px,auto) 1fr auto;gap:2px 10px;align-items:baseline;padding:7px 0;border-bottom:1px solid var(--border)}
.pr:last-child{border-bottom:none}.pr b{font-size:14.5px}.pr .u{font-size:11.5px;color:var(--text-muted)}
.pr .c{font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}.pr .c.dn2{color:var(--home)}.pr .c.up2{color:var(--sun)}
.pr .ds{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:4px}.pr .ds .dish{width:auto;font-size:12px;padding:2px 7px}
.pr .sub{font-size:12px;color:var(--text-muted);text-align:right}
.mixrow{display:grid;grid-template-columns:62px 1fr 34px;gap:8px;align-items:center;margin:6px 0;font-size:12.5px}
.mixrow .bar{display:flex;height:18px;border-radius:6px;overflow:hidden;background:var(--surface-0)}
.mixrow .bar i{display:block;height:100%}.mixrow .n{color:var(--text-muted);text-align:right;font-variant-numeric:tabular-nums}
.mixrow.cur .w{font-weight:700;color:var(--accent)}
.mixlg{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--text-secondary);margin-top:8px}.mixlg i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:4px;vertical-align:-1px}
.mixnote{font-size:12.5px;color:var(--text-secondary);margin-top:8px;line-height:1.6}
.cheapt{font-size:11.5px;border-radius:999px;padding:0 7px;background:var(--accent-soft);color:var(--home);border:1px solid transparent}
</style></head><body><div class="wrap">
<header><div><h1>이번달 식단 추천</h1>
<div class="meta">생성 __GENERATED__ · 매일 갱신 · <a href="latest.pdf">PDF</a> · <a href="archive/">지난 리포트</a></div></div>
<div class="regen"><button id="regen">🔄 추천 다시 받기</button><span class="vl" id="vlabel"></span><button id="vreset" hidden>처음 추천으로</button></div></header>
__DEMO__
<nav><a href="#s0">① 오늘</a><a href="#s1">② 테마</a><a href="#s2">③ 식단 달력</a><a href="#s3">④ 음식 뉴스</a><a href="#sall">⑤ 전체 음식</a><a href="#s4">⑥ 식사 균형</a></nav>
<section id="s0"><h2><span class="num">①</span>오늘</h2>
 <div class="grid2" style="align-items:stretch">
  <div class="card"><div id="todaybox"></div><div id="logbox"></div>
   <p class="mixnote" style="margin-top:0">메뉴를 누르면 레시피·조리 방법을 볼 수 있습니다. 아래 테마를 고르거나 '추천 다시 받기'를 누르면 오늘 추천도 함께 바뀝니다.</p></div>
  <div class="card"><h3>💰 이번 주 싼 재료 <span class="muted" id="pdate"></span></h3><div id="cheap"></div></div>
 </div></section>

<section id="s1"><h2><span class="num">②</span>테마</h2>
 <div class="card"><div class="bigs" id="bigs"></div><div class="themes" id="themes"></div></div></section>

<section id="s2"><h2><span class="num">③</span>식단 달력</h2>
 <div class="card">
  <div class="calhead"><div class="mnav"><button id="prev" aria-label="이전 달">‹</button><b id="mtitle"></b><button id="next" aria-label="다음 달">›</button></div>
   <div class="legend"><span><i class="lgb" style="background:var(--home)"></i>요리</span><span><i class="lgb" style="background:var(--kit)"></i>조리</span><span><i class="lgb" style="background:var(--dlv)"></i>배달</span><span>아이콘 = 작은 테마</span><span>✔ 실제로 먹은 음식</span></div></div>
  <p class="cur" id="cur"></p>
  <div class="cal" id="cal"></div>
 </div></section>

<section id="s3"><h2><span class="num">④</span>오늘의 음식 뉴스 <span class="muted" id="newshead" style="font-weight:400"></span></h2>
 <div class="card"><ol class="news" id="news"></ol><div class="allmore" id="newsmore"></div></div></section>

<section id="sall"><h2 class="allh"><span class="num">⑤</span>전체 음식 <span class="muted" id="allcnt"></span></h2>
 <div class="card allcard"><button class="alltog" id="alltog" aria-expanded="false">펼치기 ▾</button>
 <div id="allbody" hidden>
  <div class="allopt"><label><input type="checkbox" id="allsel" checked> 고른 테마에 맞는 메뉴만</label>
   <select id="allsort"><option value="name">가나다순</option><option value="lv">쉬운 순</option><option value="time">빠른 순</option></select></div>
  <div class="allhead"><span>메뉴</span><span>난이도</span><span>시간</span><span>방법</span><span>제철</span><span>테마</span></div>
  <div id="alllist"></div><div class="allmore" id="allmore"></div></div></div></section>

<section id="s4" hidden><h2><span class="num">⑥</span>주간 식사 균형 <span class="muted" style="font-weight:400">— 식사 기록 기준</span></h2>
 <div class="card"><div id="mix"></div></div></section>
<footer>메뉴를 누르면 🍳 레시피, 📦 조리 방법·쇼핑 검색, 🛵 배달앱 검색어를 볼 수 있습니다. 배달은 음식 종류만 추천하니 가게는 배달앱에서 고르세요.
 달력 아이콘은 그 음식의 작은 테마입니다. 뉴스는 큰 테마를 누르면 그 테마 기사만 보입니다 — 출처: Google News(허용 매체만)·KBS·MBC·SBS·JTBC·YTN·조선·중앙·동아·한겨레·경향·식품음료신문·식품저널·식품외식경제·푸드투데이·농민신문(제목·링크만). 메뉴·레시피 목록 기준일 __UPDATED__ · meal_plan.py</footer>
</div>
<dialog id="dlg"><div class="mh"><div><h3 id="dt"></h3><div class="tags" id="dtags"></div></div><button class="x" id="dx" aria-label="닫기">×</button></div><div class="mb" id="db"></div></dialog>
<script>
const D=__DATA__;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const EMO=['🍳','📦','🛵'],MODE=['요리','조리','배달'],WD='일월화수목금토';
const LIST=[D.dishes,D.ready,D.dlv],KIND={'요리':0,'조리':1,'배달':2};
const item=(i,m)=>LIST[m][i];
const months=Object.keys(D.plans).sort();
const CHEAPBY={};((D.prices||{}).cheap||[]).forEach(c=>c.dishes.forEach(i=>(CHEAPBY[i]=CHEAPBY[i]||[]).push(c)));
let big='전체',sel=[],mi=0,NV=1,vsel=0;   // big: 큰 테마, sel: 고른 작은 테마들 (여러 개면 AND)
try{NV=D.plans[months[0]]['전체'].length;vsel=Math.min(NV-1,+(localStorage.getItem('meal-variant')||0))||0;
 const b=localStorage.getItem('meal-big');if(b&&D.big.some(x=>x.k===b))big=b;}catch(e){}
const dkey=(ym,k)=>`${ym}-${String(k+1).padStart(2,'0')}`;
// 지난 날짜는 기본 세트(0번), 오늘부터는 고른 세트
function mixSets(ym,base,cur){return base.map((d,k)=>dkey(ym,k)<D.today?d:(cur[k]||d));}
function getPlan(ym,t){const sets=(D.plans[ym]||{})[t]||[],dec=a=>(a||[]).map(d=>d.map(x=>[Math.floor(x/3),x%3]));
 return mixSets(ym,dec(sets[0]),dec(sets[vsel]||sets[0]));}
// ---- 페이지에서 바로 식단 짜기: 조리·배달, 요리 작은 테마 여러 개(AND). 요리 규칙은 meal_plan.py plan_month 와 같음
const LVW={'쉬움':1,'보통':.6,'어려움':.3};
function seedRng(str){let h=1779033703^str.length;for(let i=0;i<str.length;i++){h=Math.imul(h^str.charCodeAt(i),3432918353);h=h<<13|h>>>19;}
 let a=(()=>{h=Math.imul(h^h>>>16,2246822507);h=Math.imul(h^h>>>13,3266489909);return (h^=h>>>16)>>>0;})();
 return ()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}
function wgt(d,mon,kind){const w=kind===0?(LVW[d.lv]||1):1;return d.s.length?w*(d.s.includes(mon)?3:.1):w;}
function inTheme(d,t,mon){return t==='제철'?d.s.includes(mon):d.t.includes(t);}
function poolOf(kind,ts,mon){return LIST[kind].map((d,i)=>i).filter(i=>ts.every(t=>inTheme(LIST[kind][i],t,mon)));}
// 조리·배달은 철 지난 것(예: 겨울 삼계탕·빙수)을 빼고 짬 — 빼면 3가지가 안 될 때만 그대로 둠
function inSeason(kind,pool,mon){if(kind===0)return pool;const p=pool.filter(i=>{const s=LIST[kind][i].s;return !s.length||s.includes(mon);});return p.length>=3?p:pool;}
const _mc={};
function planList(ym,kind,ts,v){const key=ym+'|'+kind+'|'+ts.join('+')+'|'+v;if(_mc[key])return _mc[key];
 const [y,mo]=ym.split('-').map(Number),nd=new Date(y,mo,0).getDate(),pool=inSeason(kind,poolOf(kind,ts,mo),mo),out=[],L=LIST[kind];
 const rng=seedRng(`list|${key}|${L.length}`),per=Math.min(3,pool.length),keep=per?Math.max(0,Math.min(3,Math.floor(pool.length/per)-1)):0,recent=[];
 const pick=(av,mult)=>{const c=pool.filter(i=>!av.has(i));if(!c.length)return null;
  const ws=c.map(i=>wgt(L[i],mo,kind)*(mult[i]||1)),tot=ws.reduce((a,b)=>a+b,0);let r=rng()*tot;
  for(let k=0;k<c.length;k++){r-=ws[k];if(r<=0)return c[k];}return c[c.length-1];};
 for(let day=1;day<=nd;day++){const [ate,mult]=kind===0?((D.ctx||{})[`${ym}-${String(day).padStart(2,'0')}`]||[[],{}]):[[],{}];
  const avoid=new Set([...recent.flat(),...ate]),picks=[];
  while(picks.length<per){let p=pick(new Set([...avoid,...picks]),mult);if(p===null)p=pick(new Set(picks),mult);if(p===null)break;picks.push(p);}
  out.push(picks.map(i=>[i,kind]));recent.push(picks);if(recent.length>keep)recent.shift();}
 return _mc[key]=out;}
function planFor(ym){
 if(big==='전체')return getPlan(ym,'전체');
 const kind=KIND[big];
 if(kind===0&&sel.length<2)return getPlan(ym,sel[0]||'요리');
 const ts=[...sel].sort();return mixSets(ym,planList(ym,kind,ts,0),planList(ym,kind,ts,vsel));}
function renderV(){document.getElementById('vlabel').textContent=vsel?`추천 세트 ${vsel+1}/${NV} · 오늘부터 적용`:`기본 추천 (세트 1/${NV})`;
 document.getElementById('vreset').hidden=!vsel;}
const q=s=>encodeURIComponent(s);
const LV={'쉬움':[0,'쉬움'],'보통':[1,'중간'],'어려움':[2,'어려움']};
const lvTag=d=>{const [c,t]=LV[d.lv]||LV['쉬움'];return `<span class="lv lv${c}">${t}</span>`;};
// ---- 전체 음식 목록 (접힘) — 고른 큰 테마의 목록
function curKinds(){return big==='전체'?[0,1,2]:[KIND[big]];}
function renderAll(){const mon=+months[mi].slice(5),only=document.getElementById('allsel').checked&&sel.length,how=document.getElementById('allsort').value;
 const LVO={'쉬움':0,'보통':1,'어려움':2},lvo=([i,m])=>m===0?LVO[item(i,m).lv]:m===1?0:9,tm=([i,m])=>m===2?999:item(i,m).time;
 const kinds=curKinds(),total=kinds.reduce((a,k)=>a+LIST[k].length,0);
 let list=kinds.flatMap(k=>LIST[k].map((d,i)=>[i,k])).filter(([i,k])=>!only||sel.every(t=>inTheme(item(i,k),t,mon)));
 list.sort((a,b)=>how==='lv'?(lvo(a)-lvo(b))||(tm(a)-tm(b)):how==='time'?(tm(a)-tm(b)):item(...a).n.localeCompare(item(...b).n,'ko'));
 document.getElementById('allcnt').textContent=only?`${list.length} / ${total}가지`:`${total}가지`;
 if(document.getElementById('allbody').hidden)return;
 document.getElementById('alllist').innerHTML=list.map(([i,m])=>{const d=item(i,m);
  const how=m===0?'🍳'+(d.kit?'📦':''):EMO[m];
  const ss=d.s.length?'제철 '+d.s.join('·')+'월':'사계절';
  return `<button class="row" data-i="${i}" data-m="${m}"><span class="rn">${esc(d.n)}</span>${m===0?lvTag(d):'<span class="rt">-</span>'}<span class="rt">${m===2?'-':d.time+'분'}</span><span class="rm">${how}</span><span class="rs">${ss}</span><span class="rg">${d.t.map(t=>'#'+esc(t)).join(' ')}</span></button>`;}).join('')||'<div class="empty">고른 테마에 맞는 메뉴가 없습니다</div>';
 fitAll(list.length);}
// 목록은 10줄 높이까지만 보이고 나머지는 안에서 스크롤
function fitAll(n){const el=document.getElementById('alllist'),r=el.querySelector('.row');
 el.style.maxHeight=r?(r.offsetHeight*10)+'px':'';el.scrollTop=0;
 document.getElementById('allmore').textContent=n>10?`10개씩 보입니다 · 목록 안에서 스크롤하면 나머지 ${n-10}개`:'';}
window.addEventListener('resize',()=>{if(!document.getElementById('allbody').hidden)fitAll(document.querySelectorAll('#alllist .row').length);});
function renderThemes(){const mon=+months[mi].slice(5);
 document.getElementById('bigs').innerHTML=D.big.map(b=>{const n=b.k==='전체'?'':` <small>${LIST[KIND[b.k]].length}</small>`;
  return `<button class="big${b.k===big?' on':''}" data-b="${esc(b.k)}"><span class="be">${b.e}</span><b>${esc(b.k)}${n}</b><span class="bd">${esc(b.d)}</span></button>`;}).join('');
 const el=document.getElementById('themes');
 if(big==='전체'){el.innerHTML='<p class="muted" style="margin:2px 0 0">요리·조리·배달 중 하나를 누르면 그 아래에 작은 테마가 나옵니다.</p>';return;}
 const kind=KIND[big],all=[{k:'',e:EMO[kind]}].concat(D.themes[big]);
 el.innerHTML=all.map(t=>{
  const on=t.k===''?!sel.length:sel.includes(t.k);
  const ts=t.k===''?[]:(on?sel:[...sel,t.k]);       // 숫자 = 이 테마까지 고르면 남는 메뉴 수
  const n=poolOf(kind,ts,mon).length;
  return `<button class="th${on?' on':''}" data-t="${esc(t.k)}"${!on&&!n?' disabled':''}>${t.e} ${t.k===''?big+' 모두':'#'+esc(t.k)}<small>${n}</small></button>`}).join('');}
// 달력 아이콘 = 그 음식의 작은 테마 이모지 (D.iconorder 순서에서 가장 앞선 것). 작은 테마를 골라 놓았으면 고른 것은 빼고 골라 칸마다 다르게.
const BIGS=['요리','조리','배달'],TE=BIGS.map(b=>Object.fromEntries(D.themes[b].map(t=>[t.k,t.e]))),IO=BIGS.map(b=>D.iconorder[b]);
function iconOf(i,m){const d=item(i,m),skip=(big!=='전체'&&KIND[big]===m)?sel:[];
 const t=IO[m].find(x=>d.t.includes(x)&&!skip.includes(x))||IO[m].find(x=>d.t.includes(x));return t?[TE[m][t],t]:[EMO[m],''];}
// 요리만 오른쪽에 난이도
function dishBtn(day,k,[i,m]){const d=item(i,m),[ic,tg]=iconOf(i,m);return `<button class="dish m${m}" data-i="${i}" data-m="${m}" title="${MODE[m]}${tg?' · #'+esc(tg):''}"><span class="m">${ic}</span><span class="nm">${esc(d.n)}</span>${m===0?lvTag(d):''}</button>`;}
function curText(cnt){const tags=sel.map(t=>'#'+esc(t)).join(' + '),unit={'요리':'메뉴','조리':'종류','배달':'음식 종류'}[big];
 if(big==='전체')return '하루 3가지: 🍳 국·찌개 + 고기·생선 메인 + 별미 · 셋째 칸은 금·토와 가끔 🛵 배달, 평일 가끔 📦 조리 · 큰 테마를 누르면 그 종류만 추천';
 if(!sel.length)return big==='요리'?'🍳 요리만: 국·찌개 + 고기·생선 메인 + 별미 (레시피를 볼 수 있어요) · 아래 작은 테마로 좁히기'
  :big==='조리'?`📦 조리 ${cnt}가지 중 하루 3가지 — 밀키트·냉동·즉석식품처럼 데우거나 간단히 끓이는 음식 · 상품 이름은 쇼핑몰에서 검색`
  :`🛵 배달 ${cnt}가지 음식 종류 중 하루 3가지 — 가게는 배달앱에서 그 음식을 검색해 고르세요`;
 return (sel.length===1?`<b>${tags}</b> ${unit} ${cnt}가지로 짠 식단 · 다른 테마를 더 누르면 둘 다 해당하는 것만 · 다시 누르면 해제`
  :`<b>${tags}</b> 모두 해당하는 ${unit} ${cnt}가지로 짠 식단 · 누른 테마를 다시 누르면 해제`)+(cnt<3?' · 수가 적어 매일 같은 것이 나옵니다':cnt<7?' · 수가 적어 자주 반복됩니다':'');}
function renderCal(){const ym=months[mi],[y,mo]=ym.split('-').map(Number);
 document.getElementById('mtitle').textContent=`${y}년 ${mo}월`;
 document.getElementById('prev').disabled=mi===0;document.getElementById('next').disabled=mi===months.length-1;
 const plan=planFor(ym);
 document.getElementById('cur').innerHTML=curText(big==='전체'?0:poolOf(KIND[big],sel,mo).length);
 const first=new Date(y,mo-1,1).getDay(),nd=new Date(y,mo,0).getDate();
 let h=[...WD].map((w,i)=>`<div class="wd${i===0?' sun':i===6?' sat':''}">${w}</div>`).join('');
 for(let i=0;i<first;i++)h+='<div class="day blank"></div>';
 for(let day=1;day<=nd;day++){const ds=`${ym}-${String(day).padStart(2,'0')}`,w=(first+day-1)%7;
  const cls=ds===D.today?' today':ds<D.today?' past':'';
  const items=plan[day-1]||[],ate=(D.log||{})[ds];
  const ateH=ate?'<div class="atel">먹은 음식</div>'+ate.map(([t,i])=>i>=0?`<button class="dish ate" data-i="${i}" data-m="0"><span class="m">✔</span><span>${esc(t)}</span></button>`:`<span class="ate-s">✔ ${esc(t)}</span>`).join(''):'';
  const recH=(ate&&ds<D.today)?'':(items.length?(ate?'<div class="atel">추천</div>':'')+items.map((it,k)=>dishBtn(day,k,it)).join(''):'<div class="empty">해당 메뉴 없음</div>');
  h+=`<div class="day${cls}"><div class="dn${w===0?' sun':w===6?' sat':''}">${day}<span class="w"> (${WD[w]})${ds===D.today?' · 오늘':''}</span></div>`+ateH+recH+'</div>';}
 document.getElementById('cal').innerHTML=h;
 const tb=document.getElementById('todaybox');
 const tym=D.today.slice(0,7), tp=months.includes(tym)?(tym===ym?plan:planFor(tym)):[];   // 달력에서 다른 달을 보고 있어도 오늘 추천은 그대로
 const it=tp[+D.today.slice(8)-1]||[];
 tb.innerHTML=`<div class="todaybox"><b>오늘의 추천</b> <span class="muted">${+D.today.slice(5,7)}/${+D.today.slice(8)}</span><br>${it.length?it.map((x,k)=>dishBtn(0,k,x)).join(''):'<span class="muted">고른 테마에 맞는 메뉴가 없습니다.</span>'}</div>`;}
function renderLog(){const el=document.getElementById('logbox'),S=D.logsum;
 if(D.logon==='off'){el.innerHTML='<div class="logbox">📒 식사 기록 파일이 아직 연결되지 않아 기본 추천만 보여 줍니다.</div>';return;}
 if(D.logon==='fail'){el.innerHTML='<div class="logbox">📒 오늘은 식사 기록을 읽지 못해 기본 추천을 보여 줍니다. 다음 실행 때 다시 읽습니다.</div>';return;}
 if(!S){el.innerHTML='<div class="logbox">📒 식사 기록 연결됨 · 아직 적힌 날이 없습니다. 먹은 음식을 적으면 다음 날부터 추천에 반영됩니다.</div>';return;}
 const p=[`📒 <b>식사 기록 ${S.days}일</b> 반영 (최근 7일 ${S.days7}일) · 최근 7일에 먹은 메뉴는 추천에서 뺐습니다`];
 if(S.heavy.length)p.push(`최근 2주 많이 먹은 종류 <b>${S.heavy.map(x=>'#'+esc(x)).join(' ')}</b> → 줄여서 추천`);
 if(S.likes.length)p.push(`맛있었던 메뉴 <b>${S.likes.map(esc).join(', ')}</b> → 더 자주`);
 if(S.dislikes.length)p.push(`별로였던 메뉴 <b>${S.dislikes.map(esc).join(', ')}</b> → 덜 추천`);
 if(S.total)p.push(`기록 ${S.total}개 중 추천 메뉴와 연결된 것 ${S.matched}개`);
 el.innerHTML='<div class="logbox">'+p.join('<br>')+'</div>';}
function linkBtns(list){return '<div class="btns">'+list.map(([t,u])=>`<a href="${u}" target="_blank" rel="noopener">${esc(t)}</a>`).join('')+'</div>';}
const shopBtns=kw=>linkBtns([['쿠팡에서 찾기','https://www.coupang.com/np/search?q='+q(kw)],['컬리에서 찾기','https://www.kurly.com/search?sword='+q(kw)],['네이버쇼핑 비교','https://search.shopping.naver.com/search/all?query='+q(kw)]]);
function blkHome(d,main){return `<div class="blk${main?' main':''}"><h4>🍳 레시피 <span class="muted">${d.time}분 · 난이도 ${(LV[d.lv]||LV['쉬움'])[1]}</span></h4>
 <div class="ing"><b>재료</b> ${esc(d.ing)}</div><ol>${d.steps.map(s=>`<li>${esc(s)}</li>`).join('')}</ol></div>`;}
function blkKit(d){const kw=d.n+' 밀키트';return `<div class="blk"><h4>📦 밀키트로 사기</h4>${shopBtns(kw)}
 <ol><li>위 버튼으로 ‘${esc(kw)}’ 검색 결과를 열어 인원·후기를 비교해 고릅니다.</li>
 <li>새벽배송: 보통 밤 11시~자정 전에 주문하면 다음 날 아침에 도착합니다 (지역마다 다름).</li>
 <li>조리는 포장 뒷면 안내대로 하면 대부분 15~25분이면 됩니다.</li></ol></div>`;}
function blkReady(d){return `<div class="blk main"><h4>📦 이렇게 조리 <span class="muted">${d.time?'약 '+d.time+'분':'바로'}</span></h4>
 <div class="ing">${esc(d.how)}</div>${d.kw?`<div class="ing" style="margin-top:8px">‘${esc(d.kw)}’ 상품 찾아보기</div>${shopBtns(d.kw)}`:''}
 <ol><li>상품마다 양·조리법이 조금씩 다르니 포장 뒷면 안내를 먼저 보세요.</li>
 ${d.t.includes('밀키트')?'<li>새벽배송: 밤 11시~자정 전에 주문하면 다음 날 아침 도착 (지역마다 다름).</li>':''}
 ${d.t.includes('반찬·델리')?'<li>마트·반찬가게·편의점에서 사 와서 바로 또는 데워 먹는 메뉴입니다.</li>':''}</ol></div>`;}
function blkDlv(d){return `<div class="blk main"><h4>🛵 배달로 먹기</h4><div class="ing">${esc(d.desc)}</div>
 <ol><li>배달의민족·쿠팡이츠·요기요 앱에서 ‘${esc(d.kw)}’ 검색 → 지금 배달되는 가게와 예상 시간을 볼 수 있어요.</li>
 <li>가게마다 배달 지역·최소 주문 금액이 다르니 앱에서 주소를 먼저 확인하세요.</li></ol></div>`;}
function openDish(i,m){const d=item(i,m);
 document.getElementById('dt').textContent=(m?EMO[m]+' ':'')+d.n;
 document.getElementById('dtags').innerHTML=`<span>${EMO[m]} ${MODE[m]}</span>`+d.t.map(t=>`<span>#${esc(t)}</span>`).join('')+
  (m===0&&d.kit?'<span>#밀키트로도</span>':'')+(d.s.length?`<span>제철 ${d.s.join('·')}월</span>`:'')+
  (m===0&&(CHEAPBY[i]||[]).length?`<span class="cheapt">💰 싼 재료 ${CHEAPBY[i].map(c=>esc(c.item)+' '+c.base+'%').join(', ')}</span>`:'');
 document.getElementById('db').innerHTML=m===1?blkReady(d):m===2?blkDlv(d):blkHome(d,true)+(d.kit?'<p class="other">다른 방법</p>'+blkKit(d):'');
 const dlg=document.getElementById('dlg');dlg.showModal?dlg.showModal():dlg.setAttribute('open','');document.getElementById('db').scrollTop=0;}
// ---- 오늘의 음식 뉴스: 큰 테마(요리·조리·배달)를 누르면 그 테마 기사만. 10줄 높이까지만 보이고 나머지는 스크롤
const FAILS=D.fails||[];
function renderNews(){const el=document.getElementById('news'),k=big==='전체'?'':big;
 const list=(k?(D.newsby||{})[k]||[]:D.news.slice(0,D.newsall).map((_,i)=>i)).map(i=>D.news[i]);
 document.getElementById('newshead').textContent=list.length?(k?`— ${EMO[KIND[k]]} ${k} 관련 ${list.length}건`:`— 전체 ${list.length}건 · 큰 테마를 누르면 그 테마 기사만`):'';
 el.innerHTML=list.length?list.map(n=>`<li><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a>${n.source?` <span class="muted">${tierB(n)}${esc(n.source)}</span>`:''}</li>`).join('')
  :`<li class="muted">${FAILS.includes('오늘의 음식 뉴스')?'<b>데이터 없음</b> — 다시 시도했지만 가져오지 못했습니다. 다음 실행 때 다시 받아 옵니다.':k?`오늘은 ${k} 관련 기사가 없습니다.`:'오늘 기사가 없습니다.'}</li>`;
 fitNews();}
function fitNews(){const el=document.getElementById('news'),n=el.querySelectorAll('li a').length,ten=[...el.children].slice(0,10);
 el.style.maxHeight=n>10?ten.reduce((a,l)=>a+l.offsetHeight,0)+'px':'';el.scrollTop=0;
 document.getElementById('newsmore').textContent=n>10?`10개씩 보입니다 · 목록 안에서 스크롤하면 나머지 ${n-10}개`:'';}
window.addEventListener('resize',fitNews);
function rerender(){renderThemes();renderCal();renderAll();renderNews();}
document.addEventListener('click',e=>{
 const g=e.target.closest('.big');if(g){big=g.dataset.b;sel=[];try{localStorage.setItem('meal-big',big);}catch(x){}rerender();return;}
 const t=e.target.closest('.th');if(t){const k=t.dataset.t;
  sel=k===''?[]:(sel.includes(k)?sel.filter(x=>x!==k):[...sel,k]);rerender();return;}
 const b=e.target.closest('.dish');if(b){openDish(+b.dataset.i,+b.dataset.m);return;}
 const r=e.target.closest('.row');if(r){openDish(+r.dataset.i,+r.dataset.m);return;}});
['allsel:change','allsort:change'].forEach(x=>{const [id,ev]=x.split(':');document.getElementById(id).addEventListener(ev,renderAll);});
const dlg=document.getElementById('dlg');
document.getElementById('dx').onclick=()=>dlg.close?dlg.close():dlg.removeAttribute('open');
dlg.addEventListener('click',e=>{if(e.target===dlg)dlg.close();});
document.getElementById('prev').onclick=()=>{if(mi>0){mi--;rerender();}};
document.getElementById('next').onclick=()=>{if(mi<months.length-1){mi++;rerender();}};
function setV(v){vsel=v;try{localStorage.setItem('meal-variant',String(v));}catch(e){}renderV();renderCal();
 const c=document.getElementById('cal');c.classList.remove('flash');void c.offsetWidth;c.classList.add('flash');}
document.getElementById('regen').onclick=()=>setV((vsel+1)%NV);
document.getElementById('vreset').onclick=()=>setV(0);
document.getElementById('alltog').onclick=()=>{const b=document.getElementById('allbody'),t=document.getElementById('alltog');
 b.hidden=!b.hidden;t.textContent=b.hidden?'펼치기 ▾':'접기 ▴';if(b.hidden)document.getElementById('sall').scrollIntoView({block:'nearest'});t.setAttribute('aria-expanded',String(!b.hidden));renderAll();};
// 이번 주 싼 재료
(function(){const el=document.getElementById('cheap'),PR=D.prices;
 if(D.pricestate!=='ok'||!PR){el.innerHTML=`<p class="muted">${D.pricestate==='fail'?'<b>데이터 없음</b> — 오늘은 농산물 가격을 가져오지 못해 가격 없이 추천했습니다.':'농산물 가격(KAMIS) 인증키가 연결되면 1개월 전보다 싸진 재료와 그 재료로 만드는 메뉴를 보여 줍니다.'}</p>`;return;}
 document.getElementById('pdate').textContent=PR.date?`(${PR.date} 소매가 기준)`:'';
 const pct=v=>v==null?'':(v>0?'+':'')+v+'%', won=v=>Math.round(v).toLocaleString()+'원';
 const row=(x,up)=>`<div class="pr"><b>${esc(x.item)}${x.kind&&x.kind!==x.item?` <span class="u">${esc(x.kind)}</span>`:''}</b>
  <span class="u">${won(x.p0)}${x.unit?' / '+esc(x.unit):''}</span><span class="c ${up?'up2':'dn2'}">${pct(x.base)}</span>
  <span class="sub" style="grid-column:1/-1;text-align:left">1주 전 ${pct(x.cw)||'-'} · 1개월 전 ${pct(x.cm)||'-'} · 1년 전 ${pct(x.cy)||'-'}</span>
  ${!up&&x.dishes.length?`<div class="ds">${x.dishes.slice(0,6).map(i=>`<button class="dish m0" data-i="${i}" data-m="0">${esc(D.dishes[i].n)}</button>`).join('')}${x.n_dishes>6?`<span class="muted">외 ${x.n_dishes-6}개${x.staple?' · 자주 쓰는 재료라 식단 가중은 안 함':''}</span>`:''}</div>`:''}</div>`;
 const SHOW=4, ch=PR.cheap.map(x=>row(x,false));   // 첫 화면에는 가장 많이 싸진 4개만 (비싸진 재료 목록은 2026-12 삭제)
 el.innerHTML=(ch.length?ch.slice(0,SHOW).join('')+(ch.length>SHOW?`<details class="morepr"><summary>나머지 ${ch.length-SHOW}개 더 보기</summary>${ch.slice(SHOW).join('')}</details>`:''):'<p class="muted">1개월 전보다 싸진 재료가 없습니다.</p>')+
  `<p class="mixnote">싼 재료가 든 메뉴는 오늘부터 ${D.boostdays}일 동안 식단에 더 자주 나옵니다(재료 하나당 1.3배). 퍼센트는 1개월 전 대비 소매가 · 출처: 한국농수산식품유통공사 KAMIS(공공데이터포털)</p>`;
})();
// 주간 식사 균형
(function(){const el=document.getElementById('mix'),W=D.mix||[];
 if(!W.length){const a=document.querySelector('nav a[href="#s4"]');if(a)a.remove();return;}   // 식사 기록이 없으면 구역째 숨김(기록이 쌓이면 자동으로 나타남)
 document.getElementById('s4').hidden=false;
 const K=[['meat','고기','#c2410c'],['fish','생선·해산물','#2a78d6'],['veg','채소','#2f8f5b'],['etc','기타','#a8a29e']];
 const md=s=>{const [y,m,d]=s.split('-');return `${+m}/${+d}`};
 el.innerHTML=W.map((w,k)=>`<div class="mixrow${k===W.length-1?' cur':''}"><span class="w">${k===W.length-1?'이번 주':md(w.start)+'~'}</span>
  <div class="bar" title="${K.map(([c,l])=>l+' '+w[c]).join(' · ')}">${w.n?K.map(([c,,col])=>w[c]?`<i style="width:${(100*w[c]/w.n).toFixed(1)}%;background:${col}"></i>`:'').join(''):''}</div><span class="n">${w.n}끼</span></div>`).join('')+
  `<div class="mixlg">${K.map(([,l,c])=>`<span><i style="background:${c}"></i>${l}</span>`).join('')}</div>`;
 const last=W.slice(-2).reduce((a,w)=>{K.forEach(([c])=>a[c]=(a[c]||0)+w[c]);a.n+=w.n;return a},{n:0}), notes=[];
 if(last.n>=4){const pm=Math.round(100*last.meat/last.n),pf=Math.round(100*last.fish/last.n),pv=Math.round(100*last.veg/last.n);
  notes.push(`최근 2주: 고기 ${pm}% · 생선 ${pf}% · 채소 ${pv}%`);
  if(pm>40)notes.push('고기가 많은 편이라 고기 메뉴를 줄여서 추천합니다(최근 2주 40% 넘으면 0.6배).');
  if(pf<15)notes.push('생선·해산물이 적어요 — 💰 싼 재료에 생선이 있으면 이번 주에 넣어 보세요.');}
 else notes.push('메뉴와 연결된 기록이 4끼 이상 쌓이면 비율 해석을 보여 줍니다.');
 el.innerHTML+=`<div class="mixnote">${notes.map(esc).join('<br>')}</div>`;
})();
renderLog();renderThemes();renderV();renderCal();renderAll();renderNews();
</script></body></html>
"""


def render_html(d: dict, demo: bool) -> str:
    banner = ('<div style="background:#fff4d6;color:#5a4300;border:1px solid #f0d27a;padding:10px 14px;border-radius:10px;'
              'margin:14px 0;font-size:14px"><b>데모 모드</b> — 뉴스는 가상 데이터입니다.</div>') if demo else ""
    return (HTML.replace("__DATA__", json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
            .replace("__DEMO__", banner).replace("__DATE__", d["today"]).replace("__UPDATED__", d["updated"])
            .replace("__GENERATED__", html.escape(d["generated"])))


# ---------------------------------------------------------------- PDF
def render_pdf(d: dict, now: dt.datetime, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.patches import Rectangle

    have = {f.name for f in font_manager.fontManager.ttflist}
    for nm in ("Apple SD Gothic Neo", "AppleGothic", "Malgun Gothic", "Noto Sans CJK KR", "Noto Sans CJK JP", "NanumGothic"):
        if nm in have:
            plt.rcParams["font.family"] = nm
            break
    plt.rcParams.update({"axes.unicode_minus": False})
    TEXT, SUB, MUTED, ACC = "#1b1a17", "#56534c", "#8a867c", "#d9622b"
    MC = ["#2f8f5b", "#2a78d6", "#c2410c"]
    MK = ["", "[조리] ", "[배달] "]
    ym = now.strftime("%Y-%m")
    plan = decode(d["plans"][ym]["전체"][0])
    dishes = d["dishes"]
    lists = [d["dishes"], d["ready"], d["dlv"]]

    def wrap(t, w):
        out, cur, n = [], "", 0
        for ch in t:
            cw = 2 if ord(ch) > 0x2000 else 1
            if n + cw > w and cur:
                out.append(cur); cur, n = "", 0
            cur += ch; n += cw
        return out + ([cur] if cur else [])

    with PdfPages(path) as pdf:
        # 1쪽: 달력 (가로)
        fig = plt.figure(figsize=(11.69, 8.27))
        fig.text(0.04, 0.955, f"이번달 식단 추천 · {now.year}년 {now.month}월", fontsize=17, fontweight="bold", color=TEXT, va="top")
        fig.text(0.04, 0.918, f"생성 {d['generated']} · 하루 3가지(국·찌개 + 메인 + 별미) · 표시 없음=요리  [조리]=밀키트·간편식  [배달]=배달 음식 종류  먹음=식사 기록"
                 " · 레시피·주문 링크는 웹페이지에서", fontsize=8, color=SUB, va="top")
        if d.get("fails"):
            fig.text(0.96, 0.955, "※ 데이터 없음: " + ", ".join(d["fails"]), fontsize=8, color="#a15c00", ha="right", va="top")
        x0, x1, ytop, ybot = 0.04, 0.96, 0.885, 0.04
        cw = (x1 - x0) / 7
        first = (dt.date(now.year, now.month, 1).weekday() + 1) % 7      # 일요일 시작
        nd = calendar.monthrange(now.year, now.month)[1]
        rows = (first + nd + 6) // 7
        hh = 0.03
        rh = (ytop - hh - ybot) / rows
        for i, w in enumerate("일월화수목금토"):
            fig.text(x0 + cw * (i + 0.5), ytop - 0.006, w, fontsize=10, fontweight="bold", ha="center", va="top",
                     color="#d1352b" if i == 0 else "#2a6fd6" if i == 6 else SUB)
        for day in range(1, nd + 1):
            pos = first + day - 1
            r, c = divmod(pos, 7)
            cx, cy = x0 + c * cw, ytop - hh - (r + 1) * rh
            today = day == now.day
            fig.add_artist(Rectangle((cx + 0.002, cy + 0.003), cw - 0.004, rh - 0.006, transform=fig.transFigure,
                                     facecolor="#fff3c4" if today else "#fffdf9", edgecolor=ACC if today else "#d8d2c4", lw=1.2 if today else 0.6))
            fig.text(cx + 0.007, cy + rh - 0.011, str(day) + (" 오늘" if today else ""), fontsize=8.5, fontweight="bold", va="top",
                     color="#d1352b" if c == 0 else "#2a6fd6" if c == 6 else TEXT)
            yy = cy + rh - 0.034
            ate = d.get("log", {}).get(f"{ym}-{day:02d}")
            if ate:
                for k, part in enumerate(wrap("먹음: " + ", ".join(t for t, _ in ate), 22)[:3]):
                    fig.text(cx + 0.008, yy, part, fontsize=6.6, va="top", color=SUB, fontweight="bold")
                    yy -= 0.0165
            for i, m in ([] if ate and day < now.day else (plan[day - 1] if day - 1 < len(plan) else [])):
                for k, part in enumerate(wrap(MK[m] + lists[m][i]["n"], 22)[:2]):
                    fig.text(cx + 0.008, yy, ("· " if k == 0 else "  ") + part, fontsize=6.8, va="top", color=MC[m] if m else TEXT)
                    yy -= 0.0165
        pdf.savefig(fig); plt.close(fig)

        # 2쪽: 오늘의 추천 레시피 + 뉴스 (세로)
        fig = plt.figure(figsize=(8.27, 11.69))
        y = [0.955]

        def t(txt, size=8.5, color=TEXT, bold=False, ind=0.0, lh=0.0155, w=100, url=None):
            for part in wrap(txt, w):
                o = fig.text(0.06 + ind, y[0], part, fontsize=size, color=color, va="top", fontweight="bold" if bold else "normal")
                if url:
                    o.set_url(url)
                y[0] -= lh

        t(f"오늘의 추천 · {d['today']} ({WEEKDAY[now.weekday()]})", 15, bold=True, lh=0.03)
        today_items = plan[now.day - 1] if now.day - 1 < len(plan) else []
        for i, m in today_items:
            dd = lists[m][i]
            if m == 2:
                t(f"■ {dd['n']}  —  배달", 10.5, ACC, bold=True, lh=0.02)
                t(f"{dd['desc']} · 배달앱(배달의민족·쿠팡이츠·요기요)에서 '{dd['kw']}' 검색", 8.3, SUB, ind=0.01)
                y[0] -= 0.012
                continue
            if m == 1:
                t(f"■ {dd['n']}  —  조리 · 약 {dd['time']}분", 10.5, ACC, bold=True, lh=0.02)
                t(dd["how"] + (f" · 쿠팡·컬리·네이버쇼핑에서 '{dd['kw']}' 검색" if dd["kw"] else ""), 8.3, SUB, ind=0.01)
                y[0] -= 0.012
                continue
            t(f"■ {dd['n']}  —  요리 · {dd['time']}분 · 난이도 {({'보통': '중간'}).get(dd['lv'], dd['lv'])}", 10.5, ACC, bold=True, lh=0.02)
            t("재료  " + dd["ing"], 8, SUB, ind=0.01, lh=0.0145, w=104)
            for k, s in enumerate(dd["steps"], 1):
                t(f"{k}. {s}", 8.3, ind=0.01, lh=0.0148, w=102)
            y[0] -= 0.012
        y[0] -= 0.01
        if d.get("prices") and d["prices"].get("cheap"):
            t(f"이번 주 싼 재료 (1개월 전 대비 소매가 · {d['prices'].get('date', '')})", 11, bold=True, lh=0.022)
            t(" · ".join(f"{c['item']} {c['base']:+g}%" for c in d["prices"]["cheap"]), 8.6, ACC, ind=0.01, lh=0.016, w=102)
            y[0] -= 0.01
        t("오늘의 음식 뉴스", 13, bold=True, lh=0.025)
        for k, n in enumerate(d["news"][:10], 1):
            t(f"{k}. {n['title']}", 8.6, ind=0.01, lh=0.0158, w=102, url=n["link"] or None)
        if not d["news"]:
            t("뉴스를 가져오지 못했습니다.", 8.5, MUTED)
        fig.text(0.06, 0.02, "daily_meal-plan", fontsize=6.5, color=MUTED)
        pdf.savefig(fig); plt.close(fig)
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
    ap = argparse.ArgumentParser(description="이번달 식단 추천")
    ap.add_argument("--outdir", default="_site/daily_meal-plan")
    ap.add_argument("--keep-days", type=int, default=365)
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--date", help="테스트용 기준 날짜 YYYY-MM-DD")
    ap.add_argument("--log-file", help="테스트용: 구글 드라이브 대신 로컬 식사기록.xlsx")
    a = ap.parse_args(argv)

    now = dt.datetime.now(KST)
    if a.date:
        now = dt.datetime.strptime(a.date, "%Y-%m-%d").replace(hour=6, tzinfo=KST)
    out = Path(os.path.expanduser(a.outdir))
    (out / "archive").mkdir(parents=True, exist_ok=True)
    global HIST, LOG_STATE
    if a.log_file:
        HIST, LOG_STATE = L.History.from_xlsx(Path(a.log_file).read_bytes()), "ok"
    elif not a.demo:
        load_history()
    else:   # 데모: 가상 식사 기록 3주치
        rng = random.Random(7)
        days = {}
        for k in range(1, 22):
            dd = now.date() - dt.timedelta(days=k)
            days[dd] = {"meals": [{"t": "데모", "i": rng.randrange(len(M.DISHES))} for _ in range(2)], "like": set(), "dislike": set()}
        HIST, LOG_STATE = L.History(days), "ok"
    news = demo_news() if a.demo else fetch_news()
    load_prices(now, out, a.demo)
    d = build_data(now, news)
    d["fails"] = list(NR.FAILS)
    wd = WEEKDAY[now.weekday()]
    sfx = "_demo" if a.demo else ""
    page = SN.inject(O.decorate(NR.inject_banner(render_html(d, a.demo), state_dir=out)))
    (out / "index.html").write_text(page, encoding="utf-8")
    dated = out / "archive" / f"{now:%Y-%m-%d}_{wd}{sfx}.html"
    dated.write_text(page, encoding="utf-8")
    meta = {"date": now.strftime("%Y-%m-%d"), "weekday": wd, "month": now.strftime("%Y-%m"),
            "pdf_name": f"{now:%m%d}_{wd}{sfx}.pdf", "html_name": dated.name, "generated": d["generated"], "pdf": False}
    if not a.no_pdf:
        try:
            render_pdf(d, now, out / "latest.pdf"); meta["pdf"] = True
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
