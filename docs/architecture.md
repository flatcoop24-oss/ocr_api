# 구조와 운영 경계

## 모듈

| 파일 | 역할 |
|---|---|
| `main.py` | 업로드, 상태 조회, 결과 조회, 사용자 확인 API |
| `backends.py` | Fixture, PaddleOCR, PaddleOCR-VL 로컬 추론 어댑터 |
| `extraction.py` | OCR 토큰의 행 병합과 값·단위·참고범위 추출 |
| `dictionary.py` | 검사항목/별칭 사전 로딩과 정규화 |
| `models.py` | 작업, 보고서, 관측값, 품질 상태 스키마 |
| `service.py` | 작업 생명주기, 원문 폐기, 확인·정정 처리 |
| `data/screening_items.csv` | 지원 검진 항목과 표기 변형 |

## 신뢰 경계

OCR 출력은 임상적으로 신뢰된 값이 아닙니다. API는 다음 상태 전이를 강제합니다.

```text
업로드 -> PENDING -> PROCESSING -> COMPLETED
                                  -> FAILED

추출 관측값: REVIEW_REQUIRED -> USER_CONFIRMED
```

규칙 검증에 통과해도 OCR 기반 값은 자동으로 확정하지 않습니다. 사용자 화면은 원문 영역(`page`, `bbox`, `evidence_text`)과 구조화 값을 함께 보여주고 확인 또는 정정을 받아야 합니다.

## 현재 MVP의 한계

`OCRService`는 한 프로세스의 메모리 저장소와 FastAPI background task를 사용합니다. 여러 워커를 실행하면 작업 조회가 다른 워커로 라우팅될 수 있고, 재시작 시 상태가 사라집니다. 운영 구현에서는 API가 암호화된 임시 객체 저장소에 업로드하고, 작업 큐가 OCR 워커에 전달하며, 결과와 감사 이벤트만 DB에 기록하는 구조가 필요합니다.

## 건강관리 앱 연동

1. 앱 백엔드가 사용자 인증 후 OCR 작업을 생성합니다.
2. `job_id`를 앱의 업로드 레코드에 연결합니다.
3. 완료 결과를 받아 원문 근거와 함께 확인 UI를 표시합니다.
4. 사용자가 확인/정정한 관측값만 건강 데이터 저장 계층으로 전달합니다.
5. OCR 서비스의 `report_id`, checksum, parser version을 출처 추적용으로 보관합니다.

브라우저에서 OCR 서비스로 직접 업로드하려면 CORS보다 먼저 단기 업로드 권한, CSRF, 작업 소유권 검증을 설계해야 합니다. 초기 통합에서는 앱 백엔드를 통한 서버 간 호출이 단순하고 안전합니다.
