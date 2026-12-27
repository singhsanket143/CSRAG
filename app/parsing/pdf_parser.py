import re
from collections import Counter, defaultdict
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config.settings import Settings
from app.schemas.pdf import PDFSection, ParsedPdf

_HEADINGS = {"title", "section_header"}
_SKIPPED = {"page_header", "page_footer"}
_FURNITURE_LAYER = "furniture"
_ACCEPTED_STATUS = {"success", "partial_success"}
_PDF_HEADER = b"%PDF-"
_MAX_FURNITURE_CHARS = 120
_FURNITURE_LEAD_ITEMS = 4
_MIN_REPEAT_PAGES = 3
_MIN_MARKDOWN_HEADING_REPEATS = 8
_PAGE_NUMBER = re.compile(r"^(?:page\s+)?\d{1,3}(?:\s*(?:/|of)\s*\d{1,3})?$", re.I)
_MARKDOWN_HEADING = re.compile(r"^#+\s*")


class PdfParser:
    """Validate a PDF, then convert it with Docling"""
    def __init__(
        self, 
        *,
        max_pages: int,
        max_file_size_mb: int,
        do_ocr: bool,
        converter: object
    ) -> None:
        if max_pages < 1 or max_file_size_mb < 1:
            raise ValueError("max_pages and max_file_size_mb must be atleast 1")
        self.max_pages = max_pages
        self.max_bytes = max_file_size_mb * 1024 * 1024
        self.do_ocr = do_ocr
        self.converter = converter

    @classmethod
    def from_settings(cls, settings: Settings) -> "PdfParser":
        return cls(
            max_pages=settings.pdf_max_pages,
            max_file_size_mb=settings.pdf_max_file_size_mb,
            do_ocr=settings.pdf_do_ocr,
            converter=None,
        )

    def validate(self, pdf_path: Path) -> None:
        if not pdf_path.is_file():
            raise FileNotFoundError(f"PDF file was not found: {pdf_path}")

        size = pdf_path.stat().st_size
        if size <= 0:
            raise ValueError("PDF file size must be greater than 0")
        if size > self.max_bytes:
            raise ValueError(
                f"PDF file size {size} exceeds the maximum of {self.max_bytes} bytes"
            )

        with pdf_path.open("rb") as handle:
            header = handle.read(len(_PDF_HEADER))
        if header != _PDF_HEADER:
            raise ValueError("file is not a valid PDF")

        try:
            reader = PdfReader(pdf_path)
            pages = len(reader.pages)
        except (PdfReadError, OSError, ValueError) as exc:
            raise ValueError("file is not a valid PDF") from exc

        if pages < 1:
            raise ValueError("PDF must contain at least 1 page")
        if pages > self.max_pages:
            raise ValueError(
                f"PDF has {pages} pages, which exceeds the maximum of {self.max_pages}"
            )

    def parse(self, pdf_path: Path) -> ParsedPdf:
        path = Path(pdf_path)
        self.validate(path)

        converter = self._open_converter()
        result = converter.convert(path, raises_on_error=False)

        status = getattr(result, "status", None)
        status_value = str(getattr(status, "value", status) or "").strip().lower()
        if status_value not in _ACCEPTED_STATUS:
            raise ValueError("docling has failed to parse")

        document = getattr(result, "document", None)
        items = _document_items(document)
        furniture_texts = _repeated_furniture_texts(items)
        sections: list[PDFSection] = []
        if items:
            sections = _sections_from_items(items, document, furniture_texts)

        raw_text = ""
        export_to_markdown = getattr(document, "export_to_markdown", None)
        if callable(export_to_markdown):
            raw_text = str(export_to_markdown() or "").strip()
        if not furniture_texts:
            furniture_texts = _furniture_texts_from_markdown(raw_text)
        raw_text = _markdown_without_furniture(raw_text, furniture_texts)

        return ParsedPdf(sections=sections, raw_text=raw_text, source=str(path))

    def _open_converter(self) -> object:
        if self.converter is None:
            self.converter = _build_docling_converter(self.do_ocr)
        return self.converter


def _page_number(item: object) -> int | None:
    prov = getattr(item, "prov", None)
    if not prov:
        return None

    page_number = getattr(prov[0], "page_no", None)
    if isinstance(page_number, int) and not isinstance(page_number, bool):
        return page_number
    return None


def _label(element: object) -> str:
    label = getattr(element, "label", None)
    if label is None:
        return ""

    value = getattr(label, "value", label)
    return str(value).strip().lower()


def _content_layer(item: object) -> str:
    layer = getattr(item, "content_layer", None)
    if layer is None:
        return ""
    value = getattr(layer, "value", layer)
    return str(value).strip().lower()


def _normalize_text(text: str) -> str:
    return " ".join(text.split()).strip().lower()


def _is_short_furniture_text(text: str) -> bool:
    normalized = _normalize_text(text)
    return bool(normalized) and len(normalized) <= _MAX_FURNITURE_CHARS


def _is_page_number(text: str) -> bool:
    return bool(_PAGE_NUMBER.fullmatch(_normalize_text(text)))


def _figure_text(item: object, document: object) -> str:
    caption = ""
    extract_caption = getattr(item, "caption_text", None)
    if callable(extract_caption):
        raw_caption = extract_caption(document)
        if raw_caption:
            caption = str(raw_caption).strip()

    page = _page_number(item)
    is_image = _label(item) in {"picture", "image"}

    if caption and page is not None:
        return f"figure (page {page}): {caption}"
    if caption:
        return f"figure: {caption}"
    if is_image and page is not None:
        return f"figure on page {page}"
    if is_image:
        return "figure"
    return ""


