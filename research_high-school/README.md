# research_high-school — 고등학교 진학 가이드 (지역 탭)

- 페이지: https://hanlimy-sinkbig.github.io/reports/research_high-school/
- 탭: **양천구**(12곳, `#yangcheon`) · **잠원동**(서초구 잠원동 기준 강남·서초 학교군 27곳, `#jamwon`)
- 탭마다 ① 기본 정보·진학 실적 ② 분위기·입시 성향 ③ 입학 일정·방법
- 탭 추가: `web/curated.json` 의 `regions` 에 항목 하나(id·label·gus·문구·schools)를 넣고 push → 수집 스크립트와 페이지가 자동으로 따라감

## 데이터가 오는 곳
| 자료 | 파일 | 갱신 방법 |
|---|---|---|
| 주소·전화·홈페이지·남녀 구분·설립·개교일 | `schools.json` (gh-pages) | 페이지 **[업데이트]** 버튼 → NEIS 오픈 API |
| 올해 학년별 학급 수, 앞으로 90일 학사일정, 양천구 기타 고교 목록 | `schools.json` | 위와 같음 (**NEIS_API_KEY 필요**) |
| 학생·교사 수, 진학률, 서울대·의약학 실적, 평가·입시 성향, 고입 일정 | `web/curated.json`, `web/index.html` | 손으로 고쳐 main 에 push (페이지만 다시 게시) |
| 연·고·성·서·한·KAIST 합격 건수 (`schools[].major`: y·b(기준)·src·u{연,고,서강,성,한,KAIST,POSTECH}·note) | `web/curated.json` | 학교·언론 공개 자료를 손으로 옮김. 없는 학교는 `major` 생략 → '공개 자료 없음' |
| 학교알리미 공시 원본(선택) | `raw_schoolinfo/apiType_*.json` | `SCHOOLINFO_API_KEY` 가 있으면 저장만 함 |

## 자사고·특목고 경쟁률 (competition.py)
- 업데이트 버튼 때 서울교육소식 보도자료(enews.sen.go.kr)에서 「NNNN학년도 … 자기주도학습전형 원서접수 현황」 최신 글을 찾아 첨부 HWP/HWPX의 '최근 3개 학년도 자사고 원서접수 현황' 표를 읽음 → `competition.json`
- 대상: `curated.json` 에서 type 에 자사고·외고·국제고·과학고가 들어간 학교. 일반전형(남/여 구분 학교는 따로)·사회통합전형의 모집정원·지원자, 지원율은 지원자÷정원으로 계산
- HWP 해석은 워크플로에서 `pip install pyhwp`(실패해도 다른 수집은 계속)
- 실패하면 지난 `competition.json` 유지, 무엇을 봤는지는 gh-pages `research_high-school/raw_comp/`(목록·글 HTML, 첨부 원본, diag.json)에 남음 → 사이트 구조가 바뀌면 이걸 보고 고침
- 교육청 발표는 매년 12월 원서 접수 마감 당일~다음 날

## 업데이트 버튼 동작
1. 버튼 → GitHub API로 `research_high-school` 워크플로 실행 (`workflow_dispatch`)
2. 실행이 끝날 때까지 10초마다 확인 → gh-pages 반영 후 새 `schools.json` 을 다시 읽어 화면 갱신
3. 처음 한 번 GitHub 토큰을 물어봅니다: Fine-grained 토큰, 저장소 `reports` 만, 권한 **Actions: Read and write**.
   토큰은 그 기기 브라우저(localStorage)에만 저장되고 페이지·저장소에는 올라가지 않습니다.
   토큰 없이 하려면 Actions 탭 → research_high-school → Run workflow.

## 처음 설정
1. NEIS 인증키 발급: https://open.neis.go.kr → 활용가이드 → 인증키 신청 (즉시 발급)
2. 저장소 Settings → Secrets and variables → Actions → `NEIS_API_KEY` 등록
   - 키가 없어도 동작하지만 학교별 기본정보(주소·전화·홈페이지·남녀 구분)만 받습니다.
3. (선택) 학교알리미 공시 OpenAPI 키 → `SCHOOLINFO_API_KEY`. 받을 공시 종류는 Variables `SCHOOLINFO_API_TYPES`(쉼표 구분, 기본 `0`).
   원본을 저장해 두므로 필드 이름을 확인한 뒤 학생 수·졸업생 진로를 화면에 연결하면 됩니다.

## 실패 처리
- 네트워크 요청은 `_shared/net_retry.py` 로 3번까지 재시도.
- NEIS에서 학교를 하나도 못 받으면 지난 `schools.json` 을 그대로 두고, `status.json` 에 실패를 기록 → 페이지 상단에 빨간 안내 표시.

## 로컬 실행
```
pip install -r research_high-school/requirements.txt
NEIS_API_KEY=... python research_high-school/update.py --site _site/research_high-school
```
