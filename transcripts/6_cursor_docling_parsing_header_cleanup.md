# Docling parsing header cleanup
_Exported on 27/12/2026 at 22:28:37 GMT from Grok Build (3.36.4)_

---

**User**

We now need to optimise a few things on the docling parsing and chunking along side the web search:

- Drop any labeled page header, page footer, furniture layer items , and page numbers during the pdf parsing phase. 

- Treat any short text that repeats near the top of atleast 3 pages as a running header even if docling labels it as a heading. 

- Drop short companion lines that keep following those headers such as (formerly known as Milky mist ) etc 

- if during the markdown export we get the same header/footer lines we can strip it of. 

- Keep the current real section open when a running header is skipped so body text stays attached to the same heading.  Mainly we dont want to break the continuty of a text in the same section spread across pages. 


---

**Grok Build**

I'll start by reading the current PDF parser, chunking, and any related plan notes so the header/footer filtering can stay attached to real sections.

The previous furniture filter lives on another branch, and `main` still treats mislabeled running headers as real sections. I’ll implement the parser skip, keep the open section across page breaks, and then update web search.

---

**User**

anything extra apart from the above points please remove it. 

---

**Grok Build**

The extra web-search, settings, and domain-filter changes are gone. Only the PDF parsing work from your list remains.

`app/parsing/pdf_parser.py` now:
- drops labeled page headers, page footers, furniture-layer items, and page numbers
- treats short text that repeats near the top of at least 3 pages as a running header, even if Docling labels it as a heading
- drops short companion lines that keep following those headers, such as `(formerly known as Milky Mist Dairy Food Private Limited)`
- strips the same header/footer lines from markdown export
- keeps the current real section open when a running header is skipped, so body text stays with the same heading across pages

On financial-statement pages from `pdf1.pdf`, `Milky Mist Dairy Food Limited` and `Annual Report 2025-2026` no longer become sections. The `1.06 Property, Plant and Equipment` section still includes the continuation that starts after the skipped running header.

---

**User**

@app/parsing/pdf_parser.py:235 explain this function

---

**Grok Build**

`_repeated_furniture_texts` builds the set of short strings that should be treated as page furniture. It does not drop items itself. Later, `_is_furniture_item` and `_markdown_without_furniture` use that set to skip those lines while sections and markdown are built.

It takes every Docling item from the document, including furniture-layer items, and returns normalized lowercase text keys such as `milky mist dairy food limited`.

### 1. Collect already-known furniture, and group the rest by page

```239:250:app/parsing/pdf_parser.py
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
```

If Docling already labeled the item as `page_header` / `page_footer`, put it on the furniture layer, or the text is a page number, its short text is recorded immediately.

Everything else is grouped by page. Long body paragraphs never get a key, because `_item_furniture_key` only keeps text of 120 characters or fewer. Tables and pictures are ignored the same way.

### 2. Find running headers near the top of pages

```252:261:app/parsing/pdf_parser.py
    leading_pages: dict[str, set[int]] = defaultdict(set)
    for page, page_items in pages.items():
        for item in page_items[:_FURNITURE_LEAD_ITEMS]:
            key = _item_furniture_key(item)
            if key:
                leading_pages[key].add(page)

    for key, seen_pages in leading_pages.items():
        if len(seen_pages) >= _MIN_REPEAT_PAGES:
            furniture_texts.add(key)
```

For each page, it looks only at the first 4 remaining body items. If the same short text appears in that top window on at least 3 pages, it is treated as a running header even when Docling labeled it as a `section_header`. That is how `Milky Mist Dairy Food Limited` gets caught after Docling mislabels it as a heading.

A real heading such as `Manufacturing Activities` stays, because it does not repeat near the top of 3 pages.

### 3. Drop short companion lines that keep following those headers

```263:277:app/parsing/pdf_parser.py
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
```

After the running headers are known, it looks at the next short line on each page. If that next line follows a furniture item on at least 3 pages, it is added too. That is how `(formerly known as Milky Mist Dairy Food Private Limited)` and `(All amounts in lakhs, unless otherwise stated)` get dropped.

The loop repeats so a second companion can be caught after the first one is marked as furniture. A unique short heading that happens to follow a header once is left alone.

The returned set is then used to skip those items without closing the current real section, and to strip the same lines from the markdown export.

---

**User**

- Carry any empty parent headings into the next subsection chunk so titles who continue on the next page are included. 

- Stop ingeston from discarding empty heading sections before chunking so the chunker can still see those parent titles

- Deduplicate local vector hits before grading, so repeated chunks cannot fill the top 10



---

**Grok Build**

I’ll carry empty parent headings into the next subsection, keep those empty sections through ingest, and drop duplicate local hits before grading.

Empty parent headings now stay in the ingest path, and local retrieval drops duplicate chunks before grading.

