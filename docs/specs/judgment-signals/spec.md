### Requirement: JudgmentSignalInputs
판단 신호 계산기는 SHALL OCR 신뢰도와 사전 단어 비율을 산출·결합하여 전처리 전후 상태를 비교할 점수를 제공한다.

#### Scenario: 두 신호로 상태 비교
- GIVEN 전처리 전후의 OCR 텍스트와 엔진 신뢰도 목록이 있다
- WHEN 확정된 신호 계산 규칙을 적용한다
- THEN 두 상태의 신뢰도·사전 단어 비율과 비교 가능한 결합 점수를 얻는다

#### Scenario: 빈 출력 처리
- GIVEN OCR 텍스트 또는 신뢰도 목록이 비어 있다
- WHEN 신호를 계산한다
- THEN 검증에서 확정한 빈 출력 처리 규칙을 적용하여 상태 비교 결과를 반환한다

### Requirement: JudgmentCalibration
판단 신호 선택 절차는 SHALL 테스트와 분리된 검증셋에서 실제 CER과의 일치도를 비교하여 결합 방식을 확정한다.

#### Scenario: 결합 방식 선택
- GIVEN 검증셋의 후보 전처리 결과와 평가용 정답이 있다
- WHEN 후보 신호 결합 방식의 CER 일치도를 평가한다
- THEN 가장 일치도가 높은 방식을 선택하고 일치도 기준과 선택 설정을 기록한 뒤 테스트에서는 고정한다

### Requirement: JudgmentGroundTruthIsolation
판단 신호 계산기는 SHALL 추론 중 이미지와 OCR 결과에서 얻는 정보만 사용하고 정답 텍스트·실제 CER/WER·Oracle 선택 결과를 사용하지 않는다.

#### Scenario: 정답 없는 추론
- GIVEN 검증으로 확정한 설정과 평가 대상의 OCR 결과만 있다
- WHEN 추론 중 점수를 계산한다
- THEN 평가용 정답이나 Oracle 출력에 접근하지 않고 상태 유지·복구에 사용할 점수를 반환한다
