import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from react_prompt_parser.core import (
    detect_format,
    parse,
    parse_action,
    parse_function_calls,
    parse_react,
    repair_json,
)
from react_prompt_parser.cli import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_repair_valid_json_no_repairs():
    value, repairs = repair_json('{"a": [1, 2]}')
    assert value == {"a": [1, 2]}
    assert repairs == []


def test_repair_trailing_commas_and_single_quotes():
    value, repairs = repair_json("{'a': 1, 'b': [1, 2,],}")
    assert value == {"a": 1, "b": [1, 2]}
    assert "single_to_double_quotes" in repairs
    assert "removed_trailing_commas" in repairs


def test_repair_code_fence_and_bare_keys():
    value, repairs = repair_json('```json\n{city: "Oslo", "n": 3}\n```')
    assert value == {"city": "Oslo", "n": 3}
    assert repairs == ["removed_code_fence", "quoted_bare_keys"]


def test_repair_python_literals_and_unclosed():
    value, repairs = repair_json((EXAMPLES / "broken.json").read_text())
    assert value == {"city": "Oslo", "days": [1, 2, 3], "metric": True}
    assert "python_literals_to_json" in repairs
    assert "closed_unbalanced_brackets" in repairs


def test_repair_smart_quotes():
    value, repairs = repair_json('{\u201ca\u201d: \u201cb\u201d}')
    assert value == {"a": "b"}
    assert "normalized_smart_quotes" in repairs


def test_repair_unrecoverable():
    with pytest.raises(ValueError):
        repair_json("definitely not json ][")


def test_parse_action_json_input():
    parsed, repairs = parse_action("search", '{"query": "x"}')
    assert parsed == {"tool": "search", "arguments": {"query": "x"}}


def test_parse_action_call_syntax():
    parsed, repairs = parse_action('finish({"answer": "done"})', None)
    assert parsed == {"tool": "finish", "arguments": {"answer": "done"}}
    assert "split_call_syntax" in repairs
    parsed, repairs = parse_action('lookup(city="Oslo", limit=3)', None)
    assert parsed["arguments"] == {"city": "Oslo", "limit": 3}


def test_parse_action_plain_text_input():
    parsed, _ = parse_action("search", "capital of France")
    assert parsed == {"tool": "search", "arguments": {"input": "capital of France"}}


def test_react_example_steps():
    result = parse_react((EXAMPLES / "react_trace.txt").read_text())
    assert len(result["steps"]) == 3
    assert result["steps"][0]["action"] == {"tool": "search", "arguments": {"query": "capital of France"}}
    assert result["steps"][1]["action"]["arguments"] == {"query": "population of Paris"}
    assert result["steps"][2]["action"] == {"tool": "finish", "arguments": {"answer": "Paris, about 2.1 million"}}
    assert result["final_answer"] == "Paris, about 2.1 million."
    assert any("markdown" in r for r in result["repairs"])
    assert result["issues"] == []


def test_react_multiline_observation():
    text = "Thought: t\nAction: read\nAction Input: {}\nObservation: line one\nline two\n"
    result = parse_react(text)
    assert result["steps"][0]["observation"] == "line one\nline two"


def test_react_reports_missing_observation():
    result = parse_react("Thought: t\nAction: search\nAction Input: {}\n")
    assert result["issues"] == ["step 1: action without observation"]


def test_function_calls_example():
    result = parse_function_calls((EXAMPLES / "function_calls.txt").read_text())
    assert [c["tool"] for c in result["calls"]] == ["get_weather", "send_email"]
    assert result["calls"][0]["arguments"] == {"city": "Oslo", "units": "metric"}
    assert result["calls"][1]["arguments"]["to"] == "team@example.com"


def test_function_call_single_object():
    result = parse_function_calls('{"name": "ping", "arguments": {}}')
    assert result["calls"] == [{"tool": "ping", "arguments": {}}]


def test_detect_format():
    assert detect_format("Thought: x\nAction: y") == "react"
    assert detect_format('{"name": "x"}') == "function_call"
    assert detect_format((EXAMPLES / "function_calls.txt").read_text()) == "function_call"


def test_cli_parse_auto(capsys):
    assert main(["parse", str(EXAMPLES / "react_trace.txt")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["format"] == "react"
    assert main(["parse", str(EXAMPLES / "function_calls.txt"), "--compact"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["format"] == "function_call"


def test_cli_errors(tmp_path, capsys):
    assert main(["parse", str(tmp_path / "missing.txt")]) == 2
    assert "cannot open" in capsys.readouterr().err
    bad = tmp_path / "bad.txt"
    bad.write_text("][")
    assert main(["repair", str(bad)]) == 2


def test_module_entrypoint_repair():
    proc = subprocess.run(
        [sys.executable, "-m", "react_prompt_parser", "repair", str(EXAMPLES / "broken.json")],
        capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["value"]["metric"] is True
