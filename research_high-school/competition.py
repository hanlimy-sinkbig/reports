"""자사고·외고·국제고 경쟁률(최근 3년) — 서울시교육청 보도자료에서 받아오기

[업데이트] 버튼(워크플로 수동 실행) 때 update.py 가 부릅니다.

1. 서울교육소식 보도자료(enews.sen.go.kr) 목록에서
   'NNNN학년도 … 자기주도학습전형 원서접수 현황' 글을 찾고, 가장 최근 학년도 글을 엽니다.
   이 글의 첨부(한글 HWP/HWPX)에는 '최근 3개 학년도 고입 자사고 인터넷 원서접수 현황' 표가 들어 있습니다.
2. 첨부를 내려받아 표를 읽습니다.  HWP(옛 형식) → pyhwp 의 hwp5html,  HWPX → zip 안의 XML.
3. 페이지에 나오는 자사고·특목고(curated.json 의 type 에 '자사고' 등이 들어간 학교)만 골라
   competition.json 으로 씁니다.  일반전형·사회통합전형의 모집정원·지원자·지원율.

실패해도 지난 competition.json 은 그대로 둡니다.  무엇을 봤는지는 raw_comp/ 에 남깁니다
(목록·글 HTML, 첨부 원본, 표 텍스트, diag.json) — 사이트 구조가 바뀌었을 때 고치는 근거입니다.
"""
from __future__ import annotations

import datetime as dt
import html as H
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import net_retry as NR  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
BASE = "https://enews.sen.go.kr"
LIST = BASE + "/news/list.do"
VIEW = BASE + "/news/view.do?bbsSn={sn}&step1=3&step2=1"
KNOWN = [190368, 187948, 180139]          # 2026·2025·2023학년도 글 (목록 검색이 안 될 때 마지막 수단)
TITLE = re.compile(r"(20\d\d)\s*학년도[^<>\n]{0,60}?자기주도\s*학습\s*전형[^<>\n]{0,15}?원서\s*접수\s*현황")
TYPES = ("자사고", "자율형", "외고", "외국어고", "국제고", "과학고", "영재")
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "Mozilla/5.0 (reports research_high-school; +https://github.com/hanlimy-sinkbig/reports)"


def log(msg: str) -> None:
    print(f"[competition] {msg}", flush=True)


def get(url: str, label: str, **kw) -> requests.Response:
    def call():
        r = SESSION.get(url, timeout=30, **kw)
        r.raise_for_status()
        return r
    return NR.retry(call, label)


def text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def norm(name: str) -> str:
    """'세화여자고등학교' / '세화여고' / '세 화 여 고' → '세화여고'."""
    n = re.sub(r"\s+", "", name)
    n = n.replace("고등학교", "고").replace("여자고", "여고").replace("외국어고", "외고")
    return n


# ── 1. 보도자료 찾기 ─────────────────────────────────────────────
def scan_titles(page: str, found: dict, diag: list) -> int:
    n = 0
    for m in re.finditer(r"bbsSn=(\d+)", page):
        sn = int(m.group(1))
        t = TITLE.search(text_of(page[m.end(): m.end() + 800])[:220])
        if t and sn not in found:
            found[sn] = {"year": int(t.group(1)), "title": t.group(0), "sn": sn}
            n += 1
    return n


