import { request, runtimeUrl } from "./runtimeApi";
import type { ResearchFrame, SolutionSpaceResult } from "./runtimeApi";
import { authHeaders } from "./runtimeAuth";
import { requireRuntime } from "../domain/capabilities";

export type StageId = "problem" | "radar" | "method" | "experiment" | "paper" | "results";
export type FlowSource = "local" | "real" | "arxiv" | "fixture";
export type StageStatus = "pending" | "running" | "needs_input" | "needs_model" | "needs_execution" | "awaiting_confirmation" | "ready" | "failed" | "completed";
export interface RepositoryReference { url: string; source_ref: string; role: string }
interface ProblemExcerpt {
  ref: string; source_id: string; section: string; page: number | null; text: string; truncated?: boolean;
}
interface StageTechnique {
  id: string; name: string; input: string; output: string; mechanism: string; evidence_refs: string[]; source_domain?: string;
  prerequisites?: string; change_point?: string; required_data?: string; minimum_validation?: string;
  source_claim?: string; transfer_hypothesis?: string; required_assumptions?: string[];
  minimum_transfer_test?: string; transfer_failure_conditions?: string[];
}
export interface SolutionStageCard {
  label: string; purpose: string; inputs: string[]; outputs: string[]; constraints: string[];
  status: string; sha256: string;
}
export type ProblemMapEvidenceRole = "supporting" | "limitation" | "counter";
export type ProblemMapStageStatus = "paper_implemented" | "reported_limitation" | "inferred_intervention";
export interface ProblemMapEvidence {
  span_id: string; role: ProblemMapEvidenceRole; rationale: string;
}
export interface ProblemMapDirection {
  id: string; title: string; summary: string; problem_ids: string[];
  evidence: ProblemMapEvidence[]; coverage_note?: string; confidence?: string;
  deduplicated_source_count?: number;
}
export interface ProblemMapProblem {
  id: string; direction_id: string; statement: string; evidence: ProblemMapEvidence[];
  counter_evidence?: ProblemMapEvidence[]; research_need?: string; minimum_validation?: string;
  confidence?: string; origin?: string;
}
export interface ProblemMapPipelineStage {
  id: string; label: string; description: string; inputs: string[]; outputs: string[];
  evidence: ProblemMapEvidence[]; repository_refs?: string[]; status: ProblemMapStageStatus;
}
export interface ProblemMapInterventionStage {
  id: string; label: string; domain_description: string; cross_domain_function: string;
  inputs: string[]; outputs: string[]; constraints: string[]; pipeline_stage_ids: string[];
  evidence: ProblemMapEvidence[]; status: ProblemMapStageStatus;
}
export interface ProblemMapIntervention {
  id: string; problem_id: string; stage_id: string; intervention_reason: string;
  expected_observation: string; selection_evidence: ProblemMapEvidence[]; confidence?: string;
  basis?: "paper_reported" | "model_inferred";
}
export interface ProblemMap {
  domain: string; sha256: string; directions: ProblemMapDirection[]; problems: ProblemMapProblem[];
  pipeline_stages: ProblemMapPipelineStage[]; intervention_stages: ProblemMapInterventionStage[];
  interventions: ProblemMapIntervention[];
}
type ProblemPool = NonNullable<ResearchFrame["problem_space"]>;
type ProblemCandidate = NonNullable<ProblemPool["problems"]>[number];
export interface ExecutionConfiguration {
  workspace_root?: string;
  backend: "opencode" | "dsh-headless" | "command";
  command?: string[];
  dsh?: { executable: string; entry?: string; overlay?: string };
  timeout_seconds: number;
  allow_network: boolean;
}
export interface ExecutionPlan {
  baseline?: { mode: "cached" | "download" | "refresh"; commit?: string };
  status: string;
  plan_sha256: string;
  plan_path: string;
  executable_available: boolean;
  validation_mode?: string;
  smoke_command?: string[];
  timeout_seconds?: number;
  command_preview: string | string[];
  warnings: string[];
  paths?: { workspace?: string; output_dir?: string; receipt?: string };
  broker_command: { argv: string[]; cwd: string; timeout_sec: number };
}
export interface DataReadiness {
  ready: boolean; files_present: boolean; validation_status: string; missing_dataset_ids: string[];
  impact: string; experiment_executed: boolean;
  datasets?: Array<{ dataset_id: string; path: string; present: boolean; status: string; contract_status?: string;
    validation_status: string; sha256: string; bytes: number }>;
}
export interface RQDimension {
  id: string; question: string; kind: "overall" | "diagnostic" | "ablation";
  count: number; denominator: number; frequency: number;
  unassessed_paper_ids?: string[]; unassessed_count?: number; candidate_evidence_count?: number;
  experiment_coverage?: { present: number; assessed: number; unknown: number; frequency: number | null;
    papers: Array<{ paper_id: string; status: string; evidence_refs: string[] }> };
  frequency_scope?: string; domain_frequency?: number | null;
  paper_ids: string[]; evidence_refs: string[]; reason: string; selected: boolean;
  design?: {
    methods: string[]; datasets: string[]; metrics: PlanConfiguration["metrics"];
    conditions: string[]; rationale: string;
    answerability?: { expected_observation: string; disconfirming_observation: string; required_columns: string[];
      result_table?: { columns?: Array<{ key: string; label: string; role: string; unit?: string; purpose?: string;
        binding?: { aggregation: string; metric?: string; unit?: string; field?: string; conditions?: string[] } }>;
        template?: string; dimensions?: string[]; source?: { metric?: string; unit?: string; field?: string; purpose?: string }; row_key?: string[];
        expected_coverage?: { seeds: string; allow_empty_groups: boolean; groups: Array<string | number> } } };
  } | null;
  design_status?: "ready" | "needs_design";
  design_gaps?: Array<{ code: string; detail: string }>;
}
export interface PlanConfiguration {
  methods: string[]; datasets: string[]; metrics: Array<{ id: string; unit: string }>;
  seeds: number[]; budget_seconds: number;
}
export interface DisplayTableRow {
  values: string[];
  cell_ids?: Array<string | null>;
  group?: string;
  best_columns?: number[];
}
export interface DisplayTable {
  id: string; rq_id: string; caption: string; note?: string;
  headers: string[]; label_columns: number; rows: DisplayTableRow[];
  single_column?: boolean; metric_groups?: Array<[string, number]>;
  primary_columns?: number[]; pending?: string;
}
export interface PaperFigureExtra {
  figure_id: string; kind: string; svg?: string; caption: string;
  publication_asset?: boolean; drawing_status?: string; drawing_issues?: string[];
  components?: string[]; manifest_sha256?: string; asset_ids?: string[];
  figure_source?: string; review_passed?: boolean; review_issues?: string[];
}
export interface PaperAssetRevision {
  kind: "figure" | "table";
  parent_paper_sha256: string; job_base_paper_sha256: string; job_id: string;
  manifest_sha256?: string; design_sha256?: string;
}
export interface WorkingPaper {
  phase: string; status: string;
  interpretation_status?: "ready_for_human_review" | "needs_input";
  interpretation_audit?: {
    status: "complete" | "incomplete"; error?: string; summary?: string;
    rqs?: Array<{ rq_id: string; status: "supported" | "contradicted" | "inconclusive";
      claim_revision_needed: boolean; reason: string; safe_statement: string }>;
  };
  sections: Array<{ id: string; title: string; text: string; word_count: number; budget_min: number; budget_max: number }>;
  writing_inputs?: {
    outline: Record<string, string>; technology_reference_ids: string[]; warnings: string[];
    code_excerpts: Array<{ path: string; start_line: number; end_line: number; sha256: string }>;
    method_facts: { code_sha256: string; validation_mode: string; data_notes?: string; data_readiness?: DataReadiness };
  };
  experiment_settings?: {
    seeds: number[]; budget_seconds: number;
    rq_designs: Array<{
      rq_id: string; methods: string[]; datasets: string[]; conditions: string[];
      splits: string[]; metrics: Array<{ id: string; unit: string }>;
    }>;
  };
  tables: Array<Record<string, unknown>>;
  display_tables?: DisplayTable[];
  table_design?: { references?: Array<{ id: string; borrow?: string; source?: string; note?: string }>; [key: string]: unknown };
  asset_rendering?: { styled_tables?: string; [key: string]: unknown };
  asset_revision?: PaperAssetRevision;
  artifact_plan?: Array<{ artifact: string; section: string; width: string; purpose?: string }>;
  answerability_tables?: Array<{
    table_id: string; rq_id: string; caption: string; markdown: string; row_key?: string[];
    expected_coverage?: { seeds: string; allow_empty_groups: boolean; groups: Array<string | number> };
    columns: Array<{ key: string; label: string; role: string; unit?: string; purpose?: string;
      binding?: { aggregation: string; metric?: string; unit?: string; field?: string; conditions?: string[] } }>;
    rows: Array<Record<string, string>>;
  }>;
  answerability_pending?: Array<{ rq_id: string; column: string; reason: string;
    dimension_values?: Record<string, string>; expected_seeds?: number[]; received_seeds?: number[]; missing_seeds?: number[] }>;
  slots: Array<{ slot_id: string; token: string; metric: string; [key: string]: unknown }>;
  figures: PaperFigureExtra[];
  markdown: string; layout: Record<string, unknown>;
  latex?: string;
  contributions?: string[];
  comparison_rows?: Array<{ reference_id: string; approach: string; gap: string }>;
  result_notes?: Record<string, string>;
  rq_details?: Record<string, { question: string; rationale: string }>;
  audit: {
    ok: boolean; checks: unknown; editorial_suggestions?: string[];
    budget_deviations?: Array<{ section_id: string; actual: number; min: number; max: number }>;
    readiness_blockers?: string[];
    not_evaluated_fields?: string[];
    editorial_issues?: string[];
    citation_coverage?: {
      available_reference_count: number; cited_reference_count: number;
      planned_reference_count: number; cited_planned_reference_count: number;
      uncited_reference_ids: string[]; missing_planned_reference_ids: string[];
      missing_planned_by_section: Record<string, string[]>;
    };
  };
  paper_sha256: string; submission_ready: false;
  bindings?: unknown;
  references?: Array<{ reference_id: string; title: string; paper_id: string }>;
  [key: string]: unknown;
}
interface LocalRetrieval {
  corpus_path: string; candidate_count: number; downloaded_count: number;
  routes: Array<{ query_id: string; query?: string; search_query: string; purpose?: string; hits?: number;
    status?: string; downloaded: number }>;
}
export interface StageArtifacts {
  problem: { frame: Omit<ResearchFrame, "problem_space"> & { problem_evidence?: ProblemExcerpt[];
      problem_space?: Omit<ProblemPool, "problems"> & { problems?: Array<ProblemCandidate & { stage_card?: SolutionStageCard }> };
      problem_map?: ProblemMap; problem_map_sha256?: string;
      paper_reading_plan?: Array<{ paper_id: string; title: string; reading_tier: string; text_characters: number; omitted_sections: number[] }>;
      paper_reading_notes?: Array<{ paper_id: string; status: string; reading_tier: string; research_question?: string;
        reading_questions?: Record<string, { answer: string; evidence_refs: string[] }>;
        evaluation?: { main_findings?: string[]; reported_limitations?: string[] };
        problem_candidates?: Array<{ statement: string; evidence_refs: string[]; role: string; author_reported: boolean }>;
        unread_sections?: Array<number | string>; error?: string }>;
      evidence_candidates?: Array<{ paper_id: string; span_id: string; role: string; author_reported: boolean; model_inferred: boolean }>;
      m1_validation?: { ok?: boolean; summary?: string;
        issues?: Array<{ path: string; reason: string; severity?: string }>;
        warnings?: Array<{ path: string; message: string }> };
      reading_coverage?: { omitted_refs: string[]; incomplete_refs?: string[]; rejected_problem_citations?: number } };
    literature_summary: { source_count: number; span_count: number }; repositories: RepositoryReference[];
    publications?: Array<{ status: string; title: string; venue?: string; doi?: string }>;
    local_retrieval?: LocalRetrieval | null;
    validation?: { ok?: boolean; summary?: string; issues?: Array<{ path: string; reason: string }>;
      warnings?: Array<{ path: string; message: string }> };
    corpus_screening?: {
      papers: Array<{ source_id: string; title: string; decision: "include" | "exclude" | "undecided";
        reason: string; reading: "full" | "partial" | "omitted" | "unavailable"; characters: number; pages: number[];
        publication: { status: string; venue?: string }; repositories: RepositoryReference[] }>;
      coverage_gap: { missing: string; query: string };
    };
    repository_reading?: { status: string; files: Array<{ path: string; start_line?: number; end_line?: number }>;
      matches: Array<{ path: string; line: number; detail: string; paper_ref: string }>;
      omitted_paths?: string[]; file_list_limited?: boolean; budget_reached?: boolean;
      read_trace?: Array<{ op: string; ref?: string }> } };
  radar: SolutionSpaceResult & { repositories?: RepositoryReference[]; stage_index?: StageTechnique[];
    local_retrieval?: LocalRetrieval | null;
    stage_card?: SolutionStageCard;
    baseline_repository_clues?: RepositoryReference[]; baseline_local_path?: string;
    retrieval_trace?: { reused: Array<{ run_id: string; sha256: string }>; supplement: FlowSource | null; query: string; gap: string } };
  method: { execution_plan?: ExecutionPlan; receipt?: Record<string, unknown>;
    contrast_contract?: { actual_differences?: string[]; held_constant?: string[]; decision_time_inputs?: string[];
      evaluation_only_inputs?: string[]; supported_claims?: string[]; unsupported_claims?: string[];
      mock_limitations?: string[]; file_refs?: Array<{ path: string; reason: string }>; status?: string; error?: string;
      implementation_evidence?: { path: string; file_sha256: string; excerpt_sha256: string; excerpt_truncated?: boolean; excerpt: string;
        excerpts?: Array<{ path: string; start_line: number; end_line: number; reason: string; sha256: string }>;
        coverage?: { entry_files: string[]; imported_files: string[]; reviewed_files: string[]; unreviewed_files: string[] } } };
    scientific_readiness?: string };
  experiment: { matrix: { dimensions: RQDimension[]; data_readiness?: DataReadiness;
      revision_conflicts?: Array<{ rq_id: string; original_question: string; proposed_question: string; reason: string }>;
      question_revision_audit?: Array<{ rq_id: string; original_question: string; revised_question: string; revision_level: string }>;
      [key: string]: unknown }; plan_config: PlanConfiguration;
    rq_lab?: { candidate_pool?: Array<Record<string, unknown>>; screening_report?: Array<Record<string, unknown>>;
      rq_brief?: Array<Record<string, unknown>>; h1_coverage?: Record<string, number>; shortfall_reason?: string } };
  paper: WorkingPaper;
  results: { execution_plan?: ExecutionPlan; receipt?: Record<string, unknown>; paper?: WorkingPaper };
}
export interface FlowStage {
  id: StageId; label: string; status: StageStatus; artifact: Record<string, unknown> | null;
  error: string; attempt: number;
  pending_host_model?: unknown; next_action?: unknown;
  activity?: RadarAttempt[];
}
export interface RadarAttempt {
  attempt: number; status: "running" | "failed" | "needs_input" | "needs_model" | "completed"; finished_at?: string; error?: string;
  events: { label: string; at: string; detail?: string; inputs?: unknown; task?: string;
    model?: string; reply?: string; finished_at?: string }[];
}
export interface FlowArtifact { id: string; name: string; stage: StageId; url: string; kind: string }
export type PaperAssetJobStatus = "running" | "succeeded" | "needs_review" | "failed" | "stale" | "abandoned";
export interface PaperAssetJob {
  job_id: string; kind: "figure" | "table"; status: PaperAssetJobStatus;
  interrupted?: boolean;
  manual_insert?: boolean;
  base_paper_sha256: string; result_paper_sha256: string;
  progress: string; candidate_artifact_ids: string[];
  error: string; started_at: string; finished_at: string;
}
export interface PaperAssetJobs { figure: PaperAssetJob | null; table: PaperAssetJob | null }
export interface ResearchSession {
  schema_version: "research-session-0.1";
  session_id: string; domain: string; revision: number; status: string;
  current_stage: StageId; updated_at: string; stages: FlowStage[];
  config: { source: FlowSource; technology_source: FlowSource; allow_network: boolean; max_sources: number; technology_max_sources?: number;
    repository_url?: string; repository_path?: string; execution?: ExecutionConfiguration;
    rq_question_override_audit?: Record<string, { revision_level: string; ok: boolean; issues: string[]; summary: string }>;
    rq_set_review?: { coherent: boolean; affects_main_claim?: boolean; allowed_scope?: string; missing_comparison: string; summary: string; reviewed_rq_ids?: string[] } };
  decisions: Record<string, unknown>; artifacts: FlowArtifact[]; warnings: string[];
  pending_host_model?: unknown; pending_turn?: unknown; next_action?: unknown; interrupted?: boolean;
  paper_asset_jobs?: PaperAssetJobs;
}
export type FlowSummary = Pick<ResearchSession, "session_id" | "domain" | "status" | "current_stage" | "updated_at" | "revision">;
export interface FlowIndex {
  sessions: FlowSummary[];
  capabilities: { local_corpus: boolean; real_corpus: boolean; network_sources: string[];
    stages: Array<{ id: StageId; label: string }>; project_label: string; paper_asset_optimization?: boolean };
}
export interface CreateFlow {
  domain: string; source: FlowSource; technology_source: FlowSource; allow_network: boolean;
  max_sources?: number; technology_max_sources?: number; observations?: string; repository_url?: string; reading_repository_path?: string;
  human_reason?: string; allow_publication_lookup?: boolean; assess_rq_coverage?: boolean;
}
export type FlowAction = "select_problem" | "select_plan" | "ingest_execution" | "confirm_rqs" | "confirm_paper" | "retry" | "revise"
  | "optimize_paper_figure" | "optimize_paper_tables" | "insert_paper_figure";
