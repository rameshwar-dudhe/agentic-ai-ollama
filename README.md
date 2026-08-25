# agentic-ai

[![tests](https://github.com/rameshwar-dudhe/agentic-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/rameshwar-dudhe/agentic-ai/actions/workflows/ci.yml)
[![python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/downloads/)
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A minimal AI agent that runs a local model through [Ollama](https://ollama.com).
No API key, no account, no cost — it runs offline on your own machine.

Two source files, ~200 lines, one dependency.

```
you> write 45 and 78 to data.txt, then add them

  [calling write_file(name='data.txt', content='45 and 78')]
  [calling read_file(name='data.txt')]
  [calling calculator(expression='45 + 78')]

model> The sum of the numbers read from data.txt is 123.
```

Nothing in the code knows that sequence. The model worked it out.

---

## Contents

- [What makes it an agent](#what-makes-it-an-agent)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Adding a tool](#adding-a-tool)
- [Tests](#tests)
- [Honest notes on small models](#honest-notes-on-small-models)
- [Project layout](#project-layout)

## What makes it an agent

A plain LLM call is one question in, one answer out. Here the model can reply
with a **tool call** instead of an answer. The loop runs that tool, hands the
result back, and asks again — until the model has what it needs.

```
   user message
        │
        ▼
   ┌─────────┐   wants a tool?
   │  model  │─────── yes ──────►  run it, append the result ──┐
   └─────────┘                                                 │
        │                                                      │
        └──── no ──►  print the answer  ◄─────────────────────┘
```

The model chooses *which* tools, in *what* order, and *when to stop*. That
decision loop is the whole idea.

## Quick start

Full walkthrough with troubleshooting: **[SETUP.md](SETUP.md)**

```bash
# 1. Install Ollama (see SETUP.md for the CPU-only route on machines with no GPU)
curl -fsSL https://ollama.com/install.sh | sh

# 2. Start the server, in its own terminal
ollama serve

# 3. Pull a model (1.9 GB)
ollama pull qwen2.5:3b

# 4. Install and run
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python agent.py
```

Ctrl-D quits.

Swap models without editing anything:

```bash
AGENT_MODEL=qwen2.5:0.5b .venv/bin/python agent.py   # 397 MB, fast, unreliable
AGENT_MODEL=qwen2.5:7b   .venv/bin/python agent.py   # better, needs ~5 GB RAM
```

**Requirements:** Python 3.10+, ~2 GB free RAM for the 3B model, ~3.3 GB disk.

## How it works

### `tools.py` — what the agent can do

Each tool is an ordinary Python function. The Ollama library reads its
signature and docstring and generates the JSON schema the model sees, so the
**docstring is prompt text** — it is how the model learns what a tool is for.

| Tool | Does |
| --- | --- |
| `calculator` | Arithmetic, parsed with `ast` — never `eval` |
| `list_files` | Lists `workspace/` |
| `read_file` | Reads a file from `workspace/` |
| `write_file` | Writes a file to `workspace/` |

Both tool families take input chosen by a language model, so both are
constrained:

- `calculator` walks an AST of arithmetic nodes. `__import__("os").system(...)`
  is **rejected**, not executed.
- The file tools resolve every path and refuse anything landing outside
  `workspace/`, so `../../etc/passwd` **fails**.

Both are covered by tests.

### `agent.py` — the loop

Ollama has no built-in agent loop, so the `for _ in range(MAX_STEPS)` block
*is* the agent: ask, run tools, ask again.

It handles three things that small models actually do:

| Situation | Without handling | What the loop does |
| --- | --- | --- |
| Tools called forever | Infinite loop | Hard stop at `MAX_STEPS` (8) |
| Invented argument | `TypeError` crash | Error handed back as a tool result, so the model can recover |
| Empty reply | Prompt looks frozen | Says so explicitly |

## Adding a tool

Write a function in `tools.py` and add it to `TOOLS`:

```python
def word_count(text: str) -> str:
    """Count the words in a piece of text.

    Args:
        text: The text to count.
    """
    return str(len(text.split()))


TOOLS = [calculator, list_files, read_file, write_file, word_count]
```

That is the whole change. Schema generation and dispatch are automatic.

## Tests

```bash
.venv/bin/python -m unittest -v test_agent
```

16 tests, ~19 seconds. The agent loop is tested against a stub HTTP server
standing in for Ollama, so the awkward paths — empty replies, runaway tool
calls, invented arguments — are deterministic and fast. One test uses the real
model and skips itself if Ollama isn't running, which is why CI passes on a
runner with no model installed.

Details: **[TESTING.md](TESTING.md)**

## Honest notes on small models

`qwen2.5:3b` is a 3-billion-parameter model on CPU. Expect:

- **Slow replies** — several seconds per turn, slowest on first load.
- **Confidently wrong answers** — the worst failure mode, because nothing looks
  broken. Asked to *multiply* two numbers from a file, it called
  `calculator(expression='(19 + 23)')` and reported "the result of multiplying
  ... is 42". Right tool, wrong arguments, confident wrong answer.
- **Invented arguments** — `qwen2.5:0.5b` once called
  `read_file(name='data.txt', toolbench_rocks='calculator')`. The loop catches
  this, but the turn is wasted.
- **Short memory** — it loses track in long conversations.

This is the tradeoff for free and offline. **The code is not the limit** — if
the tests pass and the answer is still wrong, that is the model. Point it at
something bigger and the same agent gets noticeably more reliable.

## Project layout

```
agent.py           the agent loop and CLI
tools.py           the tools, as plain functions
test_agent.py      16 tests, stub-driven
SETUP.md           full install walkthrough + troubleshooting
TESTING.md         what the tests cover and why
workspace/         the only directory the agent may touch (gitignored)
```

## Where to go next

- **Stream the output** so text appears as it is generated (`stream=True`).
- **Persist `messages`** to a JSON file so the agent remembers across runs.
- **Add a tool that touches the real world** — an HTTP fetch, a database query,
  a shell command. That is where agents get genuinely useful, and where you
  want a confirmation prompt inside the tool function before it runs.

## License

MIT — see [LICENSE](LICENSE).
