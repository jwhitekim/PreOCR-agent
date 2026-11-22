문서 배치는 docs/docs-rules.md를 따른다

## 하네스: PreOCR-agent 구현

**목표:** docs/tasks.md의 W1~W4 구현을 여러 에이전트로 병렬 진행하고 항목마다 QA 검증한다.

**호출 조건:** W1~W4 구현을 에이전트로 병렬 진행하거나 그 결과를 다시 실행·보완할 때 `ocr-orchestrator` 스킬을 사용한다. 단순 질문과 문서 작업은 직접 처리한다.

**변경 이력:**
| 날짜 | 변경 내용 | 대상 | 사유 |
| --- | --- | --- | --- |
| 2026-11-20 | Harness v2로 처음 구성(W1~W4 + QA, W5·W6 제외) | 전체 | 3개 이상 에이전트 병렬 구현 준비 |
| 2026-11-21 | docs v0.4 반영: W2에 smolagents, W4에 AgenticIR 연동(baseline-dev opus로 변경), B·C 표기를 ± OCR-ACI 짝 행으로 | 에이전트 5개·스킬 3개 | 주 비교표 개편 |
| 2026-11-21 | W0 이미지 전달 검증 스킬 추가 | ocr-vision-check, ocr-orchestrator 1단계 | 선행 관문 판정 기준 통일 |
| 2026-11-21 | docs v0.5 반영: 과제문·지침 고정(W2), AgenticIR 라이선스·적용 가능성 점검(W4), 본 실험 비용 추정·승인(W3·오케스트레이터) | runtime-dev, baseline-dev, experiment-dev, ocr-orchestrator | 빠진 작업 보완 |
| 2026-11-22 | agent-base 제안 에이전트·AgenticIR 재구현·범위 결정 반영 | 에이전트 5개·스킬 4개 | 2026-11-21~22 사용자 결정 |
