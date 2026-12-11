"""모든 리포트 공용: 뉴스 피드(RSS·Atom) 읽기 + 구글 뉴스 검색 주소 + 분야별로 나누기 (2026-12 출처 확대)

사용:
    import feeds as F
    items = F.fetch("한국경제 증권", "https://www.hankyung.com/feed/finance", days=2)
    items = F.fetch("이데일리·머니투데이", F.gnews("(site:edaily.co.kr OR site:mt.co.kr) 증시", "ko", 2))
    F.query_regex("의대 정원 OR 지역의사제")     # 구글 뉴스 검색어 → 제목 고르기용 정규식
    F.merge(a, b, limit=10)                      # 제목이 같은 기사 합치고 최신순

기사 하나 = {"title", "link", "source", "date"(MM/DD HH:MM), "ts"(ISO, 한국 시간), "feed"(피드 이름),
             "src_url"(구글 뉴스가 알려 준 매체 주소), "tier"(outlets.py 의 출처 등급, 목록 밖이면 None)}
허용 매체만 남기려면 O.keep(items) (outlets.py).
실패는 NR.fail("피드·<이름>") 으로 남겨 맨 아래 '출처 상태'에만 작게 표시됩니다(3일 연속 실패 시 배너).
"""
from __future__ import annotations

import datetime as dt
import html
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import net_retry as NR  # noqa: E402
import outlets as O  # noqa: E402

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

KST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (compatible; hanlimy-sinkbig-reports/1.0; +https://hanlimy-sinkbig.github.io/reports/)"}
_LOC = {"ko": "hl=ko&gl=KR&ceid=KR:ko", "en": "hl=en-US&gl=US&ceid=US:en", "ja": "hl=ja&gl=JP&ceid=JP:ja"}


def log(m):
    print(f"[feeds] {m}", file=sys.stderr, flush=True)


def gnews(q: str, lang: str = "ko", days: int = 2) -> str:
    """구글 뉴스 검색 RSS 주소. site: 로 RSS 가 없는 언론사 기사만 받을 때도 씀."""
    return "https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:{days}d") + "&" + _LOC[lang]


def parse_date(s: str | None):
    """RFC 822(Tue, 08 Dec 2026 01:52:15 +0900) · ISO · 'YYYY-MM-DD HH:MM:SS'(국내 언론사, 한국 시간)"""
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            m = re.match(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
            if not m:
                return None
            y, mo, da, h, mi, se = (int(x) if x else 0 for x in m.groups())
            d = dt.datetime(y, mo, da, h, mi, se)
    if d.tzinfo is None:
        d = d.replace(tzinfo=KST)
    return d.astimezone(KST)


def _text(el, *names):
    for n in names:
        for c in el:
            if c.tag.split("}")[-1] == n:
                if n == "link" and not (c.text or "").strip():
                    href = c.get("href")
                    if href and c.get("rel", "alternate") == "alternate":
                        return href.strip()
                    continue
                return (c.text or "").strip()
    return ""


def source_of(it) -> tuple[str, str]:
    """<source url="https://www.hankyung.com">한국경제</source> → (이름, 주소)"""
    for c in it:
        if c.tag.split("}")[-1] == "source":
            return (c.text or "").strip(), (c.get("url") or "").strip()
    return "", ""


def clean(s: str, n: int = 200) -> str:
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# 기사가 아닌 제목(언론사 첫 화면·시세 페이지·코너 이름 등). 2026-12-11: "프로야구"·"MarketWatch: Stock Market News - Financial News"·
# "NextEra Energy, Inc. (NEE) Stock Price and Data" 같은 제목이 기사처럼 실려서 거름.
_JUNK_RE = re.compile(
    r"Stock Market News\b.*Financial News|\bFinancial News$|\bStock Price (?:and|&) (?:Data|News|Quote)|"
    r"\bStock (?:Quote|Price),? (?:History|Chart|Today)\b|\bQuote (?:&|and) (?:History|Chart)\b|"
    r"^(?:Latest|Breaking|Top) (?:News|Stories|Headlines)\b|\bNews (?:&|and) Updates$|\bHome ?page$|"
    r"^(?:최신|실시간|주요|전체) ?뉴스$|뉴스 ?홈$", re.I)
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def junk_title(title: str, source: str = "") -> bool:
    """기사가 아닌 제목이면 True: 너무 짧음(한글·일본어 6자 미만, 영어 한 단어), 매체 이름과 같음, 첫 화면·시세 페이지 제목."""
    t = (title or "").strip()
    core = re.sub(r"\W", "", t)
    if not core:
        return True
    if _CJK_RE.search(t):
        if len(core) < 6:
            return True
    elif len(t.split()) < 2:
        return True
    src = re.sub(r"\W", "", source or "").lower()
    if src and core.lower() in (src, src + "news", "news" + src):
        return True
    return bool(_JUNK_RE.search(t))


def fetch(name: str, url: str, limit: int = 40, days: float | None = 2, match: re.Pattern | None = None,
          now: dt.datetime | None = None) -> list[dict]:
    """피드 하나 읽기. days: 이보다 오래된 기사는 버림(날짜 없는 기사는 둠). match: 제목+요약 앞부분이 맞는 기사만."""
    if requests is None:
        return []
    now = now or dt.datetime.now(KST)

    def once():
        r = requests.get(url, timeout=20, headers=UA)
        r.raise_for_status()
        return ET.fromstring(r.content)
    try:
        root = NR.retry(once, f"피드·{name}")
    except Exception as e:  # noqa: BLE001
        log(f"실패 · {name}: {str(e)[:120]}")
        NR.fail(f"피드·{name}", e)
        return []
    out = []
    # 언론사 피드를 직접 받을 때는 기사 주소가 달라도 그 피드의 등급을 씀 (구글 뉴스 검색은 기사마다 매체로 판단)
    feed_tier = None if "news.google.com" in url else O.tier(name, url)
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        title = clean(_text(it, "title"), 220)
        link = _text(it, "link") or _text(it, "guid")
        src, src_url = source_of(it)
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        if junk_title(title, src or name):
            continue
        pub = parse_date(_text(it, "pubDate", "published", "updated", "date"))
        if days is not None and pub and now - pub > dt.timedelta(days=days):
            continue
        if match is not None and not match.search(title + " " + clean(_text(it, "description", "summary"), 300)):
            continue
        if title and link:
            out.append({"title": title, "link": link, "source": src or name, "feed": name, "src_url": src_url,
                        "tier": O.tier(src or name, src_url or link) or feed_tier,
                        "date": pub.strftime("%m/%d %H:%M") if pub else "", "ts": pub.isoformat() if pub else ""})
        if len(out) >= limit:
            break
    log(f"{name}: {len(out)}건")
    return out


def fetch_many(feeds: list[tuple], days: float | None = 2, workers: int = 6) -> dict[str, list[dict]]:
    """feeds: [(이름, 주소, ...)] → {이름: 기사들}. 이름 뒤 항목은 무시(호출한 쪽에서 씀)."""
    with ThreadPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(lambda f: fetch(f[0], f[1], days=days), feeds))
    return {f[0]: r for f, r in zip(feeds, res)}


