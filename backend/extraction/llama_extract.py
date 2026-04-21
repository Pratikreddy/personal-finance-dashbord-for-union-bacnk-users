from __future__ import annotations

from typing import Optional

import time
from pathlib import Path

from pydantic import BaseModel, Field

from llama_index.core.llms import ChatMessage, ImageBlock, TextBlock
from llama_index.core.output_parsers.pydantic import PydanticOutputParser
from llama_index.core.program import MultiModalLLMCompletionProgram
from llama_index.core.prompts import PromptTemplate
from llama_index.llms.openai import OpenAIResponses

from backend.settings import (
    OPENAI_API_KEY,
    OPENAI_MM_MODEL,
    OPENAI_PRICE_INPUT_PER_1M,
    OPENAI_PRICE_OUTPUT_PER_1M,
)


class TxnRow(BaseModel):
    txn_date: str = Field(..., description="YYYY-MM-DD")
    value_date: Optional[str] = Field(None, description="YYYY-MM-DD or null")
    description: str
    debit: Optional[float] = None
    credit: Optional[float] = None
    balance: Optional[float] = None
    ref: Optional[str] = None


class PageExtract(BaseModel):
    page_no: int
    columns: list[str]
    rows: list[TxnRow]
    warnings: list[str] = []


class StatementMeta(BaseModel):
    account_name: Optional[str] = None
    account_number: Optional[str] = None
    statement_period_start: Optional[str] = Field(None, description="YYYY-MM-DD")
    statement_period_end: Optional[str] = Field(None, description="YYYY-MM-DD")
    opening_balance: Optional[float] = None
    closing_balance: Optional[float] = None
    branch: Optional[str] = None
    ifsc: Optional[str] = None
    currency: Optional[str] = None
    warnings: list[str] = []


EXTRACT_PROMPT = PromptTemplate(
    "You are extracting a Union Bank statement transaction table.\n"
    "Return JSON matching the PageExtract schema.\n"
    "Rules:\n"
    "- Use YYYY-MM-DD dates for txn_date/value_date.\n"
    "- Debit and credit must be numbers (no commas), null if missing.\n"
    "- If the PDF uses Amount + Dr/Cr, map it into debit/credit accordingly.\n"
    "- Preserve original column names in columns.\n"
    "- If a row looks like a header/footer, skip it.\n"
    "- If columns are missing/unexpected, add a warning.\n"
    "Now extract transactions from this page image."
)

META_PROMPT = PromptTemplate(
    "You are extracting header metadata from a Union Bank statement first page.\n"
    "Return JSON matching the StatementMeta schema.\n"
    "Rules:\n"
    "- Use YYYY-MM-DD for dates.\n"
    "- Balances must be numbers (no commas), null if missing.\n"
    "- If a field isn't visible, return null and add a warning.\n"
)


def _build_program(output_cls, prompt: PromptTemplate) -> MultiModalLLMCompletionProgram:
    mm_llm = OpenAIResponses(model=OPENAI_MM_MODEL, api_key=OPENAI_API_KEY)
    return MultiModalLLMCompletionProgram.from_defaults(
        output_cls=output_cls,
        prompt_template_str=prompt.template,
        multi_modal_llm=mm_llm,
        verbose=False,
    )


def build_mm_program() -> MultiModalLLMCompletionProgram:
    return _build_program(PageExtract, EXTRACT_PROMPT)


def _usage_to_dict(usage):
    if not usage:
        return {}
    if isinstance(usage, dict):
        return usage
    data = {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        if hasattr(usage, key):
            data[key] = getattr(usage, key)
    return data


def _calc_cost(usage: dict) -> float | None:
    if not usage:
        return None
    if OPENAI_PRICE_INPUT_PER_1M is None or OPENAI_PRICE_OUTPUT_PER_1M is None:
        return None
    input_tokens = usage.get("input_tokens") or 0
    output_tokens = usage.get("output_tokens") or 0
    return (input_tokens * OPENAI_PRICE_INPUT_PER_1M + output_tokens * OPENAI_PRICE_OUTPUT_PER_1M) / 1_000_000


def _run_multimodal(output_cls, prompt: PromptTemplate, image_path: str):
    parser = PydanticOutputParser(output_cls=output_cls)
    prompt_text = prompt.template + "\n\n" + parser.get_format_string(escape_json=False)
    mm_llm = OpenAIResponses(model=OPENAI_MM_MODEL, api_key=OPENAI_API_KEY)
    image_block = ImageBlock(path=Path(image_path))
    blocks = [image_block, TextBlock(text=prompt_text)]

    start = time.perf_counter()
    response = mm_llm.chat(messages=[ChatMessage(role="user", blocks=blocks)])
    elapsed = time.perf_counter() - start

    raw_output = response.message.content or ""
    usage = _usage_to_dict(response.additional_kwargs.get("usage"))
    llm_meta = {
        "model": OPENAI_MM_MODEL,
        "elapsed_sec": round(elapsed, 3),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "cost_usd": _calc_cost(usage),
    }

    parsed = parser.parse(raw_output)
    return parsed, llm_meta


def extract_page(image_path: str, page_no: int):
    try:
        result, llm_meta = _run_multimodal(PageExtract, EXTRACT_PROMPT, image_path)
    except Exception:
        return (
            PageExtract(page_no=page_no, columns=[], rows=[], warnings=["Empty extraction"]),
            {"model": OPENAI_MM_MODEL},
        )
    if isinstance(result, PageExtract):
        result.page_no = page_no
        return result, llm_meta
    return PageExtract(page_no=page_no, columns=[], rows=[], warnings=["Empty extraction"]), llm_meta


def extract_statement_meta(image_path: str):
    try:
        result, llm_meta = _run_multimodal(StatementMeta, META_PROMPT, image_path)
    except Exception:
        return StatementMeta(warnings=["Empty meta extraction"]), {"model": OPENAI_MM_MODEL}
    if isinstance(result, StatementMeta):
        return result, llm_meta
    return StatementMeta(warnings=["Empty meta extraction"]), llm_meta
