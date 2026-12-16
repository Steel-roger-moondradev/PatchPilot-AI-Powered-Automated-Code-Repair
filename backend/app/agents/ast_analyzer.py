"""Extract bounded, static structural information from Python source code.

This module parses source with Python's AST. It never imports or executes the
repository being analyzed.
"""

from __future__ import annotations

import ast
from typing import Any


def analyze_python_source(source: str, *, path: str) -> dict[str, Any]:
    """Return symbols, imports, and statically identifiable calls for a file.

    Syntax errors are represented in ``parse_error`` and do not escape to the
    caller. The returned line numbers are one-based and inclusive.
    """
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path must be a non-empty string")

    try:
        tree = ast.parse(source, filename=path, type_comments=True)
    except (SyntaxError, ValueError, TypeError, RecursionError) as exc:
        error: dict[str, Any] = {"message": str(exc)}
        if isinstance(exc, SyntaxError):
            error.update({"line": exc.lineno, "column": exc.offset})
        return {
            "path": path,
            "symbols": [],
            "imports": [],
            "calls": [],
            "parse_error": error,
        }

    visitor = _StructureVisitor()
    visitor.visit(tree)
    return {
        "path": path,
        "symbols": visitor.symbols,
        "imports": visitor.imports,
        "calls": visitor.calls,
        "parse_error": None,
    }


class _StructureVisitor(ast.NodeVisitor):
    """Collect definitions and references while retaining lexical scope."""

    def __init__(self) -> None:
        self.symbols: list[dict[str, Any]] = []
        self.imports: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self._scope: list[tuple[str, str]] = []

    @property
    def _scope_name(self) -> str | None:
        if not self._scope:
            return None
        return ".".join(name for _kind, name in self._scope)

    @property
    def _enclosing_class(self) -> str | None:
        for kind, name in reversed(self._scope):
            if kind == "class":
                return name
        return None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.symbols.append(
            {
                "name": node.name,
                "qualified_name": self._qualified_name(node.name),
                "type": "class",
                "class_name": None,
                "start_line": _start_line(node),
                "end_line": node.end_lineno or node.lineno,
            }
        )
        self._scope.append(("class", node.name))
        self.generic_visit(node)
        self._scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, "function")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, "async_function")

    def _visit_function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, kind: str
    ) -> None:
        class_name = self._enclosing_class
        symbol_type = "method" if class_name is not None else kind
        self.symbols.append(
            {
                "name": node.name,
                "qualified_name": self._qualified_name(node.name),
                "type": symbol_type,
                "class_name": class_name,
                "start_line": _start_line(node),
                "end_line": node.end_lineno or node.lineno,
            }
        )
        self._scope.append(("function", node.name))
        self.generic_visit(node)
        self._scope.pop()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(
                {
                    "module": alias.name,
                    "name": None,
                    "alias": alias.asname,
                    "level": 0,
                    "type": "import",
                    "line": node.lineno,
                    "scope": self._scope_name,
                }
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.imports.append(
                {
                    "module": node.module or "",
                    "name": alias.name,
                    "alias": alias.asname,
                    "level": node.level,
                    "type": "from_import",
                    "line": node.lineno,
                    "scope": self._scope_name,
                }
            )

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node.func)
        if name is not None:
            self.calls.append(
                {
                    "name": name,
                    "line": node.lineno,
                    "scope": self._scope_name,
                }
            )
        self.generic_visit(node)

    def _qualified_name(self, name: str) -> str:
        parent = self._scope_name
        return f"{parent}.{name}" if parent else name


def _start_line(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
    """Include decorator lines in a definition's source range."""

    decorator_lines = [decorator.lineno for decorator in node.decorator_list]
    return min([node.lineno, *decorator_lines])


def _call_name(node: ast.expr) -> str | None:
    """Resolve simple names and attribute chains without guessing dynamic calls."""

    parts: list[str] = []
    current: ast.expr = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None
