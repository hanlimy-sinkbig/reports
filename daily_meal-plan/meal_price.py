# -*- coding: utf-8 -*-
"""농산물 가격(KAMIS) → '이번 주 싼 재료'와 메뉴 가중치

공공데이터포털 「한국농수산식품유통공사_최근일자 도,소매가격정보 조회」
  https://www.data.go.kr/data/15156063/openapi.do
  호출 주소 https://apis.data.go.kr/B552845/recent  (serviceKey, pageNo, numOfRows, returnType=JSON)
  조사일 가격과 1일·1주일·1개월·1년 전 가격을 함께 줍니다.

인증키는 저장소 Secrets 의 KAMIS_SERVICE_KEY (공공데이터포털 '일반 인증키(Decoding)').
키가 없거나 실패하면 가격 없이 추천합니다(페이지에 안내만 표시).

응답 칸의 영문 이름이 명세에 나오지 않아, 이름에 든 단어로 칸을 찾습니다(find_fields).
처음 실행 때 prices_sample.json 에 실제 칸 이름과 앞 3줄을 남기니, 칸을 못 찾으면 그것을 보고 FIELD_HINTS 를 고치세요.
"""
from __future__ import annotations

import datetime as dt
import os
import re

URL = "https://apis.data.go.kr/B552845/recent/price"     # 같은 기관의 '일별' API 가 /perDay/price 형식
URLS = [URL, "https://apis.data.go.kr/B552845/recent"]
CHEAP_N, DEAR_N = 10, 5
BOOST_PER_ITEM, BOOST_MAX = 0.3, 1.8     # 싼 재료 하나당 +30%, 최대 1.8배
BOOST_DAYS = 7                            # 오늘부터 며칠치 식단에 반영
STAPLE_N = 25                             # 메뉴 25개 넘게 쓰이는 재료(양파·대파·마늘 등)는 가중하지 않음

# 칸 찾기: (역할, [이름에 들어 있을 단어들 중 하나]) — 먼저 맞는 칸을 씀
FIELD_HINTS = {
    "date": ["exmn_ymd", "ymd", "date", "dt"],
    "se": ["se_nm"], "se_cd": ["se_cd"],
    "cat": ["ctgry_nm"], "item": ["item_nm"], "kind": ["vrty_nm"], "grade": ["grd_nm"],
    "unit": ["unit_nm", "unit"], "unit_sz": ["unit_sz", "sz"],
}
# 가격 칸: 'prc'(가격)가 든 칸 중 kg 환산이 아닌 것. 시점은 아래 단어로 구분
WHEN = {"p1d": ["dd1", "1dd", "day1", "1day", "bfr_dd", "yday"],
        "p1w": ["ww1", "1ww", "wk1", "1wk", "week", "bfr_ww", "wk"],
        "p1m": ["mm1", "1mm", "mon1", "1mon", "month", "bfr_mm", "mon"],
        "p1y": ["yy1", "1yy", "yr1", "1yr", "year", "bfr_yy", "yr"]}

# 품목명 → 메뉴 재료에서 찾을 단어
ALIAS = {
    "쇠고기": ["소고기", "쇠고기", "차돌", "불고기용", "양지"], "돼지고기": ["돼지", "삼겹", "목살", "앞다리", "항정"],
    "닭고기": ["닭"], "계란": ["달걀", "계란"], "호박": ["애호박", "호박"], "깐마늘": ["마늘"], "마늘": ["마늘"],
    "풋고추": ["풋고추", "청양고추", "꽈리고추"], "붉은고추": ["홍고추", "붉은고추"], "건고추": ["고춧가루", "건고추"],
    "얼갈이배추": ["얼갈이"], "알배기배추": ["알배추", "알배기"], "배추": ["배추"], "양배추": ["양배추"],
    "명태": ["동태", "명태", "황태", "북어"], "물오징어": ["오징어"], "건오징어": ["마른오징어"], "새우": ["새우"],
    "고등어": ["고등어"], "갈치": ["갈치"], "조기": ["조기"], "전복": ["전복"], "굴": ["굴"], "홍합": ["홍합"],
    "바지락": ["바지락", "조개"], "꽁치": ["꽁치"], "건멸치": ["멸치"], "김": ["김 ", "김가루", "조미김"], "미역": ["미역"],
    "새송이버섯": ["새송이"], "느타리버섯": ["느타리"], "팽이버섯": ["팽이"], "표고버섯": ["표고"],
    "파프리카": ["파프리카"], "피망": ["피망"], "브로콜리": ["브로콜리"], "콩나물": ["콩나물"], "숙주나물": ["숙주"],
    "대파": ["대파"], "쪽파": ["쪽파"], "양파": ["양파"], "감자": ["감자"], "고구마": ["고구마"], "당근": ["당근"],
    "무": ["무 ", "무를", "무는", "무채", "깍두기"], "시금치": ["시금치"], "상추": ["상추"], "깻잎": ["깻잎"],
    "오이": ["오이"], "토마토": ["토마토"], "방울토마토": ["방울토마토"], "가지": ["가지"], "부추": ["부추"],
    "미나리": ["미나리"], "생강": ["생강"], "두부": ["두부"], "쌀": ["쌀 ", "쌀,"], "찹쌀": ["찹쌀"],
}
# 이름이 겹치는 다른 재료(양배추 속 '배추' 등)는 찾기 전에 지움
EXCL = {"배추": ["양배추", "얼갈이배추"], "호박": ["단호박"], "토마토": ["방울토마토"],
        "물오징어": ["마른오징어"], "쌀": ["찹쌀", "쌀국수", "쌀가루"], "굴": ["굴소스"], "김": ["김치"],
        "무": ["무침", "무말랭이"], "가지": ["가지런"], "대파": ["쪽파"]}


