"""The agent's tools -- plain Python functions, no provider SDK involved.

The signature and docstring become the JSON schema the model sees, so the
docstring is part of the prompt: write it for the model, not just for humans.
Small local models are literal-minded, so keep descriptions blunt and concrete.

To give the agent a new ability: write a function here and add it to TOOLS.
"""

import ast
import operator
from pathlib import Path

# Everything the agent reads or writes stays inside this directory.
WORKSPACE = Path(__file__).parent / "workspace"

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval(node):
    """Walk an AST of arithmetic only -- never eval() untrusted input."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError(f"unsupported expression element: {ast.dump(node)}")


def _safe_path(name: str) -> Path:
    """Resolve `name` inside WORKSPACE, refusing anything that escapes it."""
    path = (WORKSPACE / name).resolve()
    if path != WORKSPACE.resolve() and WORKSPACE.resolve() not in path.parents:
        raise ValueError(f"path escapes the workspace: {name}")
    return path


def calculator(expression: str) -> str:
    """Evaluate an arithmetic expression and return the result.

    Args:
        expression: An arithmetic expression, e.g. "(2 + 3) * 4 ** 2".
    """
    try:
        return str(_eval(ast.parse(expression, mode="eval").body))
    except Exception as exc:
        return f"Error: {exc}"


def list_files() -> str:
    """List the files currently in the agent's workspace directory."""
    WORKSPACE.mkdir(exist_ok=True)
    names = sorted(p.name for p in WORKSPACE.iterdir() if p.is_file())
    return "\n".join(names) if names else "(the workspace is empty)"


def read_file(name: str) -> str:
    """Read a text file from the agent's workspace directory.

    Args:
        name: File name, e.g. "notes.txt".
    """
    try:
        return _safe_path(name).read_text()
    except Exception as exc:
        return f"Error: {exc}"


def write_file(name: str, content: str) -> str:
    """Write text to a file in the agent's workspace directory, overwriting it.

    Args:
        name: File name, e.g. "notes.txt".
        content: The full text to write.
    """
    try:
        path = _safe_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return f"Wrote {len(content)} characters to {name}"
    except Exception as exc:
        return f"Error: {exc}"


TOOLS = [calculator, list_files, read_file, write_file]
BY_NAME = {fn.__name__: fn for fn in TOOLS}
