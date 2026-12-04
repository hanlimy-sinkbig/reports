"""고등학교 진학 가이드(양천구 · 잠원동 탭) — 오픈 API로 기본 정보 갱신 + 페이지 게시

가져오는 것 (NEIS 교육정보 개방 포털, https://open.neis.go.kr)
  - 학교기본정보(schoolInfo): 도로명주소·전화·홈페이지·남녀공학 구분·설립 구분·고교 유형·개교일
  - 학급정보(classInfo): 올해 학년별 학급 수                         ← 인증키 필요
  - 학사일정(SchoolSchedule): 오늘부터 90일 동안의 학교 행사         ← 인증키 필요
  - 탭(지역)별 구 전체 고교 목록(특성화고 포함)                        ← 인증키 필요
  인증키(NEIS_API_KEY)가 없으면 학교별로 한 번씩 조회해 기본정보만 받습니다(키 없이 받을 수 있는 건수가 적음).

선택: 학교알리미 공시 OpenAPI (SCHOOLINFO_API_KEY 가 있을 때만)
  - 응답 원본을 raw_schoolinfo/ 에 저장만 합니다. 필드 이름을 확인한 뒤 화면에 연결합니다(README 참고).

손으로 관리하는 자료(서울대 실적·평가·입시 성향 등)는 web/curated.json 에 있습니다.

출력 (gh-pages 의 research_high-school/)
  index.html, curated.json   페이지와 수동 자료 (web/ 복사)
  schools.json               API로 받은 기본 정보 (이번에 하나도 못 받으면 지난 파일 유지)
  status.json                마지막 시도 시각·성공 여부·실패 항목 (페이지 경고 표시용)
  competition.json           자사고·특목고 최근 3년 경쟁률 (competition.py, 교육청 보도자료 첨부 HWP)
  raw_comp/                  경쟁률 수집 때 본 원본·진단 정보

사용: python update.py --site _site/research_high-school
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "_shared"))
import net_retry as NR  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
NEIS = "https://open.neis.go.kr/hub/"
OFFICE = "B10"            # 서울특별시교육청
SKIP_EVENTS = {"토요휴업일", "여름방학", "겨울방학", "학년말방학", "방학"}   # 이름이 정확히 같을 때만 뺌


def log(msg: str) -> None:
    print(f"[high-school] {msg}", flush=True)


def neis(service: str, key: str | None, **params) -> list[dict]:
    """NEIS 조회. 결과 없음(INFO-200)은 빈 목록. 키가 있으면 1000건씩 끝까지 넘겨 받는다."""
    rows: list[dict] = []
    page = 1
    while True:
        q = {"Type": "json", "pIndex": page, "pSize": 1000 if key else 5, **params}
        if key:
            q["KEY"] = key

        def call():
            r = requests.get(NEIS + service, params=q, timeout=30)
            r.raise_for_status()
            return r.json()

        js = NR.retry(call, f"NEIS {service}")
        if service not in js:                                   # {"RESULT": {"CODE": "INFO-200", ...}}
            code = js.get("RESULT", {}).get("CODE", "")
            if code == "INFO-200":
                return rows
            raise RuntimeError(f"{service}: {js.get('RESULT')}")
        head, body = js[service][0]["head"], js[service][1]["row"]
        total = head[0]["list_total_count"]
        rows += body
        if not key or len(rows) >= total or not body:
            return rows
        page += 1


def school_record(r: dict) -> dict:
    addr = " ".join(x for x in (r.get("ORG_RDNMA"), r.get("ORG_RDNDA")) if x).strip()
    home = (r.get("HMPG_ADRES") or "").strip()
    if home and not home.startswith("http"):
        home = "https://" + home
    fond = r.get("FOND_YMD") or ""
    return {
        "code": r["SD_SCHUL_CODE"],
        "name": r["SCHUL_NM"],
        "addr": addr,
        "tel": r.get("ORG_TELNO") or "",
        "homepage": home,
        "coedu": r.get("COEDU_SC_NM") or "",          # 남여공학 / 남 / 여
        "fond_sc": r.get("FOND_SC_NM") or "",         # 공립 / 사립
        "hs_type": r.get("HS_SC_NM") or "",           # 일반고 / 자율고 / 특성화고 ...
        "hs_detail": r.get("HS_GNRL_BUSNS_SC_NM") or "",
        "opened": f"{fond[:4]}-{fond[4:6]}-{fond[6:8]}" if len(fond) == 8 else "",
        "office": r.get("JU_ORG_NM") or "",
        "loaded": r.get("LOAD_DTM") or "",
    }


def collect(key: str | None, names: list[str], gus: list[str]) -> dict:
    today = dt.datetime.now(KST).date()
    out: dict = {"schools": {}, "others": []}

    # 1) 학교기본정보
    found: dict[str, dict] = {}
    if key:
        try:
            for r in neis("schoolInfo", key, ATPT_OFCDC_SC_CODE=OFFICE, SCHUL_KND_SC_NM="고등학교"):
                if any(g in (r.get("ORG_RDNMA") or "") for g in gus):
                    found[r["SCHUL_NM"]] = school_record(r)
        except Exception as e:  # noqa: BLE001
            NR.fail("NEIS 학교기본정보(구별 전체)", e)
    for n in names:                                        # 키가 없거나 위에서 빠진 학교는 이름으로 하나씩
        if n in found:
            continue
        try:
            rows = [r for r in neis("schoolInfo", key, ATPT_OFCDC_SC_CODE=OFFICE, SCHUL_NM=n) if r["SCHUL_NM"] == n]
            if rows:
                found[n] = school_record(rows[0])
            else:
                NR.fail(f"{n} 기본정보(검색 결과 없음)")
        except Exception as e:  # noqa: BLE001
            NR.fail(f"{n} 기본정보", e)

    for n, rec in found.items():
        if n not in names:
            out["others"].append({"name": n, "hs_type": rec["hs_type"], "coedu": rec["coedu"],
                                  "fond_sc": rec["fond_sc"], "addr": rec["addr"], "homepage": rec["homepage"]})
            continue
        out["schools"][n] = rec

    if not key:
        log("NEIS_API_KEY 없음 → 학급 수·학사일정은 건너뜀")
        return out

    # 2) 학급 수 (올해)
    ay = str(today.year if today.month >= 3 else today.year - 1)
    out["ay"] = ay
    for n, rec in out["schools"].items():
        try:
            rows = neis("classInfo", key, ATPT_OFCDC_SC_CODE=OFFICE, SD_SCHUL_CODE=rec["code"], AY=ay)
            by: dict[str, int] = {}
            for r in rows:
                g = str(r.get("GRADE") or "?")
                by[g] = by.get(g, 0) + 1
            rec["classes"] = {"total": sum(by.values()), "by_grade": dict(sorted(by.items()))}
        except Exception as e:  # noqa: BLE001
            NR.fail(f"{n} 학급 수", e)

    # 3) 학사일정 (오늘~90일)
    to = today + dt.timedelta(days=90)
    for n, rec in out["schools"].items():
        try:
            rows = neis("SchoolSchedule", key, ATPT_OFCDC_SC_CODE=OFFICE, SD_SCHUL_CODE=rec["code"],
                        AA_FROM_YMD=today.strftime("%Y%m%d"), AA_TO_YMD=to.strftime("%Y%m%d"))
            ev = []
            for r in rows:
                name = (r.get("EVENT_NM") or "").strip()
                d = r.get("AA_YMD") or ""
                if not name or name in SKIP_EVENTS or len(d) != 8:
                    continue
                ev.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "event": name})
            rec["schedule"] = sorted({(e["date"], e["event"]): e for e in ev}.values(), key=lambda e: e["date"])[:20]
        except Exception as e:  # noqa: BLE001
            NR.fail(f"{n} 학사일정", e)
    return out


def schoolinfo_raw(key: str, site: Path) -> None:
    """학교알리미 공시 원본 저장(선택). apiType 목록은 SCHOOLINFO_API_TYPES (쉼표 구분, 기본 0)."""
    raw = site / "raw_schoolinfo"
    raw.mkdir(parents=True, exist_ok=True)
    year = str(dt.datetime.now(KST).year)
    for t in [x.strip() for x in os.environ.get("SCHOOLINFO_API_TYPES", "0").split(",") if x.strip()]:
        try:
            def call():
                r = requests.get("https://www.schoolinfo.go.kr/openApi.do", timeout=40, params={
                    "apiKey": key, "apiType": t, "schulKndCode": "04", "sidoCode": "11", "sggCode": "11470",
                    "pbanYr": year})
                r.raise_for_status()
                return r.json()
            js = NR.retry(call, f"학교알리미 apiType {t}")
            (raw / f"apiType_{t}.json").write_text(json.dumps(js, ensure_ascii=False, indent=1), encoding="utf-8")
            log(f"학교알리미 apiType {t}: {len(js.get('list') or [])}건 저장")
        except Exception as e:  # noqa: BLE001
            NR.fail(f"학교알리미 apiType {t}", e)


def write_indexes(site: Path, sub: str) -> None:
    head = ('<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<body style="font-family:-apple-system,sans-serif;padding:20px;line-height:1.8">')
    arch = site / sub / "archive"
    arch.mkdir(parents=True, exist_ok=True)
    (arch / "index.html").write_text(f'{head}<title>{sub}</title><h2>{sub}</h2>'
                                     '<p>이 페이지는 업데이트할 때마다 같은 자리에서 새로 고쳐지므로 지난 리포트가 없습니다.</p>'
                                     '<p><a href="../">← 페이지로</a></p>', encoding="utf-8")
    subs = sorted(d.name for d in site.iterdir() if d.is_dir() and (d / "index.html").exists())
    items = "".join(f'<li><a href="{d}/">{d}</a> · <a href="{d}/archive/">지난 리포트</a></li>' for d in subs)
    (site / "index.html").write_text(f'{head}<title>reports</title><h2>reports</h2><ul>{items}</ul>', encoding="utf-8")
    (site / ".nojekyll").touch()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True, help="출력 폴더 (gh-pages 의 research_high-school/)")
    ap.add_argument("--no-fetch", action="store_true", help="API 조회 없이 페이지만 복사")
    a = ap.parse_args()
    site = Path(a.site)
    site.mkdir(parents=True, exist_ok=True)

    for f in (HERE / "web").iterdir():
        if f.is_file():
            shutil.copy2(f, site / f.name)
    write_indexes(site.parent, site.name)
    if a.no_fetch:
        log("페이지만 복사")
        return 0

    curated = json.loads((HERE / "web" / "curated.json").read_text(encoding="utf-8"))
    names = list(dict.fromkeys(s["neis"] for r in curated["regions"] for s in r["schools"]))
    gus = list(dict.fromkeys(g for r in curated["regions"] for g in r.get("gus", [])))
    key = os.environ.get("NEIS_API_KEY") or None
    now = dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")

    data = collect(key, names, gus)
    got = len(data["schools"])
    status = {"attempted": now, "key_used": bool(key), "schools_found": got, "schools_expected": len(names),
              "fails": NR.FAILS, "ok": got > 0}
    if got:
        data.update({"generated": now, "source": "NEIS 교육정보 개방 포털", "key_used": bool(key)})
        (site / "schools.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"기본정보 {got}/{len(names)}개 학교, 기타 {len(data['others'])}곳, 실패 {len(NR.FAILS)}건")
    else:
        log("::warning::NEIS에서 학교를 하나도 받지 못했습니다 → 지난 schools.json 유지")
    try:                                   # 자사고·특목고 경쟁률(교육청 보도자료 HWP). 실패해도 지난 competition.json 유지
        import competition
        competition.run(site, curated)
    except Exception as e:  # noqa: BLE001
        NR.fail("자사고 경쟁률", e)
    status["fails"] = NR.FAILS
    sk = os.environ.get("SCHOOLINFO_API_KEY")
    if sk:
        schoolinfo_raw(sk, site)
        status["fails"] = NR.FAILS
    (site / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
