"""Command-line interface for react-prompt-parser."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .core import ParseError, parse, repair_json


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="react-prompt-parser",
        description="Parse ReAct transcripts and function-call JSON into structured steps.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("parse", help="parse a transcript or function-call payload")
    s.add_argument("file", help="input file, or - for stdin")
    s.add_argument("--format", choices=["auto", "react", "function_call"], default="auto")
    s.add_argument("--compact", action="store_true", help="one-line JSON output")

    s = sub.add_parser("repair", help="repair and pretty-print JSON with LLM formatting errors")
    s.add_argument("file", help="input file, or - for stdin")
    return p


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        raise ParseError(f"cannot open {path}: {exc.strerror}") from exc


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        text = _read(args.file)
        if args.command == "parse":
            result = parse(text, args.format)
            print(json.dumps(result, ensure_ascii=False, indent=None if args.compact else 2))
            return 0
        try:
            value, repairs = repair_json(text)
        except ValueError as exc:
            raise ParseError(str(exc)) from exc
        print(json.dumps({"value": value, "repairs": repairs}, ensure_ascii=False, indent=2))
        return 0
    except (ParseError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
