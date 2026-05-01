"""
Smart chunking for KB documents.

Strategy: paragraph-first, then sentence-packing within a token budget.

  1. Split on blank lines (\\n\\s*\\n) -> paragraphs.
  2. Paragraphs that already fit the budget become a chunk as-is.
  3. Oversize paragraphs are sentence-split (en + cjk punctuation aware) and
     greedy-packed into windows of <= max_tokens, with `overlap` tokens of the
     previous window prepended to the next so semantic continuity survives the
     boundary.
  4. Sentences that are themselves longer than the budget are hard-split on
     token boundaries as a last resort.

Token counting prefers tiktoken (cl100k_base, the encoder used by ada-002 and
gpt-4o). When tiktoken is not installed we fall back to a char-based proxy so
the pipeline still runs - install tiktoken for accurate budgeting.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

_ENCODER = None
_USE_TIKTOKEN = False
try:
    import tiktoken  # type: ignore

    # `get_encoding` may need to download the BPE vocab on first use; if the
    # process can't reach the public CDN we still want chunking to work.
    _ENCODER = tiktoken.get_encoding("cl100k_base")
    _USE_TIKTOKEN = True
except Exception:  # pragma: no cover - graceful degradation (ImportError, network, etc.)
    _ENCODER = None
    _USE_TIKTOKEN = False


if _USE_TIKTOKEN and _ENCODER is not None:

    def count_tokens(text: str) -> int:
        return len(_ENCODER.encode(text))

    def _encode(text: str):
        return _ENCODER.encode(text)

    def _decode(tokens) -> str:
        return _ENCODER.decode(tokens)

else:
    # Char-based proxy. ~3 chars/token is a sane middle ground between english
    # (~4) and cjk (~1.5). max_tokens=400 still yields ~400 chars per chunk
    # which mirrors the previous fixed-window behaviour.
    def count_tokens(text: str) -> int:
        return max(1, len(text) // 3)

    def _encode(text: str):
        return list(text)

    def _decode(tokens) -> str:
        return "".join(tokens)


DEFAULT_MAX_TOKENS = 400
DEFAULT_OVERLAP = 60

# Second-stage sentence-splitting threshold/budget, expressed as a fraction of
# max_tokens. Paragraphs LARGER than (max_tokens * ratio) are sent through
# `_pack_with_overlap` even when they technically fit max_tokens, AND the packer
# uses (max_tokens * ratio) as its per-window budget so the paragraph yields
# 2+ overlapping windows. Without this, medium-sized paragraphs (e.g. 250 tok
# under a 400 budget) become single chunks and the configured overlap never
# fires. max_tokens stays the hard cap.
#
# Override via env: KB_CHUNK_SECOND_STAGE_RATIO=0.4   # finer granularity
#                   KB_CHUNK_SECOND_STAGE_RATIO=0.7   # coarser, fewer chunks
#                   KB_CHUNK_SECOND_STAGE_RATIO=1.0   # disable second stage
_SECOND_STAGE_RATIO = float(os.getenv("KB_CHUNK_SECOND_STAGE_RATIO", "0.5"))

# blank-line paragraph break (also matches windows line endings)
_PARA_SPLIT = re.compile(r"\n\s*\n+")

# sentence boundary: en/zh terminal punctuation followed by whitespace, OR
# a CJK terminal followed directly by another non-space character.
_SENT_SPLIT = re.compile(r"(?<=[。．.!?！？])\s+|(?<=[。！？])(?=[^\s。！？])")


@dataclass
class Chunk:
    text: str
    token_count: int
    chunk_idx: int  # 0-based position inside the document
    para_idx: int  # which top-level paragraph this chunk came from


def _split_sentences(para: str) -> List[str]:
    parts = [p.strip() for p in _SENT_SPLIT.split(para) if p and p.strip()]
    return parts or [para]


def _pack_with_overlap(
    sentences: List[str],
    max_tokens: int,
    overlap: int,
) -> List[str]:
    """Greedy-pack sentences into <=max_tokens windows with token-level overlap."""
    if max_tokens <= 0:
        return ["\n".join(sentences).strip()]
    overlap = max(0, min(overlap, max_tokens - 1))

    chunks: List[str] = []
    current: list = []  # current window as a list of tokens

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = _decode(current).strip()
        if text:
            chunks.append(text)
        current = list(current[-overlap:]) if overlap else []

    for sent in sentences:
        toks = _encode(sent)
        if not toks:
            continue

        # sentence alone exceeds the budget -> hard split on token boundaries
        if len(toks) >= max_tokens:
            flush()
            step = max_tokens - overlap if max_tokens > overlap else max_tokens
            for i in range(0, len(toks), step):
                window = toks[i : i + max_tokens]
                piece = _decode(window).strip()
                if piece:
                    chunks.append(piece)
                if i + max_tokens >= len(toks):
                    current = list(window[-overlap:]) if overlap else []
                    break
            continue

        joiner = _encode(" ") if current else []
        if len(current) + len(joiner) + len(toks) <= max_tokens:
            current = current + joiner + toks
        else:
            flush()
            # `flush()` already seeded `current` with the overlap tail; append
            # joiner only if there is a non-empty prefix.
            joiner = _encode(" ") if current else []
            current = current + joiner + toks

    if current:
        text = _decode(current).strip()
        if text:
            chunks.append(text)

    # de-dupe identical adjacent chunks (can happen when overlap == sentence)
    deduped: List[str] = []
    for c in chunks:
        if deduped and deduped[-1] == c:
            continue
        deduped.append(c)
    return deduped


# ---- markdown-aware preprocessing ----
#
# The base chunker is format-agnostic. For markdown we get noticeably better
# chunks if we massage the paragraph stream BEFORE the chunker sees it:
#   1. drop horizontal rules (`---`, `***`, `___`) - they carry no info
#   2. don't emit pure header paragraphs as their own chunks; instead carry
#      the header as a section breadcrumb that gets prepended to every
#      following paragraph in that section, with full hierarchy
#      (`# Project\n## Section\n\n<paragraph>`)
#   3. split oversize markdown tables row-by-row, repeating the header rows
#      in every sub-chunk so each emitted chunk is self-describing
#   4. keep fenced code blocks atomic, even when blank lines inside the fence
#      caused the paragraph splitter to chop them in half
#
# Non-markdown paragraphs pass through unchanged, so this is safe to run
# unconditionally - the worst case is a no-op.

_MD_HEADER_RE = re.compile(r"^(#{1,6})\s+\S.*$")
_MD_HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_MD_TABLE_ROW_RE = re.compile(r"^\s*\|.+\|\s*$")
_MD_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|[\s:|\-]+\|\s*$")
_MD_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")


def _is_horizontal_rule(para: str) -> bool:
    lines = [l for l in para.splitlines() if l.strip()]
    return bool(lines) and all(_MD_HR_RE.match(l) for l in lines)


def _split_inline_header(para: str) -> Tuple[Optional[str], str]:
    """If `para` starts with a markdown header on its own line, return
    (header_line, remaining_body). Otherwise (None, para).
    """
    lines = para.splitlines()
    if not lines or not _MD_HEADER_RE.match(lines[0]):
        return None, para
    header = lines[0].strip()
    rest = "\n".join(lines[1:]).strip()
    return header, rest


def _header_level(header_line: str) -> int:
    """Number of leading `#` chars; 1 for `# Title`, 2 for `## Title`, etc."""
    return len(header_line) - len(header_line.lstrip("#"))


def _merge_breadcrumb(current: str, new_header: str) -> str:
    """Maintain a section-hierarchy breadcrumb. New headers replace any
    existing breadcrumb entry at the same or deeper level, then append.
    """
    new_level = _header_level(new_header)
    if not current:
        return new_header
    keep: List[str] = []
    for line in current.split("\n"):
        if _header_level(line) < new_level:
            keep.append(line)
        else:
            break
    keep.append(new_header)
    return "\n".join(keep)


def _detect_table(para: str) -> Optional[Tuple[List[str], List[str]]]:
    """Return (header_rows, body_rows) if `para` looks like a markdown table.

    Minimum valid shape:
        | col | col |
        |-----|-----|
        | data | data |
    """
    lines = [l for l in para.splitlines() if l.strip()]
    if len(lines) < 3:
        return None
    if not _MD_TABLE_ROW_RE.match(lines[0]):
        return None
    if not _MD_TABLE_SEPARATOR_RE.match(lines[1]):
        return None
    if not all(_MD_TABLE_ROW_RE.match(l) for l in lines[2:]):
        return None
    return lines[:2], lines[2:]


def _split_table_rows(
    header_rows: List[str], body_rows: List[str], max_tokens: int
) -> List[str]:
    """Greedy-pack body rows into windows <= max_tokens, repeating the header
    rows in every output piece so each chunk is self-describing.
    """
    header_text = "\n".join(header_rows)
    header_tokens = count_tokens(header_text)
    out: List[str] = []
    current_rows: List[str] = []
    current_tokens = header_tokens
    for row in body_rows:
        row_tokens = count_tokens(row)
        if current_rows and current_tokens + row_tokens > max_tokens:
            out.append(header_text + "\n" + "\n".join(current_rows))
            current_rows = []
            current_tokens = header_tokens
        current_rows.append(row)
        current_tokens += row_tokens
    if current_rows:
        out.append(header_text + "\n" + "\n".join(current_rows))
    return out or [header_text + "\n" + "\n".join(body_rows)]


def _count_fences(text: str) -> int:
    return sum(1 for line in text.splitlines() if _MD_FENCE_RE.match(line))


def _rejoin_split_code_blocks(paragraphs: List[str]) -> List[str]:
    """If a paragraph opens a ``` fence but doesn't close it (because a blank
    line inside the code block caused _PARA_SPLIT to cut it), re-glue with
    subsequent paragraphs until we find the closing fence.
    """
    merged: List[str] = []
    i = 0
    while i < len(paragraphs):
        para = paragraphs[i]
        if _count_fences(para) % 2 == 1:
            buf = [para]
            i += 1
            while i < len(paragraphs):
                buf.append(paragraphs[i])
                if _count_fences(paragraphs[i]) % 2 == 1:
                    i += 1
                    break
                i += 1
            merged.append("\n\n".join(buf))
        else:
            merged.append(para)
            i += 1
    return merged


def _is_atomic_code_block(para: str) -> bool:
    lines = para.splitlines()
    return (
        len(lines) >= 2
        and bool(_MD_FENCE_RE.match(lines[0]))
        and bool(_MD_FENCE_RE.match(lines[-1]))
    )


def _attach_breadcrumb(breadcrumb: str, body: str) -> str:
    return f"{breadcrumb}\n\n{body}" if breadcrumb else body


def preprocess_markdown_paragraphs(
    paragraphs: List[str],
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> List[str]:
    """Markdown-aware paragraph rewrite, applied BEFORE chunking.

    Safe to call on non-markdown content - paragraphs without markdown signals
    pass through unchanged. See module-level comment for the four rules.

    Trade-off note (rule 2 + oversized paragraphs): the breadcrumb is
    prepended at the paragraph level. When a single in-section paragraph is
    itself larger than max_tokens and gets sentence-packed downstream, only
    the first sub-chunk visibly carries the section header; subsequent
    sub-chunks rely on the chunker's overlap mechanism plus topical
    continuity. Doing strictly better would require teaching the chunker
    about a sticky prefix, which we deliberately skip here.
    """
    paragraphs = _rejoin_split_code_blocks(paragraphs)

    out: List[str] = []
    breadcrumb = ""

    for para in paragraphs:
        if _is_horizontal_rule(para):
            continue

        if _is_atomic_code_block(para):
            out.append(_attach_breadcrumb(breadcrumb, para))
            continue

        header, body = _split_inline_header(para)
        if header is not None:
            breadcrumb = _merge_breadcrumb(breadcrumb, header)
            if not body:
                continue
            para = body

        table = _detect_table(para)
        if table is not None:
            header_rows, body_rows = table
            full = _attach_breadcrumb(breadcrumb, para)
            if count_tokens(full) <= max_tokens:
                out.append(full)
            else:
                for piece in _split_table_rows(header_rows, body_rows, max_tokens):
                    out.append(_attach_breadcrumb(breadcrumb, piece))
            continue

        out.append(_attach_breadcrumb(breadcrumb, para))

    return out


def chunk_document(
    text: str,
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
) -> List[Chunk]:
    """Paragraph-first, sentence-packed chunker. Returns ordered Chunk records."""
    text = (text or "").strip()
    if not text:
        return []

    paragraphs = [p.strip() for p in _PARA_SPLIT.split(text) if p.strip()]
    paragraphs = preprocess_markdown_paragraphs(paragraphs, max_tokens=max_tokens)
    if not paragraphs:
        paragraphs = [text]

    chunks: List[Chunk] = []
    chunk_idx = 0

    # Second-stage budget: paragraphs above this trigger sentence-level packing
    # AND the packer uses this same value as its per-window budget. This is
    # what makes `overlap` actually fire on real-world prose - without it,
    # paragraphs that fit max_tokens become a single chunk and overlap is moot.
    # max_tokens is still the hard cap (soft_budget <= max_tokens by construction).
    soft_budget = max(int(max_tokens * _SECOND_STAGE_RATIO), overlap + 1)
    soft_budget = min(soft_budget, max_tokens)

    for para_idx, para in enumerate(paragraphs):
        para_tokens = count_tokens(para)
        if para_tokens <= soft_budget:
            chunks.append(
                Chunk(
                    text=para,
                    token_count=para_tokens,
                    chunk_idx=chunk_idx,
                    para_idx=para_idx,
                )
            )
            chunk_idx += 1
            continue

        for piece in _pack_with_overlap(_split_sentences(para), soft_budget, overlap):
            chunks.append(
                Chunk(
                    text=piece,
                    token_count=count_tokens(piece),
                    chunk_idx=chunk_idx,
                    para_idx=para_idx,
                )
            )
            chunk_idx += 1

    if not chunks:
        chunks.append(
            Chunk(text=text, token_count=count_tokens(text), chunk_idx=0, para_idx=0)
        )
    return chunks


def using_tiktoken() -> bool:
    """Diagnostic: tells callers whether token counts are accurate or estimated."""
    return _USE_TIKTOKEN


# ---- diagnostics ----

# Characters we consider a "clean" sentence/paragraph terminator. If a chunk
# ends on one of these we treat the boundary as well placed.
_BOUNDARY_CHARS = set("。．.!?！？：:;；\n")


def _ends_on_boundary(text: str) -> bool:
    if not text:
        return False
    return text.rstrip()[-1:] in _BOUNDARY_CHARS


def _longest_overlap(prev: str, curr: str, cap: int = 400) -> int:
    """Length (chars) of the longest suffix of `prev` that prefixes `curr`."""
    if not prev or not curr:
        return 0
    upper = min(len(prev), len(curr), cap)
    for k in range(upper, 0, -1):
        if prev[-k:] == curr[:k]:
            return k
    return 0


def analyze_chunks(
    text: str,
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
    head_chars: int = 80,
    tail_chars: int = 80,
) -> dict:
    """Run the chunker and return a structured diagnostic report.

    The report is JSON-serialisable so it can be returned by the API or pretty-
    printed by the CLI.
    """
    chunks = chunk_document(text, max_tokens=max_tokens, overlap=overlap)

    items = []
    for i, c in enumerate(chunks):
        prev_text = chunks[i - 1].text if i > 0 else ""
        items.append(
            {
                "idx": c.chunk_idx,
                "para_idx": c.para_idx,
                "tokens": c.token_count,
                "chars": len(c.text),
                "head": c.text[:head_chars],
                "tail": c.text[-tail_chars:] if len(c.text) > tail_chars else "",
                "ends_clean": _ends_on_boundary(c.text),
                "overlap_chars_with_prev": _longest_overlap(prev_text, c.text),
            }
        )

    n = len(chunks)
    total_tokens = sum(c.token_count for c in chunks)
    summary = {
        "n_chunks": n,
        "total_chars": sum(len(c.text) for c in chunks),
        "total_tokens": total_tokens,
        "max_tokens_seen": max((c.token_count for c in chunks), default=0),
        "min_tokens_seen": min((c.token_count for c in chunks), default=0),
        "avg_tokens": round(total_tokens / n, 2) if n else 0,
        "over_budget_chunks": sum(1 for c in chunks if c.token_count > max_tokens),
        "ends_clean_ratio": (
            round(sum(1 for it in items if it["ends_clean"]) / n, 3) if n else 0
        ),
        "tiktoken_available": _USE_TIKTOKEN,
    }
    return {
        "params": {"max_tokens": max_tokens, "overlap": overlap},
        "summary": summary,
        "chunks": items,
    }
