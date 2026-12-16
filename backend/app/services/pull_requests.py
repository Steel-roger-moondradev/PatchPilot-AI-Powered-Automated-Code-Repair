"""Exact-patch approval and idempotent GitHub pull-request publication."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings, get_settings
from app.schemas.workflow import WorkflowStatus
from app.schemas.patch import PatchProposal
from app.tools.patch_validator import proposal_hash, validate_patch
from app.services.github import (
    GITHUB_API_BASE_URL,
    GitHubServiceError,
)
from app.services.persistence import (
    PersistenceError,
    PersistenceService,
)


class ApprovalRequest(BaseModel):
    """Human approval for one exact, currently persisted patch."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(min_length=1, max_length=64)
    expected_patch_hash: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    )
    comment: str | None = Field(default=None, max_length=2000)


class PullRequestResult(BaseModel):
    """Safe publication result persisted with the workflow."""

    model_config = ConfigDict(extra="forbid")

    branch: str
    number: int
    url: str
    base_branch: str | None = None
    base_sha: str | None = None
    commit_sha: str | None = None


class PullRequestWriter(Protocol):
    """Minimal GitHub write surface used by the publisher."""

    def publish(
        self,
        *,
        owner: str,
        repo: str,
        base_branch: str | None,
        branch: str,
        changes: list[dict[str, Any]],
        title: str,
        body: str,
        commit_message: str | None = None,
    ) -> PullRequestResult: ...


