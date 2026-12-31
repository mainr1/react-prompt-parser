# react-prompt-parser

Parse ReAct-style `Thought` / `Action` / `Action Input` / `Observation` transcripts and function-call JSON into structured steps, repairing common LLM formatting mistakes along the way.

- Zero runtime dependencies, Python 3.11+
- MIT licensed

## What it handles

- Plain ReAct labels, bold markdown labels such as `**Action:**`, and numbered labels such as `Thought 3:`
- `Action Input` as JSON, as single-quoted or trailing-comma JSON, or as plain text
- Call syntax such as `finish({"answer": "done"})` or `lookup(city="Oslo", limit=3)`
- Multi-line observations
- Function-call payloads: one call, a list of calls, or `{"tool_calls": [...]}`, including `arguments` stored as a JSON string
- JSON repairs: code fences, smart quotes, single quotes, bare keys, trailing commas, Python `True`/`False`/`None`, and unclosed brackets or strings

Every repair is listed in the output, and structural problems such as an action without an observation are reported under `issues`.

## Install

```bash
pip install .
```

Or from the source tree:

```bash
PYTHONPATH=src python -m react_prompt_parser --help
```

## Commands

| Command | What it does |
| --- | --- |
| `parse FILE [--format auto\|react\|function_call] [--compact]` | Parse a transcript or function-call payload. `FILE` can be `-` for stdin. |
| `repair FILE` | Repair and pretty-print JSON that has LLM formatting errors, and list the repairs. |

## Example

```console
$ react-prompt-parser parse examples/react_trace.txt
{
  "format": "react",
  "steps": [
    {
      "thought": "I need the population of the capital of France, so I should find the capital first.",
      "action": {
        "tool": "search",
        "arguments": {
          "query": "capital of France"
        }
      },
      "observation": "Paris is the capital of France."
    },
    {
      "thought": "Now look up the population of Paris.",
      "action": {
        "tool": "search",
        "arguments": {
          "query": "population of Paris"
        }
      },
      "observation": "Paris has a population of about 2.1 million."
    },
    {
      "thought": "I have both facts.",
      "final_answer": "Paris, about 2.1 million.",
      "action": {
        "tool": "finish",
        "arguments": {
          "answer": "Paris, about 2.1 million"
        }
      }
    }
  ],
  "final_answer": "Paris, about 2.1 million.",
  "repairs": [
    "stripped markdown around label 'thought'",
    "stripped markdown around label 'action'",
    "stripped markdown around label 'action_input'",
    "normalized numbered label 'Thought 3'",
    "step 2: single_to_double_quotes",
    "step 2: removed_trailing_commas",
    "normalized numbered label 'Action 3'",
    "step 3: split_call_syntax"
  ],
  "issues": []
}

$ react-prompt-parser parse examples/function_calls.txt --compact
{"format": "function_call", "calls": [{"tool": "get_weather", "arguments": {"city": "Oslo", "units": "metric"}}, {"tool": "send_email", "arguments": {"to": "team@example.com", "subject": "Weather"}}], "repairs": ["removed_code_fence", "quoted_bare_keys", "removed_trailing_commas", "call 0: decoded arguments string", "call 0 arguments: single_to_double_quotes"], "issues": []}

$ react-prompt-parser repair examples/broken.json
{
  "value": {
    "city": "Oslo",
    "days": [
      1,
      2,
      3
    ],
    "metric": true
  },
  "repairs": [
    "removed_trailing_commas",
    "python_literals_to_json",
    "closed_unbalanced_brackets"
  ]
}
```

## Exit codes

- `0` success
- `2` unreadable file or JSON that cannot be repaired

## Development

```bash
pip install pytest
pytest
```

## License

MIT
