# 문서 배치 규칙 v0.2

## 파일의 역할

| 위치 | 쓰는 내용 |
| --- | --- |
| `docs/README.md` | 진입점, 읽는 순서, capability 의존관계 |
| `docs/contract.md` | 연구 전체의 변하지 않는 계약. 최초 작성 후 FROZEN |
| `docs/proposal.md` | 왜·무엇을 바꾸는지와 버전별 변경이력 |
| `docs/design.md` | capability를 가로지르는 기술 결정과 미정 사항 |
| `docs/tasks.md` | 전체 구현·검증 체크리스트 |
| `docs/specs/<capability>/spec.md` | 해당 capability의 요구사항과 시나리오만 |

프로젝트 전체에 design.md와 tasks.md는 하나씩만 둔다. capability 구분은 두 문서 안의 섹션으로 한다. capability 폴더에는 spec.md만 두며, 별도 design.md나 tasks.md를 만들지 않는다.

`openspec/`, `AGENTS.md`, `changes/<id>/` 등 OpenSpec 전용 이름이나 델타 폴더를 사용하지 않는다. 파일명에 버전 번호를 붙이지 않는다. 버전은 파일 내부 제목과 proposal.md 변경이력 표에서만 관리한다.

contract.md는 최초 한 번만 작성하고 FROZEN으로 유지한다. 후속 문서는 해당 계약을 인용하며 다시 해석하거나 고쳐 쓰지 않는다. 배경과 변경 이유는 proposal, 구현 방식은 design, 작업 상태는 tasks에 쓴다.

## spec 작성 형식

Requirement 이름은 프로젝트 전체에서 고유한 영문 이름으로 정한다. 제목 바로 다음 줄에 주어와 SHALL이 들어간 단정문을 쓴다. spec에는 요구사항과 그 시나리오만 두고, 설계 이유나 구현 현황은 다른 문서에 둔다.

```text
### Requirement: UniqueEnglishName
시스템은 SHALL 요구되는 동작을 수행한다.

#### Scenario: 동작 확인
- GIVEN 전제 상태
- WHEN 트리거 조건
- THEN 기대 결과
```

모든 Scenario에 GIVEN/WHEN/THEN 세 줄을 넣는다. 세 줄은 Scenario 제목 다음 6줄 안에 있어야 하며 볼드를 사용하지 않는다. 미확정 값을 임의로 정하지 않는다.

## tasks와 검증

tasks는 capability별 섹션으로 나눈다. 모든 체크리스트 항목 끝에 `(근거: <Requirement 이름>)`을 붙이고 spec의 이름을 그대로 사용한다. 구현·검증을 마친 evaluation 작업은 `[x]`, 아직 끝나지 않은 작업은 `[ ]`로 표시한다.

문서 형식은 다음 명령으로 확인한다. 이 검사는 코드와의 의미 일치나 작업 완료 여부를 대신 검증하지 않는다.

```bash
bash ~/.claude/plugins/marketplaces/jwhitekim-tools/skills/spec-docs/scripts/check-spec.sh docs/
```