def query_regex(q: str) -> re.Pattern:
    """구글 뉴스 검색어('A OR B -C', 따옴표·괄호·site: 포함) → 제목에서 A 또는 B 를 찾는 정규식.
    여러 단어 묶음('의대 입시')은 모든 단어가 들어 있으면 맞는 것으로 봄."""
    q = re.sub(r"\bsite:\S+", " ", q)

    def pat(w):
        e = re.escape(w)
        return rf"(?<![A-Za-z]){e}(?![A-Za-z])" if re.fullmatch(r"[A-Za-z0-9.\-]+", w) else e
    negs = [pat(w[1:].strip('"()')) for w in q.split() if w.startswith("-") and len(w) > 1]
    alts = []
    for part in re.split(r"\s+OR\s+", q):
        words = [w.strip('"()') for w in part.split() if w and not w.startswith("-") and w.strip('"()')]
        if not words:
            continue
        alts.append("".join(f"(?=.*{pat(w)})" for w in words) if len(words) > 1 else pat(words[0]))
    neg = f"(?!.*(?:{'|'.join(negs)}))" if negs else ""
    return re.compile(f"^{neg}(?=.*(?:{'|'.join(alts) or '(?!)'}))", re.I | re.S)


def norm(title: str) -> str:
    return re.sub(r"\W", "", title).lower()[:28]


def merge(*lists: list[dict], limit: int | None = None) -> list[dict]:
    """같은 제목(앞 28자) 기사 하나만, 최신순."""
    seen, out = set(), []
    for lst in lists:
        for x in lst or []:
            k = norm(x.get("title", ""))
            if k and k not in seen:
                seen.add(k)
                out.append(x)
    out.sort(key=lambda x: x.get("ts") or "", reverse=True)
    return out[:limit] if limit else out


def diverse(items: list[dict], limit: int, per: int | None = None) -> list[dict]:
    """매체가 고루 나오게 고르기. 들어온 순서(최신순·관련도순)를 지키면서 매체마다 1건씩 돌아가며 뽑고,
    한 바퀴 돌고도 자리가 남으면 2건째를 뽑는다. per: 매체당 최대 건수(없으면 제한 없음).
    같은 매체는 outlets.outlet() 로 가림 — 직접 받은 피드와 구글 뉴스에서 온 같은 언론사를 하나로 셈."""
    groups: dict[str, list[dict]] = {}
    for x in items or []:
        groups.setdefault(O.outlet(x.get("source", ""), x.get("src_url") or x.get("link", "")), []).append(x)
    out, r = [], 0
    while len(out) < limit and (per is None or r < per):
        row = [g[r] for g in groups.values() if len(g) > r]
        if not row:
            break
        out += row
        r += 1
    return out[:limit]
