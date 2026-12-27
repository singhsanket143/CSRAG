from langchain_core.documents import Document

from app.repositories.vector_repository import _unique_documents


def test_unique_documents_drops_repeated_header_chunks() -> None:
    header = Document(page_content="Section: Milky Mist Dairy Food Limited\n\n(formerly known as Milky Mist Dairy Food Private Limited)")
    body = Document(page_content="Section: Manufacturing Activities\n\nThe Company has completed Phase-III expansion project.")
    hits = [header, header, header, body, header]

    unique = _unique_documents(hits, limit=10)

    assert [doc.page_content for doc in unique] == [header.page_content, body.page_content]
