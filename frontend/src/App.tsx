import { FormEvent, useEffect, useMemo, useState } from "react";

type Status =
  | "queued"
  | "running"
  | "patch_ready"
  | "testing"
  | "needs_human_review"
  | "approved"
  | "pr_created"
  | "failed"
  | "rejected";

type Workflow = {
  workflow_id: string;
  owner?: string;
  repo?: string;
  issue_number?: number;
  request_id?: string;
  celery_task_id?: string;
  celery_task_status?: string;
  created_at?: string;
  updated_at?: string;
  pull_request?: {
    url?: string; number?: number; branch?: string;
    base_branch?: string; base_sha?: string; commit_sha?: string;
  };
  publication?: {
    url?: string; number?: number; branch?: string;
    base_branch?: string; base_sha?: string; commit_sha?: string;
  };
  status: Status;
  issue?: {
    owner: string;
    repo: string;
    issue_number: number;
    title: string;
    body: string;
    html_url: string;
    state?: string;
    labels?: string[];
    comments?: string[];
  };
  analysis?: {
    summary: string;
    problem_type: string;
    expected_behavior: string;
    acceptance_criteria: string[];
    constraints: string[];
    confidence: number;
  };
  relevant_files?: {
    path: string;
    start_line: number;
    end_line: number;
    content: string;
    keyword_score?: number;
    semantic_score?: number;
    relevance_score?: number;
    score?: number;
  }[];
  proposal?: {
    summary: string;
    assumptions: string[];
    risks: string[];
    changes: {
      path: string;
      operation: string;
      rationale: string;
      original_content: string;
      updated_content: string;
    }[];
  };
  validation?: {
    valid: boolean;
    errors: string[];
    validated_paths: string[];
    passed_checks?: string[];
    patch_hash?: string;
    issues?: { code: string; message: string; path?: string | null }[];
  };
  diff?: {
    diff_text: string;
    changed_files: string[];
    additions: number;
    deletions: number;
    patch_hash: string;
  };
  sandbox_result?: {
    status: string;
    exit_code?: number;
    test_summary?: string;
    stdout?: string;
    stderr?: string;
    duration_ms?: number;
    execution_duration_ms?: number;
    test_passed_count?: number;
    test_failed_count?: number;
    test_skipped_count?: number;
    test_error_count?: number;
    test_results?: { node_id: string; status: string }[];
    generated_test_count?: number;
    error?: string | null;
  };
  review?: {
    verdict: string;
    summary: string;
    correctness_concerns: string[];
    security_concerns: string[];
    maintainability_notes: string[];
    test_coverage_notes: string[];
    evidence: string[];
    confidence?: number;
    risks?: string[];
    recommendations?: string[];
  };
  human_decision?: {
    decision: "approved" | "rejected";
    patch_hash: string;
    comment?: string | null;
    decided_at: string;
  } | null;
  errors: string[];
  no_op_reason?:
    | "already_satisfied"
    | "insufficient_evidence"
    | "patch_not_generated"
    | "empty_patch_proposal"
    | string
    | null;
  no_op_message?: string | null;
  audit_events?: {
    event_type: string;
    metadata: {
      stage?: string;
      status?: string;
      duration_ms?: number;
      retry_count?: number;
      node?: string;
      errors?: string[];
      error?: string;
      reason?: string;
      error_category?: string;
      [key: string]: unknown;
    };
    created_at?: string;
  }[];
};

const stages = [
  ["analysis", "Issue analysis"],
  ["evidence", "Evidence map"],
  ["proposal", "Patch proposal"],
  ["sandbox", "Sandbox run"],
  ["review", "Review gate"],
  ["publish", "Pull request"],
];

const statusLabels: Record<Status, string> = {
  queued: "Queued",
  running: "In flight",
  patch_ready: "Patch ready",
  testing: "Testing",
  needs_human_review: "Awaiting approval",
  approved: "AI review passed",
  pr_created: "PR created",
  failed: "Failed",
  rejected: "Rejected",
};

function Icon({
  name,
}: {
  name: "spark" | "arrow" | "check" | "lock" | "external" | "pulse";
}) {
  const paths = {
    spark: (
      <>
        <path d="m12 2 1.8 6.2L20 10l-6.2 1.8L12 18l-1.8-6.2L4 10l6.2-1.8L12 2Z" />
        <path d="m19 16 .7 2.3L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-.7L19 16Z" />
      </>
    ),
    arrow: (
      <>
        <path d="M5 12h13" />
        <path d="m13 6 6 6-6 6" />
      </>
    ),
    check: <path d="m5 12 4 4L19 6" />,
    lock: (
      <>
        <rect x="5" y="10" width="14" height="11" rx="2" />
        <path d="M8 10V7a4 4 0 0 1 8 0v3" />
      </>
    ),
    external: (
      <>
        <path d="M14 5h5v5" />
        <path d="m19 5-8 8" />
        <path d="M18 13v5a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" />
      </>
    ),
    pulse: <path d="M3 12h4l2-7 4 14 2-7h6" />,
  };
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      {paths[name]}
    </svg>
  );
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(body.detail || "The API returned an unexpected response.");
  return body as T;
}

