"""모든 리포트 공용: 매체 허용 목록 + 출처 등급 (2026-12 출처 신뢰도 개선)

등급
  major     주요      통신사·방송사·전국 종합일간지·경제지 (해외는 통신·방송·주요 일간지·경제 매체)
  trade     전문      분야 전문지 (IT·교육·의료·스포츠·식품·금융)
  official  공식      기업·기관·리그의 자체 발표
  community 커뮤니티  이용자 글 모음·개인 블로그
  other     기타      허용 목록 밖 매체 — 목록 밖 기사를 일부러 남기는 칸(사회인야구)에서만 보임

사용
    import outlets as O
    O.tier("한국경제", "https://www.hankyung.com")      # → "major" / 목록 밖이면 None
    items = O.keep(items)                                # 등급 없는 기사 빼고, 뺀 매체는 세어 둠
    O.site_q(O.BROADCAST)                                # 구글 뉴스 검색용 "(site:… OR site:…)"
    page = O.decorate(page, other=False)                 # 등급 표시 꾸밈·설명·뺀 기사 수를 페이지에 넣음

매체를 더하려면 OUTLETS 의 알맞은 등급에 "도메인" 한 줄(필요하면 이름도)을 추가하세요.
구글 뉴스 기사는 <source url="…"> 의 도메인으로, 없으면 매체 이름으로 찾습니다.
"""
from __future__ import annotations

import re
import threading
import urllib.parse
from collections import Counter

LABEL = {"major": "주요", "trade": "전문", "official": "공식", "community": "커뮤니티", "other": "기타"}
DESC = {"major": "통신사·방송사·종합일간지·경제지", "trade": "분야 전문지", "official": "기업·기관·리그 발표",
        "community": "이용자 글·개인 블로그", "other": "그 밖의 매체"}

# 출처 확대(2026-12)로 모든 탭에 더한 곳 — 구글 뉴스 site: 검색에 씀
BROADCAST = ["kbs.co.kr", "imbc.com", "sbs.co.kr", "jtbc.co.kr", "ytn.co.kr"]            # KBS·MBC·SBS·JTBC·YTN
DAILIES = ["chosun.com", "joongang.co.kr", "donga.com", "hani.co.kr", "khan.co.kr"]      # 조선·중앙·동아·한겨레·경향

