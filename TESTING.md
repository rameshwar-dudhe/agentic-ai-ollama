# Testing

```bash
.venv/bin/python -m unittest -v test_agent
```

```
Ran 16 tests in 18.609s

OK
```

Without Ollama running, 15 pass and the live test skips — so the suite is
still useful on a machine with nothing installed:

```
Ran 16 tests in 3.335s

OK (skipped=1)
```

## How the agent loop is tested without a model

A real model is the wrong thing to test plumbing against: it is slow, and it is
free to answer differently on every run. A test that asks a 3B model to add two
numbers is really testing the model's mood.

So `test_agent.py` runs a **stub HTTP server** in place of Ollama. It speaks the
same `/api/chat` protocol, returns a scripted list of replies, and records every
request the agent sent. That makes it possible to script the awkward cases on
demand — a model that returns nothing, one that calls tools forever, one that
invents an argument — and to assert on what the agent sent *back*, which is
where the interesting behaviour lives.

One test does use the real model, and skips itself if Ollama isn't up.

## What is covered

### The tools (6 tests)

| Test | Asserts |
| --- | --- |
| `test_arithmetic` | `2+3`, `137*24`, `(2+3)*4**2`, unary minus |
| `test_rejects_code_execution` | `__import__("os").system(...)`, `open("/etc/passwd")`, and `().__class__.__bases__` are all refused — and no file was created |
| `test_reports_bad_syntax` | Malformed input returns an error string, not an exception |
| `test_write_then_read` | Round-trips content |
| `test_list_files` | Empty case, and sorted output |
| `test_missing_file_reports_error` | Missing file returns an error string |
| `test_path_escape_is_refused` | `../secret`, `../../etc/passwd`, `/etc/passwd` all refused, on both read and write, and nothing was written |
| `test_subdirectory_is_allowed` | Nested paths *inside* the workspace still work |

The two security tests matter most. `calculator` receives a string chosen by a
language model and must never execute it; the file tools receive a path chosen
the same way and must never leave `workspace/`.

### The agent loop (7 tests)

| Test | Asserts |
| --- | --- |
| `test_tool_call_runs_and_result_is_fed_back` | The tool actually ran, and the *real* result (`3288`) was sent back to the model with the right `tool_name`. This is the test that proves it's an agent and not a chatbot. |
| `test_chained_tool_calls` | `write_file` → `read_file` → `calculator` across four turns, with the file really written |
| `test_empty_reply_is_reported` | A silent turn prints a message instead of looking hung |
| `test_runaway_tool_calls_are_capped` | A model that asks for tools forever is stopped at exactly `MAX_STEPS` |
| `test_unknown_tool_name_is_handled` | An invented tool name comes back as a tool result the model can read, not a crash |
| `test_invented_argument_is_handled` | An invented *argument* does the same |
| `test_tools_are_advertised_to_the_model` | All four schemas reach the model, generated from the docstrings, with the right `required` fields |

### The real model (1 test, skippable)

`test_model_uses_the_calculator` asks the live model `what is 137 * 24?` and
asserts it chose `calculator` rather than answering from memory — then runs the
arguments it produced and checks the result is `3288`.

## The last two tests came from real failures

`test_invented_argument_is_handled` and `test_empty_reply_is_reported` are not
hypothetical.

Running `qwen2.5:0.5b` against a two-step task, it called:

```python
read_file(name='data.txt', toolbench_rocks='calculator')
```

`toolbench_rocks` is not a parameter of anything. It came out of nowhere. The
`TypeError` is now caught and handed back to the model as a tool result.

In a separate three-turn conversation, `qwen2.5:3b` returned a completely empty
turn — no text, no tool call. The loop printed nothing at all, so the prompt
just sat there looking frozen. Both paths now have a test.

## What is deliberately not tested

**Answer quality.** Whether the model picks the right tool or reasons correctly
is a property of the model, not this code, and it changes with every model. The
one live test only checks that the model *reaches for a tool at all*.

This distinction matters when something goes wrong. If the tests pass and the
agent still gives a bad answer, the plumbing is fine and the model is the
problem — try a bigger one. A real example is in the
[README](README.md#honest-notes-on-small-models): asked to multiply, the model
called the calculator with `(19 + 23)` and reported the sum as the product.
Every test here would still pass, and should.

## Running the tests in CI

The suite is built to run on a machine with no Ollama and no model: 15 tests
pass against the stub and the one live test skips itself. That is what makes it
a usable CI job.

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs the suite on every
push and pull request against Python 3.10 through 3.13.

One note if you fork this and CI will not push: anything under
`.github/workflows/` requires a token with the `workflow` scope. GitHub keeps
that separate from ordinary write access, because a workflow file runs
arbitrary code with access to repository secrets. `gh auth refresh -s workflow`
grants it; on a headless machine prefix it with `GH_BROWSER=echo` so `gh`
prints the URL instead of failing with `cannot open display`. Pushing over SSH
is not subject to the restriction at all.
