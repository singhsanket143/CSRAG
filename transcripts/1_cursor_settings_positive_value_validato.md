# Settings positive value validator
_Exported on 20/12/2026 at 12:19:07 GMT from Cursor (3.30.14)_

---

**User**

in @app/config/settings.py lets add a validator for @app/config/settings.py:21 @app/config/settings.py:22 such that the values are always positive (>0)

---

**Cursor**

I'll inspect the settings module and how those two PDF limits are used so the validator can keep both values strictly positive.

The file already uses `field_validator` for other settings. I’ll add one validator covering both PDF limits so each must be greater than zero.

`pdf_max_pages` and `pdf_max_file_size_mb` now reject any value that is not greater than 0.

```39:44:app/config/settings.py
    @field_validator("pdf_max_pages", "pdf_max_file_size_mb")
    @classmethod
    def pdf_limits_are_positive(cls, value: int) -> int:
        if value > 0:
            return value
        raise ValueError("must be greater than 0")
```

A quick check confirmed that `1` is accepted for both fields, while `0` and negative values raise a validation error.

---

**User**

A new utility function underscore page underscore number, which is going to take an item and inside this item, we will try to extract the page number using the provenance object from docling, right? We will try to first of all check whether that item has a provenance property or not, which is the PROV property. If there is no provenance property, then we are going to just return none, because maybe docling was not able to parse the page number of that particular item. If there is a provenance property, then we will try to extract the zeroth item of that provenance and put it as the page number. And then we will check if that zeroth property is a valid integer, we are going to return that as the page number. Otherwise, we are going to return none.

---

**Cursor**

I'll inspect the PDF parser, related schemas, and how Docling provenance is represented so the page-number helper can match the rest of the code.

Docling stores page numbers on `item.prov[0].page_no`. I’ll add `_page_number` so a missing or empty `prov`, or a non-integer page value, returns `None`.

`_page_number` is now in `app/parsing/pdf_parser.py`. It reads Docling provenance and returns an integer page number, or `None` when that value is missing.

```6:14:app/parsing/pdf_parser.py
def _page_number(item: object) -> int | None:
    prov = getattr(item, "prov", None)
    if not prov:
        return None

    page_number = getattr(prov[0], "page_no", None)
    if isinstance(page_number, int) and not isinstance(page_number, bool):
        return page_number
    return None
```

The helper:

1. Looks for `item.prov`. If it is missing or empty, it returns `None`.
2. Takes the first provenance entry and reads `page_no` from it. In Docling, `prov[0]` is a `ProvenanceItem`, and the page number lives on `page_no`.
3. Returns that value only when it is a real integer; otherwise it returns `None`.

---

**User**

So in pdf-parser.py, let's write one more function underscore label. This label will take an element and will try to extract the label property out of it. And from the label property, we can try to extract the value property and eventually return the string format of the value by stripping any white spaces and converting that to the lowercase. Our main agenda is to make sure that any docling item we extract the label is actually converted into a plain lowercase string for the corresponding value.

---

**Cursor**

I’ll add `_label` next to `_page_number` so Docling enum labels become stripped lowercase strings.

`_label` is now in `app/parsing/pdf_parser.py`. It turns a Docling item’s label into a stripped lowercase string.

```17:23:app/parsing/pdf_parser.py
def _label(element: object) -> str:
    label = getattr(element, "label", None)
    if label is None:
        return ""

    value = getattr(label, "value", label)
    return str(value).strip().lower()
```

It reads `element.label`, then `label.value` when that property exists, which is how Docling enums such as `DocItemLabel.SECTION_HEADER` expose `"section_header"`. The result is converted with `str()`, stripped, and lowercased, so values like `section_header` and `page_header` can be compared against `_HEADINGS` and `_SKIPPED`. If the element has no label, the function returns an empty string.

---

**User**

