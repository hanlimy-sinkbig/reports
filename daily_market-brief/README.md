# daily_market-brief — 모닝 마켓 브리핑

평일 아침 GitHub Actions가 아래 5개 섹션 리포트를 만들어 GitHub Pages에 게시합니다.
PDF는 아이패드 단축어 자동화가 받아 아이클라우드 드라이브에 월별로 저장합니다.

| 섹션 | 내용 |
|---|---|
| ① 지수 | 나스닥 종합·코스피 6개월 캔들(20/60일선), S&P500·나스닥100·SOX·코스닥·VIX·미10년물·원달러, 자동 요약 |
| ② 섹터 히트맵 | 미국 대형주 46개 / 코스피 대형주 30개 트리맵(면적=시총, 색=전일 등락), 섹터 등락 막대 |
| ③ 주요 종목 차트 | '이상 움직임 점수'(전일 등락 ÷ 20일 평균 변동폭 × √거래량 배수)로 미국·한국 각 3종목 자동 선정 |
| ④ 선정 이유·뉴스 | 변동 크기·거래량·52주 고저·이평선 돌파 + Google News 최근 3일 기사 |
| ⑤ 연관 종목 분석 | 같은 업종 + 공급망·한미 연관주 성과·60일 상관(한미 시차 반영)·해석 |
| ⑥ 주요 공시 | 최근 3일 미국 대형주 SEC 공시(8-K 항목 번역: 실적 발표·주요 계약·임원 변경 등) + 한국 대형주 DART 공시(잠정실적·공급계약·증자·자사주 등 '주요' 표시) |

2026-12 추가
- ① 지수 칸마다 최근 30거래일 추이선, **이번 주 일정**(FOMC·미국 CPI·고용보고서·한국은행 금리 결정은 `market_extra.py`의 `ECON`, 미국 대형주 실적일은 yfinance) — 시각은 한국 시간. `ECON`은 2027년 말까지 들어 있으니 해마다 다음 해 일정을 채워 넣으세요(지나면 페이지에 갱신 알림).
- ① '이번 주 일정' 아래 접이식 **용어 정리**(`glossary.py`, 약자 원래 이름 + 한 줄 쉬운 설명, 찾기 칸, 오늘 뉴스·공시·일정에 나온 용어엔 '오늘' 표시). 새 용어는 `GLOSSARY`에 한 줄 추가.
- ② 미국 섹터 ETF·국내 업종의 1일·1주·1개월·3개월 수익률 히트맵 표.
- ④ 선정 종목마다 최근 공시.
- 공시 출처: SEC `data.sec.gov`(키 없음), OpenDART(`DART_API_KEY` Secret, 종목코드→고유번호 표는 게시본 `dart_corp.json`에 30일 보관). 실패해도 해당 칸만 비고(맨 아래 '출처 상태') 나머지는 그대로.
- PDF 1쪽 요약에 '이번 주 일정' 한 줄. PDF·`latest.json` 경로는 그대로라 아이패드 단축어는 바꿀 필요 없음.

## 보는 곳
| 무엇 | 어디 |
|---|---|
| 오늘 웹페이지 | https://hanlimy-sinkbig.github.io/reports/#daily_market-brief (통합 페이지 탭) |
| 지난 웹페이지 (최근 365일) | https://hanlimy-sinkbig.github.io/reports/daily_market-brief/archive/ |
| 오늘 PDF | https://hanlimy-sinkbig.github.io/reports/daily_market-brief/latest.pdf |
| 지난 PDF | 아이클라우드 드라이브 `reports/daily_market-brief/YYYY-MM/MMDD_요일.pdf` |

## 실행 일정
- 매일 06:17 KST 통합 실행(07:47 예비)(`.github/workflows/daily_digest.yml`, 주말·휴장일은 스스로 건너뜀). GitHub 예약 실행은 늦어질 수 있어 보통 7시 전후 완료.
- 한국·미국이 모두 휴장이라 새 데이터가 없으면 건너뜁니다.
- 수동 실행: 저장소 **Actions → daily_market-brief → Run workflow** (`force` 체크 시 휴장일에도 생성)
- 선택: 저장소 Settings → Secrets → Actions 에 `ANTHROPIC_API_KEY` 를 넣으면 종목별 뉴스 요약 한 줄 추가

## 아이패드 단축어 (PDF → 아이클라우드)
`latest.json`에서 파일명(`pdf_name`, 예: `1113_금.pdf`)과 월(`month`, 예: `2026-11`)을 읽고,
`latest.pdf`를 받아 `iCloud Drive/reports/daily_market-brief/<month>/<pdf_name>`으로 저장합니다.
평일 08:00 개인용 자동화로 실행합니다("즉시 실행", 같은 이름이면 덮어쓰기).

## 로컬(맥) 실행도 가능
```bash
pip install -r requirements.txt
python market_brief.py --outdir <폴더>                 # latest.* + YYYY-MM/MMDD_요일.* (드라이브용)
python market_brief.py --layout site --outdir _site/daily_market-brief   # Pages용 구조
python market_brief.py --demo                          # 인터넷 없이 가상 데이터로 레이아웃 확인
```

## 커스터마이즈
- 종목 유니버스: `US_UNIVERSE`, `KR_UNIVERSE` / 연관 관계: `CROSS_LINKS`
- 보관 기간: 워크플로의 실행 명령에 `--keep-days 365` 조정
- 색상(상승=빨강, 하락=파랑): HTML은 CSS `--up/--down` (PDF는 웹페이지를 인쇄하므로 같은 색)

무료 데이터(Yahoo Finance·Google News)라 지연·누락이 있을 수 있습니다. 투자 판단 전 원 출처를 확인하세요.
