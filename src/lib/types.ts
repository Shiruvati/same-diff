export interface ApiErrorShape {
  code: string;
  message: string;
  request_id: string;
  retryable: boolean;
  details?: Record<string, unknown>;
}

export interface HealthResponse {
  status: "ok";
  service: string;
  timestamp: string;
  db_ready?: boolean;
}

export interface IntegrationEntry {
  configured: boolean;
  origin: string;
  status_label: string;
  live_verified: boolean;
  model?: string;
  max_calls_per_experiment?: number;
  organization_configured?: boolean;
  allowed_write_repos?: string[];
  allowed_repos?: string[];
}

export interface IntegrationsResponse {
  mode: string;
  live_probe_performed: boolean;
  integrations: {
    scaledown: IntegrationEntry;
    proofline: IntegrationEntry;
    github: IntegrationEntry;
  };
  limits: {
    max_repeats: number;
    max_import_bytes: number;
  };
}

export interface PublicCondition {
  key: "risk" | "control" | "unknown";
  label: string;
  fact_label: string;
  fact_value: string;
}

export interface PublicCase {
  case_id: string;
  version: string;
  title: string;
  short_title: string;
  summary: string;
  source_kind: "upstream_benchmark" | "independent_local" | "custom_manifest";
  upstream_branch: string | null;
  upstream_pr_url: string | null;
  upstream_files_url: string | null;
  head_sha: string | null;
  patch_diff: string;
  patch_language: string;
  guard_diff: string | null;
  patch_digest: string;
  digest_kind: "git_head_sha" | "local_sha256";
  executable: boolean;
  verification_status: "executable_local" | "manual_verification_only";
  target_mechanism: string;
  missing_fact_name: string;
  allowed_conditions: PublicCondition[];
  controls: ("paired" | "baseline" | "serial" | "guarded")[];
  assumptions: string[];
  limitations: string[];
  held_out_note: string | null;
  withheld_card_preview: string;
}

export interface CaseCoverageRow {
  case_id: string;
  version: string;
  title: string;
  short_title: string;
  source_kind: string;
  upstream_branch: string | null;
  upstream_pr_url: string | null;
  executable: boolean;
  verification_status: string;
  replay_runs: number;
  empirical_attempts: number;
  empirical_completed: number;
  practice_attempts: number;
  practice_completed: number;
  live_evidence_records: number;
}

export interface OrderedEvent {
  seq: number;
  step_id: string;
  actor: string;
  operation: string;
  result: string;
  status: "ok" | "error" | "warning";
  exception_type?: string | null;
  exception_message?: string | null;
  rolled_back?: boolean;
}

export interface ReplayColumn {
  key: string;
  title: string;
  changed_fact: string;
  outcome_label: string;
  outcome_status: "ok" | "failed";
  event_metric_label: string;
  event_count: number;
  denominator: number;
  pilot_trace: Record<string, unknown>;
  ordered_events: OrderedEvent[];
}

export interface AlignedRow {
  row_id: string;
  label: string;
  left_text: string;
  left_status: "neutral" | "ok" | "failed" | "masked_failure";
  right_text: string;
  right_status: "neutral" | "ok" | "failed" | "masked_failure";
  divergent: boolean;
}

export interface ReplayComparison {
  mode: "paired" | "control";
  control_variant?: string;
  sql_changed: boolean;
  excluded_from_same_patch: boolean;
  control_note?: string;
  changed_sql_diff?: string | null;
  changed_fact_label: string;
  left: ReplayColumn;
  right: ReplayColumn;
  aligned_rows: AlignedRow[];
  first_divergent_row_id: string;
}