# 등급: [(도메인들, 이름들)] — 이름은 주소를 알 수 없을 때만 씀(공백·점 없이 소문자로 비교)
OUTLETS = {
    "major": [
        # 통신사
        ("yna.co.kr", "연합뉴스"), ("newsis.com", "뉴시스"), ("news1.kr", "뉴스1"),
        # 방송
        ("kbs.co.kr", "KBS|KBS 뉴스"), ("imbc.com", "MBC|MBC 뉴스|MBC뉴스|iMBC"), ("sbs.co.kr", "SBS|SBS 뉴스|SBS Biz"),
        ("jtbc.co.kr", "JTBC|JTBC 뉴스"), ("ytn.co.kr", "YTN"), ("yonhapnewstv.co.kr", "연합뉴스TV"), ("mbn.co.kr", "MBN"),
        ("tvchosun.com", "TV조선"), ("ichannela.com", "채널A"), ("ebs.co.kr", "EBS|EBS 뉴스"), ("nocutnews.co.kr", "노컷뉴스"),
        # 전국 종합일간지
        ("chosun.com", "조선일보|조선비즈|IT조선|조선에듀"), ("joongang.co.kr joins.com", "중앙일보"), ("donga.com", "동아일보|에듀동아"),
        ("hani.co.kr", "한겨레"), ("khan.co.kr", "경향신문"), ("hankookilbo.com", "한국일보"), ("seoul.co.kr", "서울신문"),
        ("kmib.co.kr", "국민일보"), ("segye.com", "세계일보"), ("munhwa.com", "문화일보"), ("naeil.com", "내일신문"),
        # 경제지
        ("hankyung.com", "한국경제|한경|생글생글"), ("mk.co.kr", "매일경제|매경"), ("sedaily.com", "서울경제"), ("mt.co.kr", "머니투데이"),
        ("edaily.co.kr", "이데일리"), ("asiae.co.kr", "아시아경제"), ("heraldcorp.com", "헤럴드경제"), ("fnnews.com", "파이낸셜뉴스"),
        ("einfomax.co.kr", "연합인포맥스"), ("wowtv.co.kr", "한국경제TV"), ("koreaherald.com", "The Korea Herald"), ("koreatimes.co.kr", "The Korea Times"),
        # 해외 통신·방송·일간지·경제 매체
        ("reuters.com", "Reuters"), ("apnews.com", "AP News|Associated Press|AP"), ("bloomberg.com", "Bloomberg|Bloomberg.com"),
        ("wsj.com", "WSJ|The Wall Street Journal"), ("ft.com", "Financial Times|FT"), ("nytimes.com", "The New York Times|NYT"),
        ("washingtonpost.com", "The Washington Post"), ("bbc.com bbc.co.uk", "BBC|BBC News"), ("theguardian.com", "The Guardian"),
        ("cnbc.com", "CNBC"), ("cnn.com", "CNN"), ("nbcnews.com", "NBC News"), ("cbsnews.com", "CBS News"), ("abcnews.go.com", "ABC News"),
        ("npr.org", "NPR"), ("pbs.org", "PBS"), ("economist.com", "The Economist"), ("axios.com", "Axios"), ("usatoday.com", "USA Today"),
        ("latimes.com", "Los Angeles Times"), ("time.com", "TIME"), ("fortune.com", "Fortune"), ("marketwatch.com", "MarketWatch"),
        ("barrons.com", "Barron's|Barrons.com"), ("yahoo.com", "Yahoo Finance|Yahoo Sports|Yahoo"), ("foxbusiness.com", "Fox Business"),
        ("nikkei.com", "Nikkei Asia|日本経済新聞"), ("scmp.com", "South China Morning Post"), ("semafor.com", "Semafor"),
        ("theatlantic.com", "The Atlantic"), ("politico.com", "Politico"), ("newyorker.com", "The New Yorker"), ("dw.com", "DW"),
        ("aljazeera.com", "Al Jazeera"),
        # 일본 통신·방송·일간지
        ("nhk.or.jp", "NHK"), ("asahi.com", "朝日新聞"), ("yomiuri.co.jp", "読売新聞"), ("mainichi.jp", "毎日新聞"), ("sankei.com", "産経新聞"),
        ("jiji.com", "時事通信"), ("kyodo.co.jp 47news.jp nordot.app", "共同通信"), ("chunichi.co.jp", "中日新聞|中日スポーツ"), ("yahoo.co.jp", "Yahoo!ニュース|スポーツナビ"),
        ("tbs.co.jp", "TBS NEWS DIG"), ("ntv.co.jp", "日テレNEWS NNN"), ("fnn.jp", "FNNプライムオンライン"), ("tv-asahi.co.jp", "テレ朝news|テレ朝NEWS"),
    ],
    "trade": [
        # IT·경제 전문
        ("etnews.com", "전자신문"), ("zdnet.co.kr", "지디넷코리아|ZDNet Korea"), ("bloter.net", "블로터"), ("ddaily.co.kr", "디지털데일리"),
        ("digitaltoday.co.kr", "디지털투데이"), ("aitimes.com", "AI타임스"), ("aitimes.kr", "인공지능신문"), ("inews24.com", "아이뉴스24"),
        ("thelec.kr", "디일렉"), ("techm.kr", "테크M"), ("byline.network", "바이라인네트워크"), ("dt.co.kr", "디지털타임스"),
        ("etoday.co.kr", "이투데이"), ("ajunews.com", "아주경제"), ("newspim.com", "뉴스핌"), ("newstomato.com", "뉴스토마토"),
        ("thebell.co.kr", "더벨"), ("bizwatch.co.kr", "비즈워치|비즈니스워치"), ("businesspost.co.kr", "비즈니스포스트"),
        ("dealsite.co.kr", "딜사이트"), ("moneys.co.kr", "머니S"), ("economist.co.kr", "이코노미스트"), ("themiilk.com", "더밀크"),
        ("dongascience.com", "동아사이언스"), ("itworld.co.kr cio.com", "ITWorld Korea|CIO Korea"),
        # 교육·의료
        ("veritas-a.com", "베리타스알파"), ("edujin.co.kr", "에듀진"), ("dhnews.co.kr", "대학저널"), ("edupress.kr", "에듀프레스"),
        ("newsedu.co.kr", "교육플러스"), ("unn.net", "한국대학신문"), ("hangyo.com", "한국교육신문"), ("kyosu.net", "교수신문"),
        ("docdocdoc.co.kr", "청년의사"), ("medigatenews.com", "메디게이트뉴스"), ("dailymedi.com", "데일리메디"),
        ("medicaltimes.com", "메디칼타임즈"), ("doctorsnews.co.kr", "의협신문"), ("bosa.co.kr", "의학신문"),
        # 스포츠
        ("osen.co.kr", "OSEN"), ("sportsseoul.com", "스포츠서울"), ("spotvnews.co.kr", "스포티비뉴스|SPOTV NEWS"), ("xportsnews.com", "엑스포츠뉴스"),
        ("mydaily.co.kr", "마이데일리"), ("isplus.com", "일간스포츠"), ("sportschosun.com", "스포츠조선"), ("sportsworldi.com", "스포츠월드"),
        ("starnewskorea.com", "스타뉴스"), ("mksports.co.kr", "MK스포츠"), ("sportshankook.co.kr", "스포츠한국"), ("sportalkorea.com", "스포탈코리아"),
        ("joynews24.com", "조이뉴스24"), ("stoo.com", "스포츠투데이"),
        # 식품·농업
        ("thinkfood.co.kr", "식품음료신문"), ("foodnews.co.kr", "식품저널"), ("foodbank.co.kr", "식품외식경제"), ("foodtoday.or.kr", "푸드투데이"),
        ("nongmin.com", "농민신문"), ("agrinet.co.kr", "한국농어민신문"), ("aflnews.co.kr", "농수축산신문"),
        # 해외 기술·투자·스포츠 전문
        ("techcrunch.com", "TechCrunch"), ("theverge.com", "The Verge"), ("arstechnica.com", "Ars Technica"), ("wired.com", "WIRED"),
        ("technologyreview.com", "MIT Technology Review|MIT Tech Review|MIT Tech Review AI"), ("venturebeat.com", "VentureBeat"), ("the-decoder.com", "The Decoder|THE DECODER"),
        ("theinformation.com", "The Information"), ("engadget.com", "Engadget"), ("zdnet.com", "ZDNET"), ("cnet.com", "CNET"),
        ("theregister.com", "The Register"), ("404media.co", "404 Media"), ("ieee.org", "IEEE Spectrum"), ("nature.com", "Nature"),
        ("science.org", "Science"), ("tomshardware.com", "Tom's Hardware"), ("siliconangle.com", "SiliconANGLE"), ("infoworld.com", "InfoWorld"),
        ("businessinsider.com", "Business Insider"), ("forbes.com", "Forbes"), ("investors.com", "Investor's Business Daily"),
        ("thestreet.com", "TheStreet"), ("investing.com", "Investing.com"), ("morningstar.com", "Morningstar"), ("investopedia.com", "Investopedia"),
        ("pcmag.com", "PCMag"), ("techradar.com", "TechRadar"), ("gizmodo.com", "Gizmodo"), ("techrepublic.com", "TechRepublic"), ("infoq.com", "InfoQ"),
        ("scientificamerican.com", "Scientific American"), ("restofworld.org", "Rest of World"),
        ("espn.com", "ESPN"), ("si.com", "Sports Illustrated"), ("cbssports.com", "CBS Sports"), ("foxsports.com", "FOX Sports"),
        ("nbcsports.com", "NBC Sports"), ("theathletic.com", "The Athletic"), ("mlbtraderumors.com", "MLB Trade Rumors"),
        ("fangraphs.com", "FanGraphs"), ("baseballamerica.com", "Baseball America"),
        # 일본 스포츠
        ("nikkansports.com", "日刊スポーツ"), ("sponichi.co.jp", "スポニチ|スポーツニッポン"), ("hochi.news", "スポーツ報知"), ("sanspo.com", "サンスポ"),
        ("daily.co.jp", "デイリースポーツ"), ("full-count.jp", "Full-Count"), ("baseballking.jp", "BASEBALL KING"), ("bunshun.jp", "Number Web"),
        ("baseballchannel.jp", "ベースボールチャンネル"),
    ],
    "official": [
        ("go.kr", "교육부|서울시교육청|대한민국 정책브리핑"), ("korea.kr", "정책브리핑"),
        ("openai.com", "OpenAI"), ("anthropic.com", "Anthropic"), ("deepmind.google", "Google DeepMind"), ("blog.google research.google googleblog.com", "Google AI"),
        ("meta.com fb.com", "Meta AI"), ("microsoft.com", "Microsoft AI|Microsoft Research"), ("nvidia.com", "NVIDIA"), ("huggingface.co", "Hugging Face"),
        ("aws.amazon.com", "AWS Machine Learning"), ("apple.com", "Apple ML Research"), ("mistral.ai", "Mistral AI"), ("x.ai", "xAI"),
        ("mlb.com", "MLB.com"), ("koreabaseball.com", "KBO"), ("npb.jp", "NPB"), ("pacificleague.com", "パ・リーグ.com"),
    ],
    "community": [
        ("ycombinator.com", "Hacker News"), ("reddit.com", "Reddit|Reddit r/LocalLLaMA"), ("hada.io", "GeekNews"), ("simonwillison.net", "Simon Willison"),
    ],
}


