# -*- coding: utf-8 -*-
"""배달 주문 성향 (2026-12-15 추가) — 식단 균형 맞추기에 씁니다.

자료: 쿠팡이츠 앱 주문내역 화면 녹화(2026-08-15 ~ 2026-12-13)에서 뽑은 주문.
공개 저장소라 가게 이름·메뉴·금액·주문 시각은 올리지 않고 '음식 종류별 건수'만 적습니다.
원본 표는 저장소 밖(개인 보관)에 있습니다. 새 주문내역을 받으면 아래 COUNTS 숫자와 PERIOD 만 바꾸면 됩니다.

반영 규칙
  ① 식사 주문 중 '튀김·패스트푸드' 비율이 30% 넘으면 → 요리 식단에서 튀김·패스트푸드 메뉴 ×0.35,
     채소·생선·콩 위주 메뉴(#야채 #채식 #해산물 #다이어트 #균형식) ×1.4
  ② 🛵 배달 칸은 많이 시킨 종류(치킨·햄버거·피자 등) ×0.3, 균형 잡힌 배달(샐러드·포케·백반·초밥 등) ×2
"""
from __future__ import annotations

PERIOD = ("2026-08-15", "2026-12-13")
SOURCE = "쿠팡이츠 주문내역"

# (음식 종류, 묶음, 건수) — 취소된 주문은 뺐습니다. 묶음: fast 튀김·패스트푸드 · meat 고기·찌개 · soup 국밥·국물
#   · noodle 분식·면 · fish 생선·채소 · bread 빵·브런치 · drink 커피·음료 · mart 장보기(식사 아님)
COUNTS = [
    ("햄버거", "fast", 15), ("치킨·닭강정", "fast", 11), ("돈까스", "fast", 3), ("피자", "fast", 2),
    ("고기·볶음·덮밥", "meat", 12), ("뼈해장국·국밥·곰탕", "soup", 5),
    ("떡볶이·핫도그·김밥", "noodle", 8), ("짜장면·우동·파스타", "noodle", 5),
    ("초밥·연어", "fish", 3), ("샐러드", "fish", 1),
    ("빵·프렌치토스트·프레첼", "bread", 7),
    ("커피·버블티", "drink", 15), ("마트 장보기", "mart", 2),
]
GROUPS = [  # (키, 이름, 색) — 화면 막대 순서
    ("fast", "튀김·패스트푸드", "#c2410c"), ("meat", "고기·볶음", "#e0892f"), ("soup", "국밥·국물", "#b08968"),
    ("noodle", "분식·면", "#d4a72c"), ("fish", "생선·채소", "#2f8f5b"), ("bread", "빵·브런치", "#a78bfa"),
]
MEAL_GROUPS = {k for k, _, _ in GROUPS}

# ① 요리(DISHES) — 튀김·패스트푸드에 가까운 메뉴 이름
FAST_DISHES = {"에어프라이어 치킨", "돈까스", "수제 햄버거", "또띠아 피자", "닭강정", "떡볶이", "라볶이", "로제떡볶이",
               "가츠동", "탕수육", "치즈 나초", "감자 웨지", "고구마맛탕", "군만두"}
GOOD_TAGS = {"야채", "채식", "해산물", "다이어트", "균형식"}
# ② 배달(DLV) — 이름
DLV_LESS = {"치킨", "닭강정", "햄버거", "피자", "돈까스", "떡볶이", "탕수육"}
DLV_MORE = {"샐러드·포케", "비빔밥·덮밥", "김치찌개·백반", "초밥", "회", "쌀국수", "샤브샤브", "곰탕·설렁탕", "죽", "우동·소바"}


def summary() -> dict:
    meal = sum(n for _, g, n in COUNTS if g in MEAL_GROUPS)
    by = {k: sum(n for _, g, n in COUNTS if g == k) for k, _, _ in GROUPS}
    return {
        "period": PERIOD, "source": SOURCE, "total": sum(n for *_, n in COUNTS), "meal": meal,
        "drink": sum(n for _, g, n in COUNTS if g == "drink"),
        "groups": [{"k": k, "l": l, "c": c, "n": by[k]} for k, l, c in GROUPS],
        "kinds": [{"n": name, "g": g, "c": n} for name, g, n in COUNTS if g in MEAL_GROUPS],
    }


def heavy_fast() -> bool:
    s = summary()
    return s["meal"] > 0 and s["groups"][0]["n"] / s["meal"] > 0.30


def dish_mult(dishes: list[dict]) -> dict[int, float]:
    if not heavy_fast():
        return {}
    out = {}
    for i, d in enumerate(dishes):
        if d["name"] in FAST_DISHES:
            out[i] = 0.35
        elif GOOD_TAGS & set(d["tags"]):
            out[i] = 1.4
    return out


def dlv_mult(items: list[dict]) -> dict[int, float]:
    if not heavy_fast():
        return {}
    return {i: (0.3 if x["name"] in DLV_LESS else 2.0) for i, x in enumerate(items)
            if x["name"] in DLV_LESS or x["name"] in DLV_MORE}
