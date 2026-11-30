/** GET /dashboard/summary. Field names match the backend response. */

export type CountMap = {
  total: number;
  counts: Record<string, number>;
};

export type DashboardExceptionItem = {
  id: string;
  exception_type: string;
  severity: string;
  status: string;
  message: string;
  invoice_number: string | null;
  po_number: string | null;
  grn_number: string | null;
  created_at: string;
};

export type DashboardRiskProfileItem = {
  id: string;
  entity_type: string;
  entity_id: string;
  score: number;
  risk_band: string;
  score_version: string;
  as_of: string;
  signal_count: number;
  calculated_at: string;
};

export type DashboardReviewItem = {
  id: string;
  status: string;
  priority: string;
  reason: string | null;
  document_filename: string;
  created_at: string;
};

export type DashboardActivityItem = {
  kind: string;
  record_id: string;
  occurred_at: string;
  title: string;
  detail: string;
};

export type InvoicePopulation = {
  matched_count: number;
  exception_count: number;
  received_count: number;
  match_rate: string | null;
};

export type CurrencyMonthTotal = {
  currency: string;
  month: string;
  invoice_count: number;
  total_amount: string;
};

export type ExceptionBreakdownItem = {
  exception_type: string;
  severity: string;
  open_count: number;
  resolved_count: number;
};

export type ReviewAgeBuckets = {
  open_count: number;
  days_0_to_2: number;
  days_3_to_7: number;
  days_8_plus: number;
  excluded_count: number;
};

export type ImpactByCurrency = {
  currency: string;
  amount: string;
  exception_count: number;
};

export type JobLatency = {
  median_queue_wait_seconds: string | null;
  median_processing_seconds: string | null;
  median_end_to_end_seconds: string | null;
  queue_wait_sample_count: number;
  processing_sample_count: number;
  end_to_end_sample_count: number;
};

export type DashboardSummary = {
  as_of: string;
  documents: CountMap;
  invoices: CountMap;
  invoice_population: InvoicePopulation;
  monthly_invoice_totals: CurrencyMonthTotal[];
  exception_breakdown: ExceptionBreakdownItem[];
  open_exception_impact: ImpactByCurrency[];
  review_age: ReviewAgeBuckets;
  processing_jobs: CountMap;
  job_latency: JobLatency;
  resolution_plans: CountMap;
  action_executions: CountMap;
  policy_explanations: CountMap;
  reconciliation_exceptions: CountMap;
  exception_severity: CountMap;
  open_exception_count: number;
  in_review_exception_count: number;
  open_exceptions: DashboardExceptionItem[];
  anomaly_signals: CountMap;
  risk_profiles: CountMap;
  high_or_critical_risk_count: number;
  latest_risk_profiles: DashboardRiskProfileItem[];
  review_tasks: CountMap;
  pending_review_count: number;
  pending_reviews: DashboardReviewItem[];
  recent_activity: DashboardActivityItem[];
  monthly_total_note: string;
  impact_note: string;
  job_latency_note: string;
  policy_note: string;
  reconciliation_note: string;
  risk_note: string;
  review_note: string;
  document_note: string;
};
