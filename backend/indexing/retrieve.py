from __future__ import annotations

import json
from pathlib import Path

import faiss
import numpy as np
from openai import OpenAI

from backend.settings import OPENAI_API_KEY, OPENAI_EMBED_MODEL

client = OpenAI(api_key=OPENAI_API_KEY)


def _load_chunks(index_dir: Path):
    with open(index_dir / "chunks.json", "r", encoding="utf-8") as f:
        return json.load(f)


def _embed_query(query: str):
    resp = client.embeddings.create(model=OPENAI_EMBED_MODEL, input=[query])
    return resp.data[0].embedding


def search(index_dir: Path, query: str, k: int = 5):
    index_path = index_dir / "index.faiss"
    if not index_path.exists():
        return []
    index = faiss.read_index(str(index_path))
    chunks = _load_chunks(index_dir)
    vec = np.array([_embed_query(query)]).astype("float32")
    faiss.normalize_L2(vec)
    scores, ids = index.search(vec, k)
    results = []
    for idx, score in zip(ids[0], scores[0]):
        if idx < 0 or idx >= len(chunks):
            continue
        item = chunks[idx]
        item["score"] = float(score)
        results.append(item)
    return results