def find_releases(raw: Path, diag: dict) -> list[dict]:
    found: dict[int, dict] = {}
    tried: list = []
    first = ""
    try:
        first = get(LIST, "보도자료 목록", params={"step1": 3, "step2": 1}).text
        (raw / "list_1.html").write_text(first, encoding="utf-8")
        tried.append({"page": 1, "hits": scan_titles(first, found, tried)})
    except Exception as e:  # noqa: BLE001
        NR.fail("교육청 보도자료 목록", e)
    first_ids = set(re.findall(r"bbsSn=(\d+)", first))

    # 검색어로 한 번에 찾기(파라미터 이름을 몰라 흔한 것들을 시도)
    for kw in ({"searchKeyword": "원서접수 현황", "searchCondition": "1"}, {"srchWrd": "원서접수 현황"},
               {"keyword": "원서접수 현황"}, {"searchWrd": "원서접수 현황", "searchCnd": "0"}):
        if found:
            break
        try:
            page = get(LIST, "보도자료 검색", params={"step1": 3, "step2": 1, **kw}).text
            hits = scan_titles(page, found, tried)
            tried.append({"search": kw, "hits": hits, "same_as_first": set(re.findall(r"bbsSn=(\d+)", page)) == first_ids})
        except Exception as e:  # noqa: BLE001
            tried.append({"search": kw, "error": str(e)[:160]})

    # 페이지 넘기며 찾기 (12월 첫째~둘째 주 글이라 보통 앞쪽 몇 쪽 안에 있음)
    if not found:
        for pname in ("pageIndex", "page", "pageNo", "currentPage", "cpage"):
            try:
                p2 = get(LIST, "보도자료 2쪽", params={"step1": 3, "step2": 1, pname: 2}).text
            except Exception as e:  # noqa: BLE001
                tried.append({"param": pname, "error": str(e)[:160]})
                continue
            if set(re.findall(r"bbsSn=(\d+)", p2)) == first_ids:
                tried.append({"param": pname, "works": False})
                continue
            tried.append({"param": pname, "works": True})
            scan_titles(p2, found, tried)
            for p in range(3, 21):
                if found:
                    break
                try:
                    scan_titles(get(LIST, f"보도자료 {p}쪽", params={"step1": 3, "step2": 1, pname: p}).text, found, tried)
                except Exception as e:  # noqa: BLE001
                    tried.append({"param": pname, "page": p, "error": str(e)[:160]})
                    break
            break

    # 마지막 수단: 알고 있는 글 번호
    for sn in KNOWN:
        if sn in found:
            continue
        try:
            page = get(VIEW.format(sn=sn), f"보도자료 {sn}").text
            t = TITLE.search(text_of(page))
            if t:
                found[sn] = {"year": int(t.group(1)), "title": t.group(0), "sn": sn, "known": True}
        except Exception as e:  # noqa: BLE001
            tried.append({"known": sn, "error": str(e)[:160]})
    diag["list_tries"] = tried
    rel = sorted(found.values(), key=lambda r: (r["year"], r["sn"]), reverse=True)
    diag["releases"] = rel
    return rel


# ── 2. 첨부 내려받기 ─────────────────────────────────────────────
def attachment_candidates(page: str, page_url: str) -> list[str]:
    urls: list[str] = []
    for m in re.finditer(r"""(?:href|data-[\w-]+|src)\s*=\s*["']([^"'#][^"']*)["']""", page, re.I):
        u = H.unescape(m.group(1))
        if u.lower().startswith("javascript"):
            continue
        if re.search(r"(file|down|atch|attach)", u, re.I) and not re.search(r"\.(css|js|png|gif|svg|ico)(\?|$)", u, re.I):
            urls.append(urljoin(page_url, u))
    # onclick="fnDown('123','456')" 같은 호출: 인자로 흔한 다운로드 주소를 만들어 본다
    for fn, args in re.findall(r"""on\w+\s*=\s*["'](?:javascript:)?\s*(\w+)\s*\(([^)]*)\)""", page, re.I):
        a = [x.strip().strip("'\"") for x in args.split(",") if x.strip()]
        if not a or not re.search(r"(down|file|atch)", fn, re.I):
            continue
        for path in ("/common/file/download.do", "/file/download.do", "/news/fileDown.do", "/common/fileDown.do"):
            urls.append(f"{BASE}{path}?fileSn={a[0]}")
            if len(a) > 1:
                urls.append(f"{BASE}{path}?bbsSn={a[0]}&fileSn={a[1]}")
    return list(dict.fromkeys(urls))


def kind_of(data: bytes) -> str:
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "hwp"
    if data[:2] == b"PK":
        return "hwpx" if b"Contents/" in data[:4000] or b"mimetype" in data[:200] else "zip"
    if data[:4] == b"%PDF":
        return "pdf"
    return "other"


def download_attachment(page: str, page_url: str, raw: Path, diag: dict) -> tuple[Path, str] | None:
    cands = attachment_candidates(page, page_url)
    diag["attach_candidates"] = cands[:40]
    diag["onclick_calls"] = re.findall(r"""on\w+\s*=\s*["']([^"']{0,160})["']""", page, re.I)[:40]
    diag["hwp_mentions"] = [text_of(page[max(0, m.start() - 300): m.end() + 50])[-200:]
                            for m in re.finditer(r"\.hwpx?", page, re.I)][:6]
    for u in cands:
        try:
            r = SESSION.get(u, timeout=40, headers={"Referer": page_url})
            if r.status_code != 200 or len(r.content) < 1000:
                continue
            k = kind_of(r.content)
            if k in ("hwp", "hwpx", "zip", "pdf"):
                f = raw / f"attach.{ 'hwpx' if k == 'zip' else k}"
                f.write_bytes(r.content)
                diag["attach_used"] = {"url": u, "kind": k, "bytes": len(r.content)}
                return f, k
        except Exception as e:  # noqa: BLE001
            diag.setdefault("attach_errors", []).append(f"{u}: {str(e)[:120]}")
    return None


