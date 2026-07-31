"""Shared document ingest for engineering memory (RAG).

One implementation used by the REST endpoint, the MCP tool and the agent
loop (auto-ingest of each session's spec): text is chunked with overlap,
every chunk becomes a semantic node linked to the document root; optional
version metadata (spec_rev) makes successive revisions distinguishable in
retrieval.
"""
from __future__ import annotations


def ingest_document(mem, project_id: str, title: str, text: str,
                    doc_type: str = "engineering_document",
                    chunk_size: int = 1400, overlap: int = 180,
                    max_chunks: int = 200, extra_props: dict | None = None) -> dict:
    """Chunk `text` into `project_id` memory; returns root node + chunk count."""
    props = {"doc_type": doc_type, "length": len(text)}
    props.update(extra_props or {})
    root = mem.add_node(project_id, "document", title, text[:2000], props)
    step = max(1, chunk_size - overlap)
    prev = None
    n = 0
    for i in range(0, len(text), step):
        if n >= max_chunks:
            break
        nid = mem.add_node(project_id, "document_chunk", f"{title} part {n + 1}",
                           text[i:i + chunk_size], {"source_node": root, "index": n,
                                                    "doc_type": doc_type})
        mem.link(root, nid, "contains")
        if prev:
            mem.link(prev, nid, "next_chunk")
        prev = nid
        n += 1
    return {"document_node": root, "chunks": n}
