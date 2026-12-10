# daily_baseball-insight — 야구 인사이트 대시보드

매일 06:05(KST) 통합 실행(`daily_digest`)에서 한국·미국·일본 프로야구 순위와 주요 소식, 사회인야구 소식을 모아 게시합니다.

- 웹: https://hanlimy-sinkbig.github.io/reports/#daily_baseball-insight (통합 페이지 탭) · PDF `latest.pdf` · 단축어용 `latest.json`
- 섹션: ① 오늘의 헤드라인 ② KBO 순위·구단 정보·소식·스토브리그 ③ MLB 코리안리거·소식·최근 경기 결과·지구별 순위 ④ NPB 센트럴/퍼시픽 순위·구단 정보·소식(한국어+일본 현지) ⑤ 사회인야구·생활체육 야구 소식
- 데이터: KBO 기록실(koreabaseball.com), MLB Stats API(statsapi.mlb.com), NPB 공식(npb.jp), Google News RSS(제목·링크만)
- 비시즌(3월 전)에는 지난 정규시즌 최종 순위를 보여 줍니다. 사이트 구조가 바뀌어 순위를 못 가져오면 해당 칸에 안내와 출처 링크가 나옵니다.
- **게임차 막대**: KBO·NPB 순위표의 게임차 칸에 1위와의 거리를 막대로 표시합니다.
- **순위 변화**(KBO): 경기 수가 바뀐 날만 `ranks.json`(게시본)에 순위를 쌓아 3일치 이상이면 선 그래프(범프 차트)로 그립니다. 비시즌에는 쌓이지 않습니다(NPB 순위도 함께 기록).
- **스토브리그 계약 현황**(KBO): 기사 제목에서 '○년 총액 ○억', '○만 달러', 트레이드를 뽑아 `deals.json`에 60일치 쌓습니다(검색어 `KBO_DEAL_QUERY`). 같은 팀·같은 금액은 한 번만.
- **코리안리거 이동·MLB FA 영입**: MLB Stats API 거래 기록(최근 30일)에서 출생국이 한국인 선수를 자동으로 고르고(`KOREAN_EXTRA`로 추가 가능), 최근 7일 메이저 계약 FA 영입을 보여 줍니다.
- 구단 정보(연고지·홈구장)와 뉴스 검색어는 `baseball_data.py`에서 고칩니다.

로컬 실행: `pip install -r requirements.txt && python baseball_insight.py --outdir out/daily_baseball-insight` (`--demo` 가능)
