"""A minimal agentic AI running on a local model via Ollama -- free, offline.

Run it with:  ./.venv/bin/python agent.py

The "agentic" part is that we don't just ask a question and print the answer.
The model gets a set of tools and decides for itself which to call and when it
has enough to answer. Ollama has no built-in agent loop, so the loop below is
the whole thing: ask -> run the tools it asked for -> ask again -> repeat.
"""

import os
import sys

import ollama

import tools

# Override without editing this file:  AGENT_MODEL=qwen2.5:7b python agent.py
MODEL = os.environ.get("AGENT_MODEL", "qwen2.5:3b")

# Small models drift without firm instructions, so this is blunter than a
# prompt for a large model would need to be.
SYSTEM = """You are a helpful assistant with tools.

Rules:
- Use the calculator tool for ALL arithmetic. Never do math yourself.
- Use read_file to see a file's contents. Never invent what a file contains.
- Call one tool at a time, then wait for its result before deciding next.
- Once you have the answer, reply in plain text. Keep it short."""

# Hard stop so a confused model can't loop on tools forever.
MAX_STEPS = 8


def run_tool(call) -> str:
    """Execute one tool call and return its result as a string."""
    name = call.function.name
    args = dict(call.function.arguments or {})
    shown = ", ".join(f"{k}={v!r}" for k, v in args.items())
    print(f"  [calling {name}({shown})]")

    fn = tools.BY_NAME.get(name)
    if fn is None:
        return f"Error: no tool named {name}. Available: {', '.join(tools.BY_NAME)}"
    try:
        return str(fn(**args))
    except TypeError as exc:
        # Wrong arguments -- hand the error back so the model can retry.
        return f"Error: bad arguments for {name}: {exc}"


def main() -> None:
    client = ollama.Client()
    tools.WORKSPACE.mkdir(exist_ok=True)

    print(f"Local agent on {MODEL}. Tools:", ", ".join(tools.BY_NAME))
    print("Type a message, or Ctrl-D to quit.\n")

    messages = [{"role": "system", "content": SYSTEM}]

    while True:
        try:
            user_input = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return
        if not user_input:
            continue

        messages.append({"role": "user", "content": user_input})

        # The agent loop: keep going while the model asks for tools.
        said_something = False
        for _ in range(MAX_STEPS):
            reply = client.chat(model=MODEL, messages=messages, tools=tools.TOOLS)
            message = reply.message
            messages.append(message)

            if message.content and message.content.strip():
                print(f"\nmodel> {message.content.strip()}")
                said_something = True

            if not message.tool_calls:
                break

            said_something = True
            for call in message.tool_calls:
                messages.append({
                    "role": "tool",
                    "tool_name": call.function.name,
                    "content": run_tool(call),
                })
        else:
            print(f"\n(stopped after {MAX_STEPS} steps -- the model kept calling tools)")

        # A small model sometimes returns an empty turn. Say so, rather than
        # leaving the user staring at a prompt that looks like it hung.
        if not said_something:
            print("\nmodel> (empty reply -- try rephrasing, or say it again)")
        print()


if __name__ == "__main__":
    try:
        main()
    except ollama.ResponseError as exc:
        sys.exit(f"Ollama error: {exc}\nIs the model pulled?  ollama pull {MODEL}")
    except ConnectionError:
        sys.exit("Can't reach Ollama at localhost:11434. Start it with:  ollama serve")