def _n(name: str) -> str:
    return re.sub(r"[\s·.\-'’]", "", (name or "").lower())


_BY_DOMAIN: dict[str, str] = {}
_BY_NAME: dict[str, str] = {}
_ID_DOMAIN: dict[str, str] = {}     # 도메인 → 매체 고유 이름(그 줄의 첫 도메인). 같은 회사의 다른 이름·주소를 한 매체로 셈
_ID_NAME: dict[str, str] = {}
for _t, _rows in OUTLETS.items():
    for _ds, _ns in _rows:
        _id = _ds.split()[0]
        for _d in _ds.split():
            _BY_DOMAIN[_d] = _t
            _ID_DOMAIN[_d] = _id
        for _x in _ns.split("|"):
            _BY_NAME.setdefault(_n(_x), _t)
            _ID_NAME.setdefault(_n(_x), _id)


def host(url: str) -> str:
    try:
        h = urllib.parse.urlsplit(url if "//" in url else "//" + url).hostname or ""
    except ValueError:
        return ""
    return h.lower().removeprefix("www.")


def tier(name: str = "", url: str = "") -> str | None:
    """매체 등급. 주소(도메인)로 먼저 찾고, 구글 뉴스 주소이거나 없으면 이름으로."""
    h = host(url or "")
    if h and not h.endswith("news.google.com"):
        parts = h.split(".")
        for i in range(len(parts) - 1):
            t = _BY_DOMAIN.get(".".join(parts[i:]))
            if t:
                return t
    return _BY_NAME.get(_n(name))


