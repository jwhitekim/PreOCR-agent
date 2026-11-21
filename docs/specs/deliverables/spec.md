# 논문·발표 산출물 요구사항 v0.5

### Requirement: DeliverablePaperStructure
논문은 SHALL 2절에 ACI 필요성과 관찰 기반 원칙, 3절에 원칙별 OCR-ACI 구현을 두고 런타임·버전 및 판단 신호·비교군 보정 세부는 부록에 둔다.

#### Scenario: 원칙과 구현의 구분
- GIVEN 파일럿 관찰과 그에 근거한 원칙 및 OCR-ACI 도구 설계가 있다
- WHEN 논문 본문과 부록을 작성한다
- THEN 2절에서 필요성·관찰·원칙을 설명하고 3절에서 원칙별 도구와 두 프레임워크 결합을 연결하며 실행·보정 세부는 부록에 배치한다

#### Scenario: 투고처 결정과 원고 형식
- GIVEN 논문 투고처는 사용자 결정 필요이다
- WHEN 최종 제출용 원고를 편집한다
- THEN 투고처를 임의로 정하지 않고 결정된 형식·분량을 적용하며 결정 전에는 그에 의존하는 최종 편집을 시작하지 않는다

### Requirement: DeliverablePrincipleEvidence
논문은 SHALL 각 설계 원칙을 대응하는 ablation 결과와 연결하고 실제 제거 범위에 맞춰 정확도·비용의 기여와 한계를 보고한다.

#### Scenario: 원칙별 실험 근거 제시
- GIVEN 확정한 원칙과 OpenHands + OCR-ACI 전체 구성 및 대응 ablation의 같은 평가 대상·모델·OCR 설정 결과가 있다
- WHEN 원칙별 결과 표·그림과 해석을 작성한다
- THEN 각 원칙과 제거 조건의 대응 및 정확도·비용 차이를 제시하고 부분 제거의 결과를 원칙 전체의 독립적인 효과로 단정하지 않는다

### Requirement: DeliverableRelatedWork
논문은 SHALL 관련 연구 절에서 복원 에이전트·문서 복원과 OCR 전처리·에이전트 인터페이스 연구를 이번 연구와의 차이 중심으로 정리하고 인용한 소프트웨어는 사용 버전과 함께 참고문헌에 남긴다.

#### Scenario: 관련 연구와 차이 서술
- GIVEN 복원 에이전트(AgenticIR 등)·문서 복원과 OCR 전처리(DocRes·Bui 등)·에이전트와 ACI(SWE-agent·CodeAct·OpenHands 등) 문헌 목록이 있다
- WHEN 관련 연구 절을 작성한다
- THEN 범주별로 판단 기준·도구 공간·평가 지표의 차이를 이번 연구와 비교하고 실험에 쓴 방법은 4절 결과와 같은 이름으로 연결한다

#### Scenario: 새로움 주장의 근거
- GIVEN LLM 에이전트가 OCR 기준으로 전처리를 고르는 선행 연구가 있는지 충분히 조사하지 않았다
- WHEN 기여와 새로움을 서술하기 전에 문헌을 조사한다
- THEN 검색 출처·검색어·조사 날짜와 가장 가까운 연구를 기록하고 조사 범위를 넘어 최초라고 단정하지 않는다

#### Scenario: 논문 없는 소프트웨어 인용
- GIVEN smolagents처럼 논문 없이 저장소의 인용 형식만 제공하는 소프트웨어를 사용했다
- WHEN 참고문헌을 정리한다
- THEN 공식 인용 형식을 쓰고 실험에 쓴 버전 또는 커밋을 본문이나 부록에 함께 적는다

### Requirement: DeliverableFramingSections
논문은 SHALL 확정한 실험 결과에 맞춰 제목·초록·1절 서론의 기여와 6절 결론을 작성하고 결과로 확인하지 않은 기여를 쓰지 않는다.

#### Scenario: 결과에 맞춘 기여 서술
- GIVEN 본 실험 결과와 한계가 기록되어 있다
- WHEN 제목·초록·서론·결론을 작성한다
- THEN 각 기여를 확인한 결과와 대응시키고 효과가 없거나 실행하지 않은 항목은 한계나 향후 과제로 구분한다

