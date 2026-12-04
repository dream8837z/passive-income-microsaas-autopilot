# 광고 제거 영향(R-07)

- 대상: index 정책(`microsaas_engine/index_policy.py`)으로 noindex(`noindex, follow`) 또는 다른 URL canonical이 된 페이지. 이 페이지에는 광고 스크립트·광고 슬롯·AdSense 계정 메타·앵커 예약을 넣지 않는다(`tests/test_no_ads_on_noindex.py`). 건수는 빌드마다 결과 JSON의 `index_policy`(`index`, `noindex`, `canonical`)와 step summary의 'WealthStack index policy' 표에 기록된다.
- 28일 수익·노출 합: needs_data(AdSense 보고서 미제공). 계획서 §10 기본 동작에 따라 제거 대상 URL의 수익·노출 비중을 0으로 기록하고 일괄 제거한다.
- 비중 > 20% 예외(클릭 상위 URL 누적 80% 광고 유지 + 디렉터리 변경 2회 분할 배포): 적용 안 함(데이터 대기).
- 데이터가 들어오면: 제거 대상 URL의 28일 수익·노출 합과 사이트 전체 대비 비중을 이 문서에 출처(보고서 이름·기간)와 함께 적고, 비중 > 20%면 위 예외 절차로 바꾼다. 출처 없는 수치는 적지 않는다.

## 재심사

- 상태: 미요청(U-4 대기). 정책 수정분 배포 후 소유자가 AdSense 정책 센터에서 '검토 요청'을 하면 결과와 날짜를 이 절에 적는다.
- 승인이면 index 페이지 광고 게재를 유지하고, 거절이면 유지 URL 광고를 즉시 제거한다(예외 미적용 상태에서는 유지 URL 없음).
