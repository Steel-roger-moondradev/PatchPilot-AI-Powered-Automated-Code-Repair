"""LangGraph workflow for processing and repairing one GitHub issue."""

from __future__ import annotations

import asyncio
from pathlib import Path

from langgraph.graph import END, START, StateGraph

from app.agents.state import PatchPilotState
from app.agents.issue_analyst import LLMAdapter, issue_analyst_node
from app.agents.repository_explorer import repository_explorer_node
from app.agents.patch_node import patch_node
from app.agents.reviewer import reviewer_node
from app.config import Settings, get_settings
from app.schemas.patch import PatchProposal
from app.schemas.workflow import WorkflowStatus, transition_status
from app.services.github import GitHubClient, GitHubServiceError
from app.services.repository import RepositoryService, RepositoryServiceError
from app.services.sandbox import SandboxService
from app.tools.registry import ToolRegistry
from app.tools.diff_generator import generate_diff
from app.tools.patch_validator import validate_patch


async def fetch_issue_node(
    state: PatchPilotState,
    github_client: GitHubClient,
) -> PatchPilotState:
    """Fetch the GitHub issue."""

    try:
        issue = await github_client.get_issue(
            state["owner"],
            state["repo"],
            state["issue_number"],
        )

        return {
            "issue": issue,
            "status": transition_status(
                state.get("status", WorkflowStatus.QUEUED),
                WorkflowStatus.RUNNING,
            ),
        }

    except (GitHubServiceError, ValueError) as exc:
        current_status = state.get("status", WorkflowStatus.QUEUED)

        return {
            "status": transition_status(
                current_status,
                WorkflowStatus.FAILED,
            ),
            "errors": [f"{getattr(exc, 'category', 'invalid_request')}: {exc}"],
        }


async def prepare_repository_node(
    state: PatchPilotState,
    settings: Settings | None = None,
) -> PatchPilotState:
    """Clone the GitHub repository before repository exploration."""

    effective_settings = settings or get_settings()
    repository_service = RepositoryService(effective_settings)

    clone_url = f"https://github.com/{state['owner']}/{state['repo']}.git"

    try:
        await asyncio.to_thread(
            repository_service.clone_repository,
            clone_url,
        )

        return {
            "status": state.get(
                "status",
                WorkflowStatus.RUNNING,
            ),
        }

    except (RepositoryServiceError, ValueError, OSError) as exc:
        current_status = state.get(
            "status",
            WorkflowStatus.RUNNING,
        )

        return {
            "status": transition_status(
                current_status,
                WorkflowStatus.FAILED,
            ),
            "errors": [f"repository_preparation_failed: {exc}"],
        }


