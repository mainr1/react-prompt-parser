"""Parse and repair ReAct-style agent output."""

from __future__ import annotations

import json
import re
from typing import Any

LABELS = {
    "thought": "thought",
    "thinking": "thought",
    "action": "action",
    "action input": "action_input",
    "action_input": "action_input",
    "observation": "observation",
    "final answer": "final_answer",
    "answer": "final_answer",
}

LABEL_RE = re.compile(
    r"^\s*(?:\*\*|__)?\s*(thought|thinking|action input|action_input|action|observation|final answer|answer)"
    r"\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$",
    re.IGNORECASE,
)
FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
CALL_RE = re.compile(r"^\s*([A-Za-z_][\w.\-]*)\s*\((.*)\)\s*$", re.DOTALL)


class ParseError(ValueError):
    """Raised when input cannot be read."""


def repair_json(text: str) -> tuple[Any, list[str]]:
    """Parse JSON, repairing common LLM formatting mistakes.

    Returns (value, repairs). Raises ValueError if it still cannot be parsed.
    """
    repairs: list[str] = []
    s = text.strip()
    m = FENCE_RE.search(s)
    if m:
        s = m.group(1).strip()
        repairs.append("removed_code_fence")
    try:
        return json.loads(s), repairs
    except json.JSONDecodeError:
        pass

    fixed = s
    translated = fixed.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    if translated != fixed:
        fixed = translated
        repairs.append("normalized_smart_quotes")

    requoted = _single_to_double(fixed)
    if requoted != fixed:
        fixed = requoted
        repairs.append("single_to_double_quotes")

    unquoted = re.sub(r'([{,]\s*)([A-Za-z_][\w\-]*)(\s*:)', r'\1"\2"\3', fixed)
    if unquoted != fixed:
        fixed = unquoted
        repairs.append("quoted_bare_keys")

    no_trailing = re.sub(r",(\s*[}\]])", r"\1", fixed)
    if no_trailing != fixed:
        fixed = no_trailing
        repairs.append("removed_trailing_commas")

    py_literals = re.sub(r"\bTrue\b", "true", fixed)
    py_literals = re.sub(r"\bFalse\b", "false", py_literals)
    py_literals = re.sub(r"\bNone\b", "null", py_literals)
    if py_literals != fixed:
        fixed = py_literals
        repairs.append("python_literals_to_json")

    try:
        return json.loads(fixed), repairs
    except json.JSONDecodeError:
        pass

    balanced = _close_brackets(fixed)
    balanced = re.sub(r",(\s*[}\]])", r"\1", balanced)
    if balanced != fixed:
        try:
            value = json.loads(balanced)
            repairs.append("closed_unbalanced_brackets")
            return value, repairs
        except json.JSONDecodeError:
            pass
    raise ValueError("could not parse JSON even after repairs")


def _single_to_double(s: str) -> str:
    if '"' in s or "'" not in s:
        return s
    return s.replace("'", '"')


def _close_brackets(s: str) -> str:
    stack: list[str] = []
    in_str = False
    escape = False
    for ch in s:
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack and stack[-1] == ch:
            stack.pop()
    if in_str:
        s = s + '"'
    return s + "".join(reversed(stack))


def parse_action(action: str, action_input: str | None) -> tuple[dict[str, Any], list[str]]:
    """Turn an action name plus input text into {"tool": ..., "arguments": ...}."""
    repairs: list[str] = []
    action = action.strip().strip("`").strip()
    m = CALL_RE.match(action)
    if m and action_input in (None, ""):
        tool, inner = m.group(1), m.group(2).strip()
        repairs.append("split_call_syntax")
        if not inner:
            return {"tool": tool, "arguments": {}}, repairs
        if inner.startswith("{") or inner.startswith("["):
            args, r = repair_json(inner)
            return {"tool": tool, "arguments": args}, repairs + r
        if "=" in inner:
            args = {}
            for part in _split_args(inner):
                if "=" in part:
                    k, v = part.split("=", 1)
                    args[k.strip()] = _literal(v.strip())
            repairs.append("parsed_keyword_arguments")
            return {"tool": tool, "arguments": args}, repairs
        return {"tool": tool, "arguments": {"input": _literal(inner)}}, repairs
    tool = action
    if action_input is None or action_input.strip() == "":
        return {"tool": tool, "arguments": {}}, repairs
    raw = action_input.strip()
    try:
        args, r = repair_json(raw)
        if not isinstance(args, (dict, list)):
            args = {"input": args}
        return {"tool": tool, "arguments": args}, repairs + r
    except ValueError:
        return {"tool": tool, "arguments": {"input": raw}}, repairs


def _split_args(s: str) -> list[str]:
    parts, buf, quote = [], [], None
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == ",":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return [p for p in parts if p.strip()]


def _literal(s: str) -> Any:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


