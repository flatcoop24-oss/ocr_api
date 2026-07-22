# Health Screening OCR API

한국 건강검진 결과지의 JPEG, PNG, WEBP, PDF를 로컬 OCR로 읽고 검사항목·결과·단위·참고범위를 구조화하는 FastAPI 서비스입니다. 외부 멀티모달 API로 원본 문서를 전송하지 않습니다.

> 이 프로젝트는 문서 전사와 구조화를 위한 MVP입니다. 질병 진단, 의료영상 판독, 결과 해석을 수행하지 않으며 OCR 결과는 사용자가 확인하기 전까지 `REVIEW_REQUIRED` 상태입니다.

## 처리 흐름

```mermaid
flowchart LR
  A["건강검진 결과지 업로드"] --> B["로컬 PaddleOCR / PaddleOCR-VL"]
  B --> C["행·표 구조 복원"]
  C --> D["검진 항목 사전 매칭"]
  D --> E["값·단위·참고범위 검증"]
  E --> F["사용자 확인/정정"]
  F --> G["USER_CONFIRMED 결과"]
```

원본 바이트는 작업 처리 후 메모리에서 제거합니다. 현재 작업 상태는 프로세스 메모리에만 있으므로 서버 재시작 시 사라집니다.

## 빠른 실행

Python 3.10 이상이 필요합니다.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
OCR_BACKEND=fixture uvicorn health_ocr.main:app --reload
```

`fixture`는 모델 없이 API 연동을 검증하기 위한 개발 전용 백엔드입니다. 실제 이미지/PDF를 처리하려면 CPU 또는 GPU 환경에 맞는 PaddlePaddle을 설치한 뒤 다음을 실행합니다.

```bash
pip install -e ".[paddle]"
pip install paddlepaddle
OCR_BACKEND=paddle_vl uvicorn health_ocr.main:app --host 0.0.0.0 --port 8000
```

GPU용 PaddlePaddle 설치 방법은 사용 중인 CUDA 환경에 따라 달라지므로 공식 설치 가이드를 기준으로 선택해야 합니다. 첫 실행 시 모델 가중치가 내려받아질 수 있으므로 폐쇄망 배포에서는 이미지 빌드 단계에서 모델 캐시를 준비하세요.

Swagger UI: `http://localhost:8000/docs`

## API 사용 예

작업 생성:

```bash
curl -X POST http://localhost:8000/v1/ocr-jobs \
  -F "file=@sample-checkup.pdf" \
  -F "client_user_id=user-123" \
  -F "screened_on=2026-07-22" \
  -F "provider_name=검진기관"
```

상태 및 결과 조회:

```bash
curl http://localhost:8000/v1/ocr-jobs/{job_id}
curl http://localhost:8000/v1/ocr-jobs/{job_id}/result
```

모든 관측값 확인:

```bash
curl -X POST http://localhost:8000/v1/ocr-jobs/{job_id}/confirm \
  -H "Content-Type: application/json" \
  -d '{"accepted_observation_ids":["observation-uuid"]}'
```

정정할 때는 `corrections`에 `observation_id`, `value_numeric` 또는 `value_text`, `raw_unit`을 보냅니다.

## 주요 환경변수

| 변수 | 기본값 | 설명 |
|---|---:|---|
| `OCR_BACKEND` | `paddle_vl` | `paddle_vl`, `paddle`, `fixture` |
| `OCR_MAX_UPLOAD_BYTES` | `20971520` | 최대 업로드 크기(20 MiB) |

## Docker

기본 이미지는 CPU PaddlePaddle과 PaddleOCR-VL 의존성을 포함하므로 크기가 큽니다.

```bash
docker compose up --build
```

## 지원 항목

내장 사전은 신장, 체중, 허리둘레, BMI, 혈압, 공복혈당, 지질, 혈색소, AST/ALT/감마GTP, 크레아티닌, eGFR, 요단백을 우선 지원합니다. 항목과 별칭은 [`src/health_ocr/data/screening_items.csv`](src/health_ocr/data/screening_items.csv)에서 확장할 수 있습니다.

## 테스트

```bash
pip install -e ".[dev]"
ruff check .
pytest -q
```

테스트와 CI는 모델 다운로드 없이 `fixture` 백엔드 및 Paddle 출력 어댑터를 검증합니다.

## 운영 전 필수 보강

- 인증·인가와 사용자별 작업 접근 통제
- Redis/DB 및 작업 큐를 이용한 영속 작업 처리
- 암호화 저장, 보존기간과 완전 삭제 정책
- 원문/추출값이 남지 않는 로그 마스킹과 감사 로그
- 악성 파일 검사, PDF 페이지 수·픽셀 수 제한, 요청 속도 제한
- 실제 검진 양식 기반 항목별 정확도 평가와 회귀 데이터셋
- 모델 가중치 버전 고정 및 오프라인 배포 절차

세부 구조와 운영 경계는 [`docs/architecture.md`](docs/architecture.md)를 참고하세요.
