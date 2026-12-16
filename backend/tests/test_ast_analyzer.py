"""Offline tests for static Python AST extraction."""

from app.agents.ast_analyzer import analyze_python_source


def test_extracts_functions_classes_methods_and_line_ranges() -> None:
    source = """\
class UserService:
    @staticmethod
    def normalize(value):
        return value.strip()

    async def create(self, value):
        return normalize(value)

def helper():
    return True
"""

    result = analyze_python_source(source, path="app/services/user.py")

    assert result["parse_error"] is None
    assert result["symbols"] == [
        {
            "name": "UserService",
            "qualified_name": "UserService",
            "type": "class",
            "class_name": None,
            "start_line": 1,
            "end_line": 7,
        },
        {
            "name": "normalize",
            "qualified_name": "UserService.normalize",
            "type": "method",
            "class_name": "UserService",
            "start_line": 2,
            "end_line": 4,
        },
        {
            "name": "create",
            "qualified_name": "UserService.create",
            "type": "method",
            "class_name": "UserService",
            "start_line": 6,
            "end_line": 7,
        },
        {
            "name": "helper",
            "qualified_name": "helper",
            "type": "function",
            "class_name": None,
            "start_line": 9,
            "end_line": 10,
        },
    ]


def test_extracts_regular_and_relative_imports() -> None:
    source = """\
import os
import requests as http
from pathlib import Path
from ..services.users import UserService as Service
"""

    result = analyze_python_source(source, path="app/api/routes.py")

    assert result["imports"] == [
        {
            "module": "os",
            "name": None,
            "alias": None,
            "level": 0,
            "type": "import",
            "line": 1,
            "scope": None,
        },
        {
            "module": "requests",
            "name": None,
            "alias": "http",
            "level": 0,
            "type": "import",
            "line": 2,
            "scope": None,
        },
        {
            "module": "pathlib",
            "name": "Path",
            "alias": None,
            "level": 0,
            "type": "from_import",
            "line": 3,
            "scope": None,
        },
        {
            "module": "services.users",
            "name": "UserService",
            "alias": "Service",
            "level": 2,
            "type": "from_import",
            "line": 4,
            "scope": None,
        },
    ]


def test_extracts_simple_function_calls_and_scope() -> None:
    source = """\
def build():
    client.users.create()
    print("ready")
    factory()("dynamic")
"""

    result = analyze_python_source(source, path="app/main.py")

    assert result["calls"] == [
        {"name": "client.users.create", "line": 2, "scope": "build"},
        {"name": "print", "line": 3, "scope": "build"},
        {"name": "factory", "line": 4, "scope": "build"},
    ]


def test_records_syntax_error_without_raising() -> None:
    result = analyze_python_source("def broken(:\n    pass\n", path="broken.py")

    assert result["symbols"] == []
    assert result["imports"] == []
    assert result["calls"] == []
    assert result["parse_error"]["line"] == 1
    assert "invalid syntax" in result["parse_error"]["message"]


def test_rejects_invalid_api_arguments() -> None:
    import pytest

    with pytest.raises(TypeError, match="source must be a string"):
        analyze_python_source(123, path="main.py")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="path must be a non-empty string"):
        analyze_python_source("print('ok')", path=" ")


def test_nested_definitions_keep_qualified_names() -> None:
    source = """\
class Outer:
    class Inner:
        def run(self):
            def helper():
                return target()
            return helper()
"""

    result = analyze_python_source(source, path="nested.py")

    assert [item["qualified_name"] for item in result["symbols"]] == [
        "Outer",
        "Outer.Inner",
        "Outer.Inner.run",
        "Outer.Inner.run.helper",
    ]
    assert result["calls"] == [
        {"name": "target", "line": 5, "scope": "Outer.Inner.run.helper"},
        {"name": "helper", "line": 6, "scope": "Outer.Inner.run"},
    ]