const root = "/api/research/flows";
const sessionPath = (id: string) => `${root}/${encodeURIComponent(id)}`;
export const researchFlowApi = {
  executor: () => request<ExecutionConfiguration | null>(`${root}/settings/executor`, undefined, 10000),
  saveExecutor: (config: ExecutionConfiguration) => request<ExecutionConfiguration>(`${root}/settings/executor`,
    { method: "POST", body: JSON.stringify(config) }, 10000),
  pickExecutorPath: (field: "executable" | "entry" | "overlay" | "workspace_root") => request<{ path: string }>(
    `${root}/settings/executor/pick/${field}`, { method: "POST" }, 600000),
  list: () => request<FlowIndex>(root, undefined, 10000),
  get: (id: string) => request<ResearchSession>(sessionPath(id), undefined, 10000),
  create: (input: CreateFlow) => request<ResearchSession>(root, { method: "POST", body: JSON.stringify(input) }, 120000),
  act: (id: string, revision: number, action: FlowAction, payload: Record<string, unknown> = {}) =>
    request<ResearchSession>(`${sessionPath(id)}/actions`, { method: "POST", body: JSON.stringify({ action, expected_revision: revision, payload }) }, 120000),
  async download(id: string, artifact: FlowArtifact): Promise<void> {
    // Use the registered ID, never an arbitrary URL or filesystem path from generated content.
    const path = `${sessionPath(id)}/artifacts/${encodeURIComponent(artifact.id)}`;
    requireRuntime(path);
    const response = await fetch(runtimeUrl(path), { headers: authHeaders(), signal: AbortSignal.timeout(30000) });
    if (!response.ok) throw new Error(`${response.status} 产物下载失败`);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url; link.download = artifact.name; link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
};

export function artifactFor<K extends StageId>(session: ResearchSession, id: K): StageArtifacts[K] | null {
  return session.stages.find((stage) => stage.id === id)?.artifact as StageArtifacts[K] | null;
}
