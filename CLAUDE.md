문서 배치는 docs/docs-rules.md를 따른다

## 하네스: PreOCR-agent 구현

**목표:** docs/tasks.md의 W1~W4 구현을 여러 에이전트로 병렬 진행하고 항목마다 QA 검증한다.

**호출 조건:** W1~W4 구현을 에이전트로 병렬 진행하거나 그 결과를 다시 실행·보완할 때 `ocr-orchestrator` 스킬을 사용한다. docs·하네스 전체 검증과 수정은 `ocr-docs-loop` 스킬을 쓴다. 단순 질문과 일반 문서 작업은 직접 처리한다.

**변경 이력:**
| 날짜 | 변경 내용 | 대상 | 사유 |
| --- | --- | --- | --- |
| 2026-11-20 | Harness v2로 처음 구성(W1~W4 + QA, W5·W6 제외) | 전체 | 3개 이상 에이전트 병렬 구현 준비 |
| 2026-11-21 | docs v0.4 반영: W2에 smolagents, W4에 AgenticIR 연동(baseline-dev opus로 변경), B·C 표기를 ± OCR-ACI 짝 행으로 | 에이전트 5개·스킬 3개 | 주 비교표 개편 |
| 2026-11-21 | W0 이미지 전달 검증 스킬 추가 | ocr-vision-check, ocr-orchestrator 1단계 | 선행 관문 판정 기준 통일 |
| 2026-11-21 | docs v0.5 반영: 과제문·지침 고정(W2), AgenticIR 라이선스·적용 가능성 점검(W4), 본 실험 비용 추정·승인(W3·오케스트레이터) | runtime-dev, baseline-dev, experiment-dev, ocr-orchestrator | 빠진 작업 보완 |
| 2026-11-22 | agent-base 제안 에이전트·AgenticIR 재구현·범위 결정 반영 | 에이전트 5개·스킬 4개 | 2026-11-21~22 사용자 결정 |
| 2026-11-22 | W0 독립 확인은 직원 병렬 + 리더 판정, 기록 프록시를 스킬 scripts/로, 첫 메시지 첨부·JSON 피드백 반영 | ocr-orchestrator, ocr-vision-check, runtime-dev | "직원을 병렬로 시켜 효율적으로" 피드백, W0 완료 |
| 2026-11-22 | Codex 착수 점검 반영: W0 문서 커밋 사전 허락, 9절 경계 예시·실행 환경·GPU 배정, 독립 항목 선배정, 자체 루프 삭제 순서, AgenticIR 원문→대응표→최소 재구현 순서, 통합 전 조건 한정 | ocr-orchestrator, ocr-workstream-protocol, aci-tools-dev, baseline-dev, runtime-dev | 한 번 지시로 막힘 없이 진행하기 위해 |
| 2026-11-22 | gpt-6.2-astra 착수 점검 반영: 관문 조건을 이번 구현에 필요한 항목으로 한정, 독립 항목은 묻지 않고 선배정, QA 판정을 프레임워크별로(agent-base 통과 시 핵심 경로 진행), 같은 테스트 목록 비교, 정상 종료·미제출 사례, W1 GPU 배정, `python -m pip` 설치 명령 | ocr-orchestrator, ocr-qa-check, runtime-dev | 한 번 지시로 막힘 없이 진행하기 위해 |
| 2026-11-22 | 하네스 전체 재검증 반영: W1 구성요소 전환 항목을 새 Requirement(AciComponentToggles)로 분리, QA 판정 범위를 배정 항목 문구로 한정, agent-base 지각 모듈 LLM 지정·도구 출력 길이 제한(1500/200자) 점검 | ocr-qa-check, runtime-dev, docs/specs/ocr-aci, docs/tasks | 기본 구성이 후속 ablation 때문에 통과하지 못하는 문제, agent-base 기본값의 이미지·피드백 누락 |
| 2026-11-23 | Codex(gpt-6.2-astra) 재검증 반영: agent-base 도구 출력 절단을 성공 200자·실패 1500자로 정정, 기록 프록시의 연결 실패·스트리밍·키 가림·리디렉션 처리, 비전 판정에 호출 오류 분리, 비전 실패 시 보류 범위 통일, 통합 뒤 전체 회귀, 비용 승인에 $15 상한. 11-22 experiment-dev 변경(추가 모델 범위·ablation 시점) 이력 보완 | runtime-dev, experiment-dev, ocr-orchestrator, ocr-vision-check(scripts/log_proxy.py 포함) | 재검증에서 코드·docs와 어긋난 설명 발견 |
| 2026-11-23 | 착수 전 마지막 Codex 검증 반영: 상대 묶음 완료 시 미검증 경계 재검증, 통합 점검에 미제출·한도 초과 실행 포함, QA 재실행 출력은 /tmp로, W3에 로컬 주 모델 선정 파일럿 배정, W4 커밋 SHA는 리더가 기록, 비전 실패 보류를 모델·경로 단위로, 프록시의 잘린 응답·URL 오류 처리 | ocr-qa, ocr-qa-check, ocr-orchestrator, baseline-dev, experiment-dev, ocr-vision-check(scripts) | 병렬 구현 중 교착·증거 덮어쓰기 방지 |
| 2026-11-23 | docs·하네스 검증과 수정 방식 추가: 같은 개념 전체 grep 수정, 처음부터 전체 범위, 확인 목록 병렬 분할, 지적 3분류, 작업 전체 라운드 상한 | ocr-orchestrator | 검증이 4라운드 넘게 부분적으로 나왔다는 사용자 피드백 |
| 2026-11-23 | docs·하네스 검증 루프 스킬 추가(전체 5샤드 병렬 → 구현 차단 수정 → 수정분 재검증 1회 → 멈춤), design 9절 공통 API 확정 | ocr-docs-loop(신규), ocr-orchestrator | "한 번 지시로 루프 엔지니어링" 요청 |
| 2026-11-23 | 하네스 에이전트(W1~W4·QA)를 opus로 돌리기로 확정(전역 Haiku 고정의 프로젝트 예외, `.claude/settings.json` FORCE=0 유지) | ocr-orchestrator | 사용자 결정 |