def key() -> str:
    return os.environ.get("KAMIS_SERVICE_KEY", "").strip()


def fetch(get_json, svc_key: str, max_pages: int = 10) -> list[dict]:
    rows: list[dict] = []
    url, errs = None, []
    for u in URLS:   # 호출 주소 확인 (명세에 기능 경로가 안 나와 둘 다 시도)
        try:
            js = get_json(u, {"serviceKey": svc_key, "pageNo": 1, "numOfRows": 1000, "returnType": "JSON"})
            url = u
            break
        except Exception as e:  # noqa: BLE001
            errs.append(f"{u.rsplit('/B552845', 1)[1]}: {str(e)[:160]}")
    if not url:
        raise RuntimeError(" / ".join(errs))
    for page in range(1, max_pages + 1):
        if page > 1:
            js = get_json(url, {"serviceKey": svc_key, "pageNo": page, "numOfRows": 1000, "returnType": "JSON"})
        body = (js.get("response") or js).get("body") or {}
        items = body.get("items") or []
        if isinstance(items, dict):
            items = items.get("item") or []
        if isinstance(items, dict):
            items = [items]
        rows += items
        total = int(body.get("totalCount") or 0)
        if not items or len(rows) >= total:
            break
    if not rows:
        hdr = (js.get("response") or js).get("header") or {}
        raise RuntimeError(f"가격 자료가 비어 있음 ({hdr.get('resultCode', '')} {hdr.get('resultMsg', '')})".strip())
    return rows


def find_fields(keys: list[str]) -> dict:
    low = {k: k.lower() for k in keys}
    f = {}
    for role, hints in FIELD_HINTS.items():
        f[role] = next((k for h in hints for k, l in low.items() if h in l and k not in f.values()), None)
    prc = [k for k, l in low.items() if ("prc" in l or "price" in l) and not any(x in l for x in ("kg", "cnvs", "cnvr", "cvt"))]
    used = set()
    for role, hints in WHEN.items():
        f[role] = next((k for h in hints for k in prc if h in low[k] and k not in used), None)
        if f[role]:
            used.add(f[role])
    rest = [k for k in prc if k not in used]
    f["p0"] = next((k for k in rest if any(x in low[k] for x in ("exmn", "avg", "today", "dd_"))), rest[0] if rest else None)
    return f


def num(v) -> float | None:
    try:
        x = float(str(v).replace(",", "").strip())
        return x if x > 0 else None
    except (TypeError, ValueError):
        return None


def chg(a, b):
    return round((a - b) / b * 100, 1) if a and b else None