def _table_markdown(item: object, document: object) -> str:
    export_to_markdown = getattr(item, "export_to_markdown", None)
    if not callable(export_to_markdown):
        return ""

    markdown = export_to_markdown(document)
    if markdown is None:
        return ""
    return str(markdown).strip()


def _item_text(item: object) -> str:
    text = getattr(item, "text", None)
    if text is None:
        return ""
    return str(text).strip()


def _iterate_document_items(document: object, *, include_furniture: bool) -> list[tuple[object, int]]:
    iterate_items = getattr(document, "iterate_items", None)
    if not callable(iterate_items):
        return []

    kwargs: dict[str, object] = {}
    if include_furniture:
        try:
            from docling_core.types.doc.common.content_layer import ContentLayer

            kwargs["included_content_layers"] = {ContentLayer.BODY, ContentLayer.FURNITURE}
        except Exception:
            kwargs = {}

    try:
        return list(iterate_items(**kwargs))
    except TypeError:
        return list(iterate_items())


def _document_items(document: object) -> list[object]:
    if document is None:
        return []
    return [item for item, _level in _iterate_document_items(document, include_furniture=True)]


def _is_labeled_furniture(item: object) -> bool:
    return _label(item) in _SKIPPED or _content_layer(item) == _FURNITURE_LAYER


def _item_furniture_key(item: object) -> str:
    if _label(item) in {"table", "picture", "image"}:
        return ""
    text = _item_text(item)
    if not _is_short_furniture_text(text) and not _is_page_number(text):
        return ""
    return _normalize_text(text)


def _repeated_furniture_texts(items: list[object]) -> set[str]:
    furniture_texts: set[str] = set()
    pages: dict[int, list[object]] = defaultdict(list)

    for item in items:
        text = _item_text(item)
        key = _item_furniture_key(item)
        if _is_labeled_furniture(item) or _is_page_number(text):
            if key:
                furniture_texts.add(key)
            continue

        page = _page_number(item)
        if page is None:
            continue
        pages[page].append(item)

    leading_pages: dict[str, set[int]] = defaultdict(set)
    for page, page_items in pages.items():
        for item in page_items[:_FURNITURE_LEAD_ITEMS]:
            key = _item_furniture_key(item)
            if key:
                leading_pages[key].add(page)

    for key, seen_pages in leading_pages.items():
        if len(seen_pages) >= _MIN_REPEAT_PAGES:
            furniture_texts.add(key)

    changed = True
    while changed:
        changed = False
        companion_pages: dict[str, set[int]] = defaultdict(set)
        for page, page_items in pages.items():
            for index, item in enumerate(page_items[:-1]):
                if not _is_furniture_item(item, furniture_texts):
                    continue
                key = _item_furniture_key(page_items[index + 1])
                if key:
                    companion_pages[key].add(page)
        for key, seen_pages in companion_pages.items():
            if key not in furniture_texts and len(seen_pages) >= _MIN_REPEAT_PAGES:
                furniture_texts.add(key)
                changed = True

    return furniture_texts


def _is_furniture_item(item: object, furniture_texts: set[str]) -> bool:
    if _is_labeled_furniture(item):
        return True

    text = _item_text(item)
    if _is_page_number(text):
        return True

    key = _item_furniture_key(item)
    return bool(key) and key in furniture_texts


def _sections_from_items(
    items: list[object],
    document: object,
    furniture_texts: set[str],
) -> list[PDFSection]:
    sections: list[PDFSection] = []
    title = ""
    parts: list[str] = [] # parts is the content of the section

    def flush() -> None:
        if title or parts:
            sections.append(PDFSection(title=title, content="\n\n".join(parts)))

    for item in items:
        if _is_furniture_item(item, furniture_texts):
            continue

        label = _label(item)
        if label in _HEADINGS:
            flush()
            title = _item_text(item)
            parts = []
            continue

        if label == "table":
            chunk = _table_markdown(item, document)
        elif label == "picture":
            chunk = _figure_text(item, document)
        else:
            chunk = _item_text(item)

        if chunk:
            parts.append(chunk)

    flush()
    return sections


def _sections_in_reading_order(document: object) -> list[PDFSection]:
    items = _document_items(document)
    return _sections_from_items(items, document, _repeated_furniture_texts(items))


def _markdown_line_text(line: str) -> str:
    return _MARKDOWN_HEADING.sub("", line.strip())


def _furniture_texts_from_markdown(markdown: str) -> set[str]:
    counts: Counter[str] = Counter()
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        key = _normalize_text(_markdown_line_text(stripped))
        if key and len(key) <= _MAX_FURNITURE_CHARS:
            counts[key] += 1
    return {key for key, count in counts.items() if count >= _MIN_MARKDOWN_HEADING_REPEATS}


def _markdown_without_furniture(markdown: str, furniture_texts: set[str]) -> str:
    if not markdown:
        return ""

    kept: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            kept.append(line)
            continue
        if stripped.startswith("|"):
            kept.append(line)
            continue

        key = _normalize_text(_markdown_line_text(stripped))
        if _is_page_number(key) or (key and key in furniture_texts):
            continue
        kept.append(line)

    cleaned = "\n".join(kept)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _build_docling_converter(do_ocr: bool) -> object:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableStructureOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pipeline_options = PdfPipelineOptions(
        do_ocr=do_ocr,
        do_table_structure=True,
        generate_picture_images=True,
        table_structure_options=TableStructureOptions(do_cell_matching=True),
    )
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
        }
    )
