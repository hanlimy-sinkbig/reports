# daily_digest — 데일리 리포트 통합 페이지

- 페이지: https://hanlimy-sinkbig.github.io/reports/ (상단 탭: 📈 시장 브리핑 · 🤖 AI 뉴스 · 🎓 교육·입시 · ⚾ 야구 · 🍚 오늘의 식단)
- 맨 위 왼쪽 `리포트 | 리서치 | 업무_공개`로 다른 사이트와 오갑니다. 옆의 🌿 는 커밋 기록(리서치 사이트 `#git-history/reports`), 그 옆은 최종 갱신 시각(탭 중 가장 최근에 새로 만든 리포트)입니다. `digest.py` 를 고쳐 main 에 올리면 `digest_shell.yml` 이 게시본 index.html 만 다시 만들어 바로 반영합니다. 통합 페이지(셸)에만 있고 PDF로 인쇄하는 `page.html`에는 없습니다.
- 실행: `.github/workflows/daily_digest.yml` — 매일 06:17 KST(07:47 예비, 이미 돌았으면 건너뜀)에 5개 생성기를 차례로 실행한 뒤 `digest.py`로 통합 페이지를 만들어 게시

## 동작
1. 각 생성기는 예전처럼 `_site/<이름>/index.html`, `latest.pdf`, `latest.json`, `archive/`를 만듭니다.
2. `digest.py`가 새로 만든 `index.html`을 `page.html`로 옮기고, 그 자리에 통합 페이지의 해당 탭(`/reports/#<이름>`)으로 보내는 안내 페이지를 둡니다 → 옛 주소·즐겨찾기 그대로 동작.
3. 탭은 `<이름>/page.html`을 iframe으로 띄웁니다(각 리포트의 디자인·스크립트를 그대로 유지). 마지막으로 본 탭을 기억합니다.
4. `digest.json`에 탭별 마지막 갱신 시각과 오늘 결과를 기록 → 탭 아래 작은 글씨로 표시
   - `⚠ 오늘 실패`: 생성 실패, 마지막으로 만든 리포트를 보여줌 (작업은 실패로 끝나 GitHub 실패 메일 발송)
   - `휴장`: 시장 브리핑이 주말·한미 동시 휴장일이라 건너뜀
5. `print_pdf.py`가 각 탭의 `page.html`을 헤드리스 크롬으로 열어 그대로 인쇄해 `<이름>/latest.pdf`를 덮어씁니다 → **PDF가 항상 웹과 같은 내용**. 인쇄할 때만 밝은 화면으로 바꾸고, 접힌 섹션과 10줄 스크롤 목록을 모두 펼칩니다. 한 탭이 실패하면(예: 차트 라이브러리를 못 받음) 그 탭은 생성기가 그린 예전 방식 PDF가 남고, 작업은 실패로 끝나 메일이 옵니다.
6. 리서치 저장소로 옮긴 포트폴리오 대시보드·고교 진학 가이드의 옛 주소는 새 주소로 보냅니다.

## 바뀌지 않는 것
- 탭별 PDF 주소(단축어에 추가할 때): `https://hanlimy-sinkbig.github.io/reports/<이름>/latest.pdf` — 파일명·월은 같은 폴더의 `latest.json`(`pdf_name`, `month`)
- 시장 브리핑 PDF: `https://hanlimy-sinkbig.github.io/reports/daily_market-brief/latest.pdf`, `latest.json` (아이패드 단축어 경로 그대로)
- 각 리포트의 지난 리포트: `/reports/<이름>/archive/`

## 탭 추가
`digest.py`의 `REPORTS`에 한 줄 추가 + 워크플로에 생성 단계(id)와 `OUTCOME_<이름 대문자>` 환경변수 추가.
