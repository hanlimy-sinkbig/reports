# reports

GitHub Actions가 자동으로 만드는 개인 리포트 모음입니다. 결과는 GitHub Pages로 게시됩니다.

- **통합 페이지: https://hanlimy-sinkbig.github.io/reports/** — 상단 탭으로 5개 리포트 전환, 매일 06:17(늦으면 07:47 예비) 한 번에 생성 (`daily_digest`)
  - 📈 시장 브리핑 (평일, 주말·한미 동시 휴장일은 직전 리포트) · 🤖 AI 뉴스 · 🎓 교육·입시 · ⚾ 야구 · 🍚 오늘의 식단
  - 옛 개별 주소(`/reports/daily_ai-news/` 등)는 통합 페이지의 해당 탭으로 이동
  - 시장 브리핑 PDF(단축어용): https://hanlimy-sinkbig.github.io/reports/daily_market-brief/latest.pdf
- 포트폴리오 대시보드·고등학교 진학 가이드는 2026-12 [research 저장소](https://github.com/hanlimy-sinkbig/research)로 옮김 (옛 주소는 새 주소로 이동)
  - https://hanlimy-sinkbig.github.io/research/portfolio-dashboard/
  - https://hanlimy-sinkbig.github.io/research/high-school/

## 이름 규칙
- 모두 소문자. 구획 사이는 `_`, 한 구획 안 단어 사이는 `-` → `<주기>_<주제>`
- 예: `daily_market-brief`, `daily_ai-news`, `weekly_kids-edu`, 일회성 조사·수동 갱신은 `research_<주제>`
- 리포트 하나 = 폴더 하나(`<이름>/`) + 게시 경로 하나(`/reports/<이름>/`). 데일리 리포트는 워크플로 하나(`daily_digest.yml`)에서 함께 생성

## 구조
```
main 브랜치 (코드만)                      gh-pages 브랜치 (결과물, 매번 이력 없이 덮어씀)
├── .github/workflows/daily_digest.yml    ├── index.html               통합 페이지 (상단 탭)
├── _shared/net_retry.py  (공통 재시도)   ├── digest.json              탭별 갱신 시각·결과
├── daily_digest/digest.py (통합 페이지)  └── <이름>/                  리포트마다 같은 구조
└── <이름>/                                   ├── page.html            오늘 웹페이지 (탭 안에 표시)
    ├── *.py                                  ├── index.html           옛 주소 → 통합 페이지 탭으로 이동
    ├── requirements.txt                      ├── latest.pdf           오늘 PDF
    └── README.md                             ├── latest.json          단축어용 파일명·날짜 정보
                                              └── archive/             지난 웹페이지 (최근 365일)
```
- `<이름>` = `daily_market-brief`, `daily_ai-news`, `daily_edu-insight`, `daily_baseball-insight`, `daily_meal-plan`
- 그 밖의 브랜치: `journal`·`market-data`(포트폴리오, research 저장소로 옮겨 더는 쓰지 않음), `data/*`·`theme/*`(지난 작업 브랜치)

## 새 리포트 추가 규칙
- 데일리 리포트는 `daily_digest.yml`에 생성 단계를 추가하고 `daily_digest/digest.py`의 `REPORTS`에 탭을 추가합니다 (`daily_digest/README.md`).
- 따로 도는 워크플로를 만들 때는 반드시 ① 기존 gh-pages 게시본을 먼저 가져오고 ② 자기 폴더만 바꾼 뒤 ③ `concurrency: gh-pages`로 게시해야 다른 리포트가 지워지지 않습니다.
- 네트워크 요청은 `_shared/net_retry.py`의 `NR.retry()`로 감싸고, 끝내 실패하면 `NR.fail("항목 이름")`으로 기록한 뒤 `NR.inject_banner(page)`로 페이지에 안내를 넣습니다.
- 뉴스 피드는 `_shared/feeds.py`(`F.fetch`·`F.gnews`·`F.query_regex`·`F.merge`)로 읽습니다. 2026-12 출처 확대로 탭마다 언론사 RSS와 구글 뉴스 `site:` 검색을 더했고, 각 리포트의 `*_FEEDS` 목록에 한 줄 추가하면 출처가 늘어납니다. 피드 하나가 막히면 그 피드만 비고 맨 아래 '출처 상태'에 표시됩니다.
- 출처 신뢰도(2026-12): `_shared/outlets.py`에 **허용 매체 목록과 등급**(주요=통신사·방송사·종합일간지·경제지 / 전문=분야 전문지 / 공식=기업·기관 발표 / 커뮤니티)이 있습니다. 구글 뉴스 **검색**으로 받은 기사는 이 목록에 있는 매체만 싣고(야구 탭 사회인야구 칸만 예외 — 목록 밖은 '기타' 표시), 기사 옆에 등급을 표시합니다. 페이지 맨 아래에 그날 목록 밖이라 뺀 기사 수와 많이 빠진 매체가 나오니, 넣고 싶은 매체가 보이면 `OUTLETS`에 도메인 한 줄을 추가하세요. 모든 탭에 방송 5사(KBS·MBC·SBS·JTBC·YTN)와 종합일간지 5곳(조선·중앙·동아·한겨레·경향) 기사를 구글 뉴스 `site:` 검색으로 더했습니다.
- 긴 목록 10줄 보기: `_shared/scroll10.py`의 `S10.inject(page, [(목록 상자, 줄)])`가 줄이 11개 넘는 목록을 10줄 높이로 줄이고 나머지는 목록 안에서 스크롤하게 합니다(표는 머리줄 고정). 시장 브리핑(용어 정리·주요 공시·뉴스), AI 뉴스(분야별 뉴스·공식 발표), 교육(공식 발표·일정 표·의대 정원 표·출처), 야구(뉴스·계약·이동 표)에 적용. 순위표·구단 정보처럼 한눈에 봐야 하는 표는 제외. 식단 탭은 자체 구현(전체 음식·뉴스).
- 매체 고루 뽑기: 뉴스 목록은 최신순으로 자르지 않고 `F.diverse()`로 **매체마다 1건씩 돌아가며** 뽑습니다(시장 뉴스·종목 뉴스 매체당 최대 2건, 교육·야구 3건, 식단 2건). 기사를 자주 올리는 통신사가 목록을 다 채우는 것을 막기 위한 것으로, 같은 언론사는 직접 피드든 구글 뉴스든 하나로 셉니다(`O.outlet`).

## 실패 처리 (`_shared/net_retry.py`)
- 연결 오류·시간 초과·429(요청 과다)·5xx는 최대 3번 시도(3초 → 6초 쉬고). 404처럼 다시 해도 같은 오류는 바로 포기.
- 끝내 못 받은 항목은 페이지 맨 위 노란 상자 **"⚠ 일부 데이터 없음"**과 PDF 첫 장에 이름이 나오고, 해당 칸은 "데이터 없음"으로 표시됩니다.
- 핵심 데이터가 통째로 없으면 빈 페이지로 덮어쓰지 않고 실패로 끝납니다 → 어제 페이지가 그대로 남고 GitHub이 실패 메일을 보냅니다.
  - 시장 브리핑: 나스닥·코스피 시세 둘 다 없음 / AI 뉴스: 기사 0건
  - 이때 그 탭에는 `⚠ 오늘 실패`가 표시되고, 나머지 리포트는 정상 게시됩니다.
