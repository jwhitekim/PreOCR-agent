# OCR-ACI 요구사항 v0.5

### Requirement: AciOpenHandsSpecialization
OpenHands 실행 체계는 SHALL ACI 없는 조건과 + OCR-ACI 조건에 같은 LLM·CodeActAgent·공통 실행 설정을 적용하고 + OCR-ACI 조건에만 도구 패키지·지침·전문 이미지를 추가한다.

#### Scenario: 전문화 조건의 격리
- GIVEN OpenHands의 ACI 없는 조건과 + OCR-ACI 조건이 있다
- WHEN 같은 사진에 대해 두 조건을 실행한다
- THEN 같은 모델·프레임워크 버전·temperature 0·최대 턴·웹 브라우징 및 MCP 끔·과제문을 적용하며 ACI 없는 컨테이너에는 OCR-ACI 코드·지침을 두지 않는다

#### Scenario: 기존 필터 코드 미제공
- GIVEN ACI 없는 범용 에이전트에 기존 필터 모음 코드를 제공하지 않는다는 사용자 결정(2026-11-21)이 있다
- WHEN 공통 실행 환경을 구성한다
- THEN ACI 없는 조건에는 기존 필터 모음 코드와 OCR-ACI 코드·지침을 포함하지 않는다

#### Scenario: 전문 이미지의 패키지 노출
- GIVEN 공통 이미지와 + OCR-ACI 조건의 패키지 설치 또는 마운트 방식이 확정되어 있다
- WHEN 두 조건의 실행 환경을 구성한다
- THEN + OCR-ACI 조건에서 확정 도구 패키지를 import하여 호출할 수 있고 ACI 없는 조건에서는 그 코드·지침에 접근할 수 없으며 의존성·설치 설정을 기록한다

### Requirement: AciFrameworkPortability
OCR-ACI 도구 패키지·지침은 SHALL agent-base·OpenHands·smolagents에서 같은 도구 동작·판단 규칙으로 쓰이며 실행 체계는 프레임워크별 지침·이미지 전달 차이를 기록하고 ACI 없는 smolagents 조건에서 OCR-ACI 코드·지침을 격리한다.

#### Scenario: 같은 인터페이스의 프레임워크 간 사용
- GIVEN 세 프레임워크의 버전·지침 전달·이미지 전달·실행 환경을 검증에서 고정했다
- WHEN agent-base·OpenHands·smolagents의 + OCR-ACI 조건을 구성한다
- THEN 같은 도구 패키지·지침의 동작과 판단 규칙을 적용하고 프레임워크별 전달 방식 및 smolagents 버전·images 인자 타입·샌드박스·최대 스텝을 기록한다

#### Scenario: smolagents 대조 조건 격리
- GIVEN smolagents의 ACI 없는 조건과 + OCR-ACI 조건을 짝으로 실행한다
- WHEN 같은 사진의 실행 환경을 준비한다
- THEN 같은 LLM·프레임워크 버전·temperature 0·최대 턴·웹 및 MCP 끔·과제문을 적용하고 ACI 없는 조건에는 OCR-ACI 코드·지침을 두지 않는다

### Requirement: AciTaskPromptAuthoring
OCR-ACI 실행 체계는 SHALL 모든 범용 에이전트 조건에 같은 공통 과제문을 쓰고 OCR-ACI 지침은 + OCR-ACI 조건에만 두며 두 문안을 train 검증에서만 고쳐 버전과 함께 고정한다.

#### Scenario: 과제문과 지침의 작성·고정
- GIVEN 공통 과제문과 OCR-ACI 지침 초안이 있다
- WHEN train 파일럿 관찰로 문안을 고치고 본 실험 전에 고정한다
- THEN 짝 조건의 과제문이 같고 지침만 다른지 확인하고 문안 버전과 수정 이유를 기록하며 테스트 결과로 문안을 고치지 않는다

#### Scenario: 대조 조건 과제문의 공정성
- GIVEN ACI 없는 조건에 줄 과제문이 있다
- WHEN 과제문 내용을 검토한다
- THEN 목표·제출 형식·사용 가능한 자원을 알리되 OCR-ACI의 판단 규칙이나 전략을 과제문에 넣어 대조 조건을 전문화하지 않는다

### Requirement: AciPhotoObservation
실행기는 SHALL 과제 시작 메시지에 원본 줄 몽타주 이미지를 한 번 첨부하고, 사진 보기 도구는 이미지 없이 현재 OCR 텍스트·신뢰도·허용 도구 목록을 JSON 텍스트로 반환한다.

