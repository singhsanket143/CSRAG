from pathlib import Path
from tempfile import gettempdir

from app.parsing.pdf_parser import PdfParser

ROOT = Path(__file__).resolve().parents[1]
PDF_PATH = ROOT / "sample_pdfs" / "pdf1.pdf"
OUT_DIR = Path(gettempdir()) / "csrag-pdf-parse"
OUT_PATH = OUT_DIR / "pdf1.md"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    parser = PdfParser(
        max_pages=500,
        max_file_size_mb=50,
        do_ocr=False,
        converter=None,
    )
    print(f"parsing {PDF_PATH}")
    print(f"markdown will be written to {OUT_PATH}")
    parsed = parser.parse(PDF_PATH)
    OUT_PATH.write_text(parsed.raw_text, encoding="utf-8")
    print(f"source={parsed.source}")
    print(f"sections={len(parsed.sections)}")
    print(f"markdown_chars={len(parsed.raw_text)}")
    print(f"wrote={OUT_PATH}")


if __name__ == "__main__":
    main()
