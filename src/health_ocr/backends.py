import io
import json
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from typing import Any

from PIL import Image

from .models import BoundingBox, OCRToken


class OCRBackendError(RuntimeError):
    pass


class OCRBackend(ABC):
    name = "base"

    @abstractmethod
    def extract(self, content: bytes, content_type: str) -> list[OCRToken]:
        raise NotImplementedError


class FixtureOCRBackend(OCRBackend):
    """Deterministic UTF-8 backend for tests and frontend integration."""

    name = "fixture"

    def extract(self, content: bytes, content_type: str) -> list[OCRToken]:
        try:
            lines = [line.strip() for line in content.decode("utf-8").splitlines() if line.strip()]
        except UnicodeDecodeError as exc:
            raise OCRBackendError("fixture backend requires UTF-8 text") from exc
        return [
            OCRToken(
                text=line,
                confidence=0.995,
                page=1,
                bbox=BoundingBox(x1=0, y1=index * 30, x2=1000, y2=index * 30 + 24),
            )
            for index, line in enumerate(lines)
        ]


def _result_payload(result: Any) -> dict[str, Any]:
    payload = getattr(result, "json", result)
    if callable(payload):
        payload = payload()
    if isinstance(payload, str):
        payload = json.loads(payload)
    if isinstance(payload, dict) and isinstance(payload.get("res"), dict):
        return payload["res"]
    return payload if isinstance(payload, dict) else {}


def _box(values: Sequence[Any]) -> BoundingBox:
    if len(values) == 4 and not isinstance(values[0], (list, tuple)):
        x1, y1, x2, y2 = [float(value) for value in values]
    else:
        xs = [float(point[0]) for point in values]
        ys = [float(point[1]) for point in values]
        x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
    return BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)


class PaddleOCRBackend(OCRBackend):
    """Lazy local PaddleOCR adapter supporting current and legacy outputs."""

    name = "paddle"

    def __init__(self) -> None:
        self._engine: Any = None

    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise OCRBackendError("PaddleOCR dependencies are not installed") from exc
            self._engine = PaddleOCR(
                lang="korean",
                use_doc_orientation_classify=True,
                use_doc_unwarping=True,
                use_textline_orientation=True,
            )
        return self._engine

    def extract(self, content: bytes, content_type: str) -> list[OCRToken]:
        pages = self._render_pages(content, content_type)
        engine = self._get_engine()
        tokens: list[OCRToken] = []
        for page_number, page in enumerate(pages, start=1):
            try:
                tokens.extend(self._parse_v3(engine.predict(page), page_number))
            except AttributeError:
                tokens.extend(self._parse_legacy(engine.ocr(page, cls=True), page_number))
        if not tokens:
            raise OCRBackendError("no text was detected")
        return tokens

    @staticmethod
    def _render_pages(content: bytes, content_type: str) -> list[Any]:
        import numpy as np

        if content_type == "application/pdf":
            try:
                import pypdfium2 as pdfium
            except ImportError as exc:
                raise OCRBackendError("PDF input requires pypdfium2") from exc
            document = pdfium.PdfDocument(content)
            return [np.asarray(page.render(scale=2).to_pil().convert("RGB")) for page in document]
        try:
            image = Image.open(io.BytesIO(content)).convert("RGB")
        except Exception as exc:
            raise OCRBackendError("invalid or unsupported image") from exc
        return [np.asarray(image)]

    @staticmethod
    def _parse_legacy(results: Any, page: int) -> list[OCRToken]:
        tokens: list[OCRToken] = []
        for page_result in results or []:
            for line in page_result or []:
                if len(line) < 2:
                    continue
                box, recognition = line[0], line[1]
                text, confidence = recognition[0], recognition[1]
                if str(text).strip():
                    tokens.append(OCRToken(text=str(text).strip(), confidence=float(confidence), page=page, bbox=_box(box)))
        return tokens

    @staticmethod
    def _parse_v3(results: Iterable[Any], page: int) -> list[OCRToken]:
        tokens: list[OCRToken] = []
        for result in results or []:
            payload = _result_payload(result)
            texts = payload.get("rec_texts") or []
            scores = payload.get("rec_scores") or []
            boxes = payload.get("rec_boxes") or payload.get("dt_polys") or []
            for text, score, box in zip(texts, scores, boxes):
                if str(text).strip():
                    tokens.append(OCRToken(text=str(text).strip(), confidence=float(score), page=page, bbox=_box(box)))
        return tokens


class PaddleOCRVLBackend(PaddleOCRBackend):
    """Lazy local PaddleOCR-VL document parser adapter."""

    name = "paddle_vl"

    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                from paddleocr import PaddleOCRVL
            except ImportError as exc:
                raise OCRBackendError("PaddleOCR-VL dependencies are not installed") from exc
            self._engine = PaddleOCRVL(use_doc_orientation_classify=True, use_doc_unwarping=True)
        return self._engine

    def extract(self, content: bytes, content_type: str) -> list[OCRToken]:
        tokens: list[OCRToken] = []
        for page_number, page in enumerate(self._render_pages(content, content_type), start=1):
            results = self._get_engine().predict(page, format_block_content=True)
            tokens.extend(self._parse_vl(results, page_number))
        if not tokens:
            raise OCRBackendError("no document content was detected")
        return tokens

    @staticmethod
    def _parse_vl(results: Iterable[Any], page: int) -> list[OCRToken]:
        tokens: list[OCRToken] = []
        for result in results or []:
            for block in _result_payload(result).get("parsing_res_list") or []:
                content = str(block.get("block_content") or "").strip()
                bbox_values = block.get("block_bbox")
                if not content or not bbox_values:
                    continue
                bbox = _box(bbox_values)
                lines = [line.strip() for line in content.splitlines() if line.strip()]
                line_height = max((bbox.y2 - bbox.y1) / max(len(lines), 1), 1.0)
                for index, line in enumerate(lines):
                    if _is_markdown_separator(line):
                        continue
                    tokens.append(
                        OCRToken(
                            text=line,
                            confidence=0.90,
                            page=page,
                            bbox=BoundingBox(
                                x1=bbox.x1,
                                y1=bbox.y1 + index * line_height,
                                x2=bbox.x2,
                                y2=min(bbox.y2, bbox.y1 + (index + 1) * line_height),
                            ),
                        )
                    )
        return tokens


def _is_markdown_separator(line: str) -> bool:
    return not line.replace("|", "").replace(":", "").replace("-", "").strip()


def build_backend(name: str) -> OCRBackend:
    backends = {"fixture": FixtureOCRBackend, "paddle": PaddleOCRBackend, "paddle_vl": PaddleOCRVLBackend}
    try:
        return backends[name.strip().casefold()]()
    except KeyError as exc:
        raise ValueError(f"unsupported OCR backend: {name}") from exc
