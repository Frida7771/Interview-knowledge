#!/usr/bin/env python3
"""Inspect how the KB chunker carves up a document.

Run from the repo root. Examples (all of these work as-is in this repo):

    # the project's own README
    python scripts/debug_chunks.py --file README.md

    # ad-hoc text
    python scripts/debug_chunks.py --text "long text here..."

    # piped from stdin
    cat README.md | python scripts/debug_chunks.py

    # try a different budget
    python scripts/debug_chunks.py --file README.md --max-tokens 256 --overlap 32

    # raw JSON for piping into jq
    python scripts/debug_chunks.py --file README.md --json | jq '.summary'

The script does NOT touch Elasticsearch or call OpenAI - it only runs the
local chunker, so it's safe to run anywhere the repo is checked out.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# allow running as `python scripts/debug_chunks.py` from the repo root
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from service.chunker import (  # noqa: E402  (sys.path edited above)
    DEFAULT_MAX_TOKENS,
    DEFAULT_OVERLAP,
    analyze_chunks,
    using_tiktoken,
)


def _read_input(args: argparse.Namespace) -> str:
    if args.text is not None:
        return args.text
    if args.file:
        path = Path(args.file).expanduser()
        if not path.exists():
            raise SystemExit(
                f"error: file not found: {path}\n"
                "  (the docstring shows `README.md` as a working example)"
            )
        if path.is_dir():
            raise SystemExit(f"error: --file expects a regular file, got a directory: {path}")
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise SystemExit(
                f"error: could not decode {path} as UTF-8: {exc}\n"
                "  (try converting the file to UTF-8 first)"
            )
        except OSError as exc:
            raise SystemExit(f"error: could not read {path}: {exc}")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit(
        "no input provided. use --text, --file, or pipe content via stdin "
        "(see --help)."
    )


def _bar(value: int, peak: int, width: int = 20) -> str:
    if peak <= 0:
        return ""
    n = max(1, int(round(value / peak * width))) if value > 0 else 0
    return "█" * n + "·" * (width - n)


def _color(s: str, code: str, enable: bool) -> str:
    if not enable:
        return s
    return f"\x1b[{code}m{s}\x1b[0m"


def _render(report: dict, *, color: bool) -> str:
    params = report["params"]
    summary = report["summary"]
    chunks = report["chunks"]

    lines: list[str] = []
    title = report.get("doc_title")
    if title:
        lines.append(_color(f"# doc: {title}", "1", color))
        lines.append("")

    lines.append(_color("# chunking config", "1", color))
    lines.append(
        f"  max_tokens={params['max_tokens']}  overlap={params['overlap']}  "
        f"tiktoken={'on' if summary['tiktoken_available'] else 'OFF (char-based estimate)'}"
    )
    lines.append("")

    lines.append(_color("# summary", "1", color))
    lines.append(
        f"  chunks={summary['n_chunks']}  total_chars={summary['total_chars']}  "
        f"total_tokens={summary['total_tokens']}"
    )
    lines.append(
        f"  tokens/chunk: avg={summary['avg_tokens']}  "
        f"min={summary['min_tokens_seen']}  max={summary['max_tokens_seen']}  "
        f"over_budget={summary['over_budget_chunks']}"
    )
    lines.append(
        f"  ends_clean_ratio={summary['ends_clean_ratio']:.2%}"
        f" (fraction of chunks ending on a sentence/paragraph terminator)"
    )

    if not chunks:
        lines.append("")
        lines.append(_color("(no chunks produced - input was empty)", "33", color))
        return "\n".join(lines)

    peak = max(c["tokens"] for c in chunks)
    lines.append("")
    lines.append(_color("# chunks", "1", color))
    lines.append(
        f"  {'idx':>3}  {'para':>4}  {'tok':>4}  {'chr':>5}  "
        f"{'ovrlp':>5}  end  size"
    )
    for c in chunks:
        end_marker = "✓" if c["ends_clean"] else "✗"
        end_colored = _color(
            end_marker, "32" if c["ends_clean"] else "31", color
        )
        size_bar = _bar(c["tokens"], peak)
        if c["tokens"] > params["max_tokens"]:
            size_bar = _color(size_bar, "31", color)  # over-budget in red
        lines.append(
            f"  {c['idx']:>3}  {c['para_idx']:>4}  {c['tokens']:>4}  "
            f"{c['chars']:>5}  {c['overlap_chars_with_prev']:>5}  "
            f" {end_colored}   {size_bar}"
        )

    lines.append("")
    lines.append(_color("# samples (head ... tail)", "1", color))
    for c in chunks:
        head = c["head"].replace("\n", "↵")
        tail = c["tail"].replace("\n", "↵") if c["tail"] else ""
        sep = "  …  " if tail else ""
        lines.append(_color(f"  [{c['idx']:>3}]", "36", color) + f" {head}{sep}{tail}")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run the KB chunker and report on the output."
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--file", help="read input text from a file")
    src.add_argument("--text", help="ad-hoc text to chunk")
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help=f"per-chunk token budget (default: {DEFAULT_MAX_TOKENS})",
    )
    parser.add_argument(
        "--overlap",
        type=int,
        default=DEFAULT_OVERLAP,
        help=f"overlap tokens between adjacent chunks (default: {DEFAULT_OVERLAP})",
    )
    parser.add_argument(
        "--head",
        type=int,
        default=80,
        help="characters of each chunk's head to show (default: 80)",
    )
    parser.add_argument(
        "--tail",
        type=int,
        default=80,
        help="characters of each chunk's tail to show (default: 80)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit raw JSON instead of pretty output"
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI colors (auto-disabled when not a tty)",
    )
    args = parser.parse_args()

    text = _read_input(args)
    report = analyze_chunks(
        text,
        max_tokens=args.max_tokens,
        overlap=args.overlap,
        head_chars=args.head,
        tail_chars=args.tail,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    color = sys.stdout.isatty() and not args.no_color
    print(_render(report, color=color))
    if not using_tiktoken():
        print(
            "\n[hint] install tiktoken for accurate token budgeting "
            "(pip install tiktoken)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
