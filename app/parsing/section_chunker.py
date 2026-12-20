from chonkie import MarkdownChef, RecursiveChunker, RecursiveLevel, RecursiveRules, TableChunker, OverlapRefinery
from langchain_core.documents import Document


from app.config.settings import Settings


class SectionChunker:
    """Keep each section intact unless it is too long to store as one chunk."""

    def __init__(self, *, chunk_size: int, overlap: int) -> None:
        if chunk_size < 1 or overlap < 1:
            raise ValueError("chunk_size and overlap must be greater than 0")
        
        if overlap >= chunk_size:
            raise ValueError("overlap must be less than chunk_size")

        
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.chef = MarkdownChef(tokenizer="word")
        self.text = RecursiveChunker(
            tokenizer="word",
            chunk_size=chunk_size,
            rules=[]
        )
        self.table = TableChunker(
            tokenizer="word",
            chunk_size=chunk_size
        )
        self.overlap = OverlapRefinery(
            tokenizer="word",
            context_size=overlap,
            method="prefix",
            merge=False, 
            inplace=False
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "SectionChunker":
        # we can call the object creation like: SectionChunker.from_settings(settings)
        return cls(
            chunk_size=settings.chunk_size_words,
            overlap=settings.chunk_overlap_words
        )


def _document(text: str, title: str, source: str) -> Document:
    return Document(
        page_content=text,
        metadata={
            "section_title": title,
            "source": source
        }
    )

def _collapse_padding(text: str) -> str:
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())

def _with_title(part: str, title: str) -> str:
    prefix = f"Section: {title}"
    if part.startswith(prefix):
        return part
    
    return f"{prefix}\n\n{part}"

def _word_count(text: str) -> int:
    return len(text.split())