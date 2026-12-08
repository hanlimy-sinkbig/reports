#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
야구 인사이트 대시보드 (daily_baseball-insight)
=============================================
매일 아침 한국(KBO)·미국(MLB)·일본(NPB) 프로야구 순위·팀 정보·주요 소식과
사회인야구 소식을 모아 대시보드(HTML)와 PDF 를 GitHub Pages 에 게시합니다.

  ① 오늘의 헤드라인   ② KBO 순위·팀·소식   ③ MLB 순위·어제 경기·코리안리거·소식
  ④ NPB 순위·팀·소식   ⑤ 사회인야구 소식

데이터: KBO 공식 기록실(koreabaseball.com) · MLB Stats API(statsapi.mlb.com) · NPB 공식(npb.jp)
        · 뉴스는 Google News RSS (제목·링크만)

  python baseball_insight.py --outdir _site/daily_baseball-insight
  python baseball_insight.py --demo --outdir out/daily_baseball-insight    # 네트워크 없이 레이아웃 확인
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import baseball_data as B  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import net_retry as NR  # noqa: E402
import feeds as F  # noqa: E402
import outlets as O  # noqa: E402  (허용 매체·출처 등급)
import scroll10 as S10  # noqa: E402  (긴 목록은 10줄만 보이고 스크롤)
import section_nav as SN  # noqa: E402  (대분류 탭 디자인·스크롤 스파이)

# 야구 전문 매체 (2026-12 출처 확대) — (이름, 주소, 넣을 칸). 칸이 None 이면 제목을 각 칸 검색어(B.NEWS_QUERIES)로 나눠 넣음
OPEN_SECTIONS = {"amateur", "amateur2"}   # 사회인야구: 작은 지역 매체가 주로 다뤄 허용 목록 밖 매체도 싣고 '기타'로 표시
BASEBALL_FEEDS = [
    # 2026-12 출처 신뢰도 개선: 방송 5사·종합일간지 5곳
    ("방송 5사(KBS·MBC·SBS·JTBC·YTN)", F.gnews(O.site_q(O.BROADCAST) + " 프로야구 OR KBO OR 메이저리그", "ko", 2), None),
    ("종합일간지 5곳(조선·중앙·동아·한겨레·경향)", F.gnews(O.site_q(O.DAILIES) + " 프로야구 OR KBO OR 메이저리그", "ko", 2), None),
    ("OSEN·스포츠서울·스포티비·엑스포츠·마이데일리·일간스포츠",
     F.gnews("(site:osen.co.kr OR site:sportsseoul.com OR site:spotvnews.co.kr OR site:xportsnews.com OR site:mydaily.co.kr OR site:isplus.com) 야구", "ko", 2), None),
    ("연합뉴스 스포츠", "https://www.yna.co.kr/rss/sports.xml", None),
    ("MLB.com", "https://www.mlb.com/feeds/news/rss.xml", "mlb"),
    ("MLB Trade Rumors", "https://www.mlbtraderumors.com/feed", "mlb"),
    ("ESPN·CBS Sports", F.gnews("(site:espn.com OR site:cbssports.com) MLB", "en", 2), "mlb"),   # ESPN RSS 가 빈 응답이라 구글 뉴스로
    ("닛칸·스포니치·스포츠호치", F.gnews("(site:nikkansports.com OR site:sponichi.co.jp OR site:hochi.news) プロ野球", "ja", 1), "npb_ja"),
]
KOREAN_MLB_EN = F.query_regex('"Jung Hoo Lee" OR "Jung-hoo Lee" OR "Hyeseong Kim" OR "Hye-seong Kim" OR "Ha-Seong Kim" OR "Ha-seong Kim" OR Korean OR KBO')


def news_with_feeds(news: dict) -> dict:
    got = F.fetch_many([(n, u) for n, u, _ in BASEBALL_FEEDS], days=2)
    add: dict[str, list] = {}
    for n, _, target in BASEBALL_FEEDS:
        for x in O.keep(got[n]):          # 허용 매체만
            if target:
                add.setdefault(target, []).append(x)
                if target == "mlb" and KOREAN_MLB_EN.search(x["title"]):
                    add.setdefault("korean_mlb", []).append(x)
            else:
                for k, _, q in reversed(B.NEWS_QUERIES):   # 좁은 칸(이적·코리안리거 등)부터
                    if F.query_regex(q).search(x["title"]):
                        add.setdefault(k, []).append(x)
                        break
    log("야구 매체 피드: " + ", ".join(f"{k} {len(v)}" for k, v in got.items()))
    merged = {k: F.merge(news.get(k, []), add.get(k, [])) for k in set(news) | set(add)}
    return finish_news(merged)


# ---- 같은 사건 기사 한 번만 (2026-12) — 같은 계약·같은 발언을 여러 매체가 다른 제목으로 쓰고, 한 기사가 여러 칸에 걸리던 것 정리
DEDUP_ORDER = ["kbo_move", "korean_mlb", "npb", "amateur", "kbo", "mlb"]   # 좁은 칸이 먼저 가져감
AMATEUR_LABEL = "사회인·생활체육 야구"


def _toks(title: str) -> set:
    """제목을 낱말 앞 2글자로 줄인 집합 — 조사·어미가 달라도('전병우와'·'전병우,') 같은 낱말로 셈."""
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", title)
    return {w[:2].lower() for w in re.findall(r"[0-9A-Za-z가-힣一-龥ぁ-んァ-ヶ]+", t) if len(w) >= 2 or w.isdigit()}


def same_story(a: set, b: set) -> bool:
    n = len(a & b)
    return n >= 4 and n / max(1, min(len(a), len(b))) >= 0.5


def dedupe_sections(news: dict) -> dict:
    """칸 안팎에서 같은 사건 기사는 처음 것 하나만 남김(npb_ja 는 일본어 원문이라 따로)."""
    seen: list[set] = []
    out = dict(news)
    for k in DEDUP_ORDER + [k for k in news if k not in DEDUP_ORDER and k != "npb_ja"]:
        keep = []
        for x in news.get(k, []):
            t = _toks(x.get("title", ""))
            if any(same_story(t, o) for o in seen):
                continue
            seen.append(t); keep.append(x)
        if k in news:
            out[k] = keep
    return out


def finish_news(news: dict) -> dict:
    """사회인야구 두 칸을 하나로(제목에 '야구'가 있는 기사만) → 같은 사건 묶기 → 매체 고루 12건."""
    news = dict(news)
    extra = [x for x in news.pop("amateur2", []) if "야구" in x.get("title", "")]
    news["amateur"] = F.merge([x for x in news.get("amateur", []) if "야구" in x.get("title", "") or "[데모]" in x.get("title", "")], extra)
    news = dedupe_sections(news)
    # 매체마다 1건씩 돌아가며 뽑음(매체당 최대 3건) — 한 매체가 칸을 다 채우지 않게
    return {k: F.diverse(v, 12, per=3) for k, v in news.items()}

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

KST = dt.timezone(dt.timedelta(hours=9))
WEEKDAY = "월화수목금토일"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}


def log(m):
    print(f"[{dt.datetime.now(KST):%H:%M:%S}] {m}", file=sys.stderr, flush=True)


def get(url, **kw):
    """실패하면 최대 3번까지 다시 시도(_shared/net_retry.py)."""
    def once():
        r = requests.get(url, timeout=25, headers=UA, **kw)
        r.raise_for_status()
        return r
    return NR.retry(once, url[:80])


def season_year(now: dt.datetime) -> int:
    """3월 전에는 지난 시즌 순위를 보여 준다."""
    return now.year if now.month >= 3 else now.year - 1