def outlet(name: str = "", url: str = "") -> str:
    """같은 매체인지 가리는 이름. '한국경제 증권'(직접 피드)과 '한국경제'(구글 뉴스)는 둘 다 hankyung.com."""
    h = host(url or "")
    if h and not h.endswith("news.google.com"):
        parts = h.split(".")
        for i in range(len(parts) - 1):
            d = _ID_DOMAIN.get(".".join(parts[i:]))
            if d:
                return d
    k = _n(name)
    return _ID_NAME.get(k) or k or h


# ---------------------------------------------------------------- 거르기 + 통계
KEPT = 0
DROPPED: Counter = Counter()      # 목록 밖이라 뺀 기사 수 (매체 이름별)
_lock = threading.Lock()


def note(kept: bool, name: str = "") -> None:
    global KEPT
    with _lock:
        if kept:
            KEPT += 1
        else:
            DROPPED[(name or "이름 없음").strip()[:30]] += 1


def keep(items: list[dict]) -> list[dict]:
    """등급(tier)이 있는 기사만 남김. 등급이 아직 없으면 source·src_url·link 로 매김."""
    out = []
    for x in items:
        if "tier" not in x:
            x["tier"] = tier(x.get("source", ""), x.get("src_url") or x.get("link", ""))
        note(bool(x["tier"]), x.get("source", ""))
        if x["tier"]:
            out.append(x)
    return out