#### Scenario: 시작 시 이미지 1회 제공
- GIVEN 같은 사진의 원본 줄 이미지가 있다
- WHEN 실행기가 과제를 시작한다
- THEN 첫 메시지에 원본 줄 몽타주를 첨부하고 이후 도구 결과에는 이미지를 넣지 않으며, 몽타주 표시는 최대 6줄이고 6줄을 넘는 대상 줄도 전처리·OCR·판단 점수·제출·채점에 모두 사용한다(2026-11-22 사용자 결정)

#### Scenario: 정답 없는 상태 관찰
- GIVEN 초기 또는 현재 최고 상태의 공통 OCR 결과가 있다
- WHEN 사진 보기 도구를 호출한다
- THEN 줄별 OCR 텍스트·신뢰도와 사용 가능한 필터·파라미터 목록을 JSON 텍스트로 반환한다

### Requirement: AciPlanAction
계획 시도 도구는 SHALL 허용 도구·3수준 파라미터·최대 3단계 조합을 검사하고 유효 계획의 전처리·공통 OCR·판단 점수·유지 또는 복구 결과를 이미지 없는 JSON 텍스트로 반환한다.

#### Scenario: 계획 단위 실행
- GIVEN 원본 줄 이미지와 유효한 전체 전처리 계획이 있다
- WHEN 계획 시도를 요청한다
- THEN 원본에 계획을 적용하고 공통 OCR 및 판단 점수와 유지·복구 결과를 대응하는 구조화 피드백으로 반환한다

#### Scenario: 허용되지 않은 계획 거부
- GIVEN 알 수 없는 도구·파라미터 수준, 3단계 초과 또는 형식 오류가 있는 계획이다
- WHEN 계획 시도를 요청한다
- THEN 전처리와 OCR을 실행하지 않고 제약 위반의 오류 피드백을 반환한다

### Requirement: AciSignalRollback
OCR-ACI는 SHALL 계획 시도 도구 안의 가드레일로 판단 신호가 개선된 상태만 유지하고 개선되지 않은 시도는 이전 보존 상태로 rollback하며 LLM의 호출이나 VLM의 주관적 개선 판단으로 이를 바꾸지 않는다.

#### Scenario: 개선되지 않은 상태 복구
- GIVEN 이전 상태와 새 시도의 OCR 결과·판단 점수가 있다
- WHEN 확정된 점수 비교 규칙에서 개선되지 않았다고 판정한다
- THEN 이전 계획·이미지·줄별 OCR 결과·신호·점수의 대응을 복구하고 VLM이 개선되었다고 설명해도 새 상태를 유지하지 않는다

#### Scenario: 개선 상태 유지
- GIVEN 새 시도가 판단 신호에서 개선된 것으로 판정된다
- WHEN 유지·복구를 결정한다
- THEN 새 계획·이미지·OCR 결과·신호·점수를 대응하는 상태로 유지한다

### Requirement: AciHistorySummary
상태·이력 조회 도구는 SHALL 현재 최고 상태와 시도 요약만 반환하고 이미 시도한 계획은 OCR 없이 무개선으로 처리한다.

#### Scenario: 요약된 상태 조회
- GIVEN 현재 최고 상태와 여러 계획의 시도 기록이 있다
- WHEN 상태·이력 조회를 요청한다
- THEN 현재 최고 상태와 시도별 계획·점수·유지 또는 복구 요약을 반환하고 전체 관찰을 누적해 반환하지 않는다

#### Scenario: 프레임워크 문맥 유지 방식 보존
- GIVEN 기본 구성은 각 프레임워크의 기본 문맥 유지 방식을 그대로 쓰고 실제 모델 입력 토큰을 실행 기록에 남긴다(2026-11-22 사용자 결정)
- WHEN 상태·이력 조회 도구가 요약을 반환한다
- THEN 요약 반환이 프레임워크의 문맥 관리를 바꾸지 않으며 문맥 관리 방식의 비교는 ablation 토론 후보로 둔다

#### Scenario: 같은 계획 재시도
- GIVEN 동일한 계획이 이미 시도 이력에 있다
- WHEN 그 계획을 다시 시도한다
- THEN OCR을 추가 호출하지 않고 무개선으로 기록한다

### Requirement: AciTermination
OCR-ACI는 SHALL 계획 시도 도구 안의 가드레일로 예산 도달·개선 정체·허용 형식 오류 횟수 초과 또는 제출 시 탐색을 종료하고 최고 판단 점수 상태를 확정하며, 최대 턴·시간 한도에 따른 에이전트 실행 종료는 실행기에 맡긴다.