Now let's try to write a new utility underscore figure underscore text, which is going to take an item and a document object. Now first of all, we will try to extract caption text from the item. If the caption text exists, we will try to extract that in the form of a string and strip its white spaces. Then for that item, we will try to extract the page number using the page number utility we have written. And we will also check if that item is a image or not. Now if the caption exists and the page also exist, then we are going to return it in the format of figure followed by a page wrapped in parenthesis and then colon and the remaining caption. If there is no page and only caption, then we can just say figure colon caption. If it was an image and there is a page number but no caption, we can just say figure on page and the page number. If there is neither page number nor caption, we can just say figure. If none of this is valid, we can just return an empty string.

---

**Cursor**

I’ll inspect Docling’s caption and picture APIs, then add `_figure_text` using the existing page-number helper.

Caption text comes from Docling’s `caption_text(document)`, and pictures use the `picture` label. I’ll add `_figure_text` with the return formats you described.

`_figure_text` is now in `app/parsing/pdf_parser.py`. It builds a short figure string from an item’s caption, page number, and whether the item is an image.

```26:45:app/parsing/pdf_parser.py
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
        return f"figure ({page}): {caption}"
    if caption:
        return f"figure: {caption}"
    if is_image and page is not None:
        return f"figure on page {page}"
    if is_image:
        return "figure"
    return ""
```

It reads caption text with Docling’s `caption_text(document)` when that method exists, then strips whitespace. Page numbers come from `_page_number`. An item counts as an image when its label is `picture` or `image`.

The return values are:

- caption and page: `figure (4): Architecture overview`
- caption only: `figure: Architecture overview`
- image with a page and no caption: `figure on page 2`
- image with neither: `figure`
- anything else: empty string

---

**User**

So now let's write one more utility function, underscore table underscore markdown, which is going to take an item and a document, and if the item has an export to markdown property or a method on top of it, which is callable, then we are going to call it and return the stripped string out of it.

---

**Cursor**

I’ll add `_table_markdown` using the same callable-check pattern as caption extraction, then pass the document into Docling’s `export_to_markdown`.

`_table_markdown` is now in `app/parsing/pdf_parser.py`. It exports a Docling item to markdown when that method is available.

```48:56:app/parsing/pdf_parser.py
def _table_markdown(item: object, document: object) -> str:
    export_to_markdown = getattr(item, "export_to_markdown", None)
    if not callable(export_to_markdown):
        return ""

    markdown = export_to_markdown(document)
    if markdown is None:
        return ""
    return str(markdown).strip()
```

If `item.export_to_markdown` is callable, the helper calls it with the document, converts the result to a string, and strips surrounding whitespace. If the method is missing or not callable, it returns an empty string.

---

**User**

Let's write one more utility called as sections in reading order. This utility should be returning a list of PDF sections. Now, what we would like to do, we would like to go through the document in the reading order by calling iterate items function. This will give us an item and the corresponding level. Now, for each item, we will try to extract the label. If the label is in the available set of headings, so there is a headings, variable also, then in that case, we will try to extract the text out of that and convert it to a string and strip it. If the label is a table, then we are going to call the table markdown function to get the rendered table. If the label is a picture, then we are going to call the figure text function to get the corresponding figure string. If the label is the part of the skipped subset, then we are going to just skip it. In any other case, we are going to just try to extract the text and append that. text altogether.

---

**Cursor**

I’ll inspect the parser, PDF section schema, and Docling’s `iterate_items` so `_sections_in_reading_order` can group headings and body text correctly.

I’ll add `_sections_in_reading_order` so headings start new `PDFSection`s and tables, figures, and body text are appended in Docling reading order.

`_sections_in_reading_order` is now in `app/parsing/pdf_parser.py`. It walks the Docling document in reading order and returns a list of `PDFSection` objects.

```68:99:app/parsing/pdf_parser.py
def _sections_in_reading_order(document: object) -> list[PDFSection]:
    sections: list[PDFSection] = []
    title = ""
    parts: list[str] = []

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
```

For each item from `iterate_items()`:

- `title` and `section_header` close the current section and start a new one with that heading text
- `table` items are rendered with `_table_markdown`
- `picture` items are rendered with `_figure_text`
- `page_header` and `page_footer` are skipped
- every other item contributes its stripped text

Text that appears before the first heading is kept in a section with an empty title.

