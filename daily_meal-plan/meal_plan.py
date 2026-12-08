#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
이번달 식단 추천 (daily_meal-plan)
=================================
매일 아침 이번달(+다음달) 식단 달력과 오늘의 음식 뉴스 10개를 웹페이지·PDF 로 GitHub Pages 에 게시합니다.

  ① 테마 버튼(#고기 #야채 #국물 …)  → 누르면 달력이 그 테마 메뉴로 바뀜
  ② 달력: 하루 3가지 (집밥 🍳 · 밀키트 📦 · 가끔 배달 🛵) → 메뉴를 누르면 레시피/밀키트 주문/배달 음식점
  ③ 오늘의 음식 뉴스 10개 (제목만, Google News RSS)

메뉴·레시피·테마·배달 음식점은 meal_data.py 에서 고칩니다.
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

# 식품 전문 매체 (2026-12 출처 확대). 한 곳이 목록을 채우지 않게 매체마다 최대 FOOD_PER_SRC건
_FOOD_Q = " (식품 OR 먹거리 OR 외식 OR 물가 OR 제철)"
FOOD_FEEDS = [
    # 2026-12 출처 신뢰도 개선: 방송 5사·종합일간지 5곳
    ("방송 5사(KBS·MBC·SBS·JTBC·YTN)", F.gnews(O.site_q(O.BROADCAST) + _FOOD_Q, "ko", 2)),
    ("종합일간지 5곳(조선·중앙·동아·한겨레·경향)", F.gnews(O.site_q(O.DAILIES) + _FOOD_Q, "ko", 2)),
    ("식품음료신문", "https://www.thinkfood.co.kr/rss/allArticle.xml"),
    ("식품저널", "https://www.foodnews.co.kr/rss/allArticle.xml"),
    ("식품외식경제", "https://www.foodbank.co.kr/rss/allArticle.xml"),
    ("푸드투데이", "https://www.foodtoday.or.kr/rss/allArticle.xml"),
    ("농민신문", F.gnews("site:nongmin.com (농산물 OR 식품 OR 먹거리 OR 제철 OR 가격)", "ko", 2)),
]
FOOD_PER_SRC = 3

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

KST = dt.timezone(dt.timedelta(hours=9))
WEEKDAY = "월화수목금토일"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
NEWS_QUERY = "음식 OR 식품 OR 외식 OR 맛집 OR 레시피 OR 밀키트 OR 식재료"
HOME, KIT, DLV = 0, 1, 2


def log(m):
    print(f"[{dt.datetime.now(KST):%H:%M:%S}] {m}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 식단 짜기
def in_pool(d: dict, theme: str, month: int) -> bool:
    if theme == "전체":
        return True
    if theme == "제철":
        return month in d["season"]
    if theme == "밀키트":
        return d["kit"]
    if theme == "배달맛집":
        return bool(d["dl"])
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


def plan_month(year: int, month: int, theme: str, variant: int = 0) -> list[list[list[int]]]:
    """하루마다 [[메뉴번호, 방법], ...] 3개. 방법 0=집밥 1=밀키트 2=배달."""
    dishes = M.DISHES
    idx = [i for i, d in enumerate(dishes) if in_pool(d, theme, month)]
    if not idx:
        return []
    rng = random.Random(f"meal|{year}-{month:02d}|{theme}|{len(dishes)}" + (f"|v{variant}" if variant else ""))
    per = min(3, len(idx))
    keep_days = max(0, min(3, len(idx) // per - 1))       # 메뉴가 적은 테마는 반복 허용
    recent: list[list[int]] = []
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
        dlv_day = theme != "밀키트" and (theme == "배달맛집" or wd in (4, 5) or rng.random() < 0.15)
        picks: list[int] = []
        if theme == "전체":
            # 국·찌개 1 + 고기·생선 메인 1 + 별미 1 (배달 날엔 별미를 배달 가능 메뉴로)
            for cands in (soup, main):
                p = pick(rng, cands, month, avoid | set(picks), mult)
                if p is not None:
                    picks.append(p)
            third = [i for i in idx if i not in soup and (not dlv_day or dishes[i]["dl"])]
            p = pick(rng, third, month, avoid | set(picks), mult)
            if p is not None:
                picks.append(p)
        while len(picks) < per:
            p = pick(rng, idx, month, avoid | set(picks), mult)
            if p is None:                                  # 최근 메뉴를 빼면 모자랄 때만 반복 허용
                p = pick(rng, idx, month, set(picks), mult)
            if p is None:
                break
            picks.append(p)
        modes = []
        dl_done = False
        for k, i in enumerate(reversed(picks)):           # 마지막 칸부터 배달 배정
            d = dishes[i]
            if theme == "배달맛집":
                m = DLV
            elif theme == "밀키트":
                m = KIT
            elif dlv_day and not dl_done and d["dl"]:
                m, dl_done = DLV, True
            elif d["kit"] and rng.random() < 0.45:
                m = KIT
            else:
                m = HOME
            modes.append(m)
        modes.reverse()
        out.append([[i, m] for i, m in zip(picks, modes)])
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
    """plans[YYYY-MM][테마] = [세트0, 세트1, …]"""
    themes = ["전체"] + [k for k, _ in M.THEMES]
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


def fetch_news(limit: int = 10) -> list[dict]:
    if requests is None:
        NR.fail("오늘의 음식 뉴스", "requests 없음")
        return []
    out, seen = [], set()
    for days in (1, 2):
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{NEWS_QUERY} when:{days}d")
               + "&hl=ko&gl=KR&ceid=KR:ko")
        try:
            root = ET.fromstring(get(url).content)
        except Exception as e:
            log(f"뉴스 실패: {e}")
            NR.fail("오늘의 음식 뉴스", e)
            break
        items = []
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            src, src_url = F.source_of(it)
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            key = re.sub(r"\W", "", title)[:24]
            if not title or key in seen:
                continue
            tier = O.tier(src, src_url)          # 허용 매체(outlets.py)만 — 목록 밖은 건너뜀
            O.note(bool(tier), src)
            if not tier:
                continue
            seen.add(key)
            try:
                ts = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST).isoformat()
            except Exception:
                ts = ""
            items.append({"title": title, "link": it.findtext("link") or "", "ts": ts, "source": src, "tier": tier})
        items.sort(key=lambda n: n["ts"], reverse=True)
        out += items
        if len(out) >= limit:
            break
    for x in out:
        x["source"] = x.get("source") or "구글 뉴스"
    got = F.fetch_many(FOOD_FEEDS, days=2)
    log("식품 매체 피드: " + ", ".join(f"{k} {len(v)}" for k, v in got.items()))
    pool, cnt, picked = F.merge(out, *[O.keep(v) for v in got.values()]), {}, []
    for x in pool:
        src = x.get("source") or "구글 뉴스"
        if cnt.get(src, 0) < FOOD_PER_SRC:
            cnt[src] = cnt.get(src, 0) + 1
            picked.append({"title": x["title"], "link": x["link"], "ts": x.get("ts", ""), "source": x.get("source", src), "tier": x.get("tier")})
    out = picked[:limit]
    log(f"뉴스: {len(out)}건")
    return out


def demo_news() -> list[dict]:
    return [{"title": f"[데모] 오늘의 음식·식품 뉴스 헤드라인 {i + 1}", "link": "#", "ts": "", "source": "데모", "tier": ("major", "trade")[i % 2]} for i in range(10)]


# ---------------------------------------------------------------- 데이터 조립
def build_data(now: dt.datetime, news: list[dict]) -> dict:
    dishes = []
    for d in M.DISHES:
        dl = None
        if d["dl"]:
            chains, kw = M.DELIVERY[d["dl"]]
            dl = {"chains": chains, "kw": kw}
        dishes.append({"n": d["name"], "t": d["tags"], "time": d["time"], "lv": d["lv"], "ing": d["ing"],
                       "steps": d["steps"], "kit": d["kit"], "dl": dl, "s": d["season"]})
    return {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "today": now.strftime("%Y-%m-%d"), "area": M.AREA,
        "updated": M.UPDATED, "themes": [{"k": k, "e": e} for k, e in M.THEMES], "dishes": dishes,
        "plans": build_plans(now), "news": news,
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
.themes{display:flex;flex-wrap:wrap;gap:7px}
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
.news{margin:0;padding-left:22px}.news li{padding:5px 0;border-bottom:1px solid var(--border)}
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
<section id="s1"><h2><span class="num">①</span>테마</h2>
 <div class="card"><div class="themes" id="themes"></div></div></section>

<section id="sall"><h2 class="allh"><span class="num">②</span>전체 음식 <span class="muted" id="allcnt"></span></h2>
 <div class="card allcard"><button class="alltog" id="alltog" aria-expanded="false">펼치기 ▾</button>
 <div id="allbody" hidden>
  <div class="allopt"><label><input type="checkbox" id="allsel" checked> 고른 테마에 맞는 메뉴만</label>
   <select id="allsort"><option value="name">가나다순</option><option value="lv">쉬운 순</option><option value="time">빠른 순</option></select></div>
  <div class="allhead"><span>메뉴</span><span>난이도</span><span>시간</span><span>방법</span><span>제철</span><span>테마</span></div>
  <div id="alllist"></div><div class="allmore" id="allmore"></div></div></div></section>

<section id="s2"><h2><span class="num">③</span>식단 달력</h2>
 <div class="card">
  <div class="calhead"><div class="mnav"><button id="prev" aria-label="이전 달">‹</button><b id="mtitle"></b><button id="next" aria-label="다음 달">›</button></div>
   <div class="legend"><span>🍳 집밥(레시피)</span><span>📦 밀키트</span><span>🛵 배달</span><span>✔ 실제로 먹은 음식</span></div></div>
  <p class="cur" id="cur"></p>
  <div id="logbox"></div>
  <div id="todaybox"></div>
  <div class="cal" id="cal"></div>
 </div></section>

<section id="s4"><h2><span class="num">④</span>장보기·식사 균형</h2>
 <div class="grid2">
  <div class="card"><h3>💰 이번 주 싼 재료 <span class="muted" id="pdate"></span></h3><div id="cheap"></div></div>
  <div class="card"><h3>🍽️ 주간 식사 균형 <span class="muted">— 식사 기록 기준</span></h3><div id="mix"></div></div>
 </div></section>
<section id="s3"><h2><span class="num">⑤</span>오늘의 음식 뉴스</h2>
 <div class="card"><ol class="news" id="news"></ol></div></section>

<footer>메뉴를 누르면 레시피·밀키트 주문·배달 음식점을 볼 수 있습니다. 배달 프랜차이즈는 동네마다 가맹점 유무가 다르니 지도·배달앱에서 확인하세요.
 뉴스: Google News(허용 매체만)·KBS·MBC·SBS·JTBC·YTN·조선·중앙·동아·한겨레·경향·식품음료신문·식품저널·식품외식경제·푸드투데이·농민신문(제목·링크만). 메뉴·레시피 목록 기준일 __UPDATED__ · meal_plan.py</footer>
</div>
<dialog id="dlg"><div class="mh"><div><h3 id="dt"></h3><div class="tags" id="dtags"></div></div><button class="x" id="dx" aria-label="닫기">×</button></div><div class="mb" id="db"></div></dialog>
<script>
const D=__DATA__;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const EMO=['🍳','📦','🛵'],MODE=['집밥','밀키트','배달'],WD='일월화수목금토';
const months=Object.keys(D.plans).sort();
const CHEAPBY={};((D.prices||{}).cheap||[]).forEach(c=>c.dishes.forEach(i=>(CHEAPBY[i]=CHEAPBY[i]||[]).push(c)));
let sel=[],mi=0,NV=1,vsel=0;   // sel: 고른 테마들 (여러 개면 AND)
try{NV=D.plans[months[0]]['전체'].length;vsel=Math.min(NV-1,+(localStorage.getItem('meal-variant')||0))||0;}catch(e){}
// 지난 날짜는 기본 세트(0번), 오늘부터는 고른 세트
function getPlan(ym,t){const sets=(D.plans[ym]||{})[t]||[],dec=a=>(a||[]).map(d=>d.map(x=>[Math.floor(x/3),x%3]));
 const base=dec(sets[0]),cur=dec(sets[vsel]||sets[0]);
 return base.map((d,k)=>(`${ym}-${String(k+1).padStart(2,'0')}`<D.today)?d:cur[k]);}
// ---- 테마 여러 개(AND): 페이지에서 바로 식단 짜기 (규칙은 meal_plan.py plan_month 와 같음)
const LVW={'쉬움':1,'보통':.6,'어려움':.3};
function seedRng(str){let h=1779033703^str.length;for(let i=0;i<str.length;i++){h=Math.imul(h^str.charCodeAt(i),3432918353);h=h<<13|h>>>19;}
 let a=(()=>{h=Math.imul(h^h>>>16,2246822507);h=Math.imul(h^h>>>13,3266489909);return (h^=h>>>16)>>>0;})();
 return ()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}
function wgt(d,mon){const w=LVW[d.lv]||1;return d.s.length?w*(d.s.includes(mon)?3:.1):w;}
function multiPool(ts,mon){return D.dishes.map((d,i)=>i).filter(i=>ts.every(t=>inTheme(D.dishes[i],t,mon)));}
const _mc={};
function planMulti(ym,ts,v){const key=ym+'|'+ts.join('+')+'|'+v;if(_mc[key])return _mc[key];
 const [y,mo]=ym.split('-').map(Number),nd=new Date(y,mo,0).getDate(),pool=multiPool(ts,mo),out=[];
 const rng=seedRng(`multi|${key}|${D.dishes.length}`),per=Math.min(3,pool.length),keep=per?Math.max(0,Math.min(3,Math.floor(pool.length/per)-1)):0;
 const noDl=ts.includes('밀키트'),allDl=ts.includes('배달맛집'),recent=[];
 const pick=(av,mult)=>{const c=pool.filter(i=>!av.has(i));if(!c.length)return null;
  const ws=c.map(i=>wgt(D.dishes[i],mo)*(mult[i]||1)),tot=ws.reduce((a,b)=>a+b,0);let r=rng()*tot;
  for(let k=0;k<c.length;k++){r-=ws[k];if(r<=0)return c[k];}return c[c.length-1];};
 for(let day=1;day<=nd;day++){const ds=`${ym}-${String(day).padStart(2,'0')}`,wd=new Date(y,mo-1,day).getDay();
  const [ate,mult]=(D.ctx||{})[ds]||[[],{}];
  const avoid=new Set([...recent.flat(),...ate]),dlvDay=!noDl&&(allDl||wd===5||wd===6||rng()<.15),picks=[];
  while(picks.length<per){let p=pick(new Set([...avoid,...picks]),mult);if(p===null)p=pick(new Set(picks),mult);if(p===null)break;picks.push(p);}
  let dlDone=false;const modes=[];
  for(const i of [...picks].reverse()){const d=D.dishes[i];let m=0;
   if(allDl)m=2;else if(noDl)m=1;else if(dlvDay&&!dlDone&&d.dl){m=2;dlDone=true;}else if(d.kit&&rng()<.45)m=1;modes.push(m);}
  modes.reverse();out.push(picks.map((i,k)=>[i,modes[k]]));recent.push(picks);if(recent.length>keep)recent.shift();}
 return _mc[key]=out;}
function planFor(ym){if(sel.length<2)return getPlan(ym,sel[0]||'전체');
 const ts=[...sel].sort(),base=planMulti(ym,ts,0),cur=planMulti(ym,ts,vsel);
 return base.map((d,k)=>(`${ym}-${String(k+1).padStart(2,'0')}`<D.today)?d:cur[k]);}
function renderV(){document.getElementById('vlabel').textContent=vsel?`추천 세트 ${vsel+1}/${NV} · 오늘부터 적용`:`기본 추천 (세트 1/${NV})`;
 document.getElementById('vreset').hidden=!vsel;}
const q=s=>encodeURIComponent(s);
function inTheme(d,t,mon){if(t==='전체')return true;if(t==='제철')return d.s.includes(mon);if(t==='밀키트')return d.kit;if(t==='배달맛집')return !!d.dl;return d.t.includes(t);}
// ---- 전체 음식 목록 (접힘)
function renderAll(){const mon=+months[mi].slice(5),only=document.getElementById('allsel').checked&&sel.length,how=document.getElementById('allsort').value;
 const LVO={'쉬움':0,'보통':1,'어려움':2};
 let list=D.dishes.map((d,i)=>i).filter(i=>!only||sel.every(t=>inTheme(D.dishes[i],t,mon)));
 list.sort((a,b)=>{const x=D.dishes[a],y=D.dishes[b];
  return how==='lv'?(LVO[x.lv]-LVO[y.lv])||(x.time-y.time):how==='time'?(x.time-y.time):x.n.localeCompare(y.n,'ko');});
 document.getElementById('allcnt').textContent=only?`${list.length} / ${D.dishes.length}가지`:`${D.dishes.length}가지`;
 if(document.getElementById('allbody').hidden)return;
 document.getElementById('alllist').innerHTML=list.map(i=>{const d=D.dishes[i];
  const how=['🍳',d.kit?'📦':'',d.dl?'🛵':''].join('');
  const ss=d.s.length?'제철 '+d.s.join('·')+'월':'사계절';
  return `<button class="row" data-i="${i}"><span class="rn">${esc(d.n)}</span>${lvTag(d)}<span class="rt">${d.time}분</span><span class="rm">${how}</span><span class="rs">${ss}</span><span class="rg">${d.t.map(t=>'#'+esc(t)).join(' ')}</span></button>`;}).join('')||'<div class="empty">고른 테마에 맞는 메뉴가 없습니다</div>';
 fitAll(list.length);}
// 목록은 10줄 높이까지만 보이고 나머지는 안에서 스크롤
function fitAll(n){const el=document.getElementById('alllist'),r=el.querySelector('.row');
 el.style.maxHeight=r?(r.offsetHeight*10)+'px':'';el.scrollTop=0;
 document.getElementById('allmore').textContent=n>10?`10개씩 보입니다 · 목록 안에서 스크롤하면 나머지 ${n-10}개`:'';}
window.addEventListener('resize',()=>{if(!document.getElementById('allbody').hidden)fitAll(document.querySelectorAll('#alllist .row').length);});
function renderThemes(){const mon=+months[mi].slice(5);
 const all=[{k:'전체',e:'🍽️'}].concat(D.themes);
 document.getElementById('themes').innerHTML=all.map(t=>{
  const on=t.k==='전체'?!sel.length:sel.includes(t.k);
  const ts=t.k==='전체'?[]:(on?sel:[...sel,t.k]);       // 숫자 = 이 테마까지 고르면 남는 메뉴 수
  const n=D.dishes.filter(d=>ts.every(x=>inTheme(d,x,mon))).length;
  return `<button class="th${on?' on':''}" data-t="${esc(t.k)}"${!on&&!n?' disabled':''}>${t.e} ${t.k==='전체'?'전체':'#'+esc(t.k)}<small>${n}</small></button>`}).join('');}
const LV={'쉬움':[0,'쉬움'],'보통':[1,'중간'],'어려움':[2,'어려움']};
const lvTag=d=>{const [c,t]=LV[d.lv]||LV['쉬움'];return `<span class="lv lv${c}">${t}</span>`;};
// 요리하는 메뉴(집밥·밀키트)만 오른쪽에 난이도, 배달은 표시 안 함
function dishBtn(day,k,[i,m]){const d=D.dishes[i];return `<button class="dish m${m}" data-i="${i}" data-m="${m}" title="${MODE[m]}"><span class="m">${EMO[m]}</span><span class="nm">${esc(d.n)}</span>${m===2?'':(m===1?'<span class="lv lv0">쉬움</span>':lvTag(d))}</button>`;}
function renderCal(){const ym=months[mi],[y,mo]=ym.split('-').map(Number);
 document.getElementById('mtitle').textContent=`${y}년 ${mo}월`;
 document.getElementById('prev').disabled=mi===0;document.getElementById('next').disabled=mi===months.length-1;
 const plan=planFor(ym);
 const tags=sel.map(t=>'#'+esc(t)).join(' + '),cnt=multiPool(sel,mo).length;
 document.getElementById('cur').innerHTML=!sel.length?'하루 3가지: 국·찌개 + 고기·생선 메인 + 별미 · 금·토와 가끔은 배달 메뉴 포함 · 테마를 여러 개 누르면 모두 해당하는 메뉴만 추천'
  :sel.length===1?`<b>${tags}</b> 테마로 짠 식단 (${cnt}가지) · 다른 테마를 더 누르면 둘 다 해당하는 메뉴만 · 다시 누르면 해제`
  :`<b>${tags}</b> 모두 해당하는 메뉴 ${cnt}가지로 짠 식단${cnt<3?' · 메뉴가 적어 매일 같은 메뉴가 나옵니다':cnt<7?' · 메뉴가 적어 자주 반복됩니다':''} · 누른 테마를 다시 누르면 해제, ‘전체’는 모두 해제`;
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
 if(D.today.slice(0,7)===ym&&plan.length){const it=plan[+D.today.slice(8)-1]||[];
  tb.innerHTML=`<div class="todaybox"><b>오늘의 추천</b> ${it.map((x,k)=>dishBtn(0,k,x)).join('')}</div>`;}else tb.innerHTML='';}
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
function blkHome(d,main){return `<div class="blk${main?' main':''}"><h4>🍳 레시피 <span class="muted">${d.time}분 · 난이도 ${(LV[d.lv]||LV['쉬움'])[1]}</span></h4>
 <div class="ing"><b>재료</b> ${esc(d.ing)}</div><ol>${d.steps.map(s=>`<li>${esc(s)}</li>`).join('')}</ol></div>`;}
function blkKit(d,main){const kw=d.n+' 밀키트';return `<div class="blk${main?' main':''}"><h4>📦 밀키트 주문 방법</h4>
 ${linkBtns([['쿠팡에서 찾기','https://www.coupang.com/np/search?q='+q(kw)],['컬리에서 찾기','https://www.kurly.com/search?sword='+q(kw)],['네이버쇼핑 비교','https://search.shopping.naver.com/search/all?query='+q(kw)]])}
 <ol><li>위 버튼으로 ‘${esc(kw)}’ 검색 결과를 열어 인원·후기를 비교해 고릅니다 (프레시지·마이셰프·쿡킷·피코크 등).</li>
 <li>새벽배송: 보통 밤 11시~자정 전에 주문하면 다음 날 아침에 도착합니다 (쿠팡 로켓프레시·컬리 샛별배송, 지역마다 다름).</li>
 <li>급할 땐 이마트몰·홈플러스 당일배송이나 동네 마트 밀키트 코너를 이용하세요.</li>
 <li>조리는 포장 뒷면 안내대로 하면 대부분 15~25분이면 됩니다.</li></ol></div>`;}
function blkDlv(d,main){const x=d.dl,map=s=>'https://map.naver.com/p/search/'+q(D.area+' '+s);
 return `<div class="blk${main?' main':''}"><h4>🛵 배달 가능한 주요 음식점</h4>
 ${x.chains.length?`<div class="ing">대표 프랜차이즈 — 눌러서 ${esc(D.area)} 근처 매장 찾기</div>`+linkBtns(x.chains.map(c=>[c,map(c)])):''}
 <div class="ing">동네 가게까지 보기</div>${linkBtns([[`${D.area} ${x.kw} 맛집 (네이버 지도)`,map(x.kw)]])}
 <ol><li>배달의민족·쿠팡이츠·요기요 앱에서 ‘${esc(x.kw)}’를 검색하면 지금 배달되는 가게와 예상 시간이 나옵니다.</li>
 <li>프랜차이즈는 가맹점마다 배달 지역이 달라 앱에서 주소를 먼저 확인하세요.</li></ol></div>`;}
function openDish(i,m){const d=D.dishes[i];
 document.getElementById('dt').textContent=d.n;
 document.getElementById('dtags').innerHTML=d.t.map(t=>`<span>#${esc(t)}</span>`).join('')+(d.kit?'<span>#밀키트</span>':'')+(d.dl?'<span>#배달가능</span>':'')+
  ((CHEAPBY[i]||[]).length?`<span class="cheapt">💰 싼 재료 ${CHEAPBY[i].map(c=>esc(c.item)+' '+c.base+'%').join(', ')}</span>`:'');
 const blocks={0:()=>blkHome(d,m===0),1:()=>d.kit?blkKit(d,m===1):'',2:()=>d.dl?blkDlv(d,m===2):''};
 const order=[m,...[0,1,2].filter(x=>x!==m)];
 const parts=order.map(x=>blocks[x]()).filter(Boolean);
 document.getElementById('db').innerHTML=parts[0]+(parts.length>1?'<p class="other">다른 방법</p>'+parts.slice(1).join(''):'');
 const dlg=document.getElementById('dlg');dlg.showModal?dlg.showModal():dlg.setAttribute('open','');document.getElementById('db').scrollTop=0;}
document.addEventListener('click',e=>{const t=e.target.closest('.th');if(t){const k=t.dataset.t;
  sel=k==='전체'?[]:(sel.includes(k)?sel.filter(x=>x!==k):[...sel,k]);renderThemes();renderCal();renderAll();return;}
 const b=e.target.closest('.dish');if(b){openDish(+b.dataset.i,+b.dataset.m);return;}
 const r=e.target.closest('.row');if(r){openDish(+r.dataset.i,0);return;}});
['allsel:change','allsort:change'].forEach(x=>{const [id,ev]=x.split(':');document.getElementById(id).addEventListener(ev,renderAll);});
const dlg=document.getElementById('dlg');
document.getElementById('dx').onclick=()=>dlg.close?dlg.close():dlg.removeAttribute('open');
dlg.addEventListener('click',e=>{if(e.target===dlg)dlg.close();});
document.getElementById('prev').onclick=()=>{if(mi>0){mi--;renderThemes();renderCal();renderAll();}};
document.getElementById('next').onclick=()=>{if(mi<months.length-1){mi++;renderThemes();renderCal();renderAll();}};
const FAILS=D.fails||[];
document.getElementById('news').innerHTML=D.news.length?D.news.map(n=>`<li><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a>${n.source?` <span class="muted">${tierB(n)}${esc(n.source)}</span>`:''}</li>`).join('')
 :`<li class="muted">${FAILS.includes('오늘의 음식 뉴스')?'<b>데이터 없음</b> — 다시 시도했지만 가져오지 못했습니다. 다음 실행 때 다시 받아 옵니다.':'오늘 기사가 없습니다.'}</li>`;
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
 el.innerHTML=(PR.cheap.length?PR.cheap.map(x=>row(x,false)).join(''):'<p class="muted">1개월 전보다 싸진 재료가 없습니다.</p>')+
  (PR.dear.length?`<p class="muted" style="margin:12px 0 2px"><b>비싸진 재료</b></p>`+PR.dear.map(x=>row(x,true)).join(''):'')+
  `<p class="mixnote">싼 재료가 든 메뉴는 오늘부터 ${D.boostdays}일 동안 식단에 더 자주 나옵니다(재료 하나당 1.3배). 퍼센트는 1개월 전 대비 소매가 · 출처: 한국농수산식품유통공사 KAMIS(공공데이터포털)</p>`;
})();
// 주간 식사 균형
(function(){const el=document.getElementById('mix'),W=D.mix||[];
 if(!W.length){el.innerHTML='<p class="muted">식사 기록이 쌓이면 주마다 고기·생선·채소 비율을 막대로 보여 줍니다.</p>';return;}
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
renderLog();renderThemes();renderV();renderCal();renderAll();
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
    MK = ["", "[키트] ", "[배달] "]
    ym = now.strftime("%Y-%m")
    plan = decode(d["plans"][ym]["전체"][0])
    dishes = d["dishes"]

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
        fig.text(0.04, 0.918, f"생성 {d['generated']} · 하루 3가지(국·찌개 + 메인 + 별미) · 표시 없음=집밥  [키트]=밀키트  [배달]=배달  먹음=식사 기록"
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
                for k, part in enumerate(wrap(MK[m] + dishes[i]["n"], 22)[:2]):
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
            dd = dishes[i]
            t(f"■ {dd['n']}  —  {['집밥', '밀키트', '배달'][m]} · {dd['time']}분 · 난이도 {({'보통': '중간'}).get(dd['lv'], dd['lv'])}", 10.5, ACC, bold=True, lh=0.02)
            if m == 2 and dd["dl"]:
                ch = ", ".join(dd["dl"]["chains"]) or "동네 가게"
                t(f"배달: {ch} · 배달앱에서 '{dd['dl']['kw']}' 검색 (아래는 집에서 만들 때 레시피)", 8, SUB, ind=0.01)
            elif m == 1:
                t(f"밀키트: 쿠팡·컬리·네이버쇼핑에서 '{dd['n']} 밀키트' 검색, 밤 11시~자정 전 주문 시 다음 날 아침 도착 (아래는 직접 만들 때)", 8, SUB, ind=0.01)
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
        for k, n in enumerate(d["news"], 1):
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
    page = O.decorate(NR.inject_banner(render_html(d, a.demo), state_dir=out))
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
