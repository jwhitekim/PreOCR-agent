# OCR Agent

인쇄체 영어 문서 사진의 OCR 정확도를 높이는 적응형 전처리를 연구하는 컴퓨터비전 텀프로젝트입니다. Gemini 에이전트가 사진마다 고전 공간 필터를 고르고, 고정 OCR(EasyOCR 주 엔진, Tesseract 보조)의 결과로 그 선택을 유지하거나 되돌립니다. 이 판단에는 정답 없이 계산하는 신호(OCR 신뢰도, 사전 단어 비율, 커버리지)를 씁니다.

평가는 B-MOD(Brno Mobile OCR Dataset)에서 하며, 정답이 공개된 `valid` split을 테스트셋으로 쓰고 B-MOD 규약의 CER/WER로 측정합니다.

EasyOCR용 판단 신호는 같은 사진 안 상태 쌍의 83.8%에서 실제 CER과 같은 순서를 매겼습니다. 보정에 사용한 B-MOD train 사진 40장의 상태 쌍 2,693개(CER 차이 0.5%p 이상)에서 잰 값입니다([보정 기록](config/judgment/easyocr.yaml)). 에이전트 자체의 성능은 아직 측정하지 않았습니다.

## 시작하기

전처리 없는 EasyOCR을 B-MOD 테스트 사진 20장에 실행해 봅니다. Python 3.10 이상이 필요합니다. EasyOCR은 기본적으로 GPU 사용을 요청하며, 첫 실행 때 모델을 내려받습니다. B-MOD 줄 이미지 묶음은 5.55GB입니다.

저장소 루트에서 실행합니다.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .

mkdir -p data/b-mod
curl -fL -o data/b-mod/b-mod_lines.zip "https://zenodo.org/api/records/15310982/files/b-mod_lines.zip/content"

python -m preocragent prepare --splits valid
python -m preocragent run --engine easyocr --max-photos 20 --out trajectories/easyocr_none
```

실행하면 난이도별·전체 CER/WER 표가 출력됩니다. `trajectories/easyocr_none/`에는 `predictions.txt`, `lines.jsonl`, `metrics.json`이 저장됩니다.

이 경로에는 Gemini API 키와 Tesseract가 필요하지 않습니다. 에이전트와 비교군 실행은 [설계·실험 절차](docs/design.md)에서 이어집니다.

## 관련 문서

- [문서 읽는 순서와 현재 상태](docs/README.md)
- [연구 목적·변경이력·예비 결과](docs/proposal.md)
- [코드 구조·설계 결정·실험 절차](docs/design.md)
- [구현 체크리스트](docs/tasks.md)
- [연구 계약](docs/contract.md)
