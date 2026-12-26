# Tavily API key setting
_Exported on 26/12/2026 at 15:54:45 GMT from Cursor (3.30.14)_

---

**User**

lets add the TAVILITY_API_KEY as the env var in the @app/config/settings.py 

---

**Cursor**

I'll inspect the current settings and related env files so the new key follows the same pattern.

`.env` and `.env.example` already use `TAVILY_API_KEY`, so I’ll add that same name to settings, matching the existing `OPENAI_API_KEY` field.

`TAVILY_API_KEY` is now loaded in settings, using the same name already in `.env` and `.env.example`.

```29:30:app/config/settings.py
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")
```

It defaults to an empty string, same as `openai_api_key`, so the app still starts if the key is missing. Settings now reads the existing `TAVILY_API_KEY` from `.env`.

---

**User**

add a from_settings constructor to @app/rag/web_search.py:6 

---

**Cursor**

I'll inspect `TavilyWebSearch` and how other gateways build themselves from settings so the constructor matches that pattern.

`from_settings` is in place, but construction failed because the Tavily wrapper expects `tavily_api_key`. I'll confirm the wrapper's parameter and fix the constructor so settings can actually build the client.

`TavilyWebSearch.from_settings` now builds the searcher from `settings.tavily_api_key`, matching the other gateways.

```23:25:app/rag/web_search.py
    @classmethod
    def from_settings(cls, settings: Settings) -> "TavilyWebSearch":
        return cls(api_key=settings.tavily_api_key)
```

The wrapper also needed `tavily_api_key` rather than `api_key`; without that, construction failed even when the key was present. `from_settings` now creates a `TavilySearch` client successfully.

---

**User**

