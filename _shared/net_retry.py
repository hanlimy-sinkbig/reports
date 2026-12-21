"""모든 리포트 공용: 네트워크 재시도 + 실패 기록 + '데이터 없음' 안내 배너.

사용법 (각 리포트 스크립트 맨 위):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
    import net_retry as NR

    r = NR.retry(lambda: requests.get(url, timeout=20), "KBO 순위")   # 실패하면 마지막 예외를 그대로 올림
    ...
    except Exception as e:
        NR.fail("KBO 순위", e)          # 기존 except 블록에서 실패를 기록
    ...
    page = NR.inject_banner(page)        # </header> 바로 뒤에 '가져오지 못한 데이터' 안내를 넣음

배너 규칙 (2026-12)
- 시세·순위처럼 뼈대가 되는 데이터가 실패하면 바로 맨 위 배너.
- OPTIONAL(추가 뉴스 피드·공식 발표·거래 기록·가격 등) 실패는 맨 아래 '출처 상태'에만 작게 적고,
  같은 출처가 STREAK_DAYS(3)일 이어서 실패해야 배너에 올림. 연속 일수는 각 리포트 폴더의 fail_streak.json.
  → NR.inject_banner(page, state_dir=리포트 폴더)

재시도 규칙
- 연결 오류·시간 초과·429(요청 과다)·5xx(서버 오류)만 재시도합니다. 404 같은 오류는 다시 해도 같으므로 바로 포기.
- 기본 3번 시도, 대기 3초 → 6초 (+0~1초 무작위). 429에 Retry-After가 있으면 그 값(최대 30초)을 따릅니다.
"""
from __future__ import annotations

import html
import random
import re
import sys
import time

TRIES = 3
BASE_WAIT = 3.0
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}

FAILS: list[str] = []          # 이번 실행에서 끝내 못 가져온 항목 (화면 표시용)


# 오류 메시지에 든 요청 주소의 인증키(serviceKey=… 등)를 가림 — 공개 저장소라 Actions 로그를 누구나 볼 수 있음 (2026-12-21)
_SECRET_Q = re.compile(r"((?:service|crtfc_|api_?|access_)?key|token|apikey)=[^&\s)'\"]+", re.I)


def redact(msg) -> str:
    return _SECRET_Q.sub(r"\1=***", str(msg))


def _log(msg: str) -> None:
    print(f"[retry] {redact(msg)}", file=sys.stderr, flush=True)


def _status(err: Exception) -> int | None:
    resp = getattr(err, "response", None)
    return getattr(resp, "status_code", None)


def retry(fn, label: str, tries: int = TRIES, base: float = BASE_WAIT):
    """fn()을 최대 tries번 시도. 끝내 실패하면 마지막 예외를 그대로 올린다(기록은 호출한 쪽에서 fail()로)."""
    last: Exception | None = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            st = _status(e)
            if st is not None and st not in RETRY_STATUS:
                break                                   # 404·403 등: 재시도해도 같음
            if i == tries - 1:
                break
            wait = base * (2 ** i) + random.uniform(0, 1)
            ra = getattr(getattr(e, "response", None), "headers", {}) or {}
            if st == 429 and str(ra.get("Retry-After", "")).isdigit():
                wait = min(30.0, float(ra["Retry-After"]))
            _log(f"{label} 실패 → {wait:.0f}초 후 재시도 ({i + 1}/{tries - 1}): {str(e)[:120]}")
            time.sleep(wait)
    assert last is not None
    raise last


def fail(label: str, err: Exception | str | None = None) -> None:
    """끝내 못 가져온 항목을 기록 (같은 이름은 한 번만)."""
    if label not in FAILS:
        FAILS.append(label)
    if err is not None:
        _log(f"최종 실패 · {label}: {str(err)[:160]}")


def banner_html(fails: list[str] | None = None) -> str:
    fails = FAILS if fails is None else fails
    if not fails:
        return ""
    shown = fails[:12]
    more = f" 외 {len(fails) - len(shown)}건" if len(fails) > len(shown) else ""
    items = ", ".join(html.escape(x) for x in shown) + more
    return ('<div class="fetch-fail" style="background:#fff4d6;color:#5a4300;border:1px solid #f0d27a;'
            'padding:10px 14px;border-radius:10px;margin:14px 0;font-size:14px;line-height:1.6">'
            f'<b>⚠ 일부 데이터 없음</b> — {TRIES}번 다시 시도했지만 가져오지 못했습니다: {items}. '
            '해당 칸은 비어 있거나 "데이터 없음"으로 표시됩니다. 사이트가 일시적으로 응답하지 않은 경우가 많아 '
            '보통 다음 실행 때 돌아옵니다.</div>')


