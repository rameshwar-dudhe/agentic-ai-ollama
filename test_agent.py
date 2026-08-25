"""Tests for the agent -- run with:  .venv/bin/python -m unittest -v test_agent

Most of these never touch Ollama. A stub HTTP server stands in for it and
returns whatever reply a test needs, so the agent loop can be driven through
its awkward paths (empty replies, runaway tool calls, bad arguments) in
milliseconds and with the same result every time. A real model can't do that
-- it is slow, and it is free to answer differently each run.

The one test that does use Ollama is skipped unless a model is actually
available, so this suite passes on a machine with nothing installed.
"""

import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import tools


# --------------------------------------------------------------------------
# Tools -- pure functions, no model involved
# --------------------------------------------------------------------------

class TestCalculator(unittest.TestCase):
    def test_arithmetic(self):
        self.assertEqual(tools.calculator("2 + 3"), "5")
        self.assertEqual(tools.calculator("137 * 24"), "3288")
        self.assertEqual(tools.calculator("(2 + 3) * 4 ** 2"), "80")
        self.assertEqual(tools.calculator("-7 + 2"), "-5")

    def test_rejects_code_execution(self):
        """The calculator walks an AST; it must not execute anything."""
        for hostile in (
            '__import__("os").system("touch /tmp/pwned")',
            'open("/etc/passwd").read()',
            "().__class__.__bases__",
        ):
            with self.subTest(expr=hostile):
                self.assertTrue(tools.calculator(hostile).startswith("Error:"))
        self.assertFalse(Path("/tmp/pwned").exists())

    def test_reports_bad_syntax(self):
        self.assertTrue(tools.calculator("2 +").startswith("Error:"))


class TestFileTools(unittest.TestCase):
    def setUp(self):
        """Point the workspace at a temp dir so tests never touch real files."""
        self._real_workspace = tools.WORKSPACE
        self._tmp = tempfile.TemporaryDirectory()
        tools.WORKSPACE = Path(self._tmp.name)

    def tearDown(self):
        tools.WORKSPACE = self._real_workspace
        self._tmp.cleanup()

    def test_write_then_read(self):
        self.assertIn("13 characters", tools.write_file("a.txt", "hello, world!"))
        self.assertEqual(tools.read_file("a.txt"), "hello, world!")

    def test_list_files(self):
        self.assertIn("empty", tools.list_files())
        tools.write_file("b.txt", "x")
        tools.write_file("a.txt", "y")
        self.assertEqual(tools.list_files(), "a.txt\nb.txt")  # sorted

    def test_missing_file_reports_error(self):
        self.assertTrue(tools.read_file("nope.txt").startswith("Error:"))

    def test_path_escape_is_refused(self):
        """A tool must not reach outside the workspace, however it is asked."""
        for escape in ("../secret", "../../etc/passwd", "/etc/passwd"):
            with self.subTest(path=escape):
                self.assertTrue(tools.read_file(escape).startswith("Error:"))
                self.assertTrue(tools.write_file(escape, "x").startswith("Error:"))
        self.assertEqual(
            sorted(p.name for p in Path(self._tmp.name).iterdir()), []
        )

    def test_subdirectory_is_allowed(self):
        """Inside the workspace is fine, including nested paths."""
        self.assertIn("Wrote", tools.write_file("sub/c.txt", "ok"))
        self.assertEqual(tools.read_file("sub/c.txt"), "ok")


# --------------------------------------------------------------------------
# The agent loop -- driven by a stub standing in for Ollama
# --------------------------------------------------------------------------

def _chat_reply(content="", tool_calls=None):
    """Build one /api/chat response body the way Ollama would."""
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = [
            {"function": {"name": name, "arguments": args}}
            for name, args in tool_calls
        ]
    return {
        "model": "stub",
        "created_at": "2026-01-01T00:00:00Z",
        "message": message,
        "done": True,
        "done_reason": "stop",
    }


class StubOllama:
    """Serves a scripted list of replies, and records what it was sent.

    The last reply repeats once the script runs out, which is what makes the
    runaway-tool-call test possible.
    """

    def __init__(self, replies):
        self.replies = replies
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                stub.requests.append(json.loads(body))
                i = min(len(stub.requests) - 1, len(stub.replies) - 1)
                out = json.dumps(stub.replies[i]).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        os.environ["OLLAMA_HOST"] = f"http://127.0.0.1:{self.port}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        os.environ.pop("OLLAMA_HOST", None)


def run_agent(user_lines, replies):
    """Run one agent session against a stub. Returns (printed output, stub)."""
    import agent

    with StubOllama(replies) as stub:
        buf = io.StringIO()
        real_stdin = sys.stdin
        sys.stdin = io.StringIO("".join(line + "\n" for line in user_lines))
        try:
            with redirect_stdout(buf):
                agent.main()
        finally:
            sys.stdin = real_stdin
        return buf.getvalue(), stub