# ---------------------------------------------------------------- 표 파서 (표준 라이브러리)
class Tables(HTMLParser):
    """페이지의 모든 <table>을 [행[셀 텍스트]] 목록으로 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self._stack, self._row, self._cell = [], [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._stack.append([])
        elif tag == "tr" and self._stack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._stack:
            if self._row:
                self._stack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._stack:
            self.tables.append(self._stack.pop())

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_tables(text: str) -> list[list[list[str]]]:
    p = Tables()
    p.feed(text)
    return p.tables


def nfkc(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


# ---------------------------------------------------------------- KBO
def kbo_standings_from_html(text: str) -> dict:
    rows, date = [], ""
    m = re.search(r"(20\d{2})[.\-/](\d{2})[.\-/](\d{2})", text)
    if m:
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    for tb in parse_tables(text):
        hdr = next((r for r in tb if "팀명" in r), None)
        idx = {h: i for i, h in enumerate(hdr)} if hdr else {}
        cand = []
        for r in tb:
            team = next((c for c in r if c in B.KBO_TEAMS), None)
            if not team or r is hdr:
                continue
            ti = r.index(team)

            def col(name, off):
                i = idx.get(name, ti + off)
                return r[i] if i < len(r) else ""
            cand.append({"rank": col("순위", -1), "team": team, "g": col("경기", 1), "w": col("승", 2), "l": col("패", 3),
                         "t": col("무", 4), "pct": col("승률", 5), "gb": col("게임차", 6), "l10": col("최근10경기", 7),
                         "streak": col("연속", 8)})
        if len(cand) >= 8:
            rows = cand
            break
    return {"date": date, "rows": rows}


def fetch_kbo() -> dict:
    url = "https://www.koreabaseball.com/Record/TeamRank/TeamRankDaily.aspx"
    try:
        r = get(url)
        r.encoding = r.encoding or "utf-8"
        d = kbo_standings_from_html(r.text)
        log(f"KBO 순위: {len(d['rows'])}팀 ({d['date']})")
        d["src"] = url
        return d
    except Exception as e:
        log(f"KBO 순위 실패: {e}")
        NR.fail("KBO 순위", e)
        return {"date": "", "rows": [], "src": url, "error": str(e)}


# ---------------------------------------------------------------- NPB
NPB_ALIAS = {"読売": "巨人", "ジャイアンツ": "巨人", "タイガース": "阪神", "ベイスターズ": "DeNA", "カープ": "広島",
             "スワローズ": "ヤクルト", "ドラゴンズ": "中日", "ホークス": "ソフトバンク", "ファイターズ": "日本ハム",
             "マリーンズ": "ロッテ", "イーグルス": "楽天", "ライオンズ": "西武", "バファローズ": "オリックス"}


def npb_key(cell: str) -> str | None:
    """'阪神タイガース'·'阪　神'·'巨人' 등 표기 → NPB_TEAMS 키."""
    c = nfkc(cell)
    if c in B.NPB_TEAMS:
        return c
    if len(c) > 20:
        return None
    for k in B.NPB_TEAMS:
        if c.startswith(k):
            return k
    for a, k in NPB_ALIAS.items():
        if a in c:
            return k
    return None


def npb_standings_from_html(text: str) -> list[dict]:
    out = []
    for tb in parse_tables(text):
        cand = []
        for r in tb:
            if not r:
                continue
            ti = next((i for i, c in enumerate(r[:3]) if npb_key(c)), None)
            if ti is None:
                continue
            nums = r[ti + 1: ti + 7]
            if len(nums) < 6 or not re.fullmatch(r"\d+", nfkc(nums[0])):
                continue
            key = npb_key(r[ti])
            gb = nfkc(nums[5])
            cand.append({"team": key, "g": nfkc(nums[0]), "w": nfkc(nums[1]), "l": nfkc(nums[2]), "t": nfkc(nums[3]),
                         "pct": nfkc(nums[4]), "gb": "-" if gb in ("--", "-", "") else gb})
        if len(cand) >= 6:
            # 같은 표에 팀이 두 번 나오면(맞대결 표 등) 첫 등장만
            seen, uniq = set(), []
            for c in cand:
                if c["team"] not in seen:
                    seen.add(c["team"]); uniq.append(c)
            out = uniq[:6]
            break
    for i, c in enumerate(out, 1):
        c["rank"] = str(i)
    return out


def fetch_npb(year: int) -> dict:
    res = {"year": year, "central": [], "pacific": []}
    for key, page in (("central", "std_c"), ("pacific", "std_p")):
        url = f"https://npb.jp/bis/{year}/stats/{page}.html"
        try:
            r = get(url)
            r.encoding = "utf-8"
            res[key] = npb_standings_from_html(r.text)
            log(f"NPB {key}: {len(res[key])}팀")
        except Exception as e:
            log(f"NPB {key} 실패: {e}")
            NR.fail(f"NPB {'센트럴' if key == 'central' else '퍼시픽'} 순위", e)
        res[key + "_src"] = url
    return res


# ---------------------------------------------------------------- MLB
def fetch_mlb(year: int, now: dt.datetime) -> dict:
    res = {"year": year, "divisions": [], "games": [], "game_date": "", "teams": {}}
    base = "https://statsapi.mlb.com/api/v1"
    try:
        t = get(f"{base}/teams", params={"sportId": 1, "season": year}).json()
        for tm in t.get("teams", []):
            res["teams"][tm["id"]] = {"city": tm.get("locationName", ""), "venue": (tm.get("venue") or {}).get("name", ""),
                                      "abbr": tm.get("abbreviation", "")}
    except Exception as e:
        log(f"MLB 팀 정보 실패: {e}")
        NR.fail("MLB 팀 정보", e)
    try:
        s = get(f"{base}/standings", params={"leagueId": "103,104", "season": year, "standingsTypes": "regularSeason"}).json()
        divs = {}
        for rec in s.get("records", []):
            did = (rec.get("division") or {}).get("id")
            rows = []
            for tr in rec.get("teamRecords", []):
                tid = tr["team"]["id"]
                rows.append({"rank": tr.get("divisionRank", ""), "id": tid, "team": B.MLB_KO.get(tid, tr["team"].get("name", "")),
                             "w": tr.get("wins", ""), "l": tr.get("losses", ""), "pct": tr.get("winningPercentage", ""),
                             "gb": tr.get("gamesBack", ""), "streak": (tr.get("streak") or {}).get("streakCode", "")})
            rows.sort(key=lambda r: int(r["rank"] or 99))
            divs[did] = rows
        res["divisions"] = [{"name": B.MLB_DIV.get(k, str(k)), "rows": divs[k]} for k in B.MLB_DIV_ORDER if k in divs]
        log(f"MLB 순위: {len(res['divisions'])}개 지구")
    except Exception as e:
        log(f"MLB 순위 실패: {e}")
        NR.fail("MLB 순위", e)
    # 어제(미국 기준) 경기 결과 — 시즌 중에만 있음
    us_day = (now - dt.timedelta(hours=14)).date() - dt.timedelta(days=1)
    for day in (us_day + dt.timedelta(days=1), us_day):
        try:
            sch = get(f"{base}/schedule", params={"sportId": 1, "date": day.isoformat()}).json()
            games = []
            for dd in sch.get("dates", []):
                for g in dd.get("games", []):
                    a, h = g["teams"]["away"], g["teams"]["home"]
                    games.append({"away": B.MLB_KO.get(a["team"]["id"], a["team"]["name"]), "home": B.MLB_KO.get(h["team"]["id"], h["team"]["name"]),
                                  "as": a.get("score", ""), "hs": h.get("score", ""), "state": g.get("status", {}).get("detailedState", ""),
                                  "type": g.get("gameType", "")})
            done = [g for g in games if g["state"] in ("Final", "Game Over", "Completed Early")]
            if done:
                res["games"], res["game_date"] = done, day.isoformat()
                break
        except Exception as e:
            log(f"MLB 일정 실패: {e}")
            NR.fail("MLB 경기 결과", e)
            break
    log(f"MLB 경기 결과: {len(res['games'])}경기 ({res['game_date'] or '없음'})")
    return res


# ---------------------------------------------------------------- 계약 현황 (MLB 거래 기록)
TX_KO = {"SFA": "FA 계약", "SGN": "계약", "TR": "트레이드", "DFA": "FA 선언", "DES": "양도 지명(DFA)", "REL": "방출",
         "CLW": "웨이버 영입", "OUT": "마이너 이관", "OPT": "마이너 강등", "CU": "콜업", "SE": "선발", "RTN": "복귀",
         "PUR": "구매", "ASG": "배정", "SC": "상태 변경", "RET": "은퇴", "NUM": "등번호", "DEI": "부상자 명단"}


def fetch_mlb_moves(now: dt.datetime) -> dict:
    """최근 거래 기록 → ① 한국 출생(또는 KOREAN_EXTRA) 선수 이동 ② 메이저 계약 FA 영입"""
    base = "https://statsapi.mlb.com/api/v1"
    res = {"korean": [], "signings": [], "days": B.MLB_TX_DAYS, "sign_days": B.MLB_SIGN_DAYS}
    try:
        start = (now - dt.timedelta(days=B.MLB_TX_DAYS)).date().isoformat()
        tx = get(f"{base}/transactions", params={"startDate": start, "endDate": now.date().isoformat(), "sportId": 1}).json()
        tx = tx.get("transactions", [])
    except Exception as e:
        log(f"MLB 거래 기록 실패: {e}")
        NR.fail("MLB 거래 기록", e)
        return res
    ids = sorted({t["person"]["id"] for t in tx if t.get("person", {}).get("id")})
    country = {}
    for i in range(0, len(ids), 150):
        try:
            pp = get(f"{base}/people", params={"personIds": ",".join(map(str, ids[i:i + 150])),
                                               "fields": "people,id,birthCountry"}).json()
            country.update({p["id"]: p.get("birthCountry", "") for p in pp.get("people", [])})
        except Exception as e:  # noqa: BLE001
            log(f"MLB 선수 정보 실패: {e}")
            NR.fail("MLB 선수 출생국", e)
            break

    def row(t):
        tt, ft = t.get("toTeam") or {}, t.get("fromTeam") or {}
        return {"date": t.get("date", "")[:10], "name": t["person"].get("fullName", ""), "code": t.get("typeCode", ""),
                "type": TX_KO.get(t.get("typeCode", ""), t.get("typeDesc", "")), "to": B.MLB_KO.get(tt.get("id"), tt.get("name", "")),
                "from": B.MLB_KO.get(ft.get("id"), ft.get("name", "")), "desc": t.get("description", "")}
    kor = [row(t) for t in tx if t.get("person") and (country.get(t["person"]["id"]) in ("South Korea", "Korea", "Republic of Korea")
                                                       or t["person"].get("fullName") in B.KOREAN_EXTRA)]
    res["korean"] = sorted(kor, key=lambda r: r["date"], reverse=True)[:30]
    cut = (now - dt.timedelta(days=B.MLB_SIGN_DAYS)).date().isoformat()
    sg = [row(t) for t in tx if t.get("typeCode") == "SFA" and t.get("date", "") >= cut
          and "minor league" not in t.get("description", "").lower() and t.get("person")]
    res["signings"] = sorted(sg, key=lambda r: r["date"], reverse=True)[:25]
    log(f"MLB 거래: 전체 {len(tx)}건 · 한국 선수 {len(res['korean'])}건 · 메이저 FA 영입 {len(res['signings'])}건")
    return res


# ---------------------------------------------------------------- 계약 현황 (KBO: 기사 제목에서)
_AMT = re.compile(r"(\d+\s*\+\s*\d+|\d+)\s*년[^\d억]{0,12}?(\d+(?:\.\d+)?)\s*억|총액\s*(?:최대\s*)?(\d+(?:\.\d+)?)\s*억|(\d+(?:\.\d+)?)\s*만\s*달러")
_DEAL_KIND = [("트레이드", "트레이드"), ("비FA", "비FA 다년"), ("다년", "다년계약"), ("재계약", "재계약"), ("FA", "FA"),
              ("외국인", "외국인"), ("아시아쿼터", "아시아쿼터"), ("연봉", "연봉")]
_TEAM_KEYS = {k: k for k in B.KBO_TEAMS} | {v[0].split()[1] if len(v[0].split()) > 1 else k: k for k, v in B.KBO_TEAMS.items()}


def parse_deal(title: str) -> dict | None:
    teams = sorted({k for name, k in _TEAM_KEYS.items() if re.search(r"(?<![A-Za-z가-힣])" + re.escape(name), title)})
    m = _AMT.search(title)
    kind = next((lab for kw, lab in _DEAL_KIND if kw in title), "")
    if "삼성" in teams and "삼성전자" in title:
        teams.remove("삼성")
    if not teams or not (m or kind == "트레이드"):
        return None
    amt = re.sub(r"\s+", " ", m.group(0)).strip() if m else ""
    return {"teams": teams, "amount": amt, "kind": kind or "계약"}


def kbo_deals(prev: dict, items: list[dict], now: dt.datetime) -> dict:
    deals = {d["key"]: d for d in prev.get("deals", [])}
    for it in items:
        p = parse_deal(it["title"])
        if not p:
            continue
        key = "|".join(p["teams"]) + "|" + (p["amount"] or re.sub(r"\W", "", it["title"])[:16])
        if key in deals:
            continue
        deals[key] = {**p, "key": key, "title": it["title"], "link": it["link"], "source": it["source"],
                      "tier": it.get("tier") or O.tier(it["source"]) or "other", "date": (it["ts"] or now.isoformat())[:10]}
    for d in deals.values():      # 등급 표시 전에 쌓인 기록은 매체 이름으로 등급을 매김(목록에 없으면 기타)
        d.setdefault("tier", O.tier(d.get("source", "")) or "other")
    cut = (now - dt.timedelta(days=B.KBO_DEAL_KEEP_D)).date().isoformat()
    keep = sorted((d for d in deals.values() if d["date"] >= cut), key=lambda d: d["date"], reverse=True)
    return {"deals": keep}


# ---------------------------------------------------------------- 순위 기록 (시즌 중 매일 쌓기)
def record_ranks(prev: dict, kbo: dict, npb: dict, now: dt.datetime, year: int) -> dict:
    """경기 수가 바뀐 날만 기록 → 비시즌에는 늘지 않음. {리그: [{date, rows:[[팀, 순위, 게임차]]}]}"""
    out = {k: list(v) for k, v in prev.items()}
    for lg, rows in (("kbo", kbo.get("rows", [])), ("npb_c", npb.get("central", [])), ("npb_p", npb.get("pacific", []))):
        if not rows:
            continue
        games = sum(int(re.sub(r"\D", "", str(r.get("w", 0))) or 0) + int(re.sub(r"\D", "", str(r.get("l", 0))) or 0) for r in rows)
        hist = [h for h in out.get(lg, []) if h.get("year") == year]
        if hist and hist[-1].get("games") == games:
            continue
        snap = {"date": (kbo.get("date") if lg == "kbo" and kbo.get("date") else now.date().isoformat()), "year": year,
                "games": games, "rows": [[r["team"], int(re.sub(r"\D", "", str(r["rank"])) or 0), r.get("gb", "")] for r in rows]}
        out[lg] = (out.get(lg, []) + [snap])[-400:]
    return out


def rank_view(ranks: dict, year: int) -> dict:
    v = {}
    for lg in ("kbo", "npb_c", "npb_p"):
        hist = [h for h in ranks.get(lg, []) if h.get("year") == year][-60:]
        v[lg] = [{"date": h["date"], "rows": h["rows"]} for h in hist]
    return v


# ---------------------------------------------------------------- 뉴스
def fetch_news(label: str, q: str, limit: int = 10, lang: str = "ko", days: int = 2, known_only: bool = True) -> list[dict]:
    """구글 뉴스 검색. known_only=True 면 허용 매체(outlets.py)만, False 면 모두 싣고 목록 밖은 등급 'other'(기타)."""
    if requests is None:
        return []
    loc = {"ko": "hl=ko&gl=KR&ceid=KR:ko", "ja": "hl=ja&gl=JP&ceid=JP:ja"}[lang]
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:{days}d") + "&" + loc
    try:
        root = ET.fromstring(get(url).content)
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
        key = re.sub(r"\W", "", title)[:28]
        if not title or key in seen:
            continue
        tier = O.tier(src, src_url)
        if known_only:
            O.note(bool(tier), src)
            if not tier:
                continue
        seen.add(key)
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
        except Exception:
            pub = None
        out.append({"title": title, "link": it.findtext("link") or "", "source": src, "src_url": src_url, "tier": tier or "other",
                    "date": pub.strftime("%m/%d %H:%M") if pub else "", "ts": pub.isoformat() if pub else ""})
    out.sort(key=lambda n: n["ts"], reverse=True)
    out = out[:limit]
    log(f"뉴스 · {label}: {len(out)}건")
    return out


def headlines(news: dict, n_per=2, total=10) -> list[dict]:
    """섹션마다 최신 기사 몇 건씩 모아 중복 없이 헤드라인을 만든다."""
    out, seen = [], set()
    for key, label, _ in B.NEWS_QUERIES:
        label = AMATEUR_LABEL if key == "amateur" else label
        for it in news.get(key, [])[:n_per]:
            k = re.sub(r"\W", "", it["title"])[:20]
            if k not in seen:
                seen.add(k); out.append({**it, "tag": label})
    return out[:total]


# ---------------------------------------------------------------- 데모
def demo_data(year: int):
    kbo = {"date": f"{year}-10-01", "src": "#", "rows": [
        {"rank": str(i + 1), "team": t, "g": "144", "w": str(85 - i * 4), "l": str(56 + i * 4), "t": "3",
         "pct": f"{(85 - i * 4) / 141:.3f}", "gb": "0" if i == 0 else f"{i * 4.0}", "l10": "6승0무4패", "streak": "1승"}
        for i, t in enumerate(B.KBO_TEAMS)]}
    npb = {"year": year, "central_src": "#", "pacific_src": "#"}
    for key, lg in (("central", "센트럴"), ("pacific", "퍼시픽")):
        teams = [k for k, v in B.NPB_TEAMS.items() if v[1] == lg]
        npb[key] = [{"rank": str(i + 1), "team": t, "g": "143", "w": str(80 - i * 5), "l": str(60 + i * 5), "t": "3",
                     "pct": f".{571 - i * 35}", "gb": "-" if i == 0 else f"{i * 5.0}"} for i, t in enumerate(teams)]
    ids = list(B.MLB_KO)
    mlb = {"year": year, "game_date": "", "games": [], "teams": {i: {"city": "City", "venue": "Ballpark", "abbr": "ABC"} for i in ids},
           "divisions": [{"name": B.MLB_DIV[k], "rows": [{"rank": str(j + 1), "id": ids[(n * 5 + j) % 30], "team": B.MLB_KO[ids[(n * 5 + j) % 30]],
                                                           "w": 95 - j * 6, "l": 67 + j * 6, "pct": f".{586 - j * 37}", "gb": "-" if j == 0 else str(j * 6.0),
                                                           "streak": "W1"} for j in range(5)]} for n, k in enumerate(B.MLB_DIV_ORDER)]}
    news = {k: [{"title": f"[데모] {lab} 가상 헤드라인 {i + 1}", "link": "#", "source": "데모", "date": "11/13 06:00", "ts": "",
                 "tier": "other" if k in OPEN_SECTIONS and i else ("major", "trade")[i % 2]}
                for i in range(4)] for k, lab, _ in B.NEWS_QUERIES}
    news["npb_ja"] = [{"title": f"[デモ] プロ野球 見出し {i + 1}", "link": "#", "source": "デモ", "date": "", "ts": ""} for i in range(3)]
    return kbo, npb, mlb, news


def demo_moves(now, kbo, npb, year):
    day = lambda k: (now - dt.timedelta(days=k)).date().isoformat()
    moves = {"days": B.MLB_TX_DAYS, "sign_days": B.MLB_SIGN_DAYS,
             "korean": [{"date": day(3), "name": "[데모] Ha-Seong Kim", "code": "SFA", "type": "FA 계약", "to": "디트로이트 타이거스", "from": "",
                         "desc": "Detroit Tigers signed free agent SS Ha-Seong Kim."},
                        {"date": day(12), "name": "[데모] Jung Hoo Lee", "code": "SC", "type": "상태 변경", "to": "샌프란시스코 자이언츠", "from": "", "desc": "demo"}],
             "signings": [{"date": day(k), "name": f"[데모] Player {k}", "code": "SFA", "type": "FA 계약", "to": B.MLB_KO[list(B.MLB_KO)[k]],
                           "from": "", "desc": "signed free agent."} for k in range(5)]}
    t = [f"[데모] LG, FA 내야수와 4년 총액 80억 원 계약", "[데모] 한화-KT 1대1 트레이드 단행", "[데모] KIA, 외국인 투수와 총액 100만 달러 계약"]
    deals = kbo_deals({}, [{"title": x, "link": "#", "source": "데모", "ts": day(i)} for i, x in enumerate(t)], now)
    ranks = {}
    import random
    rnd = random.Random(1)
    order = [r["team"] for r in kbo["rows"]]
    for k in range(20):   # 가상 시즌 20일치
        if k:
            i = rnd.randrange(len(order) - 1); order[i], order[i + 1] = order[i + 1], order[i]
        rows = [{"team": tm, "rank": str(j + 1), "w": str(k * 3 + 10 - j), "l": str(k * 3 + j), "gb": str(j * 1.5)} for j, tm in enumerate(order)]
        ranks = record_ranks(ranks, {"rows": rows, "date": (dt.date(year, 4, 1) + dt.timedelta(days=k)).isoformat()}, {}, now, year)
    return moves, deals, ranks


# ---------------------------------------------------------------- 데이터 조립
def build_data(kbo, npb, mlb, news, now, year, moves=None, deals=None, ranks=None) -> dict:
    kbo_rows = [{**r, "name": B.KBO_TEAMS[r["team"]][0], "city": B.KBO_TEAMS[r["team"]][1], "park": B.KBO_TEAMS[r["team"]][2]}
                for r in kbo["rows"]]
    kbo_info = [{"short": k, "name": v[0], "city": v[1], "park": v[2]} for k, v in B.KBO_TEAMS.items()]
    npb_out = {}
    for key in ("central", "pacific"):
        npb_out[key] = [{**r, "name": B.NPB_TEAMS[r["team"]][0]} for r in npb.get(key, [])]
    npb_info = [{"ja": k, "name": v[0], "league": v[1], "city": v[2], "park": v[3]} for k, v in B.NPB_TEAMS.items()]
    mlb_info = []
    for dv in mlb["divisions"]:
        for r in dv["rows"]:
            t = mlb["teams"].get(r["id"], {})
            r["city"], r["venue"] = t.get("city", ""), t.get("venue", "")
            mlb_info.append({"div": dv["name"], "name": r["team"], "city": r["city"], "venue": r["venue"]})
    sections = {k: {"label": AMATEUR_LABEL if k == "amateur" else lab, "items": news.get(k, []), "days": B.NEWS_DAYS.get(k, 2)}
                for k, lab, _ in B.NEWS_QUERIES if k != "amateur2"}
    # 비시즌(2026-12): 순위표·경기 결과가 더 바뀌지 않으면 접어서 각 리그 구역 맨 아래로. 개막해 순위 날짜가 다시 움직이면 자동으로 돌아옴
    try:
        kbo_off = (now.date() - dt.date.fromisoformat(kbo.get("date", ""))).days > 14
    except ValueError:
        kbo_off = now.month in (11, 12, 1, 2)
    off = {"kbo": kbo_off, "npb": kbo_off, "mlb": not mlb["games"] and now.month in (11, 12, 1, 2)}
    return {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "today": now.strftime("%Y-%m-%d"), "updated": B.UPDATED, "year": year,
        "headlines": headlines(news), "news": sections, "npb_ja": news.get("npb_ja", []),
        "kbo": {"date": kbo.get("date", ""), "src": kbo.get("src", ""), "rows": kbo_rows, "info": kbo_info},
        "npb": {"central": npb_out["central"], "pacific": npb_out["pacific"], "info": npb_info,
                "src_c": npb.get("central_src", ""), "src_p": npb.get("pacific_src", "")},
        "mlb": {"divisions": mlb["divisions"], "games": mlb["games"], "game_date": mlb["game_date"], "info": mlb_info},
        "moves": moves or {"korean": [], "signings": [], "days": B.MLB_TX_DAYS, "sign_days": B.MLB_SIGN_DAYS},
        "deals": (deals or {}).get("deals", [])[:40], "deal_days": B.KBO_DEAL_KEEP_D,
        "ranks": rank_view(ranks or {}, year),
        "off": off,
        "names": {"kbo": {k: v[0].split()[0] for k, v in B.KBO_TEAMS.items()}, "npb": {k: v[0] for k, v in B.NPB_TEAMS.items()}},
    }


# ---------------------------------------------------------------- HTML
HTML = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>야구 인사이트 · __DATE__</title>
<style>
:root{--surface-0:#f4f3f0;--surface-1:#fcfcfb;--border:#e3e2dd;--text-primary:#0b0b0b;--text-secondary:#52514e;--text-muted:#85847f;
 --accent:#2a78d6;--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--hl:#eaf2fc}
@media (prefers-color-scheme: dark){:root{--surface-0:#121211;--surface-1:#1a1a19;--border:#2e2e2b;--text-primary:#f0efec;--text-secondary:#c3c2b7;
 --text-muted:#8d8c84;--accent:#3987e5;--s1:#3987e5;--s2:#d95926;--s3:#199e70;--hl:#18243a}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface-0);color:var(--text-primary);line-height:1.6;font-size:15px;
 font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR","Malgun Gothic",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:24px;margin:0 0 4px}.meta{color:var(--text-secondary);font-size:13px}.meta a{color:var(--text-secondary)}
nav{position:sticky;top:0;z-index:5;background:var(--surface-0);padding:10px 0;margin:8px 0 6px;display:flex;gap:6px;overflow-x:auto;border-bottom:1px solid var(--border)}
nav a{white-space:nowrap;text-decoration:none;color:var(--text-secondary);font-size:13px;padding:6px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface-1)}
section{margin-top:28px} h2{font-size:19px;margin:0 0 12px} h2 .num{color:var(--accent);margin-right:6px} h3{font-size:16px;margin:0 0 8px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:14px;padding:16px}
.grid{display:grid;gap:14px;align-items:start}.g2{grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr))}
.g3{grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th,td{padding:6px 7px;border-bottom:1px solid var(--border);text-align:right;white-space:nowrap}
th{color:var(--text-secondary);font-weight:600;font-size:12.5px}
th.l,td.l{text-align:left}td.wrap{white-space:normal}
tr.top td{background:var(--hl)}
.tbl{overflow-x:auto}
.news li{padding:6px 0;border-bottom:1px solid var(--border);list-style:none}.news{margin:0;padding:0}
.news a{color:var(--text-primary);text-decoration:none}.news a:hover{text-decoration:underline}
.src{color:var(--text-muted);font-size:12px;margin-left:6px;white-space:nowrap}
.tag{display:inline-block;font-size:11.5px;padding:0 8px;border-radius:999px;border:1px solid var(--border);color:var(--text-secondary);margin-right:6px}
.muted{color:var(--text-muted);font-size:12.5px}.note{font-size:12.5px;color:var(--text-secondary);margin:8px 0 0}
details summary{cursor:pointer;color:var(--text-secondary);font-size:13.5px;margin-top:10px}
/* 칸 크기 통일(2026-12): 나란히 놓인 칸은 같은 높이, 목록은 정해진 높이까지만 보이고 넘치면 목록 안에서 스크롤 */
.grid.eq{align-items:stretch}
.fixh{max-height:340px;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}
.fixh th{position:sticky;top:0;z-index:1;background:var(--surface-1)}
.fixnote{font-size:12px;color:var(--text-muted);text-align:center;padding-top:6px}
details.fold{margin-top:14px}details.fold>summary{margin:0;padding:12px 16px;background:var(--surface-1);border:1px solid var(--border);border-radius:14px;font-weight:600;font-size:14px}
details.fold[open]>summary{margin-bottom:14px}details.fold>summary .muted{font-weight:400;margin-left:6px}
footer{margin-top:40px;color:var(--text-muted);font-size:12px}footer a{color:var(--text-muted)}
td.gbc{min-width:92px}.gbb{display:inline-block;width:52px;height:8px;border-radius:4px;background:color-mix(in srgb,var(--text-muted) 18%,transparent);vertical-align:middle;margin-right:6px;overflow:hidden;direction:rtl}
.gbb i{display:block;height:100%;background:var(--s2);opacity:.75;border-radius:4px}
.bump{overflow-x:auto}.bump svg{display:block;width:100%;min-width:420px;height:auto}
.mv td{white-space:normal;vertical-align:top}.mv td.d{white-space:nowrap;color:var(--text-muted);font-variant-numeric:tabular-nums}
.mv .ty{display:inline-block;font-size:11.5px;font-weight:700;padding:0 7px;border-radius:999px;background:var(--hl);color:var(--accent);white-space:nowrap}
.mv .ty.tr{color:var(--s2);background:color-mix(in srgb,var(--s2) 14%,transparent)}
.mv .desc{font-size:12px;color:var(--text-muted)}
.amt{font-weight:700;color:var(--s2);white-space:nowrap}
</style></head><body><div class="wrap">
<header><h1>야구 인사이트</h1>
<div class="meta">생성 __GENERATED__ · 매일 갱신 · <a href="latest.pdf">PDF</a> · <a href="archive/">지난 리포트</a></div></header>
__DEMO__
<nav><a href="#s1">① 헤드라인</a><a href="#s2">② KBO</a><a href="#s3">③ MLB</a><a href="#s4">④ NPB</a><a href="#s5">⑤ 사회인야구</a></nav>

<section id="s1"><h2><span class="num">①</span>오늘의 헤드라인</h2><div class="card"><ul class="news" id="hl"></ul></div></section>

<section id="s2"><h2><span class="num">②</span>KBO 리그</h2>
 <div class="grid g2 eq" id="kbo-stand">
  <div class="card tbl"><h3>순위 <span class="muted" id="kbo-date"></span></h3><table id="kbo-tbl"></table>
   <details><summary>구단 정보 (연고지·홈구장)</summary><table id="kbo-info"></table></details></div>
  <div class="card"><h3>순위 변화 <span class="muted" id="bump-note"></span></h3><div class="bump" id="bump"></div></div>
 </div>
 <div class="grid g2 eq" style="margin-top:14px"><div class="card" id="n-kbo"></div><div class="card" id="n-kbo_move"></div></div>
 <div class="card tbl" style="margin-top:14px"><h3>스토브리그 계약 현황 <span class="muted" id="deal-note"></span></h3><table class="mv" id="deals"></table>
  <p class="note">공식 계약 자료가 없어 기사 제목에서 '○년 총액 ○억' 같은 계약 내용이 있는 기사만 모았습니다. 같은 팀·같은 금액은 한 번만 표시합니다. 정확한 조건은 원문을 확인하세요.</p></div>
</section>

<section id="s3"><h2><span class="num">③</span>MLB</h2>
 <div class="grid g2 eq">
  <div class="card" id="n-korean_mlb"></div><div class="card" id="n-mlb"></div>
 </div>
 <div class="grid g2 eq" style="margin-top:14px">
  <div class="card tbl"><h3>코리안리거 이동 <span class="muted" id="kor-note"></span></h3><div class="fixh"><table class="mv" id="kor"></table></div></div>
  <div class="card tbl"><h3>MLB FA 영입 <span class="muted" id="sign-note"></span></h3><div class="fixh"><table class="mv" id="sign"></table></div></div>
 </div>
 <div id="mlb-stand">
 <div class="card" style="margin-top:14px" id="mlb-games"></div>
 <h3 style="margin:18px 0 8px">지구별 순위 <span class="muted" id="mlb-year"></span></h3>
 <div class="grid g3 eq" id="mlb-div"></div>
 </div>
</section>

<section id="s4"><h2><span class="num">④</span>NPB (일본프로야구)</h2>
 <div id="npb-stand">
 <div class="grid g2 eq">
  <div class="card tbl"><h3>센트럴 리그 <span class="muted" id="npb-year"></span></h3><table id="npb-c"></table></div>
  <div class="card tbl"><h3>퍼시픽 리그</h3><table id="npb-p"></table></div>
 </div>
 <div class="card tbl" style="margin-top:14px"><details><summary>구단 정보 (리그·연고지·홈구장)</summary><table id="npb-info"></table></details></div>
 </div>
 <div class="grid g2 eq" style="margin-top:14px" id="npb-news"><div class="card" id="n-npb"></div>
  <div class="card"><h3>일본 현지 헤드라인 <span class="muted">일본어 원문</span></h3><ul class="news fixh" id="npb-ja"></ul></div></div>
</section>

<section id="s5"><h2><span class="num">⑤</span>사회인야구</h2>
 <div class="card" id="n-amateur"></div>
</section>

<footer>출처: KBO 기록실(koreabaseball.com) · MLB Stats API(순위·경기·거래 기록) · NPB 공식(npb.jp) · 뉴스: Google News(허용 매체만, 사회인야구 칸은 예외), KBS·MBC·SBS·JTBC·YTN, 조선·중앙·동아·한겨레·경향, OSEN·스포츠서울·스포티비뉴스·엑스포츠뉴스·마이데일리·일간스포츠·연합뉴스, MLB.com·MLB Trade Rumors·ESPN, 닛칸·스포니치·스포츠호치. 기사 본문은 싣지 않고 제목과 원문 링크만 제공합니다.
 비시즌에는 마지막 정규시즌 최종 순위를 보여 줍니다. · baseball_insight.py</footer>
</div>
<script>
const D=__DATA__;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const li=n=>`<li>${n.tag?`<span class="tag">${esc(n.tag)}</span>`:''}<a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><span class="src">${tierB(n)}${esc(n.source)} ${esc(n.date)}</span></li>`;
const none='<p class="muted">가져오지 못했습니다(사이트 응답 없음 또는 비시즌). 출처 링크에서 직접 확인하세요.</p>';
const FAILS=D.fails||[];const failed=l=>FAILS.includes(l);
const nodata='<p class="muted"><b>데이터 없음</b> — 다시 시도했지만 가져오지 못했습니다. 다음 실행 때 다시 받아 옵니다.</p>';
const gbNum=v=>{const x=parseFloat(String(v).replace(/[^\d.]/g,''));return isNaN(x)?0:x};
const gbCell=(v,rows)=>{const mx=Math.max(1,...rows.map(r=>gbNum(r.gb))), x=gbNum(v);
 return `<td class="gbc"><span class="gbb" title="1위와 ${x}경기 차"><i style="width:${(100*x/mx).toFixed(0)}%"></i></span>${esc(v)}</td>`};
document.getElementById('hl').innerHTML=D.headlines.map(li).join('')||'<li class="muted">최근 2일 기사가 없습니다.</li>';
const HL=new Set(D.headlines.map(h=>h.link));   // 헤드라인에 실린 기사는 아래 칸에서 다시 보여 주지 않음
for(const [k,s] of Object.entries(D.news)){const el=document.getElementById('n-'+k);if(!el)continue;
 const its=s.items.filter(n=>!HL.has(n.link)), up=s.items.length-its.length;
 el.innerHTML=`<h3>${esc(s.label)} <span class="muted">${its.length}건${up?` · 헤드라인에 ${up}건 더`:''}</span></h3>`+(its.length?`<ul class="news fixh">${its.map(li).join('')}</ul>`:up?'<p class="muted">위 헤드라인에 실린 기사가 전부입니다.</p>':failed('뉴스·'+s.label)?nodata:`<p class="muted">최근 ${s.days}일 기사가 없습니다.</p>`);}
// KBO
const K=D.kbo;
document.getElementById('kbo-date').textContent=K.date?`(${K.date} 기준)`:'';
document.getElementById('kbo-tbl').outerHTML=K.rows.length?`<table><tr><th>순위</th><th class="l">팀</th><th>경기</th><th>승</th><th>패</th><th>무</th><th>승률</th><th>게임차</th><th>최근10</th><th>연속</th></tr>`+
 K.rows.map((r,i)=>`<tr class="${i<5?'top':''}"><td>${esc(r.rank)}</td><td class="l"><b>${esc(r.name)}</b></td><td>${esc(r.g)}</td><td>${esc(r.w)}</td><td>${esc(r.l)}</td><td>${esc(r.t)}</td><td>${esc(r.pct)}</td>${gbCell(r.gb,K.rows)}<td>${esc(r.l10)}</td><td>${esc(r.streak)}</td></tr>`).join('')+
 `</table><p class="note">음영: 5위까지(포스트시즌 진출권). 시즌이 끝나면 KBO 기록실은 포스트시즌 결과를 반영한 최종 순위를 보여 주며, 게임차는 정규시즌 기준입니다 · <a href="${esc(K.src)}" target="_blank" rel="noopener">KBO 기록실</a></p>`:none;
document.getElementById('kbo-info').innerHTML='<tr><th class="l">구단</th><th class="l">연고지</th><th class="l">홈구장</th></tr>'+K.info.map(t=>`<tr><td class="l">${esc(t.name)}</td><td class="l">${esc(t.city)}</td><td class="l">${esc(t.park)}</td></tr>`).join('');
// 순위 변화 (범프 차트)
(function(){
 const H=(D.ranks||{}).kbo||[], el=document.getElementById('bump');
 if(H.length<3){el.innerHTML='<p class="muted">정규시즌이 시작되면 매일 순위를 쌓아 선으로 그립니다(경기 수가 바뀐 날만 기록). 지금은 기록 '+H.length+'일치.</p>';return;}
 const teams=H.at(-1).rows.map(r=>r[0]), n=teams.length, W=600, Hh=40+n*36, L=16, R=96, T=16;   // 순위표 옆 반쪽 칸에 맞춘 비율
 const X=i=>L+i*(W-L-R)/Math.max(1,H.length-1), Y=k=>T+(k-1)*((Hh-T-24)/Math.max(1,n-1));
 const pal=['#2a78d6','#eb6834','#1baf7a','#eda100','#e87ba4','#6250d6','#4fb6c9','#a0522d','#8a8a85','#c43d3d'];
 let g='';
 for(let k=1;k<=n;k++)g+=`<text x="${L-6}" y="${Y(k)+4}" text-anchor="end" font-size="10" fill="currentColor" opacity=".5">${k}</text>`;
 const step=Math.ceil(H.length/8);
 H.forEach((h,i)=>{if((i%step===0&&H.length-1-i>=step/2)||i===H.length-1)g+=`<text x="${X(i)}" y="${Hh-4}" text-anchor="middle" font-size="10" fill="currentColor" opacity=".55">${h.date.slice(5).replace('-','/')}</text>`;});
 teams.forEach((tm,ti)=>{const pts=H.map((h,i)=>{const r=h.rows.find(x=>x[0]===tm);return r?[X(i),Y(r[1])]:null}).filter(Boolean);
  const c=pal[ti%pal.length], last=pts.at(-1);
  g+=`<polyline points="${pts.map(p=>p.join(',')).join(' ')}" fill="none" stroke="${c}" stroke-width="2.5" stroke-linejoin="round" opacity=".9"/>`+
   `<circle cx="${last[0]}" cy="${last[1]}" r="3.5" fill="${c}"/><text x="${last[0]+8}" y="${last[1]+4}" font-size="12" font-weight="700" fill="${c}">${esc((D.names.kbo||{})[tm]||tm)}</text>`;});
 el.innerHTML=`<svg viewBox="0 0 ${W} ${Hh}" role="img" aria-label="KBO 순위 변화" style="color:inherit">${g}</svg>`;
 document.getElementById('bump-note').textContent=`${H[0].date} ~ ${H.at(-1).date} · ${H.length}일치`;
})();
// 계약 현황
const DL=D.deals||[];
document.getElementById('deal-note').textContent=`(최근 ${D.deal_days}일 기사 누적 · ${DL.length}건)`;
document.getElementById('deals').innerHTML=DL.length?'<tr><th class="l">날짜</th><th class="l">구단</th><th class="l">구분</th><th class="l">계약</th><th class="l">기사</th></tr>'+
 DL.map(x=>`<tr><td class="l d">${esc(x.date.slice(5).replace('-','/'))}</td><td class="l"><b>${esc(x.teams.join('·'))}</b></td><td class="l"><span class="ty${x.kind==='트레이드'?' tr':''}">${esc(x.kind)}</span></td>
 <td class="l"><span class="amt">${esc(x.amount||'-')}</span></td><td class="l"><a href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="src">${tierB(x)}${esc(x.source)}</span></td></tr>`).join('')
 :`<tr><td class="l muted">${failed('뉴스·KBO 계약')?'기사를 가져오지 못했습니다.':'아직 모인 계약 기사가 없습니다. 매일 쌓입니다.'}</td></tr>`;
const MV=D.moves||{}, mvT=(rows,empty)=>rows.length?'<tr><th class="l">날짜</th><th class="l">선수</th><th class="l">내용</th></tr>'+
 rows.map(x=>`<tr><td class="l d">${esc(x.date.slice(5).replace('-','/'))}</td><td class="l"><b>${esc(x.name)}</b></td>
 <td class="l"><span class="ty${x.code==='TR'?' tr':''}">${esc(x.type)}</span> ${esc(x.to)}${x.from?` ← ${esc(x.from)}`:''}<div class="desc">${esc(x.desc)}</div></td></tr>`).join('')
 :`<tr><td class="l muted">${failed('MLB 거래 기록')?'거래 기록을 가져오지 못했습니다.':empty}</td></tr>`;
document.getElementById('kor-note').textContent=`(최근 ${MV.days||30}일 · 한국 출생 선수 자동 선별)`;
document.getElementById('kor').innerHTML=mvT(MV.korean||[],'최근 이동 기록이 없습니다.');
document.getElementById('sign-note').textContent=`(최근 ${MV.sign_days||7}일 · 메이저 계약만)`;
document.getElementById('sign').innerHTML=mvT(MV.signings||[],'최근 메이저 계약 FA 영입이 없습니다.');
// MLB
const M=D.mlb;
document.getElementById('mlb-year').textContent=`(${D.year} 정규시즌)`;
document.getElementById('mlb-games').innerHTML=M.games.length?`<h3>최근 경기 결과 <span class="muted">${esc(M.game_date)} (미국 현지)</span></h3><div class="tbl"><table>`+
 M.games.map(g=>{const aw=+g.as>+g.hs;return `<tr><td class="l">${aw?'<b>':''}${esc(g.away)}${aw?'</b>':''}</td><td>${esc(g.as)} : ${esc(g.hs)}</td><td class="l">${aw?'':'<b>'}${esc(g.home)}${aw?'':'</b>'}</td></tr>`}).join('')+'</table></div>'
 :'<h3>최근 경기 결과</h3>'+(failed('MLB 경기 결과')?nodata:'<p class="muted">최근 이틀간 경기가 없습니다(비시즌 또는 휴식일).</p>');
document.getElementById('mlb-div').innerHTML=M.divisions.length?M.divisions.map(dv=>`<div class="card tbl"><h3>${esc(dv.name)}</h3><table><tr><th>#</th><th class="l">팀</th><th>승</th><th>패</th><th>승률</th><th>GB</th></tr>`+
 dv.rows.map(r=>`<tr class="${r.rank==1?'top':''}"><td>${esc(r.rank)}</td><td class="l wrap" title="${esc(r.city)} · ${esc(r.venue)}"><b>${esc(r.team)}</b><br><span class="muted">${esc(r.venue)}</span></td><td>${esc(r.w)}</td><td>${esc(r.l)}</td><td>${esc(r.pct)}</td><td>${esc(r.gb)}</td></tr>`).join('')+'</table></div>').join(''):`<div class="card">${none}</div>`;
// NPB
const N=D.npb;
document.getElementById('npb-year').textContent=`(${D.year} 정규시즌)`;
const npbT=(rows,src)=>rows.length?`<table><tr><th>순위</th><th class="l">팀</th><th>경기</th><th>승</th><th>패</th><th>무</th><th>승률</th><th>게임차</th></tr>`+
 rows.map((r,i)=>`<tr class="${i<3?'top':''}"><td>${esc(r.rank)}</td><td class="l"><b>${esc(r.name)}</b></td><td>${esc(r.g)}</td><td>${esc(r.w)}</td><td>${esc(r.l)}</td><td>${esc(r.t)}</td><td>${esc(r.pct)}</td>${gbCell(r.gb,rows)}</tr>`).join('')+
 `</table><p class="note">음영: 3위까지(클라이맥스 시리즈) · <a href="${esc(src)}" target="_blank" rel="noopener">NPB 공식</a></p>`:none;
document.getElementById('npb-c').outerHTML=npbT(N.central,N.src_c);
document.getElementById('npb-p').outerHTML=npbT(N.pacific,N.src_p);
document.getElementById('npb-info').innerHTML='<tr><th class="l">구단</th><th class="l">리그</th><th class="l">연고지</th><th class="l">홈구장</th></tr>'+N.info.map(t=>`<tr><td class="l">${esc(t.name)}</td><td class="l">${esc(t.league)}</td><td class="l">${esc(t.city)}</td><td class="l">${esc(t.park)}</td></tr>`).join('');
document.getElementById('npb-ja').innerHTML=D.npb_ja.map(li).join('')||(failed('뉴스·NPB 일본어')?'<li class="muted"><b>데이터 없음</b> — 가져오지 못했습니다.</li>':'<li class="muted">기사가 없습니다.</li>');
// 넘쳐서 스크롤되는 목록 아래에 안내 한 줄
function fixNotes(){document.querySelectorAll('.fixh').forEach(b=>{let n=b.nextElementSibling;if(!n||!n.classList.contains('fixnote')){n=document.createElement('div');n.className='fixnote';b.after(n);}
 const over=b.scrollHeight>b.clientHeight+2;n.hidden=!over;if(over)n.textContent='목록 안에서 스크롤하면 더 볼 수 있습니다';});}
fixNotes();addEventListener('resize',fixNotes);
// 비시즌: 바뀌지 않는 순위표·경기 결과는 접어서 그 리그 구역 맨 아래로 (개막하면 원래 자리로)
const OFF=D.off||{}, fold=(id,label)=>{const el=document.getElementById(id);if(!el)return;const d=document.createElement('details');d.className='fold';
 d.innerHTML=`<summary>${label} <span class="muted">비시즌이라 접어 둠 · 눌러서 펼치기</span></summary>`;el.closest('section').appendChild(d);d.appendChild(el);};
if(OFF.kbo)fold('kbo-stand',`${D.year} KBO 최종 순위·순위 변화`);
if(OFF.mlb){document.getElementById('mlb-games').style.display='none';fold('mlb-stand',`${D.year} MLB 지구별 최종 순위`);}
if(OFF.npb)fold('npb-stand',`${D.year} NPB 최종 순위·구단 정보`);
</script></body></html>
"""


