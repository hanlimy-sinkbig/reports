# -*- coding: utf-8 -*-
"""시장 브리핑 추가 정보 (2026-12): 이번 주 경제·실적 일정, 미국 SEC 공시, 한국 DART 공시

- 경제 일정: 공식 발표 일정을 아래 ECON 에 적어 둡니다(해마다 갱신). 시각은 현지 → 한국 시간으로 바꿔 보여 줍니다.
    · FOMC: 연준 2027년 일정(2026-11-12 수정 발표 — 10월 회의는 정책 결정 없음, 12월 회의는 11월 16~17일로 이동)
    · CPI·고용보고서: 미 노동통계국(BLS) 발표 일정
    · 한국은행 기준금리 결정: 2026-10-29 금통위 의결 일정
- 실적 발표: yfinance 의 다음 실적일(미국 대형주 유니버스)
- SEC: data.sec.gov 회사별 제출 목록(키 없음, 연락처가 든 User-Agent 필수)
- DART: OpenDART(환경변수 DART_API_KEY). 종목코드→고유번호 표는 dart_corp.json 에 30일 보관
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")

# (현지 날짜, 현지 시각 HH:MM, 시간대, 이름, 종류) — 종류: fed / us / kr
ECON = [
    # 연준 FOMC (정책 결정 발표일 = 회의 둘째 날 14:00 ET)
    ("2026-12-09", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-01-27", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-03-17", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-04-28", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-06-09", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-07-28", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-09-15", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2027-10-27", "14:00", "NY", "FOMC (전략 논의, 금리 결정 없음)", "fed"),
    ("2027-11-17", "14:00", "NY", "FOMC 금리 결정", "fed"),
    ("2028-01-26", "14:00", "NY", "FOMC 금리 결정", "fed"),
    # 미국 소비자물가(CPI)
    ("2026-12-10", "08:30", "NY", "미국 CPI(11월)", "us"), ("2027-01-13", "08:30", "NY", "미국 CPI(12월)", "us"),
    ("2027-02-11", "08:30", "NY", "미국 CPI(1월)", "us"), ("2027-03-10", "08:30", "NY", "미국 CPI(2월)", "us"),
    ("2027-04-13", "08:30", "NY", "미국 CPI(3월)", "us"), ("2027-05-12", "08:30", "NY", "미국 CPI(4월)", "us"),
    ("2027-06-10", "08:30", "NY", "미국 CPI(5월)", "us"), ("2027-07-14", "08:30", "NY", "미국 CPI(6월)", "us"),
    ("2027-08-11", "08:30", "NY", "미국 CPI(7월)", "us"), ("2027-09-14", "08:30", "NY", "미국 CPI(8월)", "us"),
    ("2027-10-14", "08:30", "NY", "미국 CPI(9월)", "us"), ("2027-11-10", "08:30", "NY", "미국 CPI(10월)", "us"),
    ("2027-12-10", "08:30", "NY", "미국 CPI(11월)", "us"),
    # 미국 고용보고서(비농업 고용)
    ("2027-01-08", "08:30", "NY", "미국 고용보고서(12월)", "us"), ("2027-02-05", "08:30", "NY", "미국 고용보고서(1월)", "us"),
    ("2027-03-05", "08:30", "NY", "미국 고용보고서(2월)", "us"), ("2027-04-02", "08:30", "NY", "미국 고용보고서(3월)", "us"),
    ("2027-05-07", "08:30", "NY", "미국 고용보고서(4월)", "us"), ("2027-06-04", "08:30", "NY", "미국 고용보고서(5월)", "us"),
    ("2027-07-02", "08:30", "NY", "미국 고용보고서(6월)", "us"), ("2027-08-06", "08:30", "NY", "미국 고용보고서(7월)", "us"),
    ("2027-09-03", "08:30", "NY", "미국 고용보고서(8월)", "us"), ("2027-10-08", "08:30", "NY", "미국 고용보고서(9월)", "us"),
    ("2027-11-05", "08:30", "NY", "미국 고용보고서(10월)", "us"), ("2027-12-03", "08:30", "NY", "미국 고용보고서(11월)", "us"),
    # 한국은행 기준금리 결정 (보통 오전 10시경 발표)
    ("2027-01-14", "10:00", "KR", "한국은행 기준금리 결정", "kr"), ("2027-02-25", "10:00", "KR", "한국은행 기준금리 결정", "kr"),
    ("2027-04-09", "10:00", "KR", "한국은행 기준금리 결정", "kr"), ("2027-05-27", "10:00", "KR", "한국은행 기준금리 결정", "kr"),
    ("2027-07-15", "10:00", "KR", "한국은행 기준금리 결정", "kr"), ("2027-08-26", "10:00", "KR", "한국은행 기준금리 결정", "kr"),
    ("2027-10-15", "10:00", "KR", "한국은행 기준금리 결정", "kr"), ("2027-11-25", "10:00", "KR", "한국은행 기준금리 결정", "kr"),
]
ECON_UNTIL = "2027-12-31"     # 이 날짜가 가까워지면 다음 해 일정을 채워 넣으세요
SCHEDULE_DAYS = 7

# SEC 는 연락처(이름 + 이메일)가 든 User-Agent 를 요구함. 저장소 비밀 SEC_CONTACT("이름 이메일")가 있으면 그것을 씀(2026-12: 403 대응)
SEC_UA = {"User-Agent": os.environ.get("SEC_CONTACT", "").strip() or "hanlimy-sinkbig reports hanlimy-sinkbig@users.noreply.github.com",
          "Accept-Encoding": "gzip, deflate"}
# 티커 → SEC CIK (www.sec.gov 의 전체 목록이 막힐 때 씀. 받은 자료의 tickers 로 한 번 더 확인)
CIK = {"AAPL": 320193, "MSFT": 789019, "NVDA": 1045810, "AVGO": 1730168, "ORCL": 1341439, "AMD": 2488, "CRM": 1108524,
       "ADBE": 796343, "CSCO": 858877, "QCOM": 804328, "MU": 723125, "INTC": 50863, "LRCX": 707549, "SNDK": 2023554, "GOOGL": 1652044, "META": 1326801,
       "NFLX": 1065280, "TMUS": 1283699, "AMZN": 1018724, "TSLA": 1318605, "HD": 354950, "MCD": 63908, "NKE": 320187,
       "JPM": 19617, "V": 1403161, "MA": 1141391, "BAC": 70858, "GS": 886982, "LLY": 59478, "UNH": 731766, "JNJ": 200406,
       "ABBV": 1551152, "MRK": 310158, "GE": 40545, "CAT": 18230, "BA": 12927, "RTX": 101829, "WMT": 104169, "COST": 909832,
       "PG": 80424, "KO": 21344, "XOM": 34088, "CVX": 93410, "NEE": 753308, "LIN": 1707925, "PLD": 1045609}
SEC_FORMS = {"8-K", "10-K", "10-Q", "6-K", "S-1", "SC 13D", "SC 13G", "DEF 14A", "20-F"}
SEC_ITEMS = {"1.01": "주요 계약", "1.02": "계약 해지", "2.01": "인수·매각 완료", "2.02": "실적 발표", "2.03": "채무 발생",
             "2.05": "구조조정", "2.06": "손상", "3.01": "상장 관련", "5.02": "임원 변경", "5.03": "정관 변경",
             "5.07": "주총 결과", "7.01": "공정 공시", "8.01": "기타 중요 사항", "9.01": "재무제표·첨부"}
SEC_FORM_KO = {"8-K": "수시공시", "10-K": "연간보고서", "10-Q": "분기보고서", "6-K": "외국기업 수시공시", "S-1": "증권신고",
               "SC 13D": "5% 이상 지분(경영 참여)", "SC 13G": "5% 이상 지분", "DEF 14A": "주총 위임장", "20-F": "외국기업 연간보고서"}
DART_HOT = ["잠정실적", "영업(잠정)", "단일판매", "공급계약", "유상증자", "무상증자", "자기주식", "배당", "합병", "분할",
            "최대주주", "주요사항", "투자판단", "소송", "타법인주식"]
FILING_DAYS = 3


def log(m):
    print(f"[extra] {m}", flush=True)


# ---------------------------------------------------------------- 일정
def to_kst(day: str, hm: str, tz: str) -> dt.datetime:
    z = NY if tz == "NY" else KST
    h, m = map(int, hm.split(":"))
    return dt.datetime.fromisoformat(day).replace(hour=h, minute=m, tzinfo=z).astimezone(KST)


def fetch_earnings(yf, universe: dict) -> list[dict]:
    """미국 대형주 다음 실적 발표일 (yfinance calendar)"""
    def one(t):
        try:
            cal = yf.Ticker(t).calendar or {}
            ds = cal.get("Earnings Date") if isinstance(cal, dict) else None
            if not ds:
                return None
            d = ds[0] if isinstance(ds, (list, tuple)) else ds
            d = d.date() if hasattr(d, "date") else dt.date.fromisoformat(str(d)[:10])
            return {"ticker": t, "name": universe[t][0], "date": d.isoformat()}
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        out = [x for x in ex.map(one, list(universe)) if x]
    log(f"실적 일정: {len(out)}개 종목")
    return out


def week_schedule(now: dt.datetime, earnings: list[dict]) -> dict:
    start = now.astimezone(KST)
    end = start + dt.timedelta(days=SCHEDULE_DAYS)
    ev = []
    for day, hm, tz, name, kind in ECON:
        k = to_kst(day, hm, tz)
        if start - dt.timedelta(hours=12) <= k < end:
            ev.append({"kst": k.strftime("%Y-%m-%d %H:%M"), "name": name, "kind": kind,
                       "local": f"{day[5:].replace('-', '/')} {hm} {'ET' if tz == 'NY' else 'KST'}"})
    for e in earnings:   # 시각을 몰라 날짜만 (미국 장 전·후 발표 → 한국 시간 그날 밤~다음 날 아침)
        d = dt.date.fromisoformat(e["date"])
        if start.date() <= d < end.date():
            ev.append({"kst": f"{e['date']} 99:99", "name": f"{e['name']} 실적", "kind": "earn", "local": f"{e['date'][5:].replace('-', '/')} (미국 현지)",
                       "ticker": e["ticker"]})
    ev.sort(key=lambda x: x["kst"])
    for x in ev:
        x["day"], x["time"] = x["kst"][:10], ("" if x["kst"].endswith("99:99") else x["kst"][11:])
        if not x["time"]:            # "99:99" 는 정렬용(시각 모르는 실적을 그날 맨 뒤로) — 저장할 때는 날짜만 남김
            x["kst"] = x["day"]
    return {"events": ev, "stale": start.date().isoformat() > ECON_UNTIL}


# ---------------------------------------------------------------- SEC
def sec_filings(get, tickers: dict, days: int = FILING_DAYS) -> list[dict]:
    """tickers: {티커: 이름}. 최근 days일 주요 서식만."""
    cik = dict(CIK)
    try:
        m = get("https://www.sec.gov/files/company_tickers.json", SEC_UA).json()
        cik.update({v["ticker"].upper(): int(v["cik_str"]) for v in m.values()})
    except Exception as e:  # noqa: BLE001
        log(f"SEC 티커 목록 못 받음 → 내장 목록 사용: {str(e)[:80]}")
    fails = []
    cut = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    # 요청 간격(2026-12): 예전엔 작업 4개가 저마다 0.15초씩 쉬어 합치면 초당 20회를 넘을 수 있었음(SEC 제한 초당 10회, 넘으면 403 차단).
    # 이제 모든 요청이 한 줄로 서서 0.25초 간격(초당 4회)을 지키고, 403 을 한 번 받으면 차단이 길어지지 않게 남은 요청을 그만둠.
    import threading
    gate, state = threading.Lock(), {"next": 0.0, "blocked": False}

    def one(t):
        c = cik.get(t.upper().replace(".", "-"))
        if not c or state["blocked"]:
            if c:
                fails.append("403 차단으로 건너뜀")
            return []
        with gate:
            wait = state["next"] - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            state["next"] = time.monotonic() + 0.25
        try:
            js = get(f"https://data.sec.gov/submissions/CIK{c:010d}.json", SEC_UA).json()
        except Exception as e:  # noqa: BLE001
            fails.append(str(e)[:80])
            if "403" in str(e):
                state["blocked"] = True
            return []
        if js.get("tickers") and t.upper().replace(".", "-") not in [x.upper() for x in js["tickers"]]:
            return []   # CIK 가 다른 회사면 버림
        r = js.get("filings", {}).get("recent", {})
        out = []
        for i, form in enumerate(r.get("form", [])):
            fd = r["filingDate"][i]
            if fd < cut:
                break
            if form not in SEC_FORMS:
                continue
            acc = r["accessionNumber"][i]
            items = [x.strip() for x in (r.get("items", [""] * (i + 1))[i] or "").split(",") if x.strip()]
            out.append({"ticker": t, "name": tickers[t], "form": form, "form_ko": SEC_FORM_KO.get(form, form), "date": fd,
                        "items": [SEC_ITEMS.get(x, x) for x in items if x != "9.01"],
                        "hot": form in ("8-K", "10-K", "10-Q") and any(x in ("2.02", "1.01", "2.01", "5.02", "2.05") for x in items),
                        "link": f"https://www.sec.gov/Archives/edgar/data/{c}/{acc.replace('-', '')}/{r['primaryDocument'][i]}"})
        return out
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = [f for lst in ex.map(one, list(tickers)) for f in lst]
    if fails and len(fails) >= len(tickers) // 2:
        raise RuntimeError(f"SEC 제출 목록 {len(fails)}곳 실패: {fails[0]}")
    res.sort(key=lambda f: (f["date"], f["hot"]), reverse=True)
    log(f"SEC 공시: {len(res)}건")
    return res


# ---------------------------------------------------------------- DART
def dart_key() -> str:
    return os.environ.get("DART_API_KEY", "").strip()


def dart_corp_map(get, key: str, cache: Path, codes: set[str]) -> dict[str, str]:
    """종목코드 → DART 고유번호 (30일 보관)"""
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        if (dt.date.today() - dt.date.fromisoformat(c["date"])).days < 30 and len(c["map"]) >= len(codes) * 0.8:
            return c["map"]
    except Exception:  # noqa: BLE001
        pass
    r = get("https://opendart.fss.or.kr/api/corpCode.xml", None, params={"crtfc_key": key})
    if not r.content.startswith(b"PK"):
        raise RuntimeError("고유번호 파일이 아닌 응답: " + r.text[:160])
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        xml = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    mp = {}
    for blk in re.findall(r"<list>(.*?)</list>", xml, re.S):
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", blk)
        cc = re.search(r"<corp_code>\s*(\d+)\s*</corp_code>", blk)
        if sc and cc and sc.group(1) in codes:
            mp[sc.group(1)] = cc.group(1)
    cache.write_text(json.dumps({"date": dt.date.today().isoformat(), "map": mp}, ensure_ascii=False), encoding="utf-8")
    return mp


def dart_filings(get, key: str, universe: dict, cache_dir: Path, days: int = FILING_DAYS) -> list[dict]:
    """universe: {'005930.KS': (이름, …)}"""
    codes = {t.split(".")[0]: t for t in universe}
    mp = dart_corp_map(get, key, cache_dir / "dart_corp.json", set(codes))
    bgn = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y%m%d")
    end = dt.date.today().strftime("%Y%m%d")
    errs = []

    def one(sc):
        cc = mp.get(sc)
        if not cc:
            return []
        try:
            js = get("https://opendart.fss.or.kr/api/list.json", None, params={
                "crtfc_key": key, "corp_code": cc, "bgn_de": bgn, "end_de": end, "page_count": 100}).json()
        except Exception as e:  # noqa: BLE001
            errs.append(str(e)[:80])
            return []
        if js.get("status") not in ("000", "013"):          # 013 = 조회된 데이터 없음
            errs.append(f"{js.get('status')} {js.get('message', '')}")
            return []
        t = codes[sc]
        return [{"ticker": t, "name": universe[t][0], "title": re.sub(r"\s+", " ", x.get("report_nm", "")).strip(),
                 "date": f"{x['rcept_dt'][:4]}-{x['rcept_dt'][4:6]}-{x['rcept_dt'][6:]}", "filer": x.get("flr_nm", ""),
                 "hot": any(k in x.get("report_nm", "") for k in DART_HOT),
                 "link": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={x['rcept_no']}"} for x in js.get("list", [])]
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = [f for lst in ex.map(one, list(codes)) for f in lst]
    if errs and not res:
        raise RuntimeError("DART 조회 실패: " + "; ".join(sorted(set(errs))[:3]))
    # 같은 날 같은 회사가 같은 제목으로 여러 번 낸 공시(예: 주식매수선택권 정정 8건)는 한 줄로 묶고 건수만 표시 (2026-12-11)
    grouped: dict[tuple, dict] = {}
    for f in res:
        k = (f["ticker"], f["title"], f["date"])
        if k in grouped:
            grouped[k]["n"] = grouped[k].get("n", 1) + 1
        else:
            grouped[k] = f
    res = list(grouped.values())
    res.sort(key=lambda f: (f["date"], f["hot"]), reverse=True)
    log(f"DART 공시: {len(res)}건")
    return res


# ---------------------------------------------------------------- 데모
def demo(now: dt.datetime, us: dict, kr: dict) -> dict:
    d0 = now.date()
    earn = [{"ticker": t, "name": us[t][0], "date": (d0 + dt.timedelta(days=k)).isoformat()} for k, t in enumerate(list(us)[:3], 1)]
    sch = week_schedule(now, earn)
    t1, t2 = list(us)[:2]
    k1, k2 = list(kr)[:2]
    sec = [{"ticker": t1, "name": us[t1][0], "form": "8-K", "form_ko": "수시공시", "date": d0.isoformat(), "items": ["실적 발표"], "hot": True, "link": "#"},
           {"ticker": t2, "name": us[t2][0], "form": "10-Q", "form_ko": "분기보고서", "date": d0.isoformat(), "items": [], "hot": False, "link": "#"}]
    dart = [{"ticker": k1, "name": kr[k1][0], "title": "[데모] 연결재무제표기준영업(잠정)실적(공정공시)", "date": d0.isoformat(), "filer": kr[k1][0], "hot": True, "link": "#"},
            {"ticker": k2, "name": kr[k2][0], "title": "[데모] 임원ㆍ주요주주특정증권등소유상황보고서", "date": d0.isoformat(), "filer": "홍길동", "hot": False, "link": "#"}]
    return {"schedule": sch, "sec": sec, "dart": dart, "status": {"실적 일정": "데모", "SEC": "데모", "DART": "데모"}}