def site_q(domains: list[str]) -> str:
    return "(" + " OR ".join("site:" + d for d in domains) + ")"


# ---------------------------------------------------------------- 페이지 꾸밈
_CSS = """
.tier{display:inline-block;font-size:10px;font-weight:700;line-height:1.5;padding:0 5px;border-radius:4px;margin:0 4px 0 0;vertical-align:1px;
 white-space:nowrap;border:1px solid var(--border,#ccc);color:var(--text-secondary,#555);background:transparent}
.tier.major{color:#fff;background:var(--accent,#2a78d6);border-color:var(--accent,#2a78d6)}
.tier.trade{color:var(--accent,#2a78d6);border-color:var(--accent,#2a78d6)}
.tier.community{border-style:dashed}
.tier.other{opacity:.75;font-weight:600}
.tier-legend{margin:10px 0 0;line-height:1.9}
"""
_JS = ("<script>window.tierB=function(n){var L=" + str(LABEL).replace("'", '"') + ",T=" + str(DESC).replace("'", '"') +
       ",t=n&&n.tier;return t&&L[t]?'<span class=\"tier '+t+'\" title=\"'+T[t]+'\">'+L[t]+'</span>':'';};</script>")


def legend_html(other: bool = False) -> str:
    keys = ["major", "trade", "official", "community"] + (["other"] if other else [])
    s = " · ".join(f'<span class="tier {k}">{LABEL[k]}</span>{DESC[k]}' for k in keys)
    drop = sum(DROPPED.values())
    if drop:
        top = ", ".join(f"{re.sub('[<>&]', '', k)} {v}" for k, v in DROPPED.most_common(6))
        tail = f" 오늘 목록 밖이라 뺀 기사 {drop}건 (많이 빠진 곳: {top})."
    else:
        tail = ""
    return (f'<p class="tier-legend"><b>출처 표시</b> {s}. 구글 뉴스 검색으로 받은 기사는 허용 매체 목록에 있는 곳만 싣습니다'
            f'{" (사회인야구 칸은 예외로 모든 매체를 싣고, 목록 밖은 기타로 표시)" if other else ""}.{tail}</p>')


def decorate(page: str, other: bool = False) -> str:
    """등급 표시 CSS·JS(tierB)와 설명 문단을 넣는다. other=True 면 '기타' 설명도."""
    page = page.replace("</style>", _CSS + "</style>", 1)
    page = page.replace("</head>", _JS + "\n</head>", 1)
    return page.replace("</footer>", legend_html(other) + "</footer>", 1)