# ── 3. 표 읽기 ──────────────────────────────────────────────────
class Tables(HTMLParser):
    """HTML 의 <table> 을 [[셀 텍스트, ...], ...] 목록으로. rowspan 은 아래 행에 같은 값을 채운다."""

    def __init__(self):
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self.stack: list[dict] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.stack.append({"rows": [], "row": None, "cell": None, "span": {}})
        elif not self.stack:
            return
        elif tag == "tr":
            self.stack[-1]["row"] = []
        elif tag in ("td", "th"):
            t = self.stack[-1]
            if t["row"] is None:
                t["row"] = []
            t["cell"] = {"text": "", "rs": int(a.get("rowspan") or 1), "cs": int(a.get("colspan") or 1)}
        elif tag in ("br", "p") and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"]["text"] += " "

    def handle_data(self, data):
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"]["text"] += data

    def handle_endtag(self, tag):
        if not self.stack:
            return
        t = self.stack[-1]
        if tag in ("td", "th") and t["cell"] is not None:
            t["row"].append(t["cell"])
            t["cell"] = None
        elif tag == "tr" and t["row"] is not None:
            t["rows"].append(self._place(t, t["row"]))
            t["row"] = None
        elif tag == "table":
            self.tables.append(self.stack.pop()["rows"])

    @staticmethod
    def _place(t, cells):
        out: list[str] = []
        span = t["span"]                     # 열 위치 → [남은 행 수, 텍스트]
        col = 0
        it = iter(cells)
        cur = next(it, None)
        while cur is not None or any(c >= col and v[0] > 0 for c, v in span.items()):
            if col in span and span[col][0] > 0:
                out.append(span[col][1])
                span[col][0] -= 1
                col += 1
                continue
            if cur is None:
                break
            txt = re.sub(r"\s+", " ", cur["text"]).strip()
            for k in range(cur["cs"]):
                out.append(txt)
                if cur["rs"] > 1:
                    span[col + k] = [cur["rs"] - 1, txt]
            col += cur["cs"]
            cur = next(it, None)
        return out