def render_html(d: dict, demo: bool) -> str:
    banner = ('<div style="background:#fff4d6;color:#5a4300;border:1px solid #f0d27a;padding:10px 14px;border-radius:10px;'
              'margin:14px 0;font-size:14px"><b>데모 모드</b> — 순위·뉴스는 가상 데이터입니다.</div>') if demo else ""
    return (HTML.replace("__DATA__", json.dumps(d, ensure_ascii=False).replace("</", "<\\/")).replace("__DEMO__", banner)
            .replace("__DATE__", d["today"]).replace("__GENERATED__", html.escape(d["generated"])))


# ---------------------------------------------------------------- PDF
def render_pdf(d: dict, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.backends.backend_pdf import PdfPages

    have = {f.name for f in font_manager.fontManager.ttflist}
    for nm in ("Apple SD Gothic Neo", "AppleGothic", "Malgun Gothic", "Noto Sans CJK KR", "Noto Sans CJK JP", "NanumGothic"):
        if nm in have:
            plt.rcParams["font.family"] = nm
            break
    plt.rcParams.update({"axes.unicode_minus": False})
    TEXT, SUB, MUTED, S1 = "#0b0b0b", "#52514e", "#85847f", "#2a78d6"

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
            s.pdf, s.fig, s.y, s.pno, s.title = pdf, plt.figure(figsize=(8.27, 11.69)), 0.905, pno, title
            s.fig.text(0.06, 0.965, title, fontsize=15, fontweight="bold", color=TEXT, va="top")
            s.fig.text(0.06, 0.94, f"생성 {d['generated']} · 비시즌에는 마지막 정규시즌 최종 순위", fontsize=7.5, color=SUB, va="top")
            s.fig.text(0.94, 0.02, str(pno), fontsize=7, color=MUTED, ha="right")
            s.fig.text(0.06, 0.02, "daily_baseball-insight", fontsize=6.5, color=MUTED)

        def t(s, txt, size=8.5, color=TEXT, bold=False, ind=0.0, lh=0.0155, w=104, url=None):
            for part in wrap(txt, w):
                o = s.fig.text(0.06 + ind, s.y, part, fontsize=size, color=color, va="top", fontweight="bold" if bold else "normal")
                if url:
                    o.set_url(url)
                s.y -= lh

        def row(s, cells, xs, size=7.8, bold=False, color=TEXT):
            for c, (x, ha) in zip(cells, xs):
                s.fig.text(x, s.y, str(c), fontsize=size, color=color, ha=ha, va="top", fontweight="bold" if bold else "normal")
            s.y -= 0.0158

        def close(s):
            s.pdf.savefig(s.fig); plt.close(s.fig)

    def news_block(pg, title, items, n=6):
        pg.t("■ " + title, 9.5, S1, bold=True)
        for it in items[:n] or [{"title": "최근 기사 없음", "link": "", "source": "", "date": ""}]:
            pg.t(f"· {it['title']}  ({it['source']} {it['date']})", 7.8, ind=0.01, lh=0.0142, w=108, url=it["link"] or None)
        pg.y -= 0.006

    with PdfPages(path) as pdf:
        pg = Page(pdf, f"야구 인사이트 · {d['today']}", 1)
        if d.get("fails"):
            pg.t("※ 데이터 없음(3번 재시도 후 실패): " + ", ".join(d["fails"]), 8, "#a15c00", bold=True)
            pg.y -= 0.006
        pg.t("① 오늘의 헤드라인", 10.5, bold=True)
        for it in d["headlines"]:
            pg.t(f"[{it['tag']}] {it['title']}  ({it['source']} {it['date']})", 8, ind=0.01, lh=0.0148, w=106, url=it["link"] or None)
        pg.y -= 0.012
        pg.t(f"② KBO 순위 {('(' + d['kbo']['date'] + ' 기준)') if d['kbo']['date'] else ''}", 10.5, bold=True)
        xs = [(0.08, "right"), (0.1, "left"), (0.33, "right"), (0.39, "right"), (0.45, "right"), (0.5, "right"), (0.58, "right"), (0.66, "right"), (0.78, "right"), (0.87, "right")]
        if d["kbo"]["rows"]:
            pg.row(["순위", "팀", "경기", "승", "패", "무", "승률", "게임차", "최근10", "연속"], xs, bold=True, color=SUB)
            for r in d["kbo"]["rows"]:
                pg.row([r["rank"], r["name"], r["g"], r["w"], r["l"], r["t"], r["pct"], r["gb"], r["l10"], r["streak"]], xs)
        else:
            pg.t("순위를 가져오지 못했습니다.", 8, MUTED)
        pg.y -= 0.01
        news_block(pg, d["news"]["kbo"]["label"], d["news"]["kbo"]["items"], 6)
        news_block(pg, d["news"]["kbo_move"]["label"], d["news"]["kbo_move"]["items"], 6)
        pg.close()

        pg = Page(pdf, "③ MLB", 2)
        news_block(pg, d["news"]["korean_mlb"]["label"], d["news"]["korean_mlb"]["items"], 7)
        news_block(pg, d["news"]["mlb"]["label"], d["news"]["mlb"]["items"], 7)
        if d["mlb"]["games"]:
            pg.t(f"최근 경기 결과 ({d['mlb']['game_date']} 미국 현지)", 9.5, S1, bold=True)
            for g in d["mlb"]["games"][:15]:
                pg.t(f"{g['away']} {g['as']} : {g['hs']} {g['home']}", 7.8, ind=0.01, lh=0.0142)
            pg.y -= 0.006
        pg.t(f"지구별 순위 ({d['year']} 정규시즌)", 9.5, S1, bold=True)
        cols = [(0.06, 0.0), (0.37, 0.0), (0.68, 0.0)]
        top = pg.y
        for i, dv in enumerate(d["mlb"]["divisions"]):
            x0 = 0.06 + (i % 3) * 0.31
            pg.y = top - (i // 3) * 0.125
            pg.fig.text(x0, pg.y, dv["name"], fontsize=8.5, fontweight="bold", va="top", color=TEXT); pg.y -= 0.016
            for r in dv["rows"]:
                pg.row([r["rank"], r["team"], f"{r['w']}-{r['l']}", r["gb"]], [(x0 + 0.01, "right"), (x0 + 0.02, "left"), (x0 + 0.23, "right"), (x0 + 0.285, "right")], size=7.2)
        if not d["mlb"]["divisions"]:
            pg.t("순위를 가져오지 못했습니다.", 8, MUTED)
        pg.close()

        pg = Page(pdf, "④ NPB · ⑤ 사회인야구", 3)
        xs = [(0.08, "right"), (0.1, "left"), (0.42, "right"), (0.48, "right"), (0.54, "right"), (0.59, "right"), (0.67, "right"), (0.75, "right")]
        for key, lab in (("central", "센트럴 리그"), ("pacific", "퍼시픽 리그")):
            pg.t(f"{lab} ({d['year']})", 9.5, S1, bold=True)
            if d["npb"][key]:
                pg.row(["순위", "팀", "경기", "승", "패", "무", "승률", "게임차"], xs, bold=True, color=SUB)
                for r in d["npb"][key]:
                    pg.row([r["rank"], r["name"], r["g"], r["w"], r["l"], r["t"], r["pct"], r["gb"]], xs)
            else:
                pg.t("순위를 가져오지 못했습니다.", 8, MUTED)
            pg.y -= 0.008
        news_block(pg, d["news"]["npb"]["label"], d["news"]["npb"]["items"], 5)
        news_block(pg, d["news"]["amateur"]["label"], d["news"]["amateur"]["items"], 8)
        pg.close()

        # 4쪽: 계약 현황 · 순위 변화 (2026-12 추가)
        pg = Page(pdf, "⑥ 계약 현황 · 순위 변화", 4)
        H = (d.get("ranks") or {}).get("kbo") or []
        if len(H) >= 3:
            pg.t(f"KBO 순위 변화 ({H[0]['date']} ~ {H[-1]['date']}, {len(H)}일치)", 9.5, S1, bold=True)
            ax = pg.fig.add_axes([0.08, pg.y - 0.2, 0.78, 0.18])
            pal = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#6250d6", "#4fb6c9", "#a0522d", "#8a8a85", "#c43d3d"]
            for ti, (tm, _, _) in enumerate(H[-1]["rows"]):
                ys = [next((r[1] for r in h["rows"] if r[0] == tm), None) for h in H]
                ax.plot(range(len(H)), ys, color=pal[ti % len(pal)], lw=1.8)
                ax.text(len(H) - 0.6, ys[-1], (d.get("names", {}).get("kbo", {}) or {}).get(tm, tm), fontsize=7, color=pal[ti % len(pal)], va="center")
            ax.invert_yaxis(); ax.set_yticks(range(1, len(H[-1]["rows"]) + 1)); ax.tick_params(labelsize=6.5)
            step = max(1, len(H) // 6)
            ax.set_xticks(range(0, len(H), step)); ax.set_xticklabels([H[i]["date"][5:] for i in range(0, len(H), step)])
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(False)
            pg.y -= 0.23
        else:
            pg.t("KBO 순위 변화: 정규시즌이 시작되면 매일 쌓아 그래프로 그립니다.", 8, MUTED)
            pg.y -= 0.006
        pg.t(f"스토브리그 계약 현황 (KBO, 최근 {d.get('deal_days', 60)}일 기사 누적)", 9.5, S1, bold=True)
        for x in (d.get("deals") or [])[:18] or [{"date": "", "teams": [], "kind": "", "amount": "", "title": "아직 모인 계약 기사 없음", "link": ""}]:
            pg.t(f"{x['date'][5:]}  [{'·'.join(x['teams'])}] {x['kind']} {x['amount']}  — {x['title']}", 7.8, ind=0.01, lh=0.0142, w=108, url=x["link"] or None)
        pg.y -= 0.008
        mv = d.get("moves") or {}
        for key, lab in (("korean", f"코리안리거 이동 (최근 {mv.get('days', 30)}일)"), ("signings", f"MLB FA 영입 (최근 {mv.get('sign_days', 7)}일, 메이저 계약)")):
            if pg.y < 0.1:
                break
            pg.t(lab, 9.5, S1, bold=True)
            for x in (mv.get(key) or [])[:12] or [{"date": "", "name": "기록 없음", "type": "", "to": "", "from": ""}]:
                if pg.y < 0.06:
                    break
                pg.t(f"{x['date'][5:]}  {x['name']}  {x['type']} {x['to']}" + (f" ← {x['from']}" if x.get("from") else ""), 7.8, ind=0.01, lh=0.0142)
            pg.y -= 0.008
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
    ap = argparse.ArgumentParser(description="야구 인사이트 대시보드")
    ap.add_argument("--outdir", default="_site/daily_baseball-insight")
    ap.add_argument("--keep-days", type=int, default=365)
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args(argv)

    now = dt.datetime.now(KST)
    year = season_year(now)
    out = Path(os.path.expanduser(a.outdir))
    (out / "archive").mkdir(parents=True, exist_ok=True)
    if a.demo:
        kbo, npb, mlb, news = demo_data(year)
    else:
        kbo, npb, mlb = fetch_kbo(), fetch_npb(year), fetch_mlb(year, now)
        news = {k: fetch_news(lab, q, days=B.NEWS_DAYS.get(k, 2), known_only=k not in OPEN_SECTIONS) for k, lab, q in B.NEWS_QUERIES}
        news["npb_ja"] = fetch_news("NPB 일본어", B.NPB_JA_QUERY, limit=8, lang="ja", days=1)
        news = news_with_feeds(news)
    if a.demo:
        news = {**finish_news({k: v for k, v in news.items() if k != "npb_ja"}), "npb_ja": news["npb_ja"]}
    def load(name):
        try:
            return json.loads((out / name).read_text(encoding="utf-8"))
        except Exception:
            return {}
    if a.demo:
        moves, deals, ranks = demo_moves(now, kbo, npb, year)
    else:
        moves = fetch_mlb_moves(now)
        deals = kbo_deals(load("deals.json"), fetch_news("KBO 계약", B.KBO_DEAL_QUERY, limit=40, days=3), now)
        ranks = record_ranks(load("ranks.json"), kbo, npb, now, year)
        (out / "deals.json").write_text(json.dumps(deals, ensure_ascii=False), encoding="utf-8")
        (out / "ranks.json").write_text(json.dumps(ranks, ensure_ascii=False), encoding="utf-8")
    d = build_data(kbo, npb, mlb, news, now, year, moves, deals, ranks)
    d["fails"] = list(NR.FAILS)
    wd = WEEKDAY[now.weekday()]
    sfx = "_demo" if a.demo else ""
    page = O.decorate(NR.inject_banner(render_html(d, a.demo), state_dir=out), other=True)
    # 10줄만 보이고 나머지는 스크롤: 헤드라인, 칸별 뉴스, 일본 현지 헤드라인, 계약 현황, 코리안리거 이동, MLB FA 영입, MLB 경기 결과
    # (순위표·구단 정보 표는 한눈에 봐야 해서 그대로 둠)
    # 칸별 뉴스·일본 헤드라인·코리안리거 이동·MLB FA 영입은 칸 크기를 통일해(.fixh, 정해진 높이) 넘치면 스크롤 — 2026-12
    page = S10.inject(page, [("#hl", "li"), ("#deals", "tr"), ("#mlb-games table", "tr")])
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