def analyze(rows: list[dict], dishes: list[dict]) -> dict:
    f = find_fields(list(rows[0].keys()))
    if not (f.get("item") and f.get("p0")):
        raise RuntimeError(f"가격 칸을 찾지 못함 — prices_sample.json 의 칸 이름을 보고 FIELD_HINTS 를 고치세요 ({list(rows[0])[:12]})")
    retail = [r for r in rows if not f.get("se") or ("소매" in str(r.get(f["se"], "")) and "도매" not in str(r.get(f["se"], "")))]
    if not retail:
        retail = rows
    best: dict[str, dict] = {}
    for r in retail:
        item = re.sub(r"\(.*?\)", "", str(r.get(f["item"], ""))).strip()
        p0 = num(r.get(f["p0"]))
        if not item or not p0:
            continue
        rec = {"item": item, "kind": str(r.get(f["kind"], "") or "") if f.get("kind") else "",
               "grade": str(r.get(f["grade"], "") or "") if f.get("grade") else "",
               "cat": str(r.get(f["cat"], "") or "") if f.get("cat") else "",
               "unit": " ".join(str(r.get(f[k], "") or "") for k in ("unit_sz", "unit") if f.get(k)).strip(),
               "p0": p0, "date": str(r.get(f["date"], "") or "") if f.get("date") else ""}
        for k in ("p1d", "p1w", "p1m", "p1y"):
            rec[k] = num(r.get(f[k])) if f.get(k) else None
        rec["cw"], rec["cm"], rec["cy"] = chg(p0, rec["p1w"]), chg(p0, rec["p1m"]), chg(p0, rec["p1y"])
        # 품목마다 하나: '상품' 등급을 우선, 그다음 비교 값이 많은 줄
        score = ("상" in rec["grade"]) * 2 + sum(rec[k] is not None for k in ("cw", "cm", "cy"))
        if item not in best or score > best[item]["_s"]:
            best[item] = dict(rec, _s=score)
    items = list(best.values())
    for it in items:
        it.pop("_s", None)
        it["base"] = it["cm"] if it["cm"] is not None else it["cw"]
        words = ALIAS.get(it["item"], [it["item"]])
        def txt(d):
            t = d["ing"] + " "
            for x in EXCL.get(it["item"], []):
                t = t.replace(x, "")
            return t
        full = [i for i, d in enumerate(dishes) if any(w in txt(d) for w in words)]
        it["n_dishes"], it["staple"] = len(full), len(full) > STAPLE_N
        # 재료가 이름에 들어간 메뉴를 앞으로(배추 → 배추전·배춧국), 나머지는 뒤에
        it["dishes"] = sorted(full, key=lambda i: not any(w.strip() in dishes[i]["name"] for w in words))[:30]
    ranked = [it for it in items if it["base"] is not None]
    cheap = sorted([it for it in ranked if it["base"] < 0 and it["dishes"]], key=lambda it: it["base"])[:CHEAP_N]
    if len(cheap) < CHEAP_N:   # 메뉴와 안 이어진 품목도 보여 주되 뒤로
        cheap += sorted([it for it in ranked if it["base"] < 0 and not it["dishes"]], key=lambda it: it["base"])[:CHEAP_N - len(cheap)]
    dear = sorted([it for it in ranked if it["base"] > 0], key=lambda it: -it["base"])[:DEAR_N]
    dates = sorted({it["date"] for it in items if it["date"]})
    return {"date": dates[-1] if dates else "", "cheap": cheap, "dear": dear, "n_items": len(items),
            "fields": {k: v for k, v in f.items() if v}}


def boost(prices: dict | None) -> dict[int, float]:
    """싼 재료가 든 메뉴의 가중치 배수"""
    if not prices:
        return {}
    cnt: dict[int, int] = {}
    for it in prices.get("cheap", []):
        if it.get("staple"):
            continue
        for i in it["dishes"]:
            cnt[i] = cnt.get(i, 0) + 1
    return {i: min(BOOST_MAX, 1 + BOOST_PER_ITEM * n) for i, n in cnt.items()}


def demo(dishes: list[dict]) -> dict:
    rows = []
    for name, p0, pm, py in [("배추", 3200, 4600, 3900), ("무", 1800, 2500, 2300), ("대파", 2900, 3500, 3300), ("양파", 2600, 2900, 3100),
                             ("고등어", 3900, 4400, 4200), ("돼지고기", 2400, 2300, 2500), ("애호박", 2100, 1500, 1700),
                             ("계란", 6900, 6400, 6200), ("시금치", 3500, 4800, 4100), ("감자", 3100, 3300, 3600)]:
        rows.append({"exmn_ymd": dt.date.today().isoformat(), "se_nm": "소매", "item_nm": name, "vrty_nm": "", "grd_nm": "상품",
                     "unit": "1kg", "exmn_dd_avg_prc": p0, "ww1_bfr_prc": round((p0 + pm) / 2), "mm1_bfr_prc": pm, "yy1_bfr_prc": py})
    return analyze(rows, dishes)