def parse_react(text: str) -> dict[str, Any]:
    """Parse a ReAct transcript into steps."""
    steps: list[dict[str, Any]] = []
    repairs: list[str] = []
    issues: list[str] = []
    current: dict[str, Any] | None = None
    pending_label: str | None = None
    buffers: dict[str, list[str]] = {}

    def flush() -> None:
        nonlocal current, buffers, pending_label
        if current is None:
            return
        if "action" in buffers:
            action_text = "\n".join(buffers["action"]).strip()
            input_text = "\n".join(buffers["action_input"]).strip() if "action_input" in buffers else None
            parsed, r = parse_action(action_text, input_text)
            current["action"] = parsed
            for rep in r:
                repairs.append(f"step {len(steps) + 1}: {rep}")
        if "observation" in buffers:
            current["observation"] = "\n".join(buffers["observation"]).strip()
        if "thought" in buffers:
            current["thought"] = "\n".join(buffers["thought"]).strip()
        if "action" not in current and "final_answer" not in current and "thought" in current:
            issues.append(f"step {len(steps) + 1}: thought without action")
        if "action" in current and "observation" not in current and "final_answer" not in current:
            issues.append(f"step {len(steps) + 1}: action without observation")
        steps.append(current)
        current = None
        buffers = {}

    numbered_re = re.compile(r"^\s*(thought|action|observation)\s*(\d+)\s*:\s*(.*)$", re.IGNORECASE)
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        m = LABEL_RE.match(stripped)
        label = None
        value = ""
        if m and not numbered_re.match(stripped):
            label = LABELS[m.group(1).lower()]
            value = m.group(2)
            if "**" in stripped or "__" in stripped:
                repairs.append(f"stripped markdown around label '{label}'")
        else:
            m2 = numbered_re.match(stripped)
            if m2:
                label = m2.group(1).lower()
                value = m2.group(3)
                repairs.append(f"normalized numbered label '{m2.group(1)} {m2.group(2)}'")
            else:
                if pending_label and current is not None and stripped:
                    if pending_label == "final_answer":
                        current["final_answer"] = (current.get("final_answer", "") + "\n" + stripped).strip()
                    else:
                        buffers.setdefault(pending_label, []).append(stripped)
                elif stripped and current is None and not steps:
                    issues.append(f"ignored text before first label: {stripped[:60]}")
                continue
        value = value.strip()
        if label == "thought":
            if current is not None and ("action" in buffers or "thought" in buffers or "final_answer" in current):
                flush()
            if current is None:
                current = {}
            buffers["thought"] = [value] if value else []
            current["thought"] = value
            pending_label = "thought"
        elif label == "action":
            if current is not None and "action" in buffers:
                flush()
            if current is None:
                current = {}
            buffers["action"] = [value] if value else []
            pending_label = "action"
        elif label == "action_input":
            if current is None:
                current = {}
            buffers["action_input"] = [value] if value else []
            pending_label = "action_input"
        elif label == "observation":
            if current is None:
                current = {}
                issues.append(f"step {len(steps) + 1}: observation without action")
            buffers["observation"] = [value] if value else []
            pending_label = "observation"
        elif label == "final_answer":
            if current is None:
                current = {}
            current["final_answer"] = value
            pending_label = "final_answer"
    flush()
    final = None
    for s in steps:
        if "final_answer" in s:
            final = s["final_answer"]
    return {
        "format": "react",
        "steps": steps,
        "final_answer": final,
        "repairs": _dedupe(repairs),
        "issues": issues,
    }


def _dedupe(items: list[str]) -> list[str]:
    out = []
    for i in items:
        if i not in out:
            out.append(i)
    return out


def parse_function_calls(text: str) -> dict[str, Any]:
    """Parse function-call JSON: a single call, a list, or {"tool_calls": [...]}."""
    value, repairs = repair_json(text)
    calls = []
    if isinstance(value, dict) and "tool_calls" in value:
        items = value["tool_calls"]
    elif isinstance(value, list):
        items = value
    else:
        items = [value]
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"call {i} is not an object")
        if "function" in item and isinstance(item["function"], dict):
            item = {**item["function"], **{k: v for k, v in item.items() if k != "function"}}
        name = item.get("name") or item.get("tool")
        if not name:
            raise ValueError(f"call {i} has no 'name'")
        args = item.get("arguments", item.get("args", {}))
        if isinstance(args, str):
            repairs.append(f"call {i}: decoded arguments string")
            try:
                args, r = repair_json(args)
            except ValueError:
                r = []
                args = {"input": args}
            repairs.extend(f"call {i} arguments: {x}" for x in r)
        calls.append({"tool": name, "arguments": args})
    return {"format": "function_call", "calls": calls, "repairs": _dedupe(repairs), "issues": []}


def detect_format(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("[") or stripped.startswith("```"):
        return "function_call"
    numbered_re = re.compile(r"^\s*(thought|action|observation)\s*\d+\s*:", re.IGNORECASE)
    for line in stripped.splitlines():
        if LABEL_RE.match(line.strip()) or numbered_re.match(line):
            return "react"
    if "{" in stripped:
        return "function_call"
    return "react"


def parse(text: str, fmt: str = "auto") -> dict[str, Any]:
    if fmt == "auto":
        fmt = detect_format(text)
    if fmt == "function_call":
        return parse_function_calls(text)
    if fmt == "react":
        return parse_react(text)
    raise ParseError(f"unknown format {fmt!r}")
