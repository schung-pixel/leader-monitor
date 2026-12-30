# 주도업종 모니터 (개인용)

대시보드(설치형 웹앱): https://schung-pixel.github.io/leader-monitor/

매 거래일 장 마감 후 GitHub Actions가 KOSPI, KOSDAQ 종목(시가총액 1,000억원 이상 보통주)을 스크리닝해 주도 업종과 종목 후보를 `data/`에 쌓습니다. 다음 날 아침 Claude 예약 작업이 최신 결과를 읽고 해석을 붙여 메일로 보냅니다.

## 데이터

| 항목 | 출처 |
|---|---|
| 종목 목록, 시가총액, 일봉(수정주가), 업종, 테마(약 260개), 지수 | 네이버 |
| 외국인, 기관 순매수 | 네이버 종목별 매매동향(수량 x 종가 근사) |
| EPS 컨센서스 추이 | 와이즈리포트(FnGuide) 2027년 |

- NH(나무) API는 GitHub 실행 서버에서 연결이 자주 끊겨 2026-12-30에 뺐습니다. 이전 자료의 외국인 순매수는 NH 집계라 네이버 값과 차이가 있습니다(기관은 같음).
- 당일 수급은 장 마감 뒤 늦게 올라옵니다. 수집 때 없으면 직전 거래일까지의 20일로 계산하고(`meta.json`의 `flow_asof`), 다음 정기 실행에서 다시 계산합니다.
- 수급을 받지 못한 날에는 확정을 내지 않습니다.

## 판정 기준

- **RS**: 3, 6, 9, 12개월 수익률을 0.4, 0.2, 0.2, 0.2로 가중한 뒤 백분위(1~99)
- **후보**: RS 80 이상, RS선(종목/지수)이 1년 고점의 95% 이상, 20일 평균 거래대금 30억원 이상, 50일선 위
- **확정**: 후보 + 52주 고점의 90% 이상 + 2027 EPS 3개월 상향 + 같은 업종 후보 3개 이상 + 외국인 또는 기관 20일 순매수
- **이익선행**: 2027 EPS 3개월 +10% 이상, 1개월 하향 없음, RS 80 미만
- **교체 경고**: 후보 이상 종목의 EPS 1개월 하향, RS선 고점 대비 10% 이상 이탈, 거래량 없는 신고가
- **테마**: 대상 종목 6개 이상인 테마만 점수화. 구성이 많이 겹치면(자카드 0.4 이상 또는 작은 쪽의 70% 이상) 점수가 높은 테마로 묶음. 주 화면은 테마, 업종은 보조
- **업종 점수**: 신고가 비율 25, RS선 신고가 비율 20, RS 중앙값 20, EPS 상향 비율 20, 거래대금 증가 15 (각 백분위)

기준값은 `monitor/analyze.py` 상단에서 바꿀 수 있습니다.

## 설정

1. Actions 탭 → daily-leader-monitor → Run workflow로 수동 실행해 확인
2. 정기 실행: 평일 18:20, 21:20, 00:20, 03:20 KST(GitHub 지연 대비). 종가 기준 결과가 이미 있으면 바로 종료하고, 16시 전에 실행되면 직전 거래일을 기준일로 사용

## 산출물

- `data/daily/YYYYMMDD/report.md`: 요약 보고서
- `data/daily/YYYYMMDD/stocks.csv.gz`: 종목별 전체 지표
- `data/daily/YYYYMMDD/industries.csv`: 업종 집계
- `data/daily/YYYYMMDD/themes.csv`, `theme_drivers.json`, `theme_members.json`: 테마 점수, 내부 분해, 구성 종목
- `data/daily/YYYYMMDD/meta.json`: 생성 시각과 종가 기준 여부
- `data/latest.json`: 최신 기준일
- `data/reasons.json`: 아침 메일 작업이 조사한 상승 이유 기록
- `data/dashboard/index.json`: 웹앱용 날짜 간 요약(업종 순위 추이, 단계 이력)
- `index.html`, `sw.js`, `manifest.webmanifest`: 웹앱(GitHub Pages, main 브랜치 루트)

## 유의

- 네이버와 와이즈리포트는 공식 API가 아니어서 예고 없이 막히거나 형식이 바뀔 수 있습니다.
- 규칙 기반 신호이며 투자 판단을 대신하지 않습니다.


## 급등 묶음(주도 전 단계)
- 감지(monitor/surge.py): 당일 +10% 이상, 거래량 20일 평균의 2.5배 이상, 거래대금 10억원 이상 종목이 같은 업종이나 겹치는 테마(80종목 이하)로 5개 이상 묶이면 기록합니다.
- 추적: data/surges/track.json(코드만 씀). 20거래일 동안 바구니 평균 수익률, 신고가, RS선 신고가, 후보 수를 매일 갱신하고, 후보가 3개 이상으로 늘면 "주도 전환", 20거래일이 지나면 "종료(주도 미전환)"로 닫습니다.
- 명명: data/surges/names.json(아침 작업의 Claude만 씀). 상승 논리로 이름, 하위 분류, 계기를 붙입니다. 같은 이름이 두 번 나오면 data/surges/baskets.json 에 고정 바구니로 저장합니다.
- 주도 판정(신고가, RS선, EPS)과는 별개이며, 메일과 대시보드에서 주도 테마 위에 따로 보여 줍니다.

## 공개 브리핑 페이지(Muse Space 연동)

- 아침 메일을 만들 때 같은 내용이 `brief/`에 자동 저장되고 푸시됩니다(`monitor/publish.py`). 끄려면 `python -m monitor.mail --no-publish`.
- 원문 화면: https://schung-pixel.github.io/leader-monitor/brief/ , 전문 텍스트: `brief/latest.txt`, JSON: `brief/latest.json`
- 지난 호: `brief/archive/`에 기준일별로 쌓입니다(20261222 호부터). 목록은 `archive/index.html`, `archive/list.json`