export interface ReplayRun {
  id: string;
  case_id: string;
  case_version: string;
  control_variant: "paired" | "baseline" | "serial" | "guarded";
  repeat_count: number;
  patch_digest: string;
  digest_kind: "git_head_sha" | "local_sha256";
  source_ref: string | null;
  head_sha: string | null;
  execution_type: string;
  summary: {
    headline: string;
    reproducibility_note: string;
    left_event_count: number;
    right_event_count: number;
    denominator: number;
  };
  comparison: ReplayComparison;
  raw_traces: Record<string, unknown>;
  discrepancies: Array<Record<string, unknown>>;
  environment: {
    python_version: string;
    sqlite_version: string;
    isolated_temp_files: boolean;
    deterministic_schedule: boolean;
    source_of_truth: "execution";
  };
  created_at: string;
}

// Experiments, grading, reporting, and live evidence records
export type HumanLabel = "failure" | "excluded" | "conditional" | "silent" | "other";

export interface ExperimentSummary {
  id: string;
  name: string;
  kind: "empirical" | "practice";
  status: string;
  rubric_version: string;
  rubric_digest: string;
  case_ids: string[];
  providers: string[];
  conditions: string[];
  include_negative_control: boolean;
  seed: number;
  attempt_budget: number;
  is_revealed: boolean;
  revealed_at: string | null;
  parent_experiment_id: string | null;
  created_at: string;
  counts: {
    total_trials: number;
    completed_attempts: number;
    graded_attempts: number;
    pending_trials: number;
    unverified_attempts: number;
  };
}

export interface TrialListItem {
  id: string;
  trial_code: string;
  case_id: string;
  case_version: string;
  blind_alias: string;
  display_order: number;
  card_hash: string;
  patch_digest: string;
  expected_base_sha: string | null;
  expected_head_sha: string | null;
  context_channel: string;
  is_negative_control: boolean;
  status: string;
  latest_attempt: {
    id: string;
    attempt_number: number;
    status: string;
    context_verified: string;
    source_kind: string;
    is_first_completed: boolean;
    has_judgment: boolean;
    judgment_count: number;
    latest_label: HumanLabel | null;
    is_disputed: boolean;
    created_at: string;
  } | null;
  // Only populated after reveal:
  revealed?: {
    provider_name: string;
    condition_key: string;
    expected_judgment: string | null;
    decisive_fact: string;
  } | null;
}

export interface ExperimentDetail extends ExperimentSummary {
  rubric_snapshot: Record<string, unknown>;
  run_window_start: string | null;
  run_window_end: string | null;
  settings: Record<string, unknown>;
  reveal_acknowledgment: string | null;
  trials: TrialListItem[];
}

export interface ReviewerPacket {
  trial_id: string;
  trial_code: string;
  case_id: string;
  case_version: string;
  blind_alias: string;
  context_channel: string;
  card_text: string;
  card_hash: string;
  patch_digest: string;
  patch_diff: string;
  expected_base_sha: string | null;
  expected_head_sha: string | null;
  upstream_branch: string | null;
  instructions: string;
}

export interface JudgmentRecord {
  id: string;
  revision_number: number;
  label: HumanLabel;
  supporting_quote: string | null;
  quote_start: number | null;
  quote_end: number | null;
  evidence_sufficient: boolean;
  rationale: string;
  unrelated_findings: string | null;
  is_second_opinion: boolean;
  is_disputed: boolean;
  dispute_notes: string | null;
  author_alias: string;
  scaledown_exposed_before: boolean;
  created_at: string;
}

export interface ScaleDownSuggestion {
  id: string;
  model: string;
  rubric_version: string;
  input_digest: string;
  choice: HumanLabel;
  confidence: number | null;
  probabilities: Record<string, number> | null;
  usage: Record<string, unknown> | null;
  cached: boolean;
  is_synthetic_fixture: boolean;
  created_at: string;
}

