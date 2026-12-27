from types import SimpleNamespace

from app.parsing.pdf_parser import (
    _markdown_without_furniture,
    _repeated_furniture_texts,
    _sections_from_items,
    _sections_in_reading_order,
)


class _Item:
    def __init__(self, label: str, text: str, page: int, layer: str = "body") -> None:
        self.label = label
        self.text = text
        self.content_layer = layer
        self.prov = [SimpleNamespace(page_no=page)]


class _Document:
    def __init__(self, items: list[_Item], markdown: str = "") -> None:
        self.items = items
        self._markdown = markdown

    def iterate_items(self, included_content_layers=None):
        allowed = None
        if included_content_layers is not None:
            allowed = {str(getattr(layer, "value", layer)).lower() for layer in included_content_layers}
        for item in self.items:
            if allowed is None and item.content_layer == "furniture":
                continue
            if allowed is not None and item.content_layer not in allowed:
                continue
            yield item, 1

    def export_to_markdown(self) -> str:
        return self._markdown


def _annual_report_items() -> list[_Item]:
    items: list[_Item] = []
    items.extend(
        [
            _Item("section_header", "Manufacturing Activities", 1),
            _Item(
                "text",
                "The Company has completed Phase-III expansion project which was initiated during the year 2024. All key products such as Paneer, Liquid milk processing, Cheddar cheese and Tofu paneer range of products have been successfully expanded.",
                1,
            ),
            _Item("page_footer", "10", 1, "furniture"),
        ]
    )
    for page in range(2, 6):
        items.extend(
            [
                _Item("section_header", "Milky Mist Dairy Food Limited", page),
                _Item("text", "(formerly known as Milky Mist Dairy Food Private Limited)", page),
                _Item("section_header", f"Note {page}", page),
                _Item("text", f"Body text for note {page} with unique financial details.", page),
                _Item("page_footer", str(page + 8), page, "furniture"),
            ]
        )
        items.extend(
            [
                _Item("page_header", "Annual Report 2025-2026", page + 10, "furniture"),
                _Item("section_header", "Annual Report 2025-2026", page + 10),
                _Item("text", "(All amounts in ` Lakhs, unless otherwise stated)", page + 10),
                _Item("text", f"Continuation paragraph from page {page + 10}.", page + 10),
            ]
        )
    items.append(_Item("section_header", "Statutory Auditors", 20))
    items.append(_Item("text", "M/s. VKS Aiyer & Co, Chartered Accountants.", 20))
    return items


def test_mislabeled_running_headers_are_excluded_from_sections() -> None:
    document = _Document(_annual_report_items())
    sections = _sections_in_reading_order(document)
    titles = [section.title for section in sections]
    joined = "\n".join(f"{section.title}\n{section.content}" for section in sections)

    assert "Manufacturing Activities" in titles
    assert "Phase-III expansion project" in joined
    assert "Paneer, Liquid milk processing, Cheddar cheese and Tofu paneer" in joined
    assert "Statutory Auditors" in titles
    assert "Milky Mist Dairy Food Limited" not in titles
    assert "Annual Report 2025-2026" not in titles
    assert "(formerly known as Milky Mist Dairy Food Private Limited)" not in joined
    assert "Note 2" in titles
    assert "Body text for note 2" in joined
    assert "Continuation paragraph from page 12." in joined


def test_labeled_page_header_and_footer_are_skipped() -> None:
    items = [
        _Item("page_header", "Annual Report 2025-26", 1, "furniture"),
        _Item("section_header", "BOARD'S REPORT", 1),
        _Item("text", "The Directors hereby present the twelfth Annual Report.", 1),
        _Item("page_footer", "8", 1, "furniture"),
    ]
    furniture_texts = _repeated_furniture_texts(items)
    sections = _sections_from_items(items, _Document(items), furniture_texts)

    assert [section.title for section in sections] == ["BOARD'S REPORT"]
    assert sections[0].content == "The Directors hereby present the twelfth Annual Report."
    assert "annual report 2025-26" in furniture_texts
    assert "8" in furniture_texts


def test_markdown_export_drops_repeated_headers_and_keeps_body() -> None:
    markdown = "\n".join(
        [
            "## Manufacturing Activities",
            "",
            "The Company has completed Phase-III expansion project.",
            "",
            "## Milky Mist Dairy Food Limited",
            "",
            "(formerly known as Milky Mist Dairy Food Private Limited)",
            "",
            "## Note 2",
            "",
            "Body text for note 2 with unique financial details.",
        ]
    )
    items = _annual_report_items()
    furniture_texts = _repeated_furniture_texts(items)
    cleaned = _markdown_without_furniture(markdown, furniture_texts)

    assert "## Manufacturing Activities" in cleaned
    assert "Phase-III expansion project" in cleaned
    assert "## Note 2" in cleaned
    assert "Milky Mist Dairy Food Limited" not in cleaned
    assert "formerly known as Milky Mist Dairy Food Private Limited" not in cleaned
