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