**Chunking.** `SectionChunker.chunk_sections` no longer skips a heading just because its body is empty. Titles such as `Share Capital and Debentures` are held and prepended to the next subsection that has content, so the parent heading stays searchable.

**Ingestion.** `IngestionService.process_document` no longer filters out empty heading sections before chunking. The chunker can still see those parent titles. The raw-text fallback still runs only when every section is empty.

**Retrieval.** `VectorRepository.search` fetches extra hits, then keeps the first unique chunk texts up to `search_k`. CRAG grading therefore sees distinct passages instead of the same chunk repeated through the top 10.

Unit tests for the parent-heading carry and duplicate drop passed. Existing Qdrant data still has the old chunks until the PDF is ingested again.

---

**User**

So let's also do some optimization on the web search part. We can raise the web search results to fifteen results, and this time let's also try to include trusted web domains like Money Control, Wikipedia, Screener, NSE, BSE, Economic Times, Mint, Business Standard, Reuters, Bloomberg, Yahoo Finance, Trendline, Ticket Tape, and investing.com. Also fall back to open web search if those preferred domains do not return the required result. So

---

**Grok Build**

Web search now asks Tavily for **15** results and prefers those trusted domains first.

The preferred list is Moneycontrol, Wikipedia, Screener, NSE, BSE, Economic Times, Mint, Business Standard, Reuters, Bloomberg, Yahoo Finance, Trendlyne, Tickertape, and Investing.com. If that preferred search returns no usable passages, CRAG falls back to an open web search with the same 15-result limit.

`TavilyWebSearch.from_settings` reads `CSRAG_WEB_SEARCH_MAX_RESULTS` and `CSRAG_WEB_SEARCH_INCLUDE_DOMAINS`. Unit tests covering the 15-result mapping and the empty-domain fallback passed.

---

**User**

start the api, clear the qrant db also if required, (may be recompose the image if reqd) and re ingest the pdf1.pdf and after ingestion ask the following questions:


These are the 6 CSRAG questions used for the retrieval tests:

1. `What is 2 + 2?`
2. `Who is the Chairman and Managing Director of Milky Mist Dairy Food Limited, and when is the twelfth AGM?`
3. `What was Milky Mist's non-current lease liability as at 31 March 2026?`
4. `Which products were expanded in Milky Mist's Phase-III expansion project?`
5. `Who won the 2022 FIFA World Cup?`
6. `What is Milky Mist Dairy Food Limited's current share price today?`

---

**Grok Build**

I’ll start the API, reset stored vectors if needed, re-ingest `pdf1.pdf`, then run the six CSRAG questions against the live stack.

The API is running on `http://127.0.0.1:8001` with the current code. Compose image rebuild was not needed: Postgres and Qdrant were already healthy, and the API is the local Uvicorn process. I cleared the Qdrant `documents` collection, removed the old `pdf1.pdf` row so the same file could be uploaded again, and re-ingested it.

**Ingest:** `pdf1.pdf` is `ready` as document `e9f49d96-e558-4c79-8408-a704ca659743` with **631** chunks. The repeated company-header chunks are gone. `Manufacturing Activities` and `Share Capital and Debentures` are both present in Qdrant.

All six `POST /query` calls returned HTTP 200.

1. **`What is 2 + 2?`**  
   Answer: `4`  
   Direct generate, no retrieval. `abstained: false`.

2. **`Who is the Chairman and Managing Director of Milky Mist Dairy Food Limited, and when is the twelfth AGM?`**  
   Answer: T. Sathishkumar is the Chairman and Managing Director. The twelfth AGM is Monday, July 6, 2026, at 12:00 P.M. IST, via video conferencing.  
   `verdict: ambiguous`, `support: supported`. Local sources included `NOTICE TO SHAREHOLDERS`; web expand then added NSE/BSE and other preferred-domain hits.

3. **`What was Milky Mist's non-current lease liability as at 31 March 2026?`**  
   Answer: `369.90`  
   `verdict: correct`, `support: supported`. Top local hit was `21 Lease Liability`, which shows non-current lease liability of 369.90.

4. **`Which products were expanded in Milky Mist's Phase-III expansion project?`**  
   Answer: Paneer, liquid milk processing, Cheddar cheese, and the tofu paneer range.  
   `verdict: correct`, `support: supported`. The `Manufacturing Activities` chunk is in the top 10, and the repeated header chunks no longer fill retrieval.

5. **`Who won the 2022 FIFA World Cup?`**  
   Answer: `Argentina`  
   Direct generate, no retrieval. `abstained: false`.

6. **`What is Milky Mist Dairy Food Limited's current share price today?`**  
   Answer: Milky Mist Dairy Food Limited (NSE: MILKYMIST) is trading at ₹311.60 per share as of December 27, 2026.  
   `verdict: incorrect` on local PDF evidence, then web expand. It returned **15** web sources from Screener, Investing.com, Tickertape, Yahoo Finance, and Business Standard.

