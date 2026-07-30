"""Deterministic local embeddings (development fallback).

When no real embedding model (Ollama/LM Studio/OpenRouter) is configured we
still want *meaningful* similarity for the engineering memory. The old
fallback hashed raw bytes with SHA-512, which made cosine similarity of
related texts essentially random.

This module implements a classic hashing projection: word uni-/bi-grams are
hashed (signed) into a fixed vector and L2-normalised. Texts sharing technical
terms get high cosine scores; unrelated texts stay near zero. It is model-free,
works for RU/EN and needs zero dependencies.
"""
from __future__ import annotations
import re
from hashlib import blake2b

_WORD = re.compile(r"[\w\-]+", re.UNICODE)

def tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())

def ngrams(text: str) -> list[str]:
    toks = tokens(text)
    return toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]

def fallback_embedding(text: str, dims: int = 768) -> list[float]:
    vec = [0.0] * dims
    for ng in ngrams(text):
        h = blake2b(ng.encode("utf-8"), digest_size=9, person=b"ai_gel_emb").digest()
        idx = int.from_bytes(h[:8], "little") % dims
        sign = 1.0 if h[8] & 1 else -1.0
        vec[idx] += sign
    norm = sum(v * v for v in vec) ** 0.5
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec
