from __future__ import annotations

import json
from pathlib import Path

import faiss
import numpy as np
from openai import OpenAI

from backend.settings import OPENAI_API_KEY, OPENAI_EMBED_MODEL


client = OpenAI(api_key=OPENAI_API_KEY)


def build_chunks(transactions, monthly_points):
    chunks = []
    for row in transactions:
        text = (
            f"{row.get('txn_date')} | "
            f"Debit {row.get('debit')} INR | "
            f"Credit {row.get('credit')} INR | "
            f"{row.get('description')} | "
            f"Balance {row.get('balance')} | Ref {row.get('ref')}"
        )
        chunks.append(
            {
                "chunk_id": row.get("row_hash"),
                "text": text,
                "metadata": {
                    "txn_date": row.get("txn_date"),
                    "statement_id": row.get("statement_id"),
                },
            }
        )
    for point in monthly_points:
        text = (
            f"{point['month']} summary: total_debit={point['debit']}, "
            f"total_credit={point['credit']}, net={point['net']}"
        )
        chunks.append(
            {
                "chunk_id": f"summary_{point['month']}",
                "text": text,
                "metadata": {"month": point["month"], "type": "summary"},
            }
        )
    return chunks


def embed_texts(texts):
    if not texts:
        return []
    resp = client.embeddings.create(model=OPENAI_EMBED_MODEL, input=texts)
    return [item.embedding for item in resp.data]


def build_faiss_index(embeddings):
    if not embeddings:
        return None
    dim = len(embeddings[0])
    index = faiss.IndexFlatIP(dim)
    vecs = np.array(embeddings).astype("float32")
    faiss.normalize_L2(vecs)
    index.add(vecs)
    return index


def save_index(base_dir: Path, chunks, embeddings):
    base_dir.mkdir(parents=True, exist_ok=True)
    index = build_faiss_index(embeddings)
    if index is None:
        return None
    faiss.write_index(index, str(base_dir / "index.faiss"))
    with open(base_dir / "chunks.json", "w", encoding="utf-8") as f:
        json.dump(chunks, f, indent=2)
    return str(base_dir)
