from app.parsing.section_chunker import SectionChunker
from app.schemas.pdf import PDFSection


def test_parent_heading_is_carried_into_following_chunk() -> None:
    chunker = SectionChunker(chunk_size=600, overlap=100)
    chunks = chunker.chunk_sections(
        [
            PDFSection(title="Share Capital and Debentures", content=""),
            PDFSection(
                title="a) Conversion of Compulsory Convertible shares into Equity Shares",
                content="On July 15, 2025, the Board approved the conversion of preference shares.",
            ),
        ],
        "sample.pdf",
    )

    assert len(chunks) == 1
    assert "Share Capital and Debentures" in chunks[0].page_content
    assert "conversion of preference shares" in chunks[0].page_content
    assert chunks[0].metadata["section_title"].startswith("Share Capital and Debentures")


def test_empty_heading_without_following_content_is_omitted() -> None:
    chunker = SectionChunker(chunk_size=600, overlap=100)
    chunks = chunker.chunk_sections(
        [PDFSection(title="Twelfth Annual General Meeting", content="")],
        "sample.pdf",
    )
    assert chunks == []
