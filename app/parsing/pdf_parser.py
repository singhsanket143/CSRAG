from app.schemas.pdf import PDFSection

_HEADINGS = {"title", "section_header"}
_SKIPPED = {"page_header", "page_footer"}
_ACCEPTED_STATUS = {"success", "partial_success"}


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


def _sections_in_reading_order(document: object) -> list[PDFSection]:
    sections: list[PDFSection] = []
    title = ""
    parts: list[str] = [] # parts is the content of the section

    def flush() -> None:
        if title or parts:
            sections.append(PDFSection(title=title, content="\n\n".join(parts)))

    for item, _level in document.iterate_items():
        label = _label(item)
        if label in _SKIPPED:
            continue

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


def _build_docling_converter(do_ocr: bool) -> object:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableStructureOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pipeline_options = PdfPipelineOptions(
        do_ocr=do_ocr,
        do_table_structure=True,
        generate_picture_images=True,
        table_structure_options=TableStructureOptions(do_cell_matching=False),
    )
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
        }
    )





