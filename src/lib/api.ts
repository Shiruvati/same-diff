import type {
  ApiErrorShape,
  BlindGradingView,
  CaseCoverageRow,
  ExperimentDetail,
  ExperimentReport,
  ExperimentSummary,
  HealthResponse,
  HumanLabel,
  IntegrationsResponse,
  LiveEvidenceRecord,
  PublicCase,
  ReplayRun,
  ReviewerPacket,
  ScaleDownSuggestion,
} from "./types";

const API_BASE = "/api";
const DEFAULT_TIMEOUT_MS = 20_000;

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string;
  readonly retryable: boolean;
  readonly details?: Record<string, unknown>;

  constructor(status: number, err: ApiErrorShape) {
    super(err.message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = err.code;
    this.requestId = err.request_id;
    this.retryable = err.retryable;
    this.details = err.details;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit & { timeoutMs?: number } = {}
): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, signal, ...fetchInit } = options;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      clearTimeout(timeout);
      throw new DOMException("Aborted", "AbortError");
    }
    signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...fetchInit,
      cache: "no-store",
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(fetchInit.body ? { "Content-Type": "application/json" } : {}),
        ...(fetchInit.headers || {}),
      },
    });

    const contentType = response.headers.get("content-type") || "";
    const reqId = response.headers.get("x-request-id") || "unknown";

    if (!response.ok) {
      if (contentType.includes("application/json")) {
        const parsed = (await response.json().catch(() => null)) as {
          error?: ApiErrorShape;
          detail?: string;
        } | null;
        if (parsed?.error) {
          throw new ApiClientError(response.status, parsed.error);
        }
        throw new ApiClientError(response.status, {
          code: `HTTP_${response.status}`,
          message: parsed?.detail || `Request failed with status ${response.status}.`,
          request_id: reqId,
          retryable: response.status >= 500 || response.status === 429,
        });
      }
      const rawText = (await response.text().catch(() => "")).slice(0, 200);
      throw new ApiClientError(response.status, {
        code: "NON_JSON_UPSTREAM_ERROR",
        message: rawText
          ? `Server returned non-JSON error (${response.status}).`
          : `Request failed with status ${response.status}.`,
        request_id: reqId,
        retryable: response.status >= 500,
      });
    }

    if (!contentType.includes("application/json")) {
      throw new ApiClientError(response.status, {
        code: "INVALID_RESPONSE_FORMAT",
        message: "Expected JSON response from local API.",
        request_id: reqId,
        retryable: true,
      });
    }

    return (await response.json()) as T;
  } catch (err: unknown) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (err instanceof Error && err.name === "AbortError") {
      if (signal?.aborted) {
        throw err;
      }
      throw new ApiClientError(504, {
        code: "CLIENT_TIMEOUT",
        message: "Request timed out waiting for the local backend.",
        request_id: "client-timeout",
        retryable: true,
      });
    }
    throw new ApiClientError(0, {
      code: "NETWORK_ERROR",
      message: "Unable to reach the Same Diff API. Check that both local services are running.",
      request_id: "client-network",
      retryable: true,
    });
  } finally {
    clearTimeout(timeout);
    if (signal) {
      signal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export const api = {
  health(signal?: AbortSignal) {
    return requestJson<HealthResponse>("/health", { signal, timeoutMs: 5000 });
  },

  integrations(signal?: AbortSignal) {
    return requestJson<IntegrationsResponse>("/integrations", { signal });
  },

  listCases(signal?: AbortSignal) {
    return requestJson<{
      cases: PublicCase[];
      coverage: CaseCoverageRow[];
      total: number;
    }>("/cases", { signal });
  },

  createCustomCase(manifest: Record<string, unknown>) {
    return requestJson<{ case: PublicCase }>("/cases", {
      method: "POST",
      body: JSON.stringify(manifest),
    });
  },

  runReplay(payload: {
    case_id: string;
    control_variant: "paired" | "baseline" | "serial" | "guarded";
    repeat_count: 1 | 5 | 20;
  }) {
    return requestJson<{ replay: ReplayRun }>("/replays", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listReplays(caseId?: string, limit = 20, signal?: AbortSignal) {
    const params = new URLSearchParams();
    if (caseId) params.set("case_id", caseId);
    params.set("limit", String(limit));
    return requestJson<{ replays: ReplayRun[]; count: number }>(
      `/replays?${params.toString()}`,
      { signal }
    );
  },

  getReplay(replayId: string, signal?: AbortSignal) {
    return requestJson<{ replay: ReplayRun }>(
      `/replays/${encodeURIComponent(replayId)}`,
      { signal }
    );
  },

  // Experiments & reviews
  listExperiments(signal?: AbortSignal) {
    return requestJson<{ experiments: ExperimentSummary[]; count: number }>(
      "/experiments",
      { signal }
    );
  },

  createExperiment(payload: {
    name: string;
    case_ids: string[];
    providers: string[];
    context_channel?: string;
    include_negative_control?: boolean;
    seed?: number;
    attempt_budget?: number;
  }) {
    return requestJson<{ experiment: ExperimentDetail }>("/experiments", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  createPracticeExperiment(seed = 731) {
    return requestJson<{ experiment: ExperimentDetail; imported_attempts: number }>(
      "/experiments/practice",
      {
        method: "POST",
        body: JSON.stringify({ seed }),
      }
    );
  },

  getExperiment(experimentId: string, signal?: AbortSignal) {
    return requestJson<{ experiment: ExperimentDetail }>(
      `/experiments/${encodeURIComponent(experimentId)}`,
      { signal }
    );
  },

  retestExperiment(experimentId: string, name?: string) {
    return requestJson<{ experiment: ExperimentDetail }>(
      `/experiments/${encodeURIComponent(experimentId)}/retest`,
      {
        method: "POST",
        body: JSON.stringify({ name }),
      }
    );
  },

  getTrialPacket(trialId: string, signal?: AbortSignal) {
    return requestJson<{ packet: ReviewerPacket }>(
      `/trials/${encodeURIComponent(trialId)}/packet`,
      { signal }
    );
  },

  importAttempts(payload: {
    experiment_id: string;
    format: "pilot_csv" | "json" | "paste";
    content: string;
    trial_id?: string;
    source_kind?: string;
    base_sha?: string;
    head_sha?: string;
    context_verified?: "yes" | "no" | "declared";
    context_receipt?: string;
    status?: string;
    dry_run?: boolean;
    explicit_retry?: boolean;
  }) {
    return requestJson<{
      dry_run: boolean;
      valid_rows: number;
      invalid_rows: number;
      duplicate_rows: number;
      saved_attempt_ids: string[];
      rows: Array<{
        row_index: number;
        trial_code: string | null;
        trial_id: string | null;
        status: string;
        valid: boolean;
        duplicate: boolean;
        errors: string[];
        redacted_preview: string;
        branding_flags: string[];
      }>;
    }>("/attempts/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  captureAttempt(payload: {
    experiment_id: string;
    trial_id: string;
    provider_adapter: "proofline" | "github";
    review_id?: string;
    repository?: string;
    pr_number?: number;
    bot_login?: string;
    expected_base_sha?: string;
    context_receipt?: string;
    trigger_new_review?: boolean;
  }) {
    return requestJson<{
      attempt_id: string;
      status: string;
      deduplicated: boolean;
      summary: Record<string, unknown>;
    }>("/attempts/capture", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getGradingView(attemptId: string, signal?: AbortSignal) {
    return requestJson<BlindGradingView>(
      `/grading/${encodeURIComponent(attemptId)}`,
      { signal }
    );
  },

  submitJudgment(
    attemptId: string,
    payload: {
      label: HumanLabel;
      supporting_quote: string;
      evidence_sufficient: boolean;
      rationale: string;
      unrelated_findings?: string;
      is_second_opinion?: boolean;
      is_disputed?: boolean;
      dispute_notes?: string;
      author_alias?: string;
      scaledown_exposed_before?: boolean;
    }
  ) {
    return requestJson<{ judgment: Record<string, unknown>; grading: BlindGradingView }>(
      `/grading/${encodeURIComponent(attemptId)}/judgments`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  requestScaleDownSuggestion(attemptId: string, previewOnly = false) {
    return requestJson<{
      preview_only: boolean;
      skipped_quiet_review: boolean;
      preview: BlindGradingView["scaledown_preview_payload"];
      suggestion: ScaleDownSuggestion | null;
      remaining_budget: number;
    }>(`/grading/${encodeURIComponent(attemptId)}/suggest`, {
      method: "POST",
      body: JSON.stringify({ preview_only: previewOnly }),
    });
  },

  revealExperiment(experimentId: string, acknowledgeIncomplete: boolean, note?: string) {
    return requestJson<{ experiment: ExperimentDetail; report: ExperimentReport }>(
      `/experiments/${encodeURIComponent(experimentId)}/reveal`,
      {
        method: "POST",
        body: JSON.stringify({
          acknowledge_incomplete: acknowledgeIncomplete,
          acknowledgment_note: note || null,
        }),
      }
    );
  },

  getReport(experimentId: string, signal?: AbortSignal) {
    return requestJson<{ report: ExperimentReport }>(
      `/experiments/${encodeURIComponent(experimentId)}/report`,
      { signal }
    );
  },

  getExportPreview(
    experimentId: string,
    format: "markdown" | "json" | "csv",
    mode: "safe" | "local_evidence" = "safe"
  ) {
    const params = new URLSearchParams({ format, mode, preview: "true" });
    return requestJson<{
      format: string;
      mode: string;
      filename: string;
      redacted_fields: string[];
      warnings: string[];
      content: string;
    }>(`/experiments/${encodeURIComponent(experimentId)}/export?${params.toString()}`);
  },

  exportDownloadUrl(
    experimentId: string,
    format: "markdown" | "json" | "csv",
    mode: "safe" | "local_evidence" = "safe"
  ) {
    const params = new URLSearchParams({ format, mode, preview: "false" });
    return `${API_BASE}/experiments/${encodeURIComponent(experimentId)}/export?${params.toString()}`;
  },

  listLiveEvidence(signal?: AbortSignal) {
    return requestJson<{ records: LiveEvidenceRecord[] }>("/live-evidence", { signal });
  },

  createLiveEvidence(payload: {
    case_id: string;
    environment_label: "local_smoke_check" | "live_aws_invocation" | "ci_workflow";
    commit_sha: string;
    pr_url?: string;
    workflow_url?: string;
    request_id?: string;
    receipt_notes: string;
  }) {
    return requestJson<{ record: LiveEvidenceRecord }>("/live-evidence", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  resetPracticeData() {
    return requestJson<{ deleted_experiments: number; message: string }>(
      "/admin/reset-practice",
      { method: "POST" }
    );
  },
};