def build_issue_workflow(
    github_client: GitHubClient,
    *,
    llm: LLMAdapter | None = None,
    tool_registry: ToolRegistry | None = None,
    settings: Settings | None = None,
    sandbox_service: SandboxService | None = None,
):
    """Compile the issue workflow without performing network calls."""

    graph = StateGraph(PatchPilotState)

    async def fetch_node(
        state: PatchPilotState,
    ) -> PatchPilotState:
        return await fetch_issue_node(state, github_client)

    graph.add_node("fetch_issue", fetch_node)

    if llm is None or tool_registry is None:
        graph.add_edge(START, "fetch_issue")
        graph.add_edge("fetch_issue", END)

    else:

        async def analyze_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            return await issue_analyst_node(state, llm)

        async def prepare_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            return await prepare_repository_node(state, settings)

        async def explore_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            return await repository_explorer_node(
                state,
                tool_registry=tool_registry,
                settings=settings,
            )

        async def patch_proposal_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            return await patch_node(state, llm)

        async def validate_and_diff_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            proposal = state.get("proposal")

            if not isinstance(proposal, PatchProposal):
                return {
                    "status": transition_status(
                        state.get(
                            "status",
                            WorkflowStatus.RUNNING,
                        ),
                        WorkflowStatus.FAILED,
                    ),
                    "errors": ["missing_proposal: validator requires a patch proposal"],
                }

            effective_settings = settings or get_settings()

            repository_path = (
                Path(effective_settings.repository_root).expanduser().resolve()
                / state["owner"]
                / state["repo"]
            )

            # A test path is eligible for modification only when the analyst
            # explicitly identified it and the explorer retrieved that exact
            # file. The validator still verifies the on-disk original content.
            analyst_paths = {
                path.replace("\\", "/")
                for path in (state.get("analysis").relevant_file_paths or [])
                if isinstance(path, str)
            }
            retrieved_paths = {
                item.get("path").replace("\\", "/")
                for item in (state.get("relevant_files") or [])
                if isinstance(item, dict) and isinstance(item.get("path"), str)
            }
            authorized_test_paths = analyst_paths & retrieved_paths

            validation = validate_patch(
                repository_path,
                proposal,
                settings=effective_settings,
                allowed_test_paths=authorized_test_paths,
            )

            if not validation.valid:
                return {
                    "validation": validation,
                    "status": transition_status(
                        state.get(
                            "status",
                            WorkflowStatus.RUNNING,
                        ),
                        WorkflowStatus.FAILED,
                    ),
                    "errors": validation.errors,
                }

            current_status = state.get(
                "status",
                WorkflowStatus.RUNNING,
            )

            next_status = (
                transition_status(
                    current_status,
                    WorkflowStatus.PATCH_READY,
                )
                if current_status == WorkflowStatus.RUNNING
                else current_status
            )

            return {
                "validation": validation,
                "diff": generate_diff(
                    repository_path,
                    proposal,
                ),
                "status": next_status,
            }

        graph.add_node("issue_analyst", analyze_node)
        graph.add_node("prepare_repository", prepare_node)
        graph.add_node("repository_explorer", explore_node)
        graph.add_node("patch_node", patch_proposal_node)

        def route_failed(
            state: PatchPilotState,
            next_node: str,
        ) -> str:
            """Stop the workflow when a node reports failure."""

            return END if state.get("status") == WorkflowStatus.FAILED else next_node

        def route_after_patch(
            state: PatchPilotState,
        ) -> str:
            """Send no-op candidates to human review; validate real proposals."""
            if state.get("status") == WorkflowStatus.FAILED:
                return END
            if state.get("status") == WorkflowStatus.NEEDS_HUMAN_REVIEW:
                return "human_review"
            return "validate_and_diff"

        def route_after_analysis(
            state: PatchPilotState,
        ) -> str:
            """Route unsupported or ambiguous issues to human review."""

            if state.get("status") == WorkflowStatus.FAILED:
                return END

            analysis = state.get("analysis")

            if analysis is None:
                return END

            if analysis.needs_clarification or analysis.problem_type == "documentation":
                return "human_review"

            return "prepare_repository"

        def human_review_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            """Mark the workflow for human review."""

            current_status = state.get(
                "status",
                WorkflowStatus.RUNNING,
            )

            return {
                "status": (
                    current_status
                    if current_status == WorkflowStatus.NEEDS_HUMAN_REVIEW
                    else transition_status(
                        current_status,
                        WorkflowStatus.NEEDS_HUMAN_REVIEW,
                    )
                )
            }

        def failed_status(
            state: PatchPilotState,
        ) -> WorkflowStatus:
            """Return the failed status without repeating a transition."""

            current = state.get(
                "status",
                WorkflowStatus.RUNNING,
            )

            return (
                current
                if current == WorkflowStatus.FAILED
                else transition_status(
                    current,
                    WorkflowStatus.FAILED,
                )
            )

        async def sandbox_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            if state.get("validation") is None or not state["validation"].valid:
                return {
                    "status": failed_status(state),
                    "errors": ["sandbox rejected: patch validation did not succeed"],
                }

            if state.get("diff") is None or sandbox_service is None:
                return {
                    "status": failed_status(state),
                    "errors": ["sandbox unavailable: no sandbox service configured"],
                }

            effective_settings = settings or get_settings()

            repository_path = (
                Path(effective_settings.repository_root).expanduser().resolve()
                / state["owner"]
                / state["repo"]
            )

            result = sandbox_service.execute(
                repository_path,
                state["proposal"],
            )

            if result.status != "passed":
                return {
                    "sandbox_result": result,
                    "status": failed_status(state),
                    "errors": [result.error or "sandbox execution failed"],
                }

            return {
                "sandbox_result": result,
            }

        async def review_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            return await reviewer_node(state, llm)

        async def increment_repair_node(
            state: PatchPilotState,
        ) -> PatchPilotState:
            # Capture the completed attempt before patch_node replaces its artifacts.
            history = list(state.get("review_history", []))
            previous = state.get("review")
            diff = state.get("diff")
            sandbox = state.get("sandbox_result")
            if previous is not None:
                history.append(
                    {
                        "attempt": state.get("repair_attempts", 0) + 1,
                        "patch_hash": diff.patch_hash if diff else None,
                        "changed_files": diff.changed_files if diff else [],
                        "verdict": previous.verdict,
                        "summary": previous.summary,
                        "correctness_concerns": previous.correctness_concerns,
                        "security_concerns": previous.security_concerns,
                        "test_coverage_notes": previous.test_coverage_notes,
                        "sandbox_status": sandbox.status if sandbox else None,
                        "sandbox_summary": sandbox.test_summary if sandbox else None,
                    }
                )
            return {
                "repair_attempts": state.get("repair_attempts", 0) + 1,
                "review_history": history[-5:],
            }

        def route_sandbox(
            state: PatchPilotState,
        ) -> str:
            return (
                "reviewer"
                if (
                    state.get("sandbox_result") is not None
                    and state["sandbox_result"].status == "passed"
                )
                else END
            )

        def route_review(
            state: PatchPilotState,
        ) -> str:
            review = state.get("review")

            if review is None:
                return END

            if review.verdict == "needs_changes":
                effective_settings = settings or get_settings()
                max_attempts = effective_settings.max_repair_attempts

                if state.get("repair_attempts", 0) < max_attempts:
                    return "increment_repair"

                return "human_review"

            if review.verdict == "needs_human_review":
                return "human_review"

            return END

        graph.add_node(
            "validate_and_diff",
            validate_and_diff_node,
        )
        graph.add_node(
            "human_review",
            human_review_node,
        )

        if sandbox_service is not None:
            graph.add_node("sandbox", sandbox_node)
            graph.add_node("reviewer", review_node)
            graph.add_node(
                "increment_repair",
                increment_repair_node,
            )

        graph.add_edge(START, "fetch_issue")

        graph.add_conditional_edges(
            "fetch_issue",
            lambda state: route_failed(
                state,
                "issue_analyst",
            ),
            {
                "issue_analyst": "issue_analyst",
                END: END,
            },
        )

        graph.add_conditional_edges(
            "issue_analyst",
            route_after_analysis,
            {
                "prepare_repository": "prepare_repository",
                "human_review": "human_review",
                END: END,
            },
        )

        graph.add_conditional_edges(
            "prepare_repository",
            lambda state: route_failed(
                state,
                "repository_explorer",
            ),
            {
                "repository_explorer": "repository_explorer",
                END: END,
            },
        )

        graph.add_conditional_edges(
            "repository_explorer",
            lambda state: route_failed(
                state,
                "patch_node",
            ),
            {
                "patch_node": "patch_node",
                END: END,
            },
        )

        graph.add_conditional_edges(
            "patch_node",
            route_after_patch,
            {
                "validate_and_diff": "validate_and_diff",
                "human_review": "human_review",
                END: END,
            },
        )

        if sandbox_service is not None:
            graph.add_edge(
                "validate_and_diff",
                "sandbox",
            )

            graph.add_conditional_edges(
                "sandbox",
                route_sandbox,
                {
                    "reviewer": "reviewer",
                    END: END,
                },
            )

            graph.add_conditional_edges(
                "reviewer",
                route_review,
                {
                    "increment_repair": "increment_repair",
                    "human_review": "human_review",
                    END: END,
                },
            )

            graph.add_edge(
                "increment_repair",
                "patch_node",
            )

        else:
            graph.add_edge(
                "validate_and_diff",
                END,
            )

        graph.add_edge(
            "human_review",
            END,
        )

    return graph.compile()


def initial_state(
    *,
    owner: str,
    repo: str,
    issue_number: int,
    workflow_id: str,
) -> PatchPilotState:
    """Create the initial workflow state."""

    return {
        "owner": owner,
        "repo": repo,
        "issue_number": issue_number,
        "issue": None,
        "analysis": None,
        "repository_tree": [],
        "search_results": [],
        "relevant_files": [],
        "proposal": None,
        "validation": None,
        "diff": None,
        "sandbox_result": None,
        "review": None,
        "review_history": [],
        "workflow_id": workflow_id,
        "status": WorkflowStatus.QUEUED,
        "repair_attempts": 0,
        "errors": [],
    }