function App() {
  const [issueUrl, setIssueUrl] = useState(
    "https://github.com/Steel-roger-moondradev/patchpilot-demo-target/issues/1",
  );
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState<"overview" | "diff" | "evidence">(
    "overview",
  );
  const [toast, setToast] = useState("");
  const [history, setHistory] = useState<Workflow[]>([]);

  useEffect(() => {
    api<{ items: Workflow[] }>("/api/v1/workflows?page=1&page_size=12")
      .then((result) => setHistory(result.items || []))
      .catch(() => setHistory([]));
  }, []);

  useEffect(() => {
    if (
      !workflow ||
      [
        "pr_created",
        "failed",
        "rejected",
        "needs_human_review",
        "approved",
      ].includes(workflow.status) ||
      (workflow.status === "patch_ready" && Boolean(workflow.review))
    )
      return;
    const timer = window.setInterval(async () => {
      try {
        const refreshed = await api<Workflow>(`/api/v1/workflows/${workflow.workflow_id}`);
        setWorkflow(refreshed);
        setHistory((items) => [refreshed, ...items.filter((item) => item.workflow_id !== refreshed.workflow_id)].slice(0, 12));
      } catch {
        /* keep current state */
      }
    }, 2200);
    return () => window.clearInterval(timer);
  }, [workflow]);

  const completedStages = useMemo(
    () => (workflow ? getCompletedStageCount(workflow) : 0),
    [workflow],
  );

  async function startWorkflow(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setWorkflow(null);
    try {
      const result = await api<Workflow>("/api/v1/workflows", {
        method: "POST",
        body: JSON.stringify({
          issue_url: issueUrl,
          idempotency_key: `console-${Date.now()}`,
        }),
      });
      setWorkflow(result);
      setHistory((items) => [result, ...items.filter((item) => item.workflow_id !== result.workflow_id)].slice(0, 12));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to start workflow.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    const patchHash = workflow?.validation?.patch_hash;
    if (!workflow || !patchHash) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ branch: string; number: number; url: string }>(
        `/api/v1/workflows/${workflow.workflow_id}/approve`,
        {
          method: "POST",
          body: JSON.stringify({
            workflow_id: workflow.workflow_id,
            expected_patch_hash: patchHash,
          }),
        },
      );
      const fallback: Workflow = {
        ...workflow,
        status: "pr_created",
        human_decision: {
          decision: "approved",
          patch_hash: patchHash,
          decided_at: new Date().toISOString(),
        },
        pull_request: {
          url: result.url,
          number: result.number,
          branch: result.branch,
        },
      };

      // The API response confirms publication; GET reloads the durable record
      // (decision, audit events and publication metadata) as the source of truth.
      setWorkflow(fallback);
      setHistory((items) =>
        [fallback, ...items.filter((item) => item.workflow_id !== workflow.workflow_id)].slice(0, 12),
      );
      try {
        const persisted = await api<Workflow>(
          `/api/v1/workflows/${workflow.workflow_id}`,
        );
        setWorkflow(persisted);
        setHistory((items) =>
          [persisted, ...items.filter((item) => item.workflow_id !== persisted.workflow_id)].slice(0, 12),
        );
      } catch {
        setError("Pull request was created, but the persisted workflow could not be refreshed. Use Refresh or reopen this workflow to reload its record.");
      }
      setToast(`Pull request #${result.number} created`);
      window.setTimeout(() => setToast(""), 5000);
      window.open(result.url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setBusy(false);
    }
  }

  async function reject() {
    const patchHash = workflow?.validation?.patch_hash;
    if (!workflow || !patchHash) return;
    setBusy(true);
    setError("");
    try {
      const decision = await api<NonNullable<Workflow["human_decision"]>>(
        `/api/v1/workflows/${workflow.workflow_id}/reject`,
        {
          method: "POST",
          body: JSON.stringify({
            workflow_id: workflow.workflow_id,
            expected_patch_hash: patchHash,
          }),
        },
      );
      const fallback: Workflow = {
        ...workflow,
        status: "rejected",
        human_decision: decision,
      };
      setWorkflow(fallback);
      setHistory((items) =>
        [fallback, ...items.filter((item) => item.workflow_id !== workflow.workflow_id)].slice(0, 12),
      );
      try {
        const persisted = await api<Workflow>(
          `/api/v1/workflows/${workflow.workflow_id}`,
        );
        setWorkflow(persisted);
        setHistory((items) =>
          [persisted, ...items.filter((item) => item.workflow_id !== persisted.workflow_id)].slice(0, 12),
        );
      } catch {
        setError("Patch rejection was recorded, but the persisted workflow could not be refreshed. Reopen this workflow to reload its record.");
      }
      setToast("Patch rejected; no pull request was published");
      window.setTimeout(() => setToast(""), 5000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rejection failed.");
    } finally {
      setBusy(false);
    }
  }

  async function refreshWorkflow() {
    if (!workflow) return;

    try {
      const refreshed = await api<Workflow>(
        `/api/v1/workflows/${workflow.workflow_id}`,
      );
      setWorkflow(refreshed);
      setHistory((items) =>
        [
          refreshed,
          ...items.filter(
            (item) => item.workflow_id !== refreshed.workflow_id,
          ),
        ].slice(0, 12),
      );
      setError("");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to refresh workflow.",
      );
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/">
          <span className="brand-mark">
            <Icon name="spark" />
          </span>
          <span>
            patch<span>pilot</span>
          </span>
        </a>
        <div className="topbar-right">
          <span className="live-dot" /> <span>ENGINE ONLINE</span>
          <span className="divider" />
          <span className="version">MVP / 16</span>
        </div>
      </header>
      <main className="main">
        <section className="hero">
          <div className="eyebrow">
            <span className="eyebrow-line" /> AUTONOMOUS PATCH OPERATIONS
          </div>
          <h1>
            From issue to <em>ship-ready</em>
            <br />
            in one controlled flight.
          </h1>
          <p className="hero-copy">
            PatchPilot turns a GitHub issue into a tested, reviewable pull
            request—without touching your default branch.
          </p>
        </section>

        <section className="launch-grid">
          <div className="launch-card">
            <div className="card-kicker">
              <span className="kicker-number">01</span> LAUNCH A WORKFLOW
            </div>
            <form onSubmit={startWorkflow}>
              <label htmlFor="issue-url">GitHub issue URL</label>
              <div className="input-row">
                <span className="input-prefix">github.com /</span>
                <input
                  id="issue-url"
                  value={issueUrl}
                  onChange={(e) => setIssueUrl(e.target.value)}
                  placeholder="owner/repository/issues/123"
                  required
                />
                <button className="launch-button" disabled={busy} type="submit">
                  {busy ? "Processing" : "Analyze issue"} <Icon name="arrow" />
                </button>
              </div>
            </form>
            <div className="launch-note">
              <Icon name="lock" /> Runs in an isolated Docker sandbox{" "}
              <span>·</span> Human approval required before publish
            </div>
          </div>
          <div className="signal-card">
            <div className="signal-top">
              <span className="signal-label">SYSTEM SIGNAL</span>
              <span className="signal-live">● LIVE</span>
            </div>
            <div className="signal-chart">
              <div className="chart-grid" />
              <svg viewBox="0 0 340 100" preserveAspectRatio="none">
                <path d="M0 76 C20 76 18 54 37 60 S60 84 77 55 S100 68 116 49 S139 38 155 51 S176 22 194 38 S215 65 231 48 S254 40 270 45 S290 20 307 30 S325 24 340 10" />
              </svg>
            </div>
          </div>
        </section>

        <section className="history-panel">
          <div className="history-heading">
            <div>
              <div className="card-kicker">02 / EXECUTION HISTORY</div>
              <p>Recent workflow runs persisted by the API.</p>
            </div>
            <span>{history.length} shown</span>
          </div>
          {history.length ? (
            <div className="history-list">
              {history.map((item) => (
                <button className={`history-item ${workflow?.workflow_id === item.workflow_id ? "selected" : ""}`} key={item.workflow_id}
                  onClick={async () => {
                    try { setWorkflow(await api<Workflow>(`/api/v1/workflows/${item.workflow_id}`)); setError(""); }
                    catch (err) { setError(err instanceof Error ? err.message : "Unable to load workflow."); }
                  }}>
                  <span className="history-repo">{item.owner || item.issue?.owner || "unknown"}/{item.repo || item.issue?.repo || "repository"} #{item.issue_number ?? item.issue?.issue_number ?? "—"}</span>
                  <StatusPill status={item.status} />
                  <small>{item.created_at ? new Date(item.created_at).toLocaleString() : item.workflow_id.slice(0, 8)}</small>
                </button>
              ))}
            </div>
          ) : <p className="history-empty">No persisted workflow runs found yet.</p>}
        </section>

        {error && (
          <div className="error-banner">
            <strong>Workflow paused</strong>
            <span>{error}</span>
          </div>
        )}

        {workflow ? (
          <WorkflowView
            workflow={workflow}
            completedStages={completedStages}
            activeTab={activeTab}
            setActiveTab={setActiveTab}
            approve={approve}
            reject={reject}
            refreshWorkflow={refreshWorkflow}
            busy={busy}
          />
        ) : (
          <section className="empty-state">
            <div className="empty-orbit">
              <Icon name="spark" />
            </div>
            <h2>Your next safe change starts here.</h2>
            <p>
              Paste an issue above to map the repository, generate a minimal
              patch, and watch the evidence accumulate.
            </p>
          </section>
        )}
      </main>
      {toast && (
        <div className="toast">
          <span className="toast-check">
            <Icon name="check" />
          </span>
          {toast}
        </div>
      )}
      <footer>
        <span>PATCHPILOT</span>
        <span>SAFE BY DEFAULT / EVIDENCE FIRST</span>
        <span>© 2026</span>
      </footer>
    </div>
  );
}

function WorkflowView({
  workflow,
  completedStages,
  activeTab,
  setActiveTab,
  approve,
  reject,
  refreshWorkflow,
  busy,
}: {
  workflow: Workflow;
  completedStages: number;
  activeTab: string;
  setActiveTab: (tab: "overview" | "diff" | "evidence") => void;
  approve: () => void;
  reject: () => void;
  refreshWorkflow: () => Promise<void>;
  busy: boolean;
}) {
  const reviewAvailable =
    !workflow.human_decision &&
    ["patch_ready", "needs_human_review", "approved"].includes(
      workflow.status,
    ) &&
    Boolean(
      workflow.proposal &&
      workflow.review &&
      workflow.validation?.valid &&
      workflow.sandbox_result?.status === "passed",
    );
  const canApprove =
    reviewAvailable &&
    ["approved", "needs_human_review"].includes(workflow.review?.verdict || "");
  return (
    <section className="workflow-area">
      <div className="workflow-heading">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-line" /> ACTIVE FLIGHT
          </div>
          <h2>{workflow.issue?.title || "Workflow in progress"}</h2>
          <a href={workflow.issue?.html_url} target="_blank" rel="noreferrer">
            {workflow.issue?.owner}/{workflow.issue?.repo}{" "}
            <Icon name="external" />
          </a>
        </div>
        <div>
          <StatusPill status={workflow.status} />
          {workflow.status === "running" && workflow.audit_events?.length ? (
            <small className="workflow-stage-note">
              Last completed:{" "}
              {workflow.audit_events
                .filter((event) => event.event_type === "stage_completed")
                .slice(-1)[0]
                ?.metadata.stage?.replaceAll("_", " ") || "Starting"}
            </small>
          ) : null}
        </div>
      </div>
      <div className="stage-rail">
        {stages.map(([key, label], index) => (
          <div
            className={`stage ${index < completedStages ? "done" : index === completedStages ? "current" : ""}`}
            key={key}
          >
            <div className="stage-marker">
              {index < completedStages ? (
                <Icon name="check" />
              ) : (
                <span>0{index + 1}</span>
              )}
            </div>
            <span>{label}</span>
            {index < stages.length - 1 && <div className="stage-connector" />}
          </div>
        ))}
      </div>
      <div className="runtime-strip">
        <div><span>CELERY TASK</span><strong>{workflow.celery_task_status || (workflow.celery_task_id ? "Status unavailable" : "Not queued")}</strong></div>
        <div><span>TASK ID</span><code>{workflow.celery_task_id || "—"}</code></div>
        <div><span>LAST UPDATE</span><strong>{workflow.updated_at ? new Date(workflow.updated_at).toLocaleString() : "—"}</strong></div>
        <button
          className="refresh-workflow-button"
          type="button"
          disabled={busy}
          onClick={refreshWorkflow}
        >
          Refresh record
        </button>
      </div>
      {workflow.status === "failed" && (
        <section className="failure-panel" aria-live="polite">
          <div className="failure-heading">
            <div>
              <strong>Workflow failed</strong>
              <p>Recorded failure details for this execution.</p>
            </div>
            <span>{workflow.errors?.length || 0} error(s)</span>
          </div>
          {workflow.errors?.length ? (
            <ol className="failure-list">
              {workflow.errors.map((message, index) => (
                <li key={`${index}-${message}`}>{message}</li>
              ))}
            </ol>
          ) : (
            <p className="failure-empty">
              No application error message was persisted. Check the worker logs
              using the task ID shown above.
            </p>
          )}
          {(workflow.audit_events || [])
            .filter((event) => ["stage_failed", "workflow_failed", "worker_failed"].includes(event.event_type))
            .map((event, index) => (
              <div className="failure-diagnostic" key={`${event.event_type}-${event.created_at || index}`}>
                <strong>{String(event.metadata.stage || event.metadata.node || event.event_type).replaceAll("_", " ")}</strong>
                {typeof event.metadata.error_category === "string" && (
                  <span>Category: {event.metadata.error_category}</span>
                )}
                {typeof event.metadata.retry_count === "number" && (
                  <span>Retry count: {event.metadata.retry_count}</span>
                )}
                {typeof event.metadata.duration_ms === "number" && (
                  <span>Duration: {formatDuration(event.metadata.duration_ms)}</span>
                )}
              </div>
            ))}
          <details className="failure-audit">
            <summary>Show raw failure audit events</summary>
            <pre>
              {JSON.stringify(
                (workflow.audit_events || []).filter((event) =>
                  ["stage_failed", "workflow_failed", "worker_failed"].includes(
                    event.event_type,
                  ),
                ),
                null,
                2,
              )}
            </pre>
          </details>
        </section>
      )}
      <div className="tabs">
        <button
          className={activeTab === "overview" ? "active" : ""}
          onClick={() => setActiveTab("overview")}
        >
          Flight overview
        </button>
        <button
          className={activeTab === "diff" ? "active" : ""}
          onClick={() => setActiveTab("diff")}
        >
          Patch preview{" "}
          {workflow.diff && (
            <b>{workflow.diff.additions + workflow.diff.deletions}</b>
          )}
        </button>
        <button
          className={activeTab === "evidence" ? "active" : ""}
          onClick={() => setActiveTab("evidence")}
        >
          Evidence log
        </button>
      </div>
      {activeTab === "overview" && <Overview workflow={workflow} />}
      {activeTab === "diff" && <DiffView workflow={workflow} />}
      {activeTab === "evidence" && <EvidenceView workflow={workflow} />}
      {workflow.status === "needs_human_review" && !workflow.proposal && (
        workflow.no_op_reason ? (
          <section className="failure-panel review-required-note" aria-live="polite">
            <div className="failure-heading">
              <div>
                <strong>
                  {workflow.no_op_reason === "already_satisfied"
                    ? "Issue may already be resolved"
                    : workflow.no_op_reason === "insufficient_evidence"
                      ? "Unable to verify whether the issue is resolved"
                      : workflow.no_op_reason === "patch_not_generated"
                        ? "Patch could not be generated"
                        : "No patch generated — issue may already be resolved"}
                </strong>
                <p>PatchPilot did not produce a patch for this workflow.</p>
              </div>
              <span>Human verification required</span>
            </div>
            <p>
              {workflow.no_op_message ||
                (workflow.no_op_reason === "already_satisfied"
                  ? "The available repository evidence suggests that the current implementation may already satisfy the acceptance criteria."
                  : workflow.no_op_reason === "insufficient_evidence"
                    ? "PatchPilot could not gather enough reliable source evidence to determine whether the issue is already resolved."
                    : workflow.no_op_reason === "patch_not_generated"
                      ? "The model did not produce a valid source change. The issue may still require a fix."
                      : "The model returned an empty patch. The issue may already be resolved, or the model may not have identified the required change.")}
            </p>
            <p>
              Verify the current implementation against the issue's acceptance
              criteria. This result is not proof that the issue is resolved.
              No patch was validated, no sandbox run was performed, and no
              pull request was created.
            </p>
          </section>
        ) : (
          <div className="error-banner review-required-note">
            <strong>Clarification required</strong>
            <span>
              This issue needs human clarification before a patch can be
              generated. No patch is available to approve or publish.
            </span>
          </div>
        )
      )}
      {reviewAvailable && (
        <div className="approval-bar">
          <div>
            <div className="approval-icon">
              <Icon name="lock" />
            </div>
            <div>
              <strong>
                {canApprove
                  ? "Ready for human approval"
                  : "Human decision required"}
              </strong>
              <p>
                {canApprove
                  ? "All mandatory checks passed. Review the exact patch before publishing to GitHub."
                  : "The reviewer still recommends changes. Approval is blocked; you can reject this proposal."}
              </p>
            </div>
          </div>
          <div className="approval-actions">
            <button className="reject-button" onClick={reject} disabled={busy}>
              Reject patch
            </button>
            {canApprove && (
              <button
                className="approve-button"
                onClick={approve}
                disabled={busy}
              >
                {busy ? "Processing..." : "Approve & create PR"}{" "}
                <Icon name="arrow" />
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

function stageIndexFromAuditEvent(event: NonNullable<Workflow["audit_events"]>[number]): number {
  if (event.event_type !== "stage_completed") return -1;
  const raw = `${event.metadata.stage || ""} ${event.metadata.node || ""}`
    .toLowerCase()
    .replaceAll("-", "_");

  if (/publish|pull_request|create_pr/.test(raw)) return 5;
  if (/review/.test(raw)) return 4;
  if (/sandbox|test/.test(raw)) return 3;
  if (/proposal|patch_node|patch_generation/.test(raw)) return 2;
  if (/retriev|evidence|search|index/.test(raw)) return 1;
  if (/analysis|analyst|issue/.test(raw)) return 0;
  return -1;
}

function getCompletedStageCount(workflow: Workflow): number {
  // Artifacts remain a fallback because older workflow records may not contain
  // stage audit events for every node.
  const completed = new Set<number>();
  (workflow.audit_events || []).forEach((event) => {
    const index = stageIndexFromAuditEvent(event);
    if (index >= 0) completed.add(index);
  });

  if (workflow.analysis) completed.add(0);
  if (workflow.relevant_files?.length) completed.add(1);
  if (workflow.proposal) completed.add(2);
  if (workflow.sandbox_result) completed.add(3);
  if (workflow.review) completed.add(4);
  if (workflow.status === "pr_created" || workflow.pull_request || workflow.publication) {
    completed.add(5);
  }

  // The rail is sequential: do not mark later stages complete across a gap.
  let count = 0;
  while (completed.has(count) && count < stages.length) count += 1;
  return count;
}

function StatusPill({ status }: { status: Status }) {
  return (
    <span className={`status-pill ${status}`}>
      <span />
      {statusLabels[status]}
    </span>
  );
}

function formatDuration(milliseconds: number): string {
  if (!Number.isFinite(milliseconds) || milliseconds < 0) return "—";
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  return `${(milliseconds / 1000).toFixed(2)} s`;
}

const validationExplanations: Record<string, string> = {
  INVALID_PATH: "The path is not a valid repository-relative Python file path.",
  PATH_TRAVERSAL: "The path attempts to leave the repository using traversal segments.",
  SYMLINK_NOT_ALLOWED: "The target path contains a symbolic link; validation blocks symlink redirection.",
  OUTSIDE_REPOSITORY: "The resolved target is outside the repository root.",
  PROTECTED_PATH: "The target is a protected test, configuration, or project-control file.",
  DUPLICATE_PATH: "The same file appears more than once in the proposed changes.",
  INVALID_OPERATION: "The operation is inconsistent with the target or its supplied original content.",
  SOURCE_MISMATCH: "The supplied original content does not exactly match the current repository file.",
  TARGET_MISSING: "A modification was requested for a file that does not exist.",
  TARGET_EXISTS: "A creation was requested, but the target already exists.",
  INVALID_ENCODING: "The content cannot be decoded or encoded as valid UTF-8.",
  FILE_TOO_LARGE: "The file exceeds the configured per-file size limit.",
  PATCH_TOO_LARGE: "The combined original and updated content exceeds the configured patch size limit.",
  TOO_MANY_FILES: "The proposal exceeds the configured maximum number of changed files.",
  PYTHON_SYNTAX_ERROR: "The updated source could not be parsed by Python's AST parser.",
  HASH_MISMATCH: "The proposal hash differs from the expected hash; the patch may have changed since approval or validation.",
  REPOSITORY_INVALID: "The repository root is missing, inaccessible, or not a directory.",
  IO_ERROR: "The validator could not safely read the target file.",
};

function validationReason(code: string): string {
  return validationExplanations[code] || "The deterministic validator rejected this condition.";
}

function confidenceLabel(value?: number): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Not supplied";
  return `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
}

function Overview({ workflow }: { workflow: Workflow }) {
  const stageEvents = (workflow.audit_events || []).filter(
    (event) =>
      ["stage_completed", "stage_failed"].includes(event.event_type) &&
      typeof event.metadata.duration_ms === "number",
  );
  const totalStageDuration = stageEvents.reduce(
    (total, event) => total + Number(event.metadata.duration_ms || 0),
    0,
  );
  const hasRetrievalScores = (workflow.relevant_files || []).some(
    (file) =>
      file.keyword_score !== undefined ||
      file.semantic_score !== undefined ||
      file.relevance_score !== undefined ||
      file.score !== undefined,
  );
  return (
    <div className="overview-grid">
      <article className="panel analysis-panel">
        <PanelTitle label="ANALYSIS" index="01" />
        <h3>{workflow.analysis?.summary || "Reading the issue..."}</h3>
        <p>
          {workflow.analysis?.expected_behavior ||
            "PatchPilot is gathering context from the issue and repository."}
        </p>
        {workflow.analysis && (
          <div className="criteria">
            <strong>ACCEPTANCE CRITERIA</strong>
            {workflow.analysis.acceptance_criteria.map((item) => (
              <div key={item}>
                <Icon name="check" />
                {item}
              </div>
            ))}
          </div>
        )}
      </article>
      <article className="panel issue-meta-panel">
        <PanelTitle label="GITHUB ISSUE" index="02" />
        <div className="issue-meta-title">
          <strong>#{workflow.issue?.issue_number ?? workflow.issue_number ?? "—"} {workflow.issue?.title || "Issue details unavailable"}</strong>
          {workflow.issue?.html_url && (
            <a href={workflow.issue.html_url} target="_blank" rel="noreferrer">
              Open issue <Icon name="external" />
            </a>
          )}
        </div>
        <div className="issue-meta-facts">
          <span>REPOSITORY <strong>{workflow.issue?.owner}/{workflow.issue?.repo || workflow.repo || "—"}</strong></span>
          <span>STATE <strong>{workflow.issue?.state || "—"}</strong></span>
        </div>
        {!!workflow.issue?.labels?.length && (
          <div className="issue-labels">
            {workflow.issue.labels.map((label) => <span key={label}>{label}</span>)}
          </div>
        )}
        <p>{workflow.issue?.body?.trim() || "No issue description was provided."}</p>
      </article>
      <article className="panel metrics-panel">
        <PanelTitle label="RUN METRICS" index="03" />
        <div className="metrics">
          <Metric
            value={workflow.validation?.valid ? "PASS" : "—"}
            label="VALIDATION"
            tone="green"
          />
          <Metric
            value={workflow.sandbox_result?.status === "passed" ? "PASS" : "—"}
            label="SANDBOX"
            tone="green"
          />
          <Metric
            value={
              workflow.review?.verdict === "approved"
                ? "PASS"
                : workflow.review?.verdict === "needs_human_review"
                  ? "HUMAN"
                  : workflow.review?.verdict === "needs_changes"
                    ? "CHANGES"
                    : "—"
            }
            label="AI REVIEW"
            tone="green"
          />
        </div>
        {workflow.validation && (
          <div className="validation-details">
            <strong>DETERMINISTIC VALIDATION</strong>
            <p>
              {workflow.validation.valid
                ? `Passed: ${workflow.validation.validated_paths.length} file(s) satisfied the deterministic validation rules.`
                : `Blocked: ${(workflow.validation.issues || []).length || workflow.validation.errors.length} validation condition(s) failed. A rejected patch cannot proceed to approval or publication.`}
            </p>
            {(workflow.validation.passed_checks || []).map((check, index) => (
              <p className="validation-pass-detail" key={`pass-${index}`}>✓ {check}</p>
            ))}
            {(workflow.validation.issues || []).map((issue, index) => (
              <div className="validation-explanation" key={`${issue.code}-${index}`}>
                <strong>{issue.code.replaceAll("_", " ")}</strong>
                <span>{issue.path ? `${issue.path} — ` : ""}{issue.message}</span>
                <small>{validationReason(issue.code)}</small>
              </div>
            ))}
            {workflow.validation.validated_paths.map((path) => (
              <code key={path}>{path}</code>
            ))}
          </div>
        )}
        <div className="repo-line">
          <span className="repo-avatar">GH</span>
          <span>
            {workflow.issue?.owner}/{workflow.issue?.repo}
          </span>
          <span className="repo-branch">main</span>
        </div>
      </article>
      <article className="panel files-panel">
        <PanelTitle label="RETRIEVAL DIAGNOSTICS" index="04" />
        <div className="retrieval-summary">
          <strong>{workflow.relevant_files?.length || 0} files retrieved</strong>
          <span>{hasRetrievalScores ? "Hybrid ranking scores available" : "Ranking scores not recorded for all retrieved files"}</span>
        </div>
        <div className="file-list">
          {(workflow.relevant_files || []).map((file) => (
            <div className="file-row" key={file.path}>
              <span className="file-icon">PY</span>
              <code>{file.path}</code>
              <span className="file-lines">
                L{file.start_line}–{file.end_line}
              </span>
              {(file.keyword_score !== undefined || file.semantic_score !== undefined || file.relevance_score !== undefined || file.score !== undefined) && (
                <span className="retrieval-scores">
                  {file.keyword_score !== undefined ? `KW ${file.keyword_score.toFixed(3)} ` : ""}
                  {file.semantic_score !== undefined ? `SEM ${file.semantic_score.toFixed(3)} ` : ""}
                  {(file.relevance_score ?? file.score) !== undefined ? `RANK ${(file.relevance_score ?? file.score)!.toFixed(3)}` : ""}
                </span>
              )}
              <details className="source-preview">
                <summary>Source context</summary>
                <pre>{file.content}</pre>
              </details>
            </div>
          ))}
        </div>
      </article>
      <article className="panel timeline-panel">
        <PanelTitle label="EXECUTION TIMELINE" index="05" />
        {(workflow.audit_events || []).length ? (
          <ol className="timeline-list">
            {(workflow.audit_events || []).map((event, index) => (
              <li key={`${event.event_type}-${event.created_at || index}`}>
                <span className="timeline-dot" />
                <div>
                  <strong>{event.event_type.replaceAll("_", " ")}</strong>
                  <small>
                    {event.metadata.stage
                      ? String(event.metadata.stage).replaceAll("_", " ")
                      : String(event.metadata.node || event.metadata.status || "")}
                  </small>
                  {Array.isArray(event.metadata.errors) &&
                    event.metadata.errors.map((message, errorIndex) => (
                      <small className="timeline-error" key={errorIndex}>
                        {String(message)}
                      </small>
                    ))}
                  {typeof event.metadata.error === "string" && (
                    <small className="timeline-error">{event.metadata.error}</small>
                  )}
                  {typeof event.metadata.reason === "string" && (
                    <small className="timeline-error">{event.metadata.reason}</small>
                  )}
                </div>
                <time>
                  {event.created_at ? new Date(event.created_at).toLocaleTimeString() : ""}
                  {typeof event.metadata.duration_ms === "number" && (
                    <small className="stage-duration">{formatDuration(event.metadata.duration_ms)}</small>
                  )}
                </time>
              </li>
            ))}
          </ol>
        ) : <p>No stage events have been recorded yet.</p>}
      </article>
      <article className="panel llm-panel">
        <PanelTitle label="STAGE PERFORMANCE" index="06" />
        <div className="stage-performance-total">
          <strong>{formatDuration(totalStageDuration)}</strong>
          <span>RECORDED NODE EXECUTION TIME</span>
        </div>
        {stageEvents.length ? stageEvents.map((event, index) => (
          <div className="stage-performance-row" key={`${event.metadata.stage || "stage"}-${index}`}>
            <span>{String(event.metadata.stage || "workflow stage").replaceAll("_", " ")}</span>
            <strong>{formatDuration(Number(event.metadata.duration_ms || 0))}</strong>
          </div>
        )) : <p>Stage durations will appear after the next workflow run with the updated worker.</p>}
        <div className="metric-note">Durations are recorded by the workflow worker; LLM-specific latency is not included.</div>
      </article>
      {(workflow.pull_request?.url || workflow.publication?.url) && (() => {
        const pr = workflow.pull_request || workflow.publication || {};
        return (
          <article className="panel pr-panel">
            <PanelTitle label="PUBLISHED PULL REQUEST" index="07" />
            <a href={pr.url} target="_blank" rel="noreferrer">
              {`#${pr.number ?? "—"} · ${workflow.issue?.owner || workflow.owner || "unknown"}/${workflow.issue?.repo || workflow.repo || "repository"}`}
              <Icon name="external" />
            </a>
            <div className="pr-metadata-grid">
              <div><span>HEAD BRANCH</span><code>{pr.branch || "—"}</code></div>
              <div><span>BASE BRANCH</span><code>{pr.base_branch || "Not recorded"}</code></div>
              <div><span>COMMIT</span><code>{pr.commit_sha || "Not recorded"}</code></div>
              <div><span>BASE SHA</span><code>{pr.base_sha || "Not recorded"}</code></div>
            </div>
          </article>
        );
      })()}
    </div>
  );
}

function PanelTitle({ label, index }: { label: string; index: string }) {
  return (
    <div className="panel-title">
      <span>{index}</span>
      {label}
      <i />
    </div>
  );
}
function Metric({
  value,
  label,
  tone,
}: {
  value: string;
  label: string;
  tone: string;
}) {
  return (
    <div className="metric">
      <strong className={tone}>{value}</strong>
      <span>{label}</span>
    </div>
  );
}
function DiffView({ workflow }: { workflow: Workflow }) {
  const diffText = workflow.diff?.diff_text || "";
  async function copyDiff() {
    if (!diffText) return;
    try {
      await navigator.clipboard.writeText(diffText);
    } catch {
      const temporary = document.createElement("textarea");
      temporary.value = diffText;
      temporary.style.position = "fixed";
      temporary.style.opacity = "0";
      document.body.appendChild(temporary);
      temporary.select();
      document.execCommand("copy");
      temporary.remove();
    }
  }
  function downloadDiff() {
    if (!diffText) return;
    const blob = new Blob([diffText], { type: "text/x-diff;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `patchpilot-${workflow.workflow_id}.patch`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }
  return (
    <div className="panel diff-panel">
      <div className="diff-heading-row">
        <PanelTitle label="PROPOSED PATCH" index="01" />
        <div className="diff-actions">
          <button type="button" onClick={copyDiff} disabled={!diffText}>Copy diff</button>
          <button type="button" onClick={downloadDiff} disabled={!diffText}>Download .patch</button>
        </div>
      </div>
      <div className="diff-meta">
        <span>
          {workflow.diff?.changed_files?.join(", ") ||
            workflow.proposal?.changes
              ?.map((change) => change.path)
              .join(", ") ||
            "Waiting for patch..."}
        </span>
        <span className="add">+{workflow.diff?.additions || 0}</span>
        <span className="remove">−{workflow.diff?.deletions || 0}</span>
      </div>
      <pre className="diff-code">
        {(
          workflow.diff?.diff_text ||
          "Patch preview will appear once the proposal is ready."
        )
          .split("\n")
          .map((line, i) => (
            <span
              className={
                line.startsWith("+")
                  ? "line-add"
                  : line.startsWith("-")
                    ? "line-remove"
                    : ""
              }
              key={`${line}-${i}`}
            >
              {line || " "}
            </span>
          ))}
      </pre>
    </div>
  );
}
function EvidenceView({ workflow }: { workflow: Workflow }) {
  const sandbox = workflow.sandbox_result;
  const validation = workflow.validation;
  const testResults = sandbox?.test_results || [];
  return (
    <div className="evidence-grid">
      <article className="panel sandbox-panel">
        <PanelTitle label="SANDBOX TEST REPORT" index="01" />
        <div className="evidence-status">
          <span className={sandbox?.status === "passed" ? "pass-dot" : ""} />
          {sandbox?.status || "Pending"}
        </div>
        {sandbox && (
          <div className="test-count-grid">
            <div><strong>{sandbox.test_passed_count ?? 0}</strong><span>PASSED</span></div>
            <div><strong>{sandbox.test_failed_count ?? 0}</strong><span>FAILED</span></div>
            <div><strong>{sandbox.test_skipped_count ?? 0}</strong><span>SKIPPED</span></div>
            <div><strong>{sandbox.test_error_count ?? 0}</strong><span>ERRORS</span></div>
          </div>
        )}
        <div className="sandbox-facts">
          <span>Exit code <strong>{sandbox?.exit_code ?? "—"}</strong></span>
          <span>Duration <strong>{formatDuration(sandbox?.execution_duration_ms ?? sandbox?.duration_ms ?? 0)}</strong></span>
          <span>Generated tests <strong>{sandbox?.generated_test_count ?? 0}</strong></span>
        </div>
        {testResults.length > 0 && (
          <div className="test-case-list">
            <strong>INDIVIDUAL TEST RESULTS</strong>
            {testResults.map((test, index) => (
              <div className="test-case-row" key={`${test.node_id}-${index}`}>
                <code>{test.node_id}</code>
                <span className={`test-result ${test.status}`}>{test.status}</span>
              </div>
            ))}
          </div>
        )}
        <details className="sandbox-output" open={Boolean(sandbox?.test_failed_count || sandbox?.test_error_count)}>
          <summary>Execution output and logs</summary>
          <pre>
            {sandbox?.test_summary || "Awaiting isolated test execution."}
            {sandbox?.stdout ? `\n\nSTDOUT\n${sandbox.stdout}` : ""}
            {sandbox?.stderr ? `\n\nSTDERR\n${sandbox.stderr}` : ""}
            {sandbox?.error ? `\n\nERROR\n${sandbox.error}` : ""}
          </pre>
        </details>
      </article>
      <article className="panel validation-panel">
        <PanelTitle label="DETERMINISTIC VALIDATION" index="02" />
        <div className="evidence-status">
          <span className={validation?.valid ? "pass-dot" : ""} />
          {validation ? (validation.valid ? "passed" : "failed") : "Pending"}
        </div>
        {validation ? (
          <>
            <div className="validation-check-row">
              <span>Patch validation</span>
              <strong className={validation.valid ? "check-good" : "check-bad"}>{validation.valid ? "PASSED" : "FAILED"}</strong>
            </div>
            <div className="validation-check-row">
              <span>Validated files</span>
              <strong>{validation.validated_paths?.length || 0}</strong>
            </div>
            <div className="validation-check-row">
              <span>Validation issues</span>
              <strong>{validation.issues?.length || validation.errors?.length || 0}</strong>
            </div>
            {(validation.passed_checks || []).map((check, index) => (
              <div className="validation-pass-detail" key={`check-${index}`}>✓ {check}</div>
            ))}
            {validation.validated_paths?.map((path) => (
              <div className="validated-path" key={path}><span>✓</span><code>{path}</code></div>
            ))}
            {(validation.issues || []).map((issue, index) => (
              <div className="validation-issue" key={`${issue.code}-${index}`}>
                <strong>{issue.code}</strong>
                <span>{issue.path ? `${issue.path}: ` : ""}{issue.message}</span>
              </div>
            ))}
            {(validation.errors || []).map((message, index) => (
              <p className="concern" key={`validation-error-${index}`}>{message}</p>
            ))}
            {validation.patch_hash && (
              <div className="hash">
                <span>VALIDATED PATCH HASH</span>
                <code>{validation.patch_hash}</code>
              </div>
            )}
          </>
        ) : <p>Deterministic validation details will appear when patch validation runs.</p>}
      </article>
      <article className="panel reviewer-panel">
        <PanelTitle label="AI REVIEW FINDINGS" index="03" />
        <p className="review-copy">
          {workflow.review?.summary || "The reviewer will summarize correctness, security, and maintainability evidence here."}
        </p>
        {workflow.review && (
          <div className="review-details">
            <div className={`review-verdict ${workflow.review.verdict}`}>
              <strong>VERDICT: {workflow.review.verdict.replaceAll("_", " ").toUpperCase()}</strong>
              <span>Confidence: {confidenceLabel(workflow.review.confidence)}</span>
            </div>
            {!!workflow.review.risks?.length && (
              <div className="review-section">
                <strong>AI-IDENTIFIED RISKS</strong>
                {workflow.review.risks.map((item, index) => <p className="review-risk" key={index}>{item}</p>)}
              </div>
            )}
            {!!workflow.proposal?.risks?.length && (
              <div className="review-section">
                <strong>PROPOSAL-DECLARED RISKS</strong>
                {workflow.proposal.risks.map((item, index) => <p className="review-risk" key={`proposal-risk-${index}`}>{item}</p>)}
              </div>
            )}
            {!!workflow.review.recommendations?.length && (
              <div className="review-section">
                <strong>RECOMMENDATIONS</strong>
                {workflow.review.recommendations.map((item, index) => <p className="review-recommendation" key={index}>{item}</p>)}
              </div>
            )}
            {[
              ...(workflow.review.correctness_concerns || []).map((item) => ({ group: "Correctness", item })),
              ...(workflow.review.security_concerns || []).map((item) => ({ group: "Security", item })),
              ...(workflow.review.maintainability_notes || []).map((item) => ({ group: "Maintainability", item })),
              ...(workflow.review.test_coverage_notes || []).map((item) => ({ group: "Test coverage", item })),
            ].map(({ group, item }, index) => (
              <div className="review-finding" key={`${group}-${index}`}>
                <span>{group}</span><p>{item}</p>
              </div>
            ))}
            {(workflow.review.evidence || []).map((item, index) => (
              <p className="evidence-item" key={`e-${index}`}>{item}</p>
            ))}
          </div>
        )}
        {workflow.human_decision && (
          <div className="hash"><span>HUMAN DECISION</span><strong>{workflow.human_decision.decision.toUpperCase()}</strong></div>
        )}
        {workflow.validation?.patch_hash && (
          <div className="hash"><span>PATCH HASH</span><code>{workflow.validation.patch_hash}</code></div>
        )}
      </article>
    </div>
  );
}

export default App;