Caption items currently stay in the body as ordinary text, so a caption can show up twice: once as its own line, and again inside the figure or table rendering. If you want captions skipped because they are already included there, that can be added next.

---

**User**

Let's write one more utility function, underscore build, underscore docling, underscore converter, which is going to take one property, do OCR as a boolean, and it is going to return the converter object for docling. we need to return the document converter, inside which we will be giving format options. The input format for PDF will be the PDF format options, and we can create a pipeline options object, inside which we can have the property do OCR, that will be coming from the parameter. The do table structure should be always true, generate picture images should be always true, and the table structure options will be do cell matching is equals to false.

---

**Cursor**

`_build_docling_converter` is now in `app/parsing/pdf_parser.py`. It returns a Docling `DocumentConverter` configured for PDF parsing.

```106:118:app/parsing/pdf_parser.py
def _build_docling_converter(do_ocr: bool) -> DocumentConverter:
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
```

The converter uses PDF format options with these pipeline settings:

- `do_ocr` comes from the function argument
- `do_table_structure` is always `True`
- `generate_picture_images` is always `True`
- `table_structure_options.do_cell_matching` is always `False`

A check with both `do_ocr=True` and `do_ocr=False` confirmed those values are stored on the converter.

---

**User**

Can you move the imports inside the function so that whenever the function is called, the imports are only used then and not always?

---

**Cursor**

I’ll move the Docling imports into `_build_docling_converter` and drop the module-level `DocumentConverter` return type so those packages load only when the function runs.

The Docling imports now live inside `_build_docling_converter`, so they load only when that function is called.

```102:117:app/parsing/pdf_parser.py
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
```

Importing `app.parsing.pdf_parser` no longer pulls in the Docling converter modules. The return type is `object` because `DocumentConverter` is not available at module import time.

---

**User**

Let's now implement the validate method in the PDF parser class. This is going to be a simpler method where we want to actually check all the remaining set of validations before we actually pass on the conversion to docling. In this one, we can check whether the file exists on the path or not, whether the size on that path is a valid size, like at least greater than zero or not. If the size on the path is, of course, within the max bytes range or not, whether it is a valid PDF by checking the initial PDF headers or not. We can use a simpler library like, let's say, PyPDF, so that, or let's say PyBDF2 also, so that we can just load the PDF in a cheap way and just very quickly verify whether it's a valid PDF or not to be loaded. And then, once that PDF is loaded, we can extract the number of pages from the PDF in a, let's say, a pages variable, and then verify whether the pages are within the max pages range or not. Mainly, this should be a validate function that will be executed before docling actually starts doing the magic.

---

**Cursor**

I’ll inspect the PDF parser class, settings, and current dependencies so `validate` can check path, size, PDF header, and page count before Docling runs.

`pypdf` isn’t installed yet, so I’ll add it and implement `validate` to check existence, size, PDF header, loadability, and page count.

`PdfParser.validate` now checks a file before Docling conversion. It confirms the path, size, PDF header, that `pypdf` can load the file, and that the page count is within range.

```31:59:app/parsing/pdf_parser.py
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
```

The checks run in this order:

1. The path must point to an existing file.
2. The file size must be greater than 0 and no larger than `max_bytes`.
3. The file must start with the `%PDF-` header.
4. `pypdf` must be able to load it.
5. The page count must be at least 1 and no greater than `max_pages`.

`pypdf` was added as a project dependency so this cheap pre-check can run without starting Docling.

---

**User**

Now let's implement the parse function in the PDF parser class, which is expected to return a parsed PDF. We are going to first of all create the path object. We will validate the path using the validator method that we have just written. Then we can call the open converter function and convert the PDF using docling. And we can check the status of the result. If the status value is in the accepted status, then we can say that we can return the document in the form of a parsed PDF object. And the sections from the document we can try to extract. And the document text we can try to extract. If there is a error in the accepted status, we can say docling has failed to parse. To extract the sections from the document, we can call the sections in reading order functions if iterate items functions is available on the document object.

---

**Cursor**

`parse` is currently an empty stub. I’ll implement it to validate the path, convert with Docling, then build a `ParsedPdf` from accepted results.

---