class TestAgentLoop(unittest.TestCase):
    def setUp(self):
        self._real_workspace = tools.WORKSPACE
        self._tmp = tempfile.TemporaryDirectory()
        tools.WORKSPACE = Path(self._tmp.name)

    def tearDown(self):
        tools.WORKSPACE = self._real_workspace
        self._tmp.cleanup()

    def test_tool_call_runs_and_result_is_fed_back(self):
        """The whole point: model asks for a tool, gets the real result back."""
        out, stub = run_agent(
            ["what is 137 * 24?"],
            [
                _chat_reply(tool_calls=[("calculator", {"expression": "137 * 24"})]),
                _chat_reply(content="It is 3288."),
            ],
        )
        self.assertIn("calling calculator", out)
        self.assertIn("3288", out)

        # The second request must carry the tool's real output, not the
        # model's guess -- that round trip is what makes this an agent.
        second = stub.requests[1]["messages"]
        tool_msg = [m for m in second if m.get("role") == "tool"]
        self.assertEqual(len(tool_msg), 1)
        self.assertEqual(tool_msg[0]["content"], "3288")
        self.assertEqual(tool_msg[0]["tool_name"], "calculator")

    def test_chained_tool_calls(self):
        """Two tools in sequence, the second using the first one's result."""
        out, stub = run_agent(
            ["write 45 and 78 to data.txt then add them"],
            [
                _chat_reply(tool_calls=[
                    ("write_file", {"name": "data.txt", "content": "45 and 78"})
                ]),
                _chat_reply(tool_calls=[("read_file", {"name": "data.txt"})]),
                _chat_reply(tool_calls=[("calculator", {"expression": "45 + 78"})]),
                _chat_reply(content="123."),
            ],
        )
        self.assertIn("123", out)
        self.assertEqual((Path(self._tmp.name) / "data.txt").read_text(), "45 and 78")

    def test_empty_reply_is_reported(self):
        """A silent turn must not look like a hang."""
        out, _ = run_agent(["hello"], [_chat_reply()])
        self.assertIn("empty reply", out)

    def test_runaway_tool_calls_are_capped(self):
        """A confused model asking for tools forever must be stopped."""
        import agent

        out, stub = run_agent(
            ["loop please"],
            [_chat_reply(tool_calls=[("calculator", {"expression": "1+1"})])],
        )
        self.assertIn(f"stopped after {agent.MAX_STEPS} steps", out)
        self.assertEqual(out.count("calling calculator"), agent.MAX_STEPS)

    def test_unknown_tool_name_is_handled(self):
        """Small models invent tool names; that must not crash the loop."""
        out, stub = run_agent(
            ["do the thing"],
            [
                _chat_reply(tool_calls=[("teleport", {"to": "mars"})]),
                _chat_reply(content="Sorry, I can't."),
            ],
        )
        tool_msg = [m for m in stub.requests[1]["messages"] if m.get("role") == "tool"]
        self.assertIn("no tool named teleport", tool_msg[0]["content"])

    def test_invented_argument_is_handled(self):
        """Observed on qwen2.5:0.5b: read_file(name=..., toolbench_rocks=...)."""
        out, stub = run_agent(
            ["read data.txt"],
            [
                _chat_reply(tool_calls=[
                    ("read_file", {"name": "d.txt", "toolbench_rocks": "calculator"})
                ]),
                _chat_reply(content="I got confused."),
            ],
        )
        tool_msg = [m for m in stub.requests[1]["messages"] if m.get("role") == "tool"]
        self.assertIn("bad arguments for read_file", tool_msg[0]["content"])

    def test_tools_are_advertised_to_the_model(self):
        """Schemas are generated from the docstrings, so check they arrive."""
        _, stub = run_agent(["hi"], [_chat_reply(content="hello")])
        sent = {t["function"]["name"] for t in stub.requests[0]["tools"]}
        self.assertEqual(sent, set(tools.BY_NAME))

        by_name = {t["function"]["name"]: t["function"] for t in stub.requests[0]["tools"]}
        calc = by_name["calculator"]
        self.assertIn("arithmetic", calc["description"].lower())
        self.assertEqual(calc["parameters"]["required"], ["expression"])


# --------------------------------------------------------------------------
# Live test -- only runs if Ollama is up with the model pulled
# --------------------------------------------------------------------------

def _model_available():
    try:
        import ollama

        model = os.environ.get("AGENT_MODEL", "qwen2.5:3b")
        names = [m.model for m in ollama.Client().list().models]
        return model in names or f"{model}:latest" in names
    except Exception:
        return False


@unittest.skipUnless(_model_available(), "Ollama not running or model not pulled")
class TestAgainstRealModel(unittest.TestCase):
    """The stub proves the plumbing. This proves a real model can drive it."""

    def test_model_uses_the_calculator(self):
        import agent
        import ollama

        client = ollama.Client()
        reply = client.chat(
            model=agent.MODEL,
            messages=[
                {"role": "system", "content": agent.SYSTEM},
                {"role": "user", "content": "what is 137 * 24?"},
            ],
            tools=tools.TOOLS,
        )
        self.assertTrue(reply.message.tool_calls, "model answered without a tool")
        call = reply.message.tool_calls[0]
        self.assertEqual(call.function.name, "calculator")
        self.assertEqual(tools.calculator(**call.function.arguments), "3288")


if __name__ == "__main__":
    unittest.main(verbosity=2)