### Requirement: DeliverablePaperFigures
논문은 SHALL 주 비교표·아키텍처 그림·정성 예시 그림을 확정 실행 기록과 실제 구현에서 만들고 정성 예시의 사진 선택 기준을 밝힌다.

#### Scenario: 주 비교표와 아키텍처 그림
- GIVEN 주 비교표 실행 기록과 확정한 OCR-ACI 도구·실행 경계가 있다
- WHEN 4절 주 비교표와 3절 아키텍처 그림을 만든다
- THEN 표의 행·열·수치를 실행 기록과 대조해 subset·seed·엔진을 표시하고 그림에는 실제 구현한 도구와 경계만 그린다

#### Scenario: 정성 예시 선택
- GIVEN 같은 사진의 무처리·AgenticIR·범용 에이전트 ± OCR-ACI 결과와 OCR 텍스트가 있다
- WHEN 정성 예시 그림에 넣을 사진을 고른다
- THEN 개선 사례와 악화 사례를 함께 다루는 등의 선택 기준을 정해 밝히고 유리한 사례만 골라 일반적인 효과처럼 제시하지 않는다

### Requirement: DeliverableObservedMotivation
논문은 SHALL 2절의 실패 사례를 train 검증 분할의 파일럿 관찰로만 제시하고 관찰하지 않은 실패·설계 원칙을 관찰로 확인한 사실로 쓰지 않는다.

#### Scenario: 후보와 관찰 근거의 구분
- GIVEN 실패 유형과 설계 원칙이 파일럿 전의 후보로 정리되어 있다
- WHEN 파일럿 기록으로 논문 2절을 작성한다
- THEN train 검증 분할에서 확인한 사례만 실패 근거로 쓰고 원칙을 그 관찰과 연결하며 테스트 실패를 설계 동기의 근거로 사용하지 않는다

### Requirement: DeliverableReportedLimits
논문은 SHALL B-MOD valid 200장 subset·seed 0, 사용 모델 목록·설정, 도구·지침·런타임의 묶음 비교와 ablation 제거 범위, AgenticIR 도구 공간 차이 및 1회 실행에 따른 해석 한계를 명시한다.

#### Scenario: 평가 범위와 해석 한계 보고
- GIVEN 본 실험 결과와 사진 집합·모델·실행 설정 및 구성요소 제거 범위가 기록되어 있다
- WHEN 결과와 한계를 서술한다
- THEN subset·seed·모델·설정과 묶음 비교·부분 제거·1회 실행의 한계를 밝혀 평가 범위 밖으로 일반화하지 않고 AgenticIR과의 차이를 판단 기준만의 효과로 단정하지 않는다

### Requirement: DeliverablePresentationDeck
발표 자료는 SHALL 프로젝트 발표용 pptx로 작성하고 논문과 같은 논리 순서·평가 수치를 사용한다.

#### Scenario: 논문과 발표의 일치
- GIVEN 논문에 사용할 관찰·원칙·실험 수치와 한계가 확정되어 있다
- WHEN 프로젝트 발표 pptx를 작성·검토한다
- THEN 문제·범용 에이전트 실패·ACI 원칙·OCR-ACI·결과(주 비교표·ablation)·한계 순서로 전개하고 논문과 같은 평가 대상·모델·수치 및 한계를 사용한다


#### Scenario: 발표 조건 결정
- GIVEN 제출 제안서 일정 외의 발표 날짜·분량·템플릿은 사용자 결정 필요이다
- WHEN 발표 최종 편집과 내보내기를 준비한다
- THEN 사용자 결정을 기록한 뒤 해당 조건을 적용하고 문서의 계획 일정을 확정된 행사 정보로 바꾸지 않는다

### Requirement: DeliverableArtifactLocation
산출물 인계는 SHALL 논문·발표의 저장소 포함 여부를 사용자에게 확인한 뒤 실제 저장 경로를 확정하고 로컬 references/ 자료를 git에 커밋하거나 배포 문서에서 파일 링크로 참조하지 않는다.

#### Scenario: 산출물 위치와 참고 자료 분리
- GIVEN 논문·발표의 저장소 포함 여부는 사용자 결정 필요이고 references/는 저장소 미포함으로 결정되어 있다
- WHEN 산출물 위치를 정하고 인계한다
- THEN 결정된 저장 방식에 따라 실제 경로를 기록하고 references/는 로컬 참고 폴더라는 텍스트로만 언급하며 그 파일을 커밋하지 않는다
