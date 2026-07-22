from fastapi.testclient import TestClient

from health_ocr.backends import FixtureOCRBackend, PaddleOCRVLBackend
from health_ocr.dictionary import ScreeningDictionary, normalize_label
from health_ocr.main import create_app
from health_ocr.models import ConfirmationRequest, VerificationStatus
from health_ocr.service import OCRService

FIXTURE = """공복혈당 | 102 | mg/dL | 70~99 | H
AST | 24 | U/L | 0~40 | N
요단백 | 음성 | | 음성 | N
""".encode()


def test_dictionary_aliases_map_to_canonical_items():
    dictionary = ScreeningDictionary.load_default()
    assert normalize_label("HDL 콜레스테롤") == "hdl콜레스테롤"
    assert dictionary.match("공복 혈장 포도당 100").item_code == "FASTING_GLUCOSE"
    assert dictionary.match("Creatinine 0.9").item_code == "SERUM_CREATININE"


def test_service_extracts_values_and_requires_confirmation():
    service = OCRService(FixtureOCRBackend())
    job = service.submit(FIXTURE, "image/png")
    service.process(job.job_id)
    completed = service.get(job.job_id)
    assert completed.status.value == "COMPLETED"
    assert len(completed.result.observations) == 3
    glucose = completed.result.observations[0]
    assert glucose.item_code == "FASTING_GLUCOSE"
    assert glucose.value_numeric == 102
    assert glucose.reference_range.lower == 70
    assert glucose.reference_range.upper == 99
    assert glucose.quality.verification_status == VerificationStatus.REVIEW_REQUIRED


def test_confirmation_marks_report_after_every_item_is_confirmed():
    service = OCRService(FixtureOCRBackend())
    job = service.submit(FIXTURE, "image/png")
    service.process(job.job_id)
    result = service.get(job.job_id).result
    confirmed = service.confirm(
        job.job_id, ConfirmationRequest(accepted_observation_ids=[item.observation_id for item in result.observations])
    )
    assert confirmed.report.verification_status == VerificationStatus.USER_CONFIRMED


def test_vl_adapter_parses_reading_order_blocks():
    results = [
        {
            "res": {
                "parsing_res_list": [
                    {
                        "block_bbox": [10, 20, 500, 120],
                        "block_label": "table",
                        "block_content": "| 검사명 | 결과 | 단위 |\n|---|---:|---|\n| 공복혈당 | 102 | mg/dL |",
                    }
                ]
            }
        }
    ]
    tokens = PaddleOCRVLBackend._parse_vl(results, page=1)
    assert len(tokens) == 2
    assert "공복혈당" in tokens[1].text
    assert tokens[1].confidence == 0.90


def test_api_uploads_job_and_fetches_result():
    client = TestClient(create_app(OCRService(FixtureOCRBackend())))
    response = client.post("/v1/ocr-jobs", files={"file": ("fixture.png", FIXTURE, "image/png")}, data={"provider_name": "테스트 검진기관"})
    assert response.status_code == 202
    result = client.get(f"/v1/ocr-jobs/{response.json()['job_id']}/result")
    assert result.status_code == 200
    assert result.json()["report"]["provider_name"] == "테스트 검진기관"
    assert len(result.json()["observations"]) == 3


def test_api_rejects_unsupported_content_type():
    client = TestClient(create_app(OCRService(FixtureOCRBackend())))
    response = client.post("/v1/ocr-jobs", files={"file": ("fixture.txt", FIXTURE, "text/plain")})
    assert response.status_code == 415