**User**

So instead of calling export to text, let's call export to Markdown so that we have at least the default Markdown in the form of the text that we are storing inside the parsed PDF.

---

**Cursor**

`parse` now stores Docling’s default Markdown export in `ParsedPdf.raw_text`.

```61:83:app/parsing/pdf_parser.py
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
        sections: list[PDFSection] = []
        if callable(getattr(document, "iterate_items", None)):
            sections = _sections_in_reading_order(document)

        raw_text = ""
        export_to_markdown = getattr(document, "export_to_markdown", None)
        if callable(export_to_markdown):
            raw_text = str(export_to_markdown() or "").strip()

        return ParsedPdf(sections=sections, raw_text=raw_text, source=str(path))
```

After validation and conversion, a successful or partially successful result still extracts sections with `_sections_in_reading_order` when `iterate_items` is available. The document text now comes from `export_to_markdown()`, stripped, and is saved as `raw_text`.

---

**User**

<timestamp>Saturday, Dec 19, 2026, 4:33 PM (UTC)</timestamp>
<system_notification>
The following task has finished. If you were already aware, ignore this notification and do not restate prior responses.

<task>
kind: shell
status: aborted
task_id: 800593
title: Parse a blank PDF through Docling and inspect ParsedPdf
tool_call_id: call-848f7d9b-d0e6-442b-af83-42b970cbe153-142
fc_85cd3bc2-9c30-943d-8026-cb0cb5317892_2
detail: terminated_by_user
output_path: /Users/sanket/.cursor/projects/Users-sanket-Developer-CSRAG/terminals/800593.txt
</task>
</system_notification>
<user_query>Briefly inform the user about the task result and perform any follow-up actions (if needed). If there's no follow-ups needed, don't explicitly say that.</user_query>

---

**Cursor**

The Docling smoke test for `parse` was stopped before it finished. It had started loading model weights, but it never printed a parsed result.

`parse` itself is in place, and `raw_text` now comes from `export_to_markdown()`. A later check with a fake converter confirmed that markdown is stored correctly.

---

**User**

So now in the root folder of the project, there is a new folder sample PDFs, which has one PDF file. I want you to try to parse this PDF file using the new PDF parser utility that we have written. And once the parsing has been done maybe try to store the final markdown that has been extracted in a temporary folder so that I can also read it.

---

**Cursor**

The sample PDF is 194 pages and about 5.6 MB, so it fits the default parser limits. I’ll parse it with Docling and write the extracted markdown to a temp folder.

---

**User**

where are you writing the final extracted text ? if the writing has started

---

**Cursor**

The markdown will be written to:

`/var/folders/h9/zp4_pjdd1bj_zsd205nb2tzw0000gn/T/csrag-pdf-parse/pdf1.md`

Writing has not started yet. The temp folder exists, but `pdf1.md` is not there because the script writes the file only after Docling finishes parsing. That parse of `sample_pdfs/pdf1.pdf` is still running.

---

**User**

<timestamp>Saturday, Dec 19, 2026, 4:43 PM (UTC)</timestamp>
<system_notification>
The following task has finished. If you were already aware, ignore this notification and do not restate prior responses.

<task>
kind: shell
status: success
task_id: 800594
title: Parse sample PDF and write markdown to temp
tool_call_id: call-207652ac-0221-4740-9787-a0631845dcde-162
fc_22a2ba2e-405a-948e-92b5-d4cee17f47cd_0
output_path: /Users/sanket/.cursor/projects/Users-sanket-Developer-CSRAG/terminals/800594.txt
</task>
</system_notification>
<user_query>Briefly inform the user about the task result and perform any follow-up actions (if needed). If there's no follow-ups needed, don't explicitly say that.</user_query>

---

**Cursor**

Parsing finished successfully. `sample_pdfs/pdf1.pdf` produced 728 sections and 807,639 characters of markdown.

You can read the extracted markdown here:

`/var/folders/h9/zp4_pjdd1bj_zsd205nb2tzw0000gn/T/csrag-pdf-parse/pdf1.md`

The file starts with the Milky Mist annual report cover and shareholder notice.