#### Scenario: 예산 또는 정체로 종료
- GIVEN 검증에서 고정한 계획 평가 예산·정체·형식 오류 규칙이 있다
- WHEN 예산에 도달하거나 개선 정체 또는 허용 형식 오류 횟수 초과가 발생한다
- THEN 추가 탐색을 종료하고 최고 판단 점수 상태를 확정하며 동점이면 먼저 도달한 상태를 유지한다

#### Scenario: 탐색 종료 후 계획 시도
- GIVEN 예산·정체·형식 오류 한도로 탐색이 종료되었다
- WHEN 에이전트가 계획 시도를 다시 요청한다
- THEN 전처리와 OCR 없이 탐색 종료와 제출 안내를 반환하고 확정된 최고 상태를 바꾸지 않는다

#### Scenario: 에이전트의 제출
- GIVEN 보존된 최고 판단 점수 상태가 있다
- WHEN 제출 도구를 호출한다
- THEN 최고 상태의 전처리 결과를 확정하여 실행기에 제출한다

### Requirement: AciPhotoPolicy
OCR-ACI는 SHALL B-MOD에서 같은 촬영 사진의 줄 묶음에 하나의 전처리 계획을 결정하고 그 사진의 모든 대상 줄에 같은 계획을 적용한다.

#### Scenario: 사진 단위 에이전트 과제
- GIVEN photo_id가 같은 B-MOD 줄 이미지들이 있다
- WHEN 사진 한 장을 에이전트 과제 하나로 처리한다
- THEN 원본 페이지 사진 없이 줄 묶음으로 결정하며 모든 대상 줄에 같은 필터 순서와 파라미터를 적용한다

### Requirement: AciGroundTruthIsolation
에이전트 실행 체계는 SHALL 모든 범용 에이전트 실행 환경의 평가 데이터를 해당 사진의 줄 이미지로 제한하고 정답·전사 목록·다른 사진·보정 결과·trajectories를 격리한다.

#### Scenario: 실행 환경에서 정답 접근 차단
- GIVEN 평가 정답과 보정·평가 산출물이 실행 환경 밖에 있다
- WHEN 범용 에이전트의 사진 과제를 시작한다
- THEN 해당 사진의 줄 이미지만 제공하고 정답 파일·B-MOD 목록·다른 사진·보정 결과·trajectories는 이미지나 마운트에서 접근할 수 없게 한다

### Requirement: AciSubmissionScoring
에이전트 평가 실행기는 SHALL 인식 텍스트 대신 전처리 결과를 제출받아 모든 조건에 같은 OCR 엔진 인스턴스로 채점하고 미제출·시간 및 턴 초과의 해당 줄을 누락으로 처리한다.

#### Scenario: 전처리 결과 공통 채점
- GIVEN 같은 OCR 설정과 평가 대상 및 제출된 계획 또는 줄별 전처리 이미지가 있다
- WHEN 모든 조건의 최종 예측을 생성한다
- THEN 실행기가 공통 OCR로 인식하며 VLM이 직접 쓴 전사는 예측으로 받지 않고 contract C6으로 채점한다

#### Scenario: 제출 실패의 삭제 오류
- GIVEN 제출이 없거나 시간·턴 한도를 넘긴 사진 과제가 있다
- WHEN 최종 평가를 집계한다
- THEN 해당 줄을 빈 예측의 삭제 오류로 포함하고 제출 완료율을 별도로 보고한다

### Requirement: AciRunRecord
에이전트 실행기는 SHALL 사진별 모델 ID·실험 날짜·에이전트 프레임워크와 버전·조건·실행 설정·종료 상태·턴·프롬프트 토큰(캐시 포함)·시간·OCR 및 VLM 호출 수를 기록한다.

#### Scenario: 실행 재현과 비용 기록
- GIVEN 범용 에이전트의 사진 과제가 성공·실패·한도 초과 중 하나로 끝났다
- WHEN 실행 기록을 저장한다
- THEN 모델·버전·조건·설정과 종료 상태 및 턴·토큰·시간·호출 수를 남겨 실패 과제도 비용과 제출 완료율 집계에 포함한다


### Requirement: AciVisionDeliveryValidation
에이전트 연동 검증은 SHALL agent-base·OpenHands·smolagents의 이미지가 실제 모델 입력으로 전달되는지와 게이트웨이 경유 선택 모델별 비전 지원을 W1·W2 의존 구현 착수 전에 확인한다.