class GitHubPullRequestWriter:
    """Synchronous GitHub writer with no default-branch writes."""

    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.Client | None = None,
    ):
        self.settings = settings or get_settings()

        self.client = http_client or httpx.Client(
            base_url=GITHUB_API_BASE_URL,
            timeout=self.settings.request_timeout_seconds,
            headers=self._headers(),
        )

        self._owns_client = http_client is None

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def publish(
        self,
        *,
        owner: str,
        repo: str,
        base_branch: str | None,
        branch: str,
        changes: list[dict[str, Any]],
        title: str,
        body: str,
        commit_message: str | None = None,
    ) -> PullRequestResult:

        repository = f"/repos/{owner}/{repo}"

        # Resolve the repository's actual default branch; never assume "main".
        metadata = self._request("GET", repository)
        resolved_base = base_branch or metadata.get("default_branch")
        if not isinstance(resolved_base, str) or not resolved_base:
            raise GitHubServiceError(
                "invalid_upstream_response",
                "GitHub returned no repository default branch",
            )
        if branch == resolved_base:
            raise GitHubServiceError(
                "unsafe_branch",
                "publication branch cannot be the base branch",
            )

        base = self._request(
            "GET",
            f"{repository}/git/ref/heads/{resolved_base}",
        )
        base_sha = base.get("object", {}).get("sha")
        if not isinstance(base_sha, str):
            raise GitHubServiceError(
                "invalid_upstream_response",
                "GitHub returned no base commit",
            )

        branch_exists = True
        branch_ref: dict[str, Any] | None = None
        try:
            branch_ref = self._request("GET", f"{repository}/git/ref/heads/{branch}")
        except GitHubServiceError as exc:
            if exc.category != "not_found":
                raise
            branch_exists = False
            self._request(
                "POST",
                f"{repository}/git/refs",
                json={"ref": f"refs/heads/{branch}", "sha": base_sha},
            )

        # On retries, reject a branch that has fallen behind or diverged from
        # the current base. This avoids publishing a patch against stale code.
        if branch_exists:
            comparison = self._request(
                "GET",
                f"{repository}/compare/{resolved_base}...{branch}",
            )
            behind_by = comparison.get("behind_by", 0)
            status = comparison.get("status")
            if status in {"behind", "diverged"} or (
                isinstance(behind_by, int) and behind_by > 0
            ):
                raise GitHubServiceError(
                    "stale_base",
                    "base branch changed; publication branch must be refreshed",
                )

        message = (commit_message or f"fix: {title}").strip()[:200]
        last_commit_sha: str | None = None
        for change in changes:
            file_path = f"{repository}/contents/{change['path']}"
            operation = change.get("operation", "modify")
            file_payload: dict[str, Any] | None

            try:
                file_payload = self._request("GET", file_path, params={"ref": branch})
            except GitHubServiceError as exc:
                if exc.category != "not_found" or operation != "create":
                    raise
                file_payload = None

            if operation == "create":
                if file_payload is not None:
                    remote_content = _decode_github_file_content(
                        file_payload, change["path"]
                    )
                    if remote_content == change["content"]:
                        continue
                    raise GitHubServiceError(
                        "stale_source",
                        f"create target already exists: {change['path']}",
                    )
                file_sha = None
            else:
                if file_payload is None:
                    raise GitHubServiceError(
                        "stale_source",
                        f"modify target disappeared: {change['path']}",
                    )
                remote_original = _decode_github_file_content(
                    file_payload, change["path"]
                )
                if remote_original == change["content"]:
                    continue
                if remote_original != change.get("original_content"):
                    raise GitHubServiceError(
                        "stale_source",
                        f"remote source changed since approval: {change['path']}",
                    )
                file_sha = file_payload.get("sha")
                if not isinstance(file_sha, str):
                    raise GitHubServiceError(
                        "invalid_upstream_response",
                        f"GitHub returned no blob SHA for {change['path']}",
                    )

            payload: dict[str, Any] = {
                "message": f"{message} ({change['path']})"[:200],
                "content": base64.b64encode(change["content"].encode("utf-8")).decode(
                    "ascii"
                ),
                "branch": branch,
            }
            if file_sha is not None:
                payload["sha"] = file_sha

            committed = self._request("PUT", file_path, json=payload)
            commit = committed.get("commit", {})
            if isinstance(commit, dict) and isinstance(commit.get("sha"), str):
                last_commit_sha = commit["sha"]

        # Recheck immediately before PR creation in case the base advanced while
        # file commits were being applied.
        final_comparison = self._request(
            "GET",
            f"{repository}/compare/{resolved_base}...{branch}",
        )
        final_behind = final_comparison.get("behind_by", 0)
        if final_comparison.get("status") in {"behind", "diverged"} or (
            isinstance(final_behind, int) and final_behind > 0
        ):
            raise GitHubServiceError(
                "stale_base",
                "base branch changed during publication; pull request was not created",
            )

        # GitHub's list endpoint is the idempotency check for retries, including
        # a retry after GitHub created the PR but before PostgreSQL was updated.
        existing = self._request(
            "GET",
            f"{repository}/pulls",
            params={
                "head": f"{owner}:{branch}",
                "base": resolved_base,
                "state": "all",
                "per_page": 100,
            },
        )
        if not isinstance(existing, list):
            raise GitHubServiceError(
                "invalid_upstream_response",
                "GitHub returned an invalid pull request list",
            )
        for item in existing:
            if not isinstance(item, dict):
                continue
            head_ref = (
                item.get("head", {}).get("ref")
                if isinstance(item.get("head"), dict)
                else None
            )
            base_ref = (
                item.get("base", {}).get("ref")
                if isinstance(item.get("base"), dict)
                else None
            )
            number, url = item.get("number"), item.get("html_url")
            if (
                head_ref == branch
                and base_ref == resolved_base
                and isinstance(number, int)
                and isinstance(url, str)
            ):
                return PullRequestResult(
                    branch=branch,
                    number=number,
                    url=url,
                    base_branch=resolved_base,
                    base_sha=base_sha,
                    commit_sha=(
                        branch_ref.get("object", {}).get("sha")
                        if isinstance(branch_ref, dict)
                        else None
                    ),
                )

        response = self._request(
            "POST",
            f"{repository}/pulls",
            json={
                "title": title[:120],
                "head": branch,
                "base": resolved_base,
                "body": body,
            },
        )
        number, url = response.get("number"), response.get("html_url")
        if not isinstance(number, int) or not isinstance(url, str):
            raise GitHubServiceError(
                "invalid_upstream_response",
                "GitHub returned an invalid pull request",
            )
        return PullRequestResult(
            branch=branch,
            number=number,
            url=url,
            base_branch=resolved_base,
            base_sha=base_sha,
            commit_sha=last_commit_sha,
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        if self.settings.github_token:
            headers["Authorization"] = "Bearer " + self.settings.github_token

        return headers

    def _request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> Any:

        try:
            response = self.client.request(
                method,
                path,
                **kwargs,
            )

        except httpx.TimeoutException as exc:
            raise GitHubServiceError(
                "upstream_timeout",
                "GitHub request timed out",
            ) from exc

        except httpx.HTTPError as exc:
            raise GitHubServiceError(
                "upstream_unavailable",
                "GitHub request failed",
            ) from exc

        if response.status_code in (401, 403):
            detail = _safe_github_detail(response)

            raise GitHubServiceError(
                "forbidden",
                f"GitHub write access was denied: {detail}",
                response.status_code,
            )

        if response.status_code == 404:
            raise GitHubServiceError(
                "not_found",
                "GitHub resource was not found",
                404,
            )

        if response.status_code >= 500:
            raise GitHubServiceError(
                "upstream_server_error",
                "GitHub service failed",
                response.status_code,
            )

        if response.status_code >= 400:
            detail = _safe_github_detail(response)

            raise GitHubServiceError(
                "upstream_error",
                f"GitHub rejected the write: {detail}",
                response.status_code,
            )

        try:
            payload = response.json()

        except ValueError as exc:
            raise GitHubServiceError(
                "invalid_upstream_response",
                "GitHub returned invalid JSON",
            ) from exc

        if not isinstance(payload, (dict, list)):
            raise GitHubServiceError(
                "invalid_upstream_response",
                "GitHub returned an invalid response",
            )

        return payload


def _safe_github_detail(response: httpx.Response) -> str:
    """Return bounded, non-secret diagnostic text."""

    try:
        payload = response.json()

    except ValueError:
        return f"HTTP {response.status_code}"

    if isinstance(payload, dict) and isinstance(
        payload.get("message"),
        str,
    ):
        detail = payload["message"].strip()

        if detail:
            return detail[:300]

    return f"HTTP {response.status_code}"


@dataclass
class PullRequestService:
    """Verify exact approval and publish one persisted patch."""

    persistence: PersistenceService
    writer: PullRequestWriter
    settings: Settings | None = None

    def approve_and_publish(
        self,
        approval: ApprovalRequest,
    ) -> PullRequestResult:

        run = self.persistence.get_run(approval.workflow_id)

        existing = next(
            (
                item["payload"]
                for item in run["artifacts"]
                if item["type"] == "pull_request"
            ),
            None,
        )

        if existing:
            return PullRequestResult.model_validate(existing)

        # APPROVED is included because the current worker records successful
        # AI review using this status. The separate endpoint call is the
        # explicit human publication approval.
        eligible_statuses = {
            WorkflowStatus.NEEDS_HUMAN_REVIEW.value,
            WorkflowStatus.PATCH_READY.value,
            WorkflowStatus.APPROVED.value,
        }

        if run["status"] not in eligible_statuses:
            raise PersistenceError("workflow is not eligible for approval")

        if run.get("patch_hash") != approval.expected_patch_hash:
            raise PersistenceError(
                "patch hash is stale or does not match the current workflow"
            )

        latest_rows = {item["type"]: item for item in run["artifacts"]}
        artifacts = {key: row["payload"] for key, row in latest_rows.items()}
        for artifact_type in (
            "proposal",
            "validation",
            "diff",
            "sandbox_result",
            "review",
        ):
            row = latest_rows.get(artifact_type)
            if row is None or row.get("patch_hash") != approval.expected_patch_hash:
                raise PersistenceError(
                    f"{artifact_type} evidence is not bound to the approved patch hash"
                )

        proposal = artifacts.get("proposal")
        validation = artifacts.get("validation")
        diff = artifacts.get("diff")
        sandbox = artifacts.get("sandbox_result")
        review = artifacts.get("review")

        if not all(
            item is not None
            for item in (
                proposal,
                validation,
                diff,
                sandbox,
                review,
            )
        ):
            raise PersistenceError("workflow is missing approval evidence")

        if validation.get("valid") is not True:
            raise PersistenceError("patch validation did not succeed")

        if sandbox.get("status") != "passed":
            raise PersistenceError("sandbox did not pass")

        if review.get("verdict") not in {"approved", "needs_human_review"}:
            raise PersistenceError("reviewer verdict does not permit human approval")

        if diff.get("patch_hash") != approval.expected_patch_hash:
            raise PersistenceError("stored diff hash does not match approval")

        if validation.get("patch_hash") != approval.expected_patch_hash:
            raise PersistenceError("stored validation hash does not match approval")

        try:
            proposal_model = PatchProposal.model_validate(proposal)
        except Exception as exc:
            raise PersistenceError("persisted proposal is malformed") from exc
        if proposal_hash(proposal_model) != approval.expected_patch_hash:
            raise PersistenceError("persisted proposal hash does not match approval")

        # Revalidate the exact persisted proposal against the current
        # local repository immediately before publication.
        if self.settings is not None:
            repository_path = (
                Path(self.settings.repository_root).expanduser().resolve()
                / run["owner"]
                / run["repo"]
            )

            fresh_validation = validate_patch(
                repository_path,
                proposal_model,
                settings=self.settings,
                expected_hash=approval.expected_patch_hash,
            )

            if not fresh_validation.valid:
                raise PersistenceError(
                    "patch revalidation failed before publication: "
                    + "; ".join(fresh_validation.errors)
                )

        elif self.settings is None:
            # The API dependency must always supply Settings.
            # Keep this guard to prevent accidental unvalidated publication
            # from a production service instance.
            raise PersistenceError(
                "publication settings are required for final patch revalidation"
            )

        branch = f"patchpilot/{_safe_workflow_id(approval.workflow_id)}"

        changes = _validated_changes(proposal)

        # The human decision is durable before the external GitHub side effect.
        self.persistence.record_human_decision(
            approval.workflow_id,
            "approved",
            approval.expected_patch_hash,
            approval.comment,
        )
        if run["status"] != WorkflowStatus.APPROVED.value:
            self.persistence.update_status(
                approval.workflow_id,
                WorkflowStatus.APPROVED,
                patch_hash=approval.expected_patch_hash,
                stage="human_approval",
            )

        try:
            result = self.writer.publish(
                owner=run["owner"],
                repo=run["repo"],
                base_branch=None,
                branch=branch,
                changes=changes,
                title=str(proposal["summary"])[:120],
                commit_message=_commit_message(proposal),
                body=_description(
                    run,
                    proposal,
                    sandbox,
                    review,
                    approval=approval,
                    issue=artifacts.get("issue"),
                    diff=diff,
                ),
            )

        except (
            PersistenceError,
            GitHubServiceError,
            OSError,
            ValueError,
        ) as exc:
            failure_payload = {
                "status": "failed",
                "patch_hash": approval.expected_patch_hash,
                "error": _safe_error(exc),
            }
            self.persistence.save_artifact(
                approval.workflow_id,
                "publication",
                failure_payload,
                patch_hash=approval.expected_patch_hash,
            )
            self.persistence.append_audit_event(
                approval.workflow_id,
                "pull_request_failed",
                failure_payload,
            )

            if isinstance(
                exc,
                (PersistenceError, GitHubServiceError),
            ):
                raise

            raise GitHubServiceError(
                "publication_failed",
                "pull request publication failed",
            ) from exc

        self.persistence.save_artifact(
            approval.workflow_id,
            "pull_request",
            result,
            patch_hash=approval.expected_patch_hash,
        )

        self.persistence.save_artifact(
            approval.workflow_id,
            "publication",
            {
                "status": "published",
                "patch_hash": approval.expected_patch_hash,
                "pull_request": result.model_dump(mode="json"),
            },
            patch_hash=approval.expected_patch_hash,
        )

        self.persistence.update_status(
            approval.workflow_id,
            WorkflowStatus.PR_CREATED,
            patch_hash=approval.expected_patch_hash,
            stage="pull_request_created",
        )

        return result

    def reject(self, approval: ApprovalRequest) -> dict[str, Any]:
        """Persist an explicit human rejection without publishing anything."""
        run = self.persistence.get_run(approval.workflow_id)
        if run.get("status") not in {
            WorkflowStatus.PATCH_READY.value,
            WorkflowStatus.NEEDS_HUMAN_REVIEW.value,
            WorkflowStatus.APPROVED.value,
        }:
            raise PersistenceError("workflow is not eligible for human rejection")
        if run.get("patch_hash") != approval.expected_patch_hash:
            raise PersistenceError(
                "patch hash is stale or does not match the current workflow"
            )
        latest_rows = {item["type"]: item for item in run["artifacts"]}
        artifacts = {key: row["payload"] for key, row in latest_rows.items()}
        for artifact_type in ("proposal", "validation", "diff"):
            row = latest_rows.get(artifact_type)
            if row is None or row.get("patch_hash") != approval.expected_patch_hash:
                raise PersistenceError(
                    f"{artifact_type} evidence is not bound to the rejected patch hash"
                )
        proposal = artifacts.get("proposal")
        validation = artifacts.get("validation")
        diff = artifacts.get("diff")
        if not proposal or not validation or not diff:
            raise PersistenceError("workflow is missing patch review evidence")
        try:
            parsed = PatchProposal.model_validate(proposal)
        except Exception as exc:
            raise PersistenceError("persisted proposal is malformed") from exc
        if proposal_hash(parsed) != approval.expected_patch_hash:
            raise PersistenceError("persisted proposal hash does not match rejection")
        self.persistence.record_human_decision(
            approval.workflow_id,
            "rejected",
            approval.expected_patch_hash,
            approval.comment,
        )
        if run["status"] != WorkflowStatus.REJECTED.value:
            self.persistence.update_status(
                approval.workflow_id,
                WorkflowStatus.REJECTED,
                patch_hash=approval.expected_patch_hash,
                stage="human_rejection",
            )
        return (
            self.persistence.get_run(approval.workflow_id).get("human_decision") or {}
        )


def _decode_github_file_content(
    payload: dict[str, Any],
    path: str,
) -> str:
    """Decode and normalize the current GitHub Contents API text payload."""

    encoded = payload.get("content")

    if not isinstance(encoded, str):
        raise GitHubServiceError(
            "invalid_upstream_response",
            f"GitHub returned no source content for {path}",
        )

    try:
        decoded = base64.b64decode(
            encoded.replace("\n", ""),
            validate=False,
        ).decode("utf-8")

    except (ValueError, UnicodeDecodeError) as exc:
        raise GitHubServiceError(
            "invalid_upstream_response",
            f"GitHub returned invalid source content for {path}",
        ) from exc

    return decoded.replace("\r\n", "\n").replace("\r", "\n")


def _safe_workflow_id(workflow_id: str) -> str:
    safe = re.sub(
        r"[^A-Za-z0-9-]",
        "-",
        workflow_id,
    )

    return safe[:48].strip("-") or "workflow"


def _validated_changes(
    proposal: dict[str, Any],
) -> list[dict[str, Any]]:

    changes: list[dict[str, Any]] = []

    for change in proposal.get("changes", []):
        path = change.get("path")

        if (
            not isinstance(path, str)
            or not path.endswith(".py")
            or "\\" in path
            or path.startswith("/")
            or ".." in path.split("/")
            or any(
                part.casefold()
                in {
                    "tests",
                    "test",
                    ".git",
                    ".venv",
                    "venv",
                }
                for part in path.split("/")
            )
            or path.split("/")[-1].casefold().startswith("test_")
            or path.split("/")[-1].casefold().endswith("_test.py")
        ):
            raise PersistenceError("proposal contains an invalid publication path")

        operation = change.get("operation", "modify")
        original_content = change.get("original_content")
        updated_content = change.get("updated_content")

        if operation not in {"create", "modify"}:
            raise PersistenceError("proposal contains an invalid publication operation")

        if operation == "create" and original_content is not None:
            raise PersistenceError("create operation must not include original content")

        if operation == "modify" and not isinstance(
            original_content,
            str,
        ):
            raise PersistenceError("modify operation requires original source content")

        if not isinstance(updated_content, str):
            raise PersistenceError("proposal contains invalid updated content")

        changes.append(
            {
                "path": path,
                "content": updated_content,
                "operation": operation,
                "original_content": original_content,
            }
        )

    if not changes:
        raise PersistenceError("proposal contains no publishable changes")

    return changes


def _commit_message(proposal: dict[str, Any]) -> str:
    summary = re.sub(
        r"\\s+", " ", str(proposal.get("summary") or "automated repair")
    ).strip()
    return f"fix: {summary}"[:200]


def _description(
    run: dict[str, Any],
    proposal: dict[str, Any],
    sandbox: dict[str, Any],
    review: dict[str, Any],
    *,
    approval: ApprovalRequest | None = None,
    issue: dict[str, Any] | None = None,
    diff: dict[str, Any] | None = None,
) -> str:
    issue_url = (issue or {}).get("html_url") or (
        f"https://github.com/{run['owner']}/{run['repo']}/issues/{run['issue_number']}"
    )
    changes = proposal.get("changes", [])
    file_lines = (
        "\\n".join(
            f"- `{item.get('path', 'unknown')}` — {item.get('operation', 'modify')}"
            for item in changes
        )
        or "- No files recorded"
    )
    rationale = "\\n".join(
        f"- `{item.get('path', 'unknown')}`: {item.get('rationale', 'No rationale supplied')}"
        for item in changes
    )
    tests = (
        sandbox.get("test_summary")
        or sandbox.get("summary")
        or sandbox.get("status", "unknown")
    )
    reviewer_comment = review.get("summary") or "No reviewer summary recorded."
    reviewer_details = []
    for field, label in (
        ("correctness_concerns", "Correctness"),
        ("security_concerns", "Security"),
        ("maintainability_notes", "Maintainability"),
        ("test_coverage_notes", "Test coverage"),
    ):
        values = review.get(field) or []
        if values:
            reviewer_details.append(
                f"- {label}: " + "; ".join(str(value) for value in values)
            )
    reviewer_notes = (
        "\\n".join(reviewer_details) or "- No additional reviewer concerns recorded."
    )
    human_comment = (
        approval.comment if approval and approval.comment else "No additional comment."
    )
    diff_text = (diff or {}).get("diff_text")
    diff_note = (
        f"\\n\\n<details><summary>Patch diff</summary>\\n\\n```diff\\n{str(diff_text)[:12000]}\\n```\\n</details>"
        if diff_text
        else ""
    )
    return (
        f"## Related issue\\nCloses #{run['issue_number']}\\n\\n"
        f"Original issue: {issue_url}\\n\\n"
        f"## Problem summary\\n{proposal.get('summary', 'No summary supplied.')}\\n\\n"
        f"## Patch explanation\\n{rationale or 'Validated patch applied.'}\\n\\n"
        f"## Changed files\\n{file_lines}\\n\\n"
        f"## Validation and tests\\n- Sandbox: {sandbox.get('status', 'unknown')}\\n"
        f"- Test results: {tests}\\n"
        f"- Exit code: {sandbox.get('exit_code', 'not recorded')}\\n\\n"
        f"## AI reviewer\\n- Verdict: {review.get('verdict', 'unknown')}\\n"
        f"- Comments: {reviewer_comment}\\n{reviewer_notes}\\n\\n"
        f"## Human approval\\n- Decision: approved\\n"
        f"- Reviewer comment: {human_comment}\\n"
        f"- Approved patch SHA-256: `{approval.expected_patch_hash if approval else 'not recorded'}`\\n"
        f"{diff_note}\\n\\n"
        "_Generated by PatchPilot. Review the changes before merging._"
    )


def _safe_error(error: Exception) -> str:
    return getattr(
        error,
        "category",
        "publication_failed",
    )
