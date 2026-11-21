# 논문·발표 산출물 요구사항 v0.4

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
