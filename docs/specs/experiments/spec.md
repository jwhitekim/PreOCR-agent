### Requirement: ExperimentRqOne
RQ1 실험은 SHALL 제안 시스템과 무처리·고정 파이프라인·Bui 등·DocRes의 CER/WER을 데이터 세트와 OCR 엔진별로 비교하고 Oracle 상한을 별도로 제시한다.

#### Scenario: 정확도 비교 보고
- GIVEN 동일한 평가 규약으로 산출한 각 방법의 결과가 있다
- WHEN RQ1을 분석한다
- THEN 합성 세트와 B-MOD 및 엔진별 결과를 구분하고 B-MOD는 easy/medium/hard와 전체를 함께 보고한다

### Requirement: ExperimentRqTwo
RQ2 실험은 SHALL OCR 신뢰도·사전 단어 비율과 실제 오류율의 관계를 평가하고 열화 유형·OCR 엔진별로 판단 신호의 유효성과 한계를 분석한다.

#### Scenario: 신호가 오류를 대변하지 못한 경우
- GIVEN 검증에서 고정한 판단 신호와 테스트 평가 오류율이 있다
- WHEN RQ2를 분석한다
- THEN 신호와 실제 CER의 일치도 및 불일치 사례를 열화·엔진별로 보고하고 테스트 결과로 신호를 다시 튜닝하지 않는다

### Requirement: ExperimentAblations
Ablation 실험은 SHALL 반성 없이 한 번만 결정한 경우와 OCR 결과 없이 이미지만 사용한 경우를 전체 시스템과 비교한다.

#### Scenario: 필수 구성요소 제거 실험
- GIVEN 전체 시스템과 두 가지 필수 ablation 실행이 준비되어 있다
- WHEN 같은 평가 대상과 OCR 설정에서 비교한다
- THEN 반성과 OCR 피드백 제거에 따른 정확도·비용 차이를 각각 보고한다

#### Scenario: 선택적인 오픈 VLM 교체
- GIVEN 오픈 VLM 교체 실험을 수행하기로 선택했다
- WHEN 교체 모델로 비교 실험을 실행한다
- THEN 사용 모델·설정을 기록하고 필수 ablation과 구분하여 결과를 보고한다

### Requirement: ExperimentCostReport
비용 분석은 SHALL 이미지당 OCR 호출 수·VLM 호출 수·처리 시간을 보고하고 B-MOD의 사진 단위 결정과 줄 단위 OCR 비용을 구분해 설명한다.

#### Scenario: 사진 그룹의 비용 집계
- GIVEN 사진별 전처리 결정과 줄별 OCR 실행 기록이 있다
- WHEN 방법별 비용을 비교한다
- THEN 집계 단위와 시간 측정 범위를 명시하여 호출 수와 처리 시간을 보고한다

### Requirement: ExperimentFailureAnalysis
실패 분석은 SHALL 무처리보다 정확도가 악화된 사례를 열화 유형과 OCR 엔진별로 분석한다.

#### Scenario: 성능 악화 원인 확인
- GIVEN 무처리보다 오류가 늘어난 이미지와 전처리·점수 이력이 있다
- WHEN 실패 사례를 정리한다
- THEN 이미지 열화·적용 필터·OCR 엔진·판단 신호와 실제 오류의 관계를 근거로 한계를 설명한다

### Requirement: ExperimentHeldOutEvaluation
실험 절차는 SHALL B-MOD valid를 테스트 전용으로 유지하고 별도 검증에서 설정을 확정하며 작은 예비 결과와 본 실험 결과를 구분한다.

#### Scenario: 본 실험 설정 확정
- GIVEN B-MOD valid와 원본이 분리된 검증 데이터가 있다
- WHEN 전처리·판단 신호·에이전트 설정을 선택한다
- THEN 검증 평가만 사용하여 설정을 고정한 뒤 테스트를 수행한다

#### Scenario: 예비 결과 인용
- GIVEN valid easy 일부 255줄의 무처리 예비 결과를 인용한다
- WHEN 결과 문서나 보고서를 작성한다
- THEN EasyOCR CER 24.1%·WER 51.3%와 Tesseract CER 37.0%·WER 43.8%를 작은 표본의 예비치로 표시하고 본 실험 성능으로 일반화하지 않는다