@app/rag/web_search.py:29 lets implement this search function, by invoking the incoming query as a payload ({"
query": "........incoming query"}) to the TavilySearch client object we have in the class. 

parse these results and then based on the context retrieved we can create multiple RetrievedChunk using the url as the source and title as the section title and origin as web

---

**Cursor**

I'll inspect the current search stub, `RetrievedChunk`, and Tavily's result shape so the parser can map URL, title, and content correctly.

I'll implement `search` to call Tavily with `{"query": ...}` and map each result into a web `RetrievedChunk`.

`TavilyWebSearch.search` now sends the query to Tavily and turns each hit into a web `RetrievedChunk`.

```30:45:app/rag/web_search.py
    def search(self, query: str) -> list[RetrievedChunk]:
        payload = self._client.invoke({"query": query})
        chunks: list[RetrievedChunk] = []
        for item in _results_from_payload(payload):
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            chunks.append(
                RetrievedChunk(
                    content=content,
                    source=str(item.get("url") or ""),
                    section_title=str(item.get("title") or ""),
                    origin="web",
                )
            )
        return chunks
```

Each result maps as:
- `content` → chunk text
- `url` → `source`
- `title` → `section_title`
- `origin` → `"web"`

Empty snippets are skipped. A live search for “What is corrective retrieval augmented generation?” returned 5 web chunks with URLs and titles filled in.

---

**User**

can u quicly write a sample script and test if @app/rag/web_search.py:10 is working or not ? Search it on the following query string: "What is the recent news on centum electronics regarding defence pacts?"

---

**Cursor**

I'll add a small sample script, then run that Centum Electronics query through `TavilyWebSearch` to confirm the search path works.

`TavilyWebSearch` is working. I ran `scripts/test_web_search.py` with:

`What is the recent news on centum electronics regarding defence pacts?`

It returned **5 web chunks**, each with `origin="web"`, a URL, a title, and snippet text.

The top hits were:
1. **Business Standard** — Centum shares jumped 13% after a JV pact with Israel’s Rafael Advanced Defense Systems for a new India defence company (70% Rafael / 30% Centum).
2. **Angel One** — partnership with Indra Air Traffic to develop air navigation systems for the Indian Navy.
3. **X post** — more detail on the Rafael JV and recent defence orders.
4. **Electronics For You** — MoU with BEL for radar, electronic warfare, and secure communications.
5. **YouTube** — coverage of the Rafael JV announced on December 7, 2026.

You can rerun it with:

```bash
uv run python scripts/test_web_search.py
```

---

**User**

now in CragNodes class add one more node function called as grade_chunks which will use the _decisions gateway to grade the chunks, the query should the active query, and the passages can be the document.content in the state.documents

---

**Cursor**

I'll inspect `CragNodes`, the graph state, and the decision gateway so `grade_chunks` can grade `state.documents` against the active query.

I'll add `grade_chunks` so it grades the active query against `state.documents` and writes the verdict back onto state.

`CragNodes` currently fails to import because of two existing typos in the decision modules. I'll correct those so `grade_chunks` can actually run.

`CragNodes.grade_chunks` now grades the active query against the retrieved passages and stores the verdict on state.

```53:58:app/rag/crag_nodes.py
    def grade_chunks(self, state: GraphState) -> GraphState:
        """CRAG grade: score retrieved chunks and set the retrieval verdict."""
        query = _find_active_query(state)
        passages = [document.content for document in state.documents]
        result = self._descisions.grade_chunks(query, passages)
        return state.model_copy(update={"verdict": result.verdict})
```

It uses the rewritten query when one exists, otherwise the original query. Each `document.content` in `state.documents` is passed to `DecisionGateway.grade_chunks`, and `route_after_grade` can then read `state.verdict`.

A fake-gateway check confirmed the rewritten query is preferred, both passage texts are sent, and the returned verdict is written back to state.

I also fixed three import blockers that stopped this node from loading: `GradeResult(BaseModel)`, the `_SUPPORT_LABELS` assignment, and `SentenceChunker(..., min_characters_per_sentence=1)`.

---

**User**

lets add one more node, for expand_with_web , in this node we will check if the web search client is available or not, if not then we return the state as is otherwise we take the active query and do a web search and then later update the state with new web documents

---

**Cursor**

I'll inspect `CragNodes` and the web search client so `expand_with_web` can skip when search is unavailable and otherwise append web documents for the active query.

`expand_with_web` is now a CRAG node. If no web search client is configured, it leaves state unchanged. Otherwise it searches with the active query and appends the web chunks to `state.documents`.

```61:69:app/rag/crag_nodes.py
    def expand_with_web(self, state: GraphState) -> GraphState:
        """CRAG expand: add web evidence when the search client is available."""
        if self._web_search is None:
            return state
        query = _find_active_query(state)
        web_documents = self._web_search.search(query)
        return state.model_copy(update={
            "documents": [*state.documents, *web_documents],
        })
```

`web_search` is optional on `CragNodes`, so the graph can run without Tavily. Web results are appended, which fits the current `grade_chunks` behavior: an incorrect verdict already clears local documents, so expansion leaves only web evidence; an ambiguous verdict keeps the local chunks and adds the web ones.

A fake-client check confirmed the skip path, rewritten-query search, and document append.

---

**User**

lets also wrap the web search with try and except 

---

**Cursor**

`expand_with_web` now catches web search failures and returns the current state unchanged, same as when no search client is configured.

```61:72:app/rag/crag_nodes.py
    def expand_with_web(self, state: GraphState) -> GraphState:
        """CRAG expand: add web evidence when the search client is available."""
        if self._web_search is None:
            return state
        query = _find_active_query(state)
        try:
            web_documents = self._web_search.search(query)
        except Exception:
            return state
        return state.model_copy(update={
            "documents": [*state.documents, *web_documents],
        })
```

A failing fake client left the local documents in place; a successful search still appended the web chunks.

---

**User**

lets add one more node, distill_context 

this will take the state.documents and split it into sentences using @app/rag/crag_nodes.py:84  

if no sentences are there then we return the state with distill_context as empty

otherwise we use the decision gateway and call the keep_Sentences function and only keep those whose keep property is true 

and at last return the state with the new distilled context

---

**Cursor**

I'll inspect `CragNodes`, `keep_sentences`, and graph state so `distill_context` can split documents, keep the useful sentences, and write `distilled_context`.

I'll add `distill_context` to split documents into sentences, keep the ones the decision gateway marks `keep=True`, and store the joined result in `distilled_context`.

`distill_context` now splits `state.documents` into sentences, keeps only those the decision gateway marks `keep=True`, and writes the joined text to `distilled_context`.

```74:87:app/rag/crag_nodes.py
    def distill_context(self, state: GraphState) -> GraphState:
        """CRAG distill: keep only sentences that help answer the query."""
        sentences = _split_sentences(state.documents)
        if not sentences:
            return state.model_copy(update={"distilled_context": ""})

        query = _find_active_query(state)
        decisions = self._descisions.keep_sentences(query, "", sentences)
        kept = [
            sentences[decision.index]
            for decision in decisions
            if decision.keep and 0 <= decision.index < len(sentences)
        ]
        return state.model_copy(update={"distilled_context": " ".join(kept)})
```

If splitting yields no sentences, the node returns the state with an empty `distilled_context`. `keep_sentences` still requires an answer argument, and generation has not run yet at this step, so the node passes an empty answer along with the active query.

A fake-gateway check confirmed empty documents produce empty context, and only the kept sentence is written back.

---

**User**

Similar to CragNodes class lets implement the SragNodes class

The nodes we will need is:

1. decision_retrieval
2. direct_generate 
3. synthesize_answer
4. support_check
5. utility_check 
6. rewrite_and_retry


make sure we also filter the active_query everywhere just like CragNodes

---

**Cursor**

I'll inspect the existing CRAG nodes, SRAG routing, generation/decision gateways, and graph state so `SragNodes` can follow the same pattern.

`GraphState` has no `answer` field yet, so I’ll add that and implement the six SRAG nodes with the same active-query helper as CRAG.

`SragNodes` now has the six Self-RAG nodes, and each one uses the same active-query rule as CRAG: rewritten query if present, otherwise the original query.

```18:64:app/rag/srag_nodes.py
    def decision_retrieval(self, state: GraphState) -> GraphState:
        """SRAG retrieval gate: decide whether the active query needs documents."""
        query = _find_active_query(state)
        result = self._decisions.decide_retrieval(query)
        return state.model_copy(update={"needs_retrieval": result.needs_retrieval})

    def direct_generate(self, state: GraphState) -> GraphState:
        """SRAG direct generate: answer the active query without retrieval."""
        query = _find_active_query(state)
        result = self._generation.generate_direct(query)
        return state.model_copy(update={"answer": result.answer})

    def synthesize_answer(self, state: GraphState) -> GraphState:
        """SRAG synthesize: write a grounded answer from the current context."""
        query = _find_active_query(state)
        result = self._generation.generate_grounded(query, _context_from_state(state))
        return state.model_copy(update={"answer": result.answer})

    def support_check(self, state: GraphState) -> GraphState:
        """SRAG support check: label whether the answer is grounded in context."""
        query = _find_active_query(state)
        result = self._decisions.check_support(
            query,
            state.answer,
            _context_from_state(state),
        )
        return state.model_copy(update={"support": result.label})

    def utility_check(self, state: GraphState) -> GraphState:
        """SRAG utility check: decide whether the answer fully addresses the query."""
        query = _find_active_query(state)
        result = self._decisions.check_utility(query, state.answer)
        return state.model_copy(update={"utility_sufficient": result.sufficient})

    def rewrite_and_retry(self, state: GraphState) -> GraphState:
        """SRAG rewrite: produce a new query and count the retry."""
        query = _find_active_query(state)
        result = self._generation.rewrite(
            query,
            state.answer,
            _context_from_state(state),
        )
        seen_queries = list(state.seen_queries)
        if query and query not in seen_queries:
            seen_queries.append(query)
        return state.model_copy(update={
            "rewritten_query": result.rewritten_query,
            "seen_queries": seen_queries,
            "loop_count": state.loop_count + 1,
        })
```

Context prefers `distilled_context` when it exists, otherwise it joins `state.documents`. I also added `answer` to `GraphState` so generate, support, utility, and rewrite can share the current answer. `rewrite_and_retry` records the used query and increments `loop_count` so the existing rewrite routing can stop on duplicates or the loop cap.

A fake-gateway check covered all six nodes, including rewritten-query preference.

---

**User**

So in the readme.md file, we have the complete structure of the CS reg graph that we technically want. We also have the relevant classes for C reg nodes and S reg nodes also created. And we have a routing class also that can help us to create routing related nodes inside the graph. Now what I want is, I want you to create the final graph compilation logic inside the CS reg underscore graph file, in which we need to have the utilities with which we can create the nodes, the utilities with which we can have the routing setup, and then a utility to compile the reg graph in which we will create a graph object using the state graph. We will add all the nodes, then we will add the straight edges and the conditional edges, and for conditional edges we can use the routing logic present. If you have any follow-up questions, you can ask me.

---

**Cursor**

I'll inspect the README graph, existing nodes, routing helpers, and project dependencies so the CSRAG compile path can follow the documented flow.

The README flow and routing names are enough to compile the graph. I’ll add LangGraph as a direct dependency, wire the nodes and edges, and clear `distilled_context` on fetch so rewrite loops don’t reuse stale context.

The hybrid CSRAG graph now compiles in `app/rag/csrag_graph.py` from the README flow, using the existing CRAG/SRAG nodes and routing helpers.

`create_csrag_nodes` maps graph names onto the node methods. The utility node is registered as `check_utility` so it matches `route_after_support` and `route_after_rewrite`.

`add_csrag_edges` adds the straight edges:
- `START` → `decision_retrieval`
- `fetch_candidates` → `grade_chunks`
- `expand_with_web` → `distill_context`
- `distill_context` → `synthesize_answer`
- `synthesize_answer` → `support_check`
- `direct_generate` → `check_utility`

`add_csrag_routing` adds the five conditional branches from `routing.py`, including `end` → `END`.

`compile_csrag_graph` builds a `StateGraph(GraphState)`, adds the nodes, wires both edge sets, and returns the compiled graph.

A fake-backed run covered direct generate, correct retrieval, web expand, rewrite retry, and the utility loop. Two supporting fixes were needed for that loop to finish: fetch now clears `distilled_context`, and a failed utility check increments `loop_count` so `route_after_utility` can stop at the cap.

```python
from app.rag.csrag_graph import compile_csrag_graph

graph = compile_csrag_graph(crag_nodes, srag_nodes)
result = graph.invoke({"query": "..."})
```

---

**User**

For expand with web, let's write one simple Lambda-like utility in which we are going to eventually call the c-c-rag expand with web, but if the utility sufficient properties falls in the state after the expand with web, we update the loop count and use that Lambda utility inside the graph.

---

**Cursor**

I'll inspect the graph wiring and utility-check loop counting so the expand wrapper can increment `loop_count` only when a failed utility result is already on state.

The graph now uses a small `expand_with_web` wrapper instead of calling the CRAG node directly. It runs web expand, then increments `loop_count` only when `utility_sufficient` is already `False`.

```20:29:app/rag/csrag_graph.py
def expand_with_web_node(crag_nodes: CragNodes) -> NodeFn:
    """Call CRAG web expand, then count a retry when utility was insufficient."""

    def _expand_with_web(state: GraphState) -> GraphState:
        expanded = crag_nodes.expand_with_web(state)
        if expanded.utility_sufficient is False:
            return expanded.model_copy(update={"loop_count": expanded.loop_count + 1})
        return expanded

    return _expand_with_web
```

That keeps the first CRAG expand after grading from counting as a retry, while a weak utility result still advances the loop cap. `create_csrag_nodes` registers this wrapper as `expand_with_web`, and `utility_check` no longer increments `loop_count` itself.

A fake graph run confirmed grade-time expand leaves `loop_count` at 0, and repeated utility failures increment it until the cap stops the loop.

---

**User**

Let's also write one last function in the graph file to actually invoke the graph such that we call graph.invoke with the maximum number of loops passed to keep the maximum number of loops as three. We'll be having an incoming query as string and the available graph. And finally, whatever is the result, we will return that result as the graph state after model validating it.

---

**Cursor**

`invoke_csrag_graph` now runs the compiled graph and returns a validated `GraphState`.

```116:119:app/rag/csrag_graph.py
def invoke_csrag_graph(graph: CompiledStateGraph, query: str) -> GraphState:
    """Run the compiled CSRAG graph and return a validated GraphState."""
    result = graph.invoke({"query": query, "max_loops": _MAX_LOOPS})
    return GraphState.model_validate(result)
```

It takes the query string and compiled graph, calls `graph.invoke` with `max_loops` set to 3, then validates the result into `GraphState`. A fake direct-generate run returned a `GraphState` with `max_loops=3` and the generated answer.

