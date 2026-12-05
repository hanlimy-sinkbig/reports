# daily_digest — 데일리 리포트 통합 페이지

- 페이지: https://hanlimy-sinkbig.github.io/reports/ (상단 탭: 📈 시장 브리핑 · 🤖 AI 뉴스 · 🎓 교육·입시 · ⚾ 야구 · 🍚 오늘의 식단)
- 실행: `.github/workflows/daily_digest.yml` — 매일 06:30 KST에 5개 생성기를 차례로 실행한 뒤 `digest.py`로 통합 페이지를 만들어 게시

## 동작
1. 각 생성기는 예전처럼 `_site/<이름>/index.html`, `latest.pdf`, `latest.json`, `archive/`를 만듭니다.
2. `digest.py`가 새로 만든 `index.html`을 `page.html`로 옮기고, 그 자리에 통합 페이지의 해당 탭(`/reports/#<이름>`)으로 보내는 안내 페이지를 둡니다 → 옛 주소·즐겨찾기 그대로 동작.
3. 탭은 `<이름>/page.html`을 iframe으로 띄웁니다(각 리포트의 디자인·스크립트를 그대로 유지). 마지막으로 본 탭을 기억합니다.
4. `digest.json`에 탭별 마지막 갱신 시각과 오늘 결과를 기록 → 탭 아래 작은 글씨로 표시
   - `⚠ 오늘 실패`: 생성 실패, 마지막으로 만든 리포트를 보여줌 (작업은 실패로 끝나 GitHub 실패 메일 발송)
   - `휴장`: 시장 브리핑이 주말·한미 동시 휴장일이라 건너뜀
5. 리서치 저장소로 옮긴 포트폴리오 대시보드·고교 진학 가이드의 옛 주소는 새 주소로 보냅니다.

## 바뀌지 않는 것
- 시장 브리핑 PDF: `https://hanlimy-sinkbig.github.io/reports/daily_market-brief/latest.pdf`, `latest.json` (아이패드 단축어 경로 그대로)
- 각 리포트의 지난 리포트: `/reports/<이름>/archive/`

## 탭 추가
`digest.py`의 `REPORTS`에 한 줄 추가 + 워크플로에 생성 단계(id)와 `OUTCOME_<이름 대문자>` 환경변수 추가.