# ---------------------------------------------------------------- 보조 출처: 조용히 표시 (2026-12)
#  '있으면 좋은' 출처(추가 뉴스 피드·공식 발표·거래 기록·가격 등)는 하루 실패해도 맨 위 배너를 띄우지 않고
#  페이지 맨 아래 '출처 상태'에만 작게 적습니다. 같은 출처가 STREAK_DAYS일 이어서 실패하면 그때 배너에 올립니다.
#  시세·순위처럼 페이지의 뼈대가 되는 데이터는 지금처럼 바로 배너에 뜹니다.
OPTIONAL = ("피드·", "뉴스·", "공식 발표·", "MLB 거래", "MLB 선수", "MLB 팀 정보", "농산물 가격", "오늘의 음식 뉴스",
            "실적 일정", "SEC 공시", "DART 공시")
STREAK_DAYS = 3
STREAK_FILE = "fail_streak.json"


def is_optional(label: str) -> bool:
    return any(label.startswith(p) for p in OPTIONAL)


def update_streaks(state_dir, fails: list[str], today: str | None = None) -> dict:
    """state_dir/fail_streak.json 에 출처별 연속 실패 일수를 기록. 오늘 실패하지 않은 출처는 지움."""
    import datetime as _dt
    import json as _json
    from pathlib import Path as _P
    path = _P(state_dir) / STREAK_FILE
    today = today or _dt.date.today().isoformat()
    try:
        old = _json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        old = {}
    new = {}
    for f in fails:
        o = old.get(f)
        if o and o.get("last") == today:
            new[f] = o                                            # 같은 날 다시 실행
        elif o and (_dt.date.fromisoformat(today) - _dt.date.fromisoformat(o["last"])).days <= 3:
            new[f] = {"n": o.get("n", 1) + 1, "last": today, "since": o.get("since", o["last"])}   # 주말·휴장 건너뜀 허용
        else:
            new[f] = {"n": 1, "last": today, "since": today}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        _log(f"실패 기록 저장 못 함: {e}")
    return new


def status_html(quiet: list[tuple[str, int]]) -> str:
    if not quiet:
        return ""
    items = ", ".join(f"{html.escape(f)}({n}일째)" for f, n in quiet)
    return ('<div class="src-status" style="max-width:1180px;margin:18px auto 30px;padding:0 16px;font-size:12px;'
            'color:#8a867c;line-height:1.6">출처 상태 · 오늘 못 받은 보조 출처: ' + items +
            f' — 해당 칸만 비어 있고 나머지는 정상입니다. {STREAK_DAYS}일 넘게 이어지면 맨 위에 알림이 뜹니다.</div>')


def inject_banner(page: str, fails: list[str] | None = None, state_dir=None) -> str:
    """맨 위 배너(뼈대 데이터 실패 + 오래 이어진 보조 출처 실패)와 맨 아래 출처 상태(나머지 보조 출처)를 넣는다.
    state_dir 을 주면 연속 실패 일수를 그 폴더에 기록해 판단하고, 안 주면 보조 출처도 배너에 올리지 않는다."""
    fails = FAILS if fails is None else fails
    st = update_streaks(state_dir, fails) if state_dir is not None else {}
    loud, quiet = [], []
    for f in fails:
        n = st.get(f, {}).get("n", 1)
        if not is_optional(f):
            loud.append(f)
        elif n >= STREAK_DAYS:
            loud.append(f"{f} ({n}일째)")
        else:
            quiet.append((f, n))
    b = banner_html(loud)
    if b:
        if "</header>" in page:
            page = page.replace("</header>", "</header>\n" + b, 1)
        else:
            page = page.replace('<div class="wrap">', '<div class="wrap">' + b, 1)
    q = status_html(quiet)
    if q:
        page = page.replace("</body>", q + "</body>", 1) if "</body>" in page else page + q
    return page