#### Scenario: 프레임워크별 이미지 전달 근거 확보
- GIVEN 사용자 선택 모델과 train 줄 몽타주 및 시험할 프레임워크 버전·설정이 있다
- WHEN agent-base의 Observation.images(LLM generate의 images 인자), OpenHands SDK 사용자 메시지의 ImageContent 또는 smolagents의 images 인자로 이미지를 전달한다
- THEN 실제 요청의 이미지 항목과 모델 응답을 대조하고 모델 ID·게이트웨이·프레임워크·버전·설정·입력 ID·성공 또는 실패 근거와 smolagents images 인자 타입을 기록한다

#### Scenario: 이미지 전달 실패
- GIVEN 이미지가 전달되지 않거나 선택 모델이 비전 입력을 처리하지 못한다
- WHEN 선행 검증이 실패한다
- THEN 의존 구현을 보류하고 관측 결과를 보고하며 사진 보기 경로를 재설계·재검증하고 사용자 결정 없이 모델을 대체하지 않는다

### Requirement: AciInterfaceAgreement
OCR-ACI 작업 체계는 SHALL 도구 API·이미지 전달·제출·실행 기록의 공통 경계와 담당 경로를 design에 확정한 뒤 W1·W2·W3의 의존 구현을 시작한다.

#### Scenario: 공통 인터페이스 확정과 인계
- GIVEN 선행 비전 검증과 관련 사용자 결정이 완료되어 있다
- WHEN 도구·런타임·실험 담당자에게 작업을 인계한다
- THEN 실제 경로·호출명·필드·줄 ID 대응·오류·제출 및 종료 상태·비용 기록을 확정해 모두 같은 경계를 참조하게 한다

### Requirement: AciLegacyMigration
에이전트 이행 작업은 SHALL 자체 루프(preocragent/agent/agent.py, run_agent.py, 기존 agent YAML)를 삭제하고 상태·복구 로직을 ACI로 이관한 뒤 기존 코드·진입점·설정·테스트 참조를 함께 정리한다.

#### Scenario: 자체 루프 삭제와 이행
- GIVEN 자체 루프 삭제는 사용자 결정(2026-11-21)이고 새 ACI의 상태·복구 검증이 준비되어 있다
- WHEN 상태·복구 로직의 이관을 검증한 뒤 기존 경로를 이행한다
- THEN CLI·dispatch·YAML·테스트 참조를 함께 정리하고 자체 루프 결과를 OpenHands·smolagents 결과로 합치지 않는다

### Requirement: AgentBasePackageDependency
제안 에이전트는 SHALL agent-base 프레임워크(지각·계획·행동·피드백·메모리 5모듈)를 패키지 의존성으로 설치해 사용하고 agent-base 코드를 이 저장소에 복사하지 않으며, agent-base 에이전트 조건과 + OCR-ACI 조건을 같은 LLM·최대 턴·과제문으로 구성하고 OCR-ACI 패키지만 다르게 둔다.

#### Scenario: agent-base 패키지 설치와 격리
- GIVEN agent-base 프레임워크가 로컬 저장소에 있고 PreOCR-agent의 의존성 설치 방식이 정해져 있다
- WHEN 제안 에이전트와 agent-base 에이전트 조건의 실행 환경을 구성한다
- THEN agent-base 모듈을 패키지로 import하여 사용하고 설치한 버전과 설치 방식을 기록하며 ACI 없는 조건에는 OCR-ACI 코드·지침을 두지 않는다

### Requirement: AciComponentToggles
OCR-ACI는 SHALL 피드백·가드레일·파라미터 단계·이력 요약 구성요소를 설정으로 하나씩 켜고 끌 수 있게 하고, 모두 켠 기본값에서 기본 구성(ablation 없는 OCR-ACI)과 같은 동작을 한다. 네 ablation 조건의 실험·비교는 ExperimentAblations의 별도 단계다(2026-11-22 사용자 결정).

#### Scenario: 구성요소 전환과 기본값 동작
- GIVEN OCR-ACI 설정에 네 구성요소의 켜기·끄기 항목이 있고 기본값은 모두 켜짐이다
- WHEN 기본값과 구성요소 하나를 끈 설정으로 각각 같은 사진의 도구를 호출한다
- THEN 기본값은 기본 구성과 같은 도구 응답을 내고, 끈 설정은 해당 구성요소만 빠진 응답을 내며 나머지 도구 동작은 같다
