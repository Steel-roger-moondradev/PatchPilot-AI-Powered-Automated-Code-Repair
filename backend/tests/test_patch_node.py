"""Tests for the structured patch-generation node."""

import json

import pytest

from app.agents.patch_node import (
    _apply_unified_diff,
    _parse_proposal,
    patch_node,
)
from app.schemas.analysis import IssueAnalysis
from app.schemas.workflow import WorkflowStatus


class CapturingLLM:
    def __init__(self, text: str):
        self.text = text
        self.system_prompt = ""
        self.user_prompt = ""

    async def complete(
        self, *, system_prompt: str, user_prompt: str, max_output_tokens: int
    ):
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt
        from app.services.llm import LLMResponse

        return LLMResponse(text=self.text, usage={})


class CountingLLM:
    """LLM fake that tracks whether patch generation was invoked."""

    def __init__(self):
        self.calls = 0

    async def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int,
    ):
        self.calls += 1
        raise AssertionError("LLM should not be called for blocked issues")


def make_analysis(
    *,
    problem_type: str = "bug",
    needs_clarification: bool = False,
) -> IssueAnalysis:
    return IssueAnalysis(
        summary="Fix incorrect application behavior",
        problem_type=problem_type,
        expected_behavior="The application should behave correctly",
        acceptance_criteria=["The issue should be resolved"],
        constraints=[],
        keywords=["application", "behavior"],
        confidence=0.95,
        needs_clarification=needs_clarification,
        clarification_questions=(
            ["Which behavior is expected?"] if needs_clarification else []
        ),
    )


def make_proposal(changes: list[dict]) -> str:
    """Build a canonical LLM proposal payload."""
    return json.dumps(
        {
            "summary": "Fix application behavior",
            "assumptions": [],
            "risks": [],
            "tests_to_add": [],
            "generated_tests": [],
            "changes": changes,
        }
    )


def make_change(
    path: str,
    operation: str,
    original_content: str | None,
    updated_content: str,
) -> dict:
    return {
        "path": path,
        "operation": operation,
        "rationale": "Implement the requested fix",
        "original_content": original_content,
        "updated_content": updated_content,
    }


@pytest.mark.asyncio
async def test_patch_generation_blocked_when_clarification_required():
    llm = CountingLLM()

    state = {
        "analysis": make_analysis(needs_clarification=True),
        "relevant_files": [{"path": "app.py", "content": "print('hello')"}],
        "status": WorkflowStatus.RUNNING,
    }

    result = await patch_node(state, llm)

    assert result["status"] == WorkflowStatus.FAILED
    assert "patch_generation_blocked" in result["errors"][0]
    assert "clarification" in result["errors"][0]
    assert llm.calls == 0


@pytest.mark.asyncio
async def test_patch_generation_blocked_for_documentation_issue():
    llm = CountingLLM()

    state = {
        "analysis": make_analysis(problem_type="documentation"),
        "relevant_files": [{"path": "README.md", "content": "# Project"}],
        "status": WorkflowStatus.RUNNING,
    }

    result = await patch_node(state, llm)

    assert result["status"] == WorkflowStatus.FAILED
    assert "patch_generation_blocked" in result["errors"][0]
    assert "documentation" in result["errors"][0]
    assert llm.calls == 0


def test_modify_requires_retrieved_source():
    payload = make_proposal([make_change("src/missing.py", "modify", "old\n", "new\n")])

    with pytest.raises(ValueError, match="not present in retrieved source"):
        _parse_proposal(payload, [])


def test_modify_uses_trusted_retrieved_content():
    payload = make_proposal(
        [
            make_change(
                "src/main.py",
                "modify",
                "model-invented-content\n",
                "updated\n",
            )
        ]
    )

    proposal = _parse_proposal(
        payload,
        [{"path": "src/main.py", "content": "trusted-original\n"}],
    )

    assert proposal.changes[0].original_content == "trusted-original\n"
    assert proposal.changes[0].updated_content == "updated\n"


def test_create_rejects_retrieved_existing_path():
    payload = make_proposal([make_change("src/main.py", "create", None, "new file\n")])

    with pytest.raises(ValueError, match="already exists"):
        _parse_proposal(
            payload,
            [{"path": "src/main.py", "content": "existing\n"}],
        )


def test_create_forces_original_content_to_none():
    payload = make_proposal(
        [
            make_change(
                "src/new.py",
                "create",
                "model-supplied-original\n",
                "new file\n",
            )
        ]
    )

    proposal = _parse_proposal(payload, [])

    assert proposal.changes[0].operation == "create"
    assert proposal.changes[0].original_content is None