def tables_from_hwp(f: Path, raw: Path, diag: dict) -> list[list[list[str]]]:
    exe = shutil.which("hwp5html")
    if not exe:
        diag["hwp_error"] = "hwp5html 없음 (pyhwp 설치 실패)"
        return []
    with tempfile.TemporaryDirectory() as td:
        p = subprocess.run([exe, "--output", td, str(f)], capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            diag["hwp_error"] = (p.stderr or p.stdout)[-600:]
            return []
        pages = sorted(Path(td).rglob("*.xhtml")) + sorted(Path(td).rglob("*.html"))
        htm = "\n".join(x.read_text(encoding="utf-8", errors="ignore") for x in pages)
    (raw / "attach.html").write_text(htm, encoding="utf-8")
    tp = Tables()
    tp.feed(htm)
    return tp.tables


def tables_from_hwpx(f: Path, raw: Path, diag: dict) -> list[list[list[str]]]:
    """HWPX: Contents/section*.xml 의 hp:tbl/hp:tr/hp:tc/hp:t (rowSpan·colSpan 은 hp:cellSpan)."""
    out: list[list[list[str]]] = []
    with zipfile.ZipFile(f) as z:
        xml = "\n".join(z.read(n).decode("utf-8", "ignore") for n in sorted(z.namelist())
                        if re.match(r"Contents/section\d+\.xml", n))
    (raw / "attach.xml").write_text(xml, encoding="utf-8")
    # XML 을 HTML 표 모양으로 바꿔 같은 파서를 쓴다
    h = re.sub(r"<(\w+:)?tbl\b[^>]*>", "<table>", xml)
    h = re.sub(r"</(\w+:)?tbl>", "</table>", h)
    h = re.sub(r"<(\w+:)?tr\b[^>]*>", "<tr>", h)
    h = re.sub(r"</(\w+:)?tr>", "</tr>", h)

    def tc(m):
        body = m.group(2)
        sp = re.search(r"cellSpan[^>]*colSpan=\"(\d+)\"[^>]*rowSpan=\"(\d+)\"", body)
        cs, rs = (sp.group(1), sp.group(2)) if sp else ("1", "1")
        txt = " ".join(re.findall(r"<(?:\w+:)?t\b[^>]*>([^<]*)</(?:\w+:)?t>", body))
        return f'<td colspan="{cs}" rowspan="{rs}">{H.escape(txt)}</td>'
    h = re.sub(r"<(\w+:)?tc\b[^>]*>(.*?)</(\w+:)?tc>", tc, h, flags=re.S)
    h = re.sub(r"<(?!/?(table|tr|td)\b)[^>]+>", "", h)
    tp = Tables()
    tp.feed(h)
    out = tp.tables
    return out


NUM = re.compile(r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?")


def parse_comp(tables: list[list[list[str]]], targets: dict[str, str], diag: dict) -> dict:
    """targets: 정규화 이름 → 페이지 표시 이름.  결과: {이름: {"일반"|"사회통합": {연도: {q,a,r}}}}"""
    res: dict = {}
    seen_rows: list = []
    for ti, rows in enumerate(tables):
        flat = " ".join(" ".join(r) for r in rows[:4])
        years = [int(y) for y in dict.fromkeys(re.findall(r"(20\d\d)\s*학년도", flat))]
        if not years:
            yy = [int("20" + y) for y in dict.fromkeys(re.findall(r"(?<!\d)'?(2\d)\s*학년도", flat))]
            years = yy
        if not years:
            continue
        cur_school = None
        for r in rows:
            joined = " ".join(r)
            names = [norm(c) for c in r[:3] if re.fullmatch(r"[가-힣]{1,10}고", norm(c))]
            if names:                           # 행의 학교 = 앞쪽 셀 중 마지막 학교 이름(위 행 rowspan 이 번진 경우 대비)
                n = names[-1]
                cur_school = next((d for k, d in targets.items() if n == k), None)
            if not cur_school:
                continue
            kind = "사회통합" if re.search(r"사회\s*통합|사통", joined) else ("일반" if "일반" in joined else None)
            sex = "남" if re.search(r"(^|\s)남(\s|$)|남학생", joined) else ("여" if re.search(r"(^|\s)여(\s|$)|여학생", joined) else "")
            label_cells = sum(1 for c in r if not NUM.fullmatch(c.replace(":1", "").replace(" ", "")) and c)
            nums = []
            for c in r[label_cells:] if label_cells < len(r) else []:
                c2 = c.replace(" ", "")
                m = re.fullmatch(r"(\d+(?:\.\d+)?)(?::1|대1)?", c2.replace(",", ""))
                if m:
                    nums.append(float(m.group(1)))
            if not kind or not nums:
                continue
            seen_rows.append({"table": ti, "school": cur_school, "kind": kind, "sex": sex, "cells": r})
            per = len(nums) // len(years) if len(nums) % len(years) == 0 else 0
            if per not in (2, 3):
                continue
            key = kind + (f"({sex})" if sex else "")
            slot = res.setdefault(cur_school, {}).setdefault(key, {})
            for i, y in enumerate(years):
                g = nums[i * per:(i + 1) * per]
                q, a = g[0], g[1]
                rt = round(a / q, 2) if q else None     # 표의 지원율 표기(%, :1)와 무관하게 직접 계산
                slot[str(y)] = {"q": int(q), "a": int(a), "r": rt}
    diag["matched_rows"] = seen_rows[:80]
    return res


# ── 4. 실행 ─────────────────────────────────────────────────────
def run(site: Path, curated: dict) -> None:
    raw = site / "raw_comp"
    raw.mkdir(parents=True, exist_ok=True)
    diag: dict = {"attempted": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")}
    targets = {norm(s["n"]): s["n"] for r in curated["regions"] for s in r["schools"]
               if any(t in s.get("type", "") for t in TYPES)}
    diag["targets"] = sorted(targets.values())
    out_f = site / "competition.json"
    ok = False
    try:
        rels = find_releases(raw, diag)
        for rel in rels[:2]:                         # 최신 글이 안 읽히면 그 전 해 글로
            url = VIEW.format(sn=rel["sn"])
            page = get(url, f"보도자료 {rel['sn']}").text
            (raw / f"view_{rel['sn']}.html").write_text(page, encoding="utf-8")
            att = download_attachment(page, url, raw, diag)
            if not att:
                NR.fail(f"{rel['year']}학년도 경쟁률 첨부 내려받기")
                continue
            f, k = att
            tables = tables_from_hwp(f, raw, diag) if k == "hwp" else tables_from_hwpx(f, raw, diag) if k in ("hwpx", "zip") else []
            diag["tables"] = [{"rows": len(t), "head": t[:3]} for t in tables][:20]
            comp = parse_comp(tables, targets, diag)
            if comp:
                years = sorted({y for s in comp.values() for kd in s.values() for y in kd})
                out = {"generated": diag["attempted"], "source": {"title": rel["title"], "url": url, "year": rel["year"]},
                       "years": years, "schools": comp}
                out_f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
                log(f"{rel['title']}: {len(comp)}개 학교, {years}")
                ok = True
                break
            NR.fail(f"{rel['year']}학년도 경쟁률 표 해석")
        if not rels:
            NR.fail("경쟁률 보도자료 찾기")
    except Exception as e:  # noqa: BLE001
        NR.fail("자사고 경쟁률", e)
        diag["error"] = str(e)[:400]
    diag["ok"] = ok
    (raw / "diag.json").write_text(json.dumps(diag, ensure_ascii=False, indent=1), encoding="utf-8")
    if not ok:
        log("::warning::자사고 경쟁률을 새로 받지 못했습니다 → 지난 competition.json 유지 (raw_comp/diag.json 참고)")