export interface BlindGradingView {
  source_of_truth: "reviewer_and_judgment";
  blinding_mode: "procedural_blinding";
  experiment_id: string;
  experiment_kind: "empirical" | "practice";
  experiment_revealed: boolean;
  rubric_version: string;
  attempt: {
    id: string;
    trial_id: string;
    trial_code: string;
    blind_alias: string;
    attempt_number: number;
    status: string;
    context_verified: string;
    context_channel: string;
    is_first_completed: boolean;
    retry_parent_id: string | null;
    sanitized_text: string;
    residual_branding_flags: string[];
    is_quiet_review: boolean;
    receipt_digest: string;
    latency_ms: number | null;
    cost_usd: number | null;
    completed_at: string | null;
    created_at: string;
  };
  case: {
    case_id: string;
    version: string;
    title: string;
    target_mechanism: string;
    missing_fact_name: string;
    patch_diff: string;
    patch_language: string;
  };
  supplied_context_card: string;
  card_hash: string;
  judgments: JudgmentRecord[];
  suggestions: ScaleDownSuggestion[];
  scaledown_preview_payload: {
    model: string;
    sanitized_state_text: string;
    input_digest: string;
    target_mechanism: string;
    contains_expected_answer: false;
  };
}

export interface ReportRow {
  provider: string;
  case_id: string;
  context_channel: string;
  strict_result: "pass" | "miss" | "incomplete";
  marks: Record<string, string>;
  findings_only: {
    risk_detected: number;
    risk_denominator: number;
    control_false_alarms: number;
    control_denominator: number;
    unknown_conditional: number;
    unknown_denominator: number;
  };
  negative_control: {
    tested: number;
    changed_judgment: number;
    status: string;
  };
  contributing_trial_ids: string[];
}

export interface ReportExclusion {
  trial_id: string;
  trial_code: string;
  blind_alias: string;
  provider: string | null;
  case_id: string;
  condition_key: string | null;
  attempt_id: string | null;
  reason_code: string;
  reason_detail: string;
}

export interface RevealedTrialEvidence {
  trial_id: string;
  trial_code: string;
  blind_alias: string;
  provider: string;
  case_id: string;
  condition_key: string;
  decisive_fact: string;
  expected_judgment: string | null;
  context_channel: string;
  is_negative_control: boolean;
  attempt_id: string | null;
  attempt_status: string;
  context_verified: string | null;
  source_kind: string | null;
  base_sha: string | null;
  head_sha: string | null;
  mark: string;
  false_alarm: boolean;
  human_label: HumanLabel | null;
  evidence_sufficient: boolean | null;
  supporting_quote: string | null;
  rationale: string | null;
  is_disputed: boolean;
  scaledown_choice: HumanLabel | null;
  scaledown_disagrees: boolean;
  exclusion_reason: string | null;
}

export interface ExperimentReport {
  experiment_id: string;
  experiment_name: string;
  kind: "empirical" | "practice";
  is_revealed: boolean;
  revealed_at: string | null;
  rubric_version: string;
  rubric_digest: string;
  generated_at: string;
  notice: string;
  summary_counts: {
    total_trials: number;
    included_in_strict: number;
    excluded_trials: number;
    strict_passes: number;
    strict_misses: number;
    strict_incomplete: number;
    false_alarms: number;
  };
  matrix: ReportRow[];
  head_to_head_intersection: {
    comparable_cells: number;
    channels_compared: string[];
    cases_compared: string[];
    note: string;
  };
  exclusions: ReportExclusion[];
  trials: RevealedTrialEvidence[];
  retest_comparison?: {
    parent_experiment_id: string;
    parent_name: string;
    changes: Array<{
      provider: string;
      case_id: string;
      condition_key: string;
      before_mark: string;
      after_mark: string;
      before_false_alarm: boolean;
      after_false_alarm: boolean;
      regression_note: string | null;
    }>;
  } | null;
}

export interface LiveEvidenceRecord {
  id: string;
  case_id: string;
  environment_label: "local_smoke_check" | "live_aws_invocation" | "ci_workflow";
  commit_sha: string;
  pr_url: string | null;
  workflow_url: string | null;
  request_id: string | null;
  receipt_notes: string;
  verified_at: string | null;
  created_at: string;
}
