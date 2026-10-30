### Requirement: AgentPlanningContext
VLM 에이전트는 SHALL Gemini를 temperature 0으로 사용하여 이미지·OCR 텍스트·신뢰도에서 열화를 인식하고 허용된 필터·파라미터·순서를 계획한다.

#### Scenario: 초기 인식과 계획
- GIVEN 입력 이미지와 초기 고정 OCR 결과가 있다
- WHEN 인식과 스케줄링을 수행한다
- THEN 허용 도구·3단계 파라미터·최대 3단계 조합을 따르는 계획을 만들고 사용 모델 ID와 실험 날짜를 기록한다

### Requirement: AgentExecutionCycle
VLM 에이전트는 SHALL 인식→스케줄링→실행→반성→재스케줄링→종료 흐름에서 전처리·고정 OCR 결과와 판단 점수를 다음 결정에 연결한다.

#### Scenario: 실행 후 재계획
- GIVEN 실행할 전처리 계획과 보존된 상태가 있다
- WHEN 전처리와 OCR 실행 후 반성에서 계속 탐색하기로 한다
- THEN 실행 결과·판단 점수·유지 또는 복구 이력을 다음 스케줄링에 전달한다

### Requirement: AgentSignalRollback
VLM 에이전트는 SHALL 판단 신호가 개선된 상태를 유지하고 개선되지 않은 시도는 이전 보존 상태로 rollback하며 VLM의 주관적 개선 판단으로 이를 바꾸지 않는다.

#### Scenario: 개선되지 않은 결과 복구
- GIVEN 이전 상태와 새 시도의 OCR 결과 및 판단 점수가 있다
- WHEN 확정된 점수 비교 규칙에서 개선되지 않은 것으로 판정한다
- THEN 이전 이미지·전처리 이력·OCR 결과·점수의 대응을 복구하고 VLM이 개선되었다고 설명해도 새 상태를 유지하지 않는다

#### Scenario: 개선된 결과 유지
- GIVEN 새 시도가 판단 신호에서 개선된 것으로 판정된다
- WHEN 반성을 수행한다
- THEN 새 이미지·전처리 이력·OCR 결과·점수를 대응하는 상태로 유지한다

### Requirement: AgentTermination
VLM 에이전트는 SHALL 개선 정체 또는 OCR 호출 예산 도달 시 탐색을 종료하고 방문한 상태 중 최고 판단 점수의 OCR 결과를 반환한다.

#### Scenario: 예산 또는 정체로 종료
- GIVEN 호출 예산과 정체 판정 규칙이 구현 시 확정되어 있다
- WHEN 예산에 도달하거나 개선 정체 조건을 만족한다
- THEN 추가 탐색을 종료하고 최고 판단 점수 상태의 결과와 전처리 이력을 반환한다

### Requirement: AgentPhotoPolicy
VLM 에이전트는 SHALL B-MOD에서 같은 촬영 사진의 줄 묶음에 대해 하나의 전처리 계획을 결정하고 그 사진의 모든 대상 줄에 같은 계획을 적용한다.

#### Scenario: 같은 사진의 여러 줄 처리
- GIVEN photo_id가 같은 B-MOD 줄 이미지들이 있다
- WHEN 사진 그룹의 전처리를 결정하고 실행한다
- THEN 원본 페이지 사진 없이 줄 묶음을 이용해 결정하며 모든 대상 줄에 같은 필터 순서와 파라미터를 적용한다
