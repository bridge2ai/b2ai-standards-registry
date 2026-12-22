#!/usr/bin/env python3
"""
Normalize typographic Unicode punctuation to ASCII for data files.

YAML files are handled with their quoting in mind. A curly apostrophe inside a
single-quoted scalar becomes a doubled straight apostrophe (''), and a curly
double quote inside a double-quoted scalar becomes an escaped quote (\\"), so the
result still parses. Before writing a YAML file the script loads both versions
and refuses to write if the normalized file does not load to the same data as
the original with its strings normalized.
"""

from __future__ import annotations

import argparse
import collections
import pathlib
import sys
import unicodedata
from typing import Any, Counter, Dict, List, Optional, Tuple

import yaml

# Map of characters we want to normalize to ASCII-friendly forms.
REPLACEMENTS: Dict[str, str] = {
    "\u2013": "-",   # en dash
    "\u2014": "--",  # em dash
    "\u2018": "'",   # left single quote
    "\u2019": "'",   # right single quote
    "\u201c": '"',   # left double quote
    "\u201d": '"',   # right double quote
    "\u2212": "-",   # minus sign
    "\u00a0": " ",  # non-breaking space
}


def normalize_text(text: str) -> tuple[str, Counter[str]]:
    """Return normalized text and a counter of replaced characters."""
    replaced: Counter[str] = collections.Counter()
    for source, target in REPLACEMENTS.items():
        hits = text.count(source)
        if hits:
            replaced[source] = hits
            text = text.replace(source, target)
    return text, replaced


YAML_SUFFIXES = {".yaml", ".yml"}
SINGLE_QUOTES = {"\u2018", "\u2019"}
DOUBLE_QUOTES = {"\u201c", "\u201d"}


class UnsafeNormalizationError(Exception):
    """Raised when normalizing a YAML file would change or break its data."""


def _quoted_spans(text: str) -> List[Tuple[int, int, str]]:
    """Return (start, end, style) for every single- or double-quoted scalar.

    Offsets are character indexes into ``text`` and include the quotes.
    """
    spans = []
    for token in yaml.scan(text, Loader=yaml.SafeLoader):
        if isinstance(token, yaml.ScalarToken) and token.style in ("'", '"'):
            spans.append((token.start_mark.index, token.end_mark.index, token.style))
    return spans


def normalize_yaml_text(text: str) -> tuple[str, Counter[str]]:
    """Normalize typographic characters in YAML text, respecting quoting."""
    replaced: Counter[str] = collections.Counter()
    if not any(source in text for source in REPLACEMENTS):
        return text, replaced
    spans = _quoted_spans(text)
    out: List[str] = []
    span_iter = iter(spans)
    current = next(span_iter, None)
    for index, ch in enumerate(text):
        while current is not None and index >= current[1]:
            current = next(span_iter, None)
        target = REPLACEMENTS.get(ch)
        if target is None:
            out.append(ch)
            continue
        replaced[ch] += 1
        style = current[2] if current is not None and current[0] < index < current[1] - 1 else ""
        if style == "'" and ch in SINGLE_QUOTES:
            target = "''"
        elif style == '"' and ch in DOUBLE_QUOTES:
            target = '\\"'
        out.append(target)
    return "".join(out), replaced


def _normalize_data(value: Any) -> Any:
    """Apply the character replacements to every string in loaded YAML data."""
    if isinstance(value, str):
        return normalize_text(value)[0]
    if isinstance(value, list):
        return [_normalize_data(item) for item in value]
    if isinstance(value, dict):
        return {_normalize_data(key): _normalize_data(item) for key, item in value.items()}
    return value


def check_yaml_normalization(original: str, normalized: str) -> None:
    """Raise UnsafeNormalizationError unless ``normalized`` loads to the same data
    as ``original`` with its strings normalized."""
    expected = _normalize_data(yaml.load(original, Loader=yaml.SafeLoader))
    try:
        actual = yaml.load(normalized, Loader=yaml.SafeLoader)
    except yaml.YAMLError as err:
        raise UnsafeNormalizationError(f"normalized text no longer parses: {err}") from err
    if actual != expected:
        raise UnsafeNormalizationError(
            "normalized text loads to different data than the original"
        )


def collect_non_ascii(text: str) -> Counter[str]:
    """Return counts of remaining non-ASCII characters."""
    return collections.Counter(ch for ch in text if ord(ch) > 127)


def describe_char(ch: str) -> str:
    """Return a readable description for a character."""
    codepoint = f"U+{ord(ch):04X}"
    name = unicodedata.name(ch, "<unknown>")
    display = ch if ch.isprintable() and ch not in {
        " ", "\t", "\n", "\r"} else repr(ch)
    return f"{display} ({codepoint}, {name})"


def process_path(path: pathlib.Path, dry_run: bool) -> dict:
    original = path.read_text(encoding="utf-8")
    error: Optional[str] = None
    if path.suffix.lower() in YAML_SUFFIXES:
        try:
            normalized, replaced = normalize_yaml_text(original)
            if normalized != original:
                check_yaml_normalization(original, normalized)
        except (yaml.YAMLError, UnsafeNormalizationError) as err:
            lines = [
                str(number)
                for number, line in enumerate(original.splitlines(), start=1)
                if any(source in line for source in REPLACEMENTS)
            ]
            error = f"{err}; typographic characters on lines {', '.join(lines)}"
            normalized, replaced = original, collections.Counter()
    else:
        normalized, replaced = normalize_text(original)
    remaining = collect_non_ascii(normalized)
    changed = normalized != original
    if changed and not dry_run:
        path.write_text(normalized, encoding="utf-8")
    return {
        "path": path,
        "changed": changed,
        "replaced": replaced,
        "remaining": remaining,
        "error": error,
    }


def print_report(report: dict, limit: int) -> None:
    path = report["path"]
    replaced = report["replaced"]
    remaining = report["remaining"]
    total_replaced = sum(replaced.values())
    if report.get("error"):
        print(f"{path}: NOT MODIFIED; normalizing would break the YAML ({report['error']})")
        print("  Fix the quoting of the affected scalars by hand and run again.")
        return
    status = "modified" if report["changed"] else "unchanged"
    print(f"{path}: {status}; replaced {total_replaced} characters")
    if replaced:
        details = ", ".join(
            f"{describe_char(ch)} x{count}" for ch, count in replaced.most_common()
        )
        print(f"  Applied replacements: {details}")
    if remaining:
        unique_count = len(remaining)
        print(f"  Remaining non-ASCII characters ({unique_count} unique):")
        for ch, count in remaining.most_common(limit):
            print(f"    {describe_char(ch)} x{count}")
        if unique_count > limit:
            print(f"    ... {unique_count - limit} more unique characters")


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalize typographic Unicode punctuation to ASCII for YAML data files."
    )
    parser.add_argument("paths", nargs="+",
                        type=pathlib.Path, help="Files to clean.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report changes without writing files.",
    )
    parser.add_argument(
        "--fail-on-remaining",
        action="store_true",
        help="Exit with code 1 if any non-ASCII characters remain after normalization.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of distinct remaining characters to display (default: 20).",
    )
    return parser.parse_args(argv)


def main(argv: List[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    reports = [process_path(path, dry_run=args.dry_run) for path in args.paths]

    exit_code = 0
    for report in reports:
        print_report(report, args.limit)
        if report.get("error"):
            exit_code = 2
        elif args.fail_on_remaining and report["remaining"] and exit_code == 0:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