def test_duplicate_change_paths_are_rejected():
    change = make_change("src/main.py", "modify", "old\n", "new\n")
    payload = make_proposal([change, change])

    with pytest.raises(ValueError, match="duplicate change path"):
        _parse_proposal(
            payload,
            [{"path": "src/main.py", "content": "old\n"}],
        )


def test_valid_create_and_modify_proposal():
    payload = make_proposal(
        [
            make_change("src/main.py", "modify", "untrusted\n", "updated\n"),
            make_change("src/new.py", "create", None, "created\n"),
        ]
    )

    proposal = _parse_proposal(
        payload,
        [{"path": "src/main.py", "content": "trusted\n"}],
    )

    assert len(proposal.changes) == 2
    assert proposal.changes[0].original_content == "trusted\n"
    assert proposal.changes[1].original_content is None


def test_legacy_diff_rejects_mismatched_context():
    original = "first line\nsecond line\n"
    invalid_diff = "@@ -1,2 +1,2 @@\n first line\n-incorrect line\n+replacement line\n"

    with pytest.raises(ValueError, match="does not match source evidence"):
        _apply_unified_diff(original, invalid_diff)


def test_legacy_diff_rejects_incorrect_hunk_counts():
    original = "old line\n"
    invalid_diff = "@@ -1,2 +1,2 @@\n-old line\n+new line\n"

    with pytest.raises(ValueError, match="line counts"):
        _apply_unified_diff(original, invalid_diff)


def test_legacy_diff_applies_valid_change():
    original = "old line\n"
    valid_diff = "@@ -1,1 +1,1 @@\n-old line\n+new line\n"

    result = _apply_unified_diff(original, valid_diff)

    assert result == "new line\n"


@pytest.mark.asyncio
async def test_patch_prompt_includes_ast_dependencies_chunks_and_existing_tests():
    source = "def calculate():\\n    return 1\\n"
    test_source = "def test_calculate():\\n    assert calculate() == 1\\n"
    payload = make_proposal(
        [
            make_change(
                "src/main.py", "modify", "ignored", "def calculate():\\n    return 2\\n"
            )
        ]
    )
    llm = CapturingLLM(payload)
    state = {
        "analysis": make_analysis(),
        "relevant_files": [
            {
                "path": "src/main.py",
                "content": source,
                "source_content": source,
                "chunks": [{"start_line": 1, "end_line": 2, "content": source}],
                "ast": {
                    "symbols": [{"name": "calculate", "type": "function"}],
                    "imports": [{"module": "math"}],
                    "calls": [],
                    "parse_error": None,
                },
                "dependencies": ["src/helpers.py"],
            },
            {
                "path": "tests/test_main.py",
                "content": test_source,
                "is_test_file": True,
            },
        ],
        "status": WorkflowStatus.RUNNING,
    }

    result = await patch_node(state, llm)

    assert result["proposal"] is not None
    assert "retrieved_code_chunks" in llm.user_prompt
    assert "calculate" in llm.user_prompt
    assert "src/helpers.py" in llm.user_prompt
    assert "existing_tests" in llm.user_prompt
    assert "smallest change" in llm.system_prompt
    assert "generated_tests" in llm.system_prompt


@pytest.mark.asyncio
async def test_malformed_llm_json_fails_without_proposal():
    llm = CapturingLLM("{not valid json")
    state = {
        "analysis": make_analysis(),
        "relevant_files": [{"path": "src/main.py", "content": "value = 1\\n"}],
        "status": WorkflowStatus.RUNNING,
    }

    result = await patch_node(state, llm)

    assert result["status"] == WorkflowStatus.FAILED
    assert result.get("proposal") is None
    assert "patch_generation_failed" in result["errors"][0]


def test_top_level_change_list_is_normalized_and_source_checked():
    changes = [make_change("src/main.py", "modify", "untrusted", "updated\\n")]
    proposal = _parse_proposal(
        json.dumps(changes),
        [{"path": "src/main.py", "content": "trusted\\n"}],
    )

    assert proposal.summary == "Apply the proposed source changes"
    assert proposal.changes[0].original_content == "trusted\\n"
    assert proposal.changes[0].updated_content == "updated\\n"


def test_top_level_change_list_still_rejects_unretrieved_paths():
    changes = [make_change("src/missing.py", "modify", "old", "new")]

    with pytest.raises(ValueError, match="not present in retrieved source"):
        _parse_proposal(json.dumps(changes), [])


def test_empty_top_level_change_list_returns_clear_no_change_error():
    with pytest.raises(ValueError, match="model proposed no changes"):
        _parse_proposal("[]", [{"path": "src/main.py", "content": "value = 1\\n"}])
