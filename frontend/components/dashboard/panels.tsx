import type { ReactNode } from "react";
import Link from "next/link";
import { AlertTriangle, ClipboardCheck, FileText, Shield } from "lucide-react";

import { CountBars } from "@/components/dashboard/count-bars";
import { EmptyState } from "@/components/ui/state";
import { EnumBadge } from "@/components/ui/enum-badge";
import { RiskBandBadge } from "@/components/ui/status-badge";
import { formatTimestamp, readableLabel } from "@/lib/labels";
import type { DashboardSummary } from "@/types/dashboard";
import type { RiskBand } from "@/types/domain";

function isRiskBand(value: string): value is RiskBand {
  return value === "LOW" || value === "MEDIUM" || value === "HIGH" || value === "CRITICAL";
}

function Panel({
  id,
  title,
  note,
  children,
}: {
  id: string;
  title: string;
  note?: string;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="reveal border-t border-white/8 pt-8">
      <h2 id={id} className="text-sm font-medium tracking-[0.16em] text-ink-faint uppercase">
        {title}
      </h2>
      {note ? <p className="mt-2 max-w-3xl text-sm leading-6 text-ink-muted">{note}</p> : null}
      <div className="mt-5">{children}</div>
    </section>
  );
}

function formatKpi(value: number | string): string {
  if (typeof value === "number") {
    return String(value).padStart(2, "0");
  }
  return value;
}

export function KpiRow({ summary }: { summary: DashboardSummary }) {
  const population = summary.invoice_population;
  const matchRate = population.match_rate == null ? "—" : `${population.match_rate}%`;
  const cards = [
    {
      label: "Match rate",
      value: matchRate,
      detail: "Matched invoices divided by matched plus exception. Received invoices are excluded.",
      icon: FileText,
    },
    {
      label: "Open exceptions",
      value: summary.open_exception_count,
      detail: "Reconciliation exceptions with status OPEN",
      icon: AlertTriangle,
    },
    {
      label: "Received invoices",
      value: population.received_count,
      detail: "Authoritative invoices that have not been reconciled",
      icon: Shield,
    },
    {
      label: "Pending review",
      value: summary.pending_review_count,
      detail: "Review tasks with status PENDING",
      icon: ClipboardCheck,
    },
  ];

  const [primary, ...rest] = cards;
  const PrimaryIcon = primary.icon;
  return (
    <div className="reveal grid gap-10 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-end">
      <div>
        <p className="flex items-center gap-2 text-[11px] font-medium tracking-[0.16em] text-ink-faint uppercase">
          <PrimaryIcon aria-hidden="true" size={14} className="text-brand" />
          {primary.label}
        </p>
        <p className="mt-3 text-7xl font-semibold tracking-tight tabular-nums text-ink">
          {formatKpi(primary.value)}
        </p>
        <p className="mt-2 max-w-sm text-sm leading-6 text-ink-muted">{primary.detail}</p>
      </div>
      <ul className="divide-y divide-white/8">
        {rest.map((card) => (
          <li key={card.label} className="flex items-baseline justify-between gap-4 py-3">
            <span className="text-[11px] font-medium tracking-[0.14em] text-ink-faint uppercase">{card.label}</span>
            <span className="text-2xl font-semibold tabular-nums text-ink">{formatKpi(card.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ReconciliationPanel({ summary }: { summary: DashboardSummary }) {
  return (
    <Panel id="reconciliation-heading" title="Reconciliation overview" note={summary.reconciliation_note}>
      <p className="mb-3 text-sm text-ink">
        Open {summary.open_exception_count}
        <span className="mx-2 text-ink-muted">·</span>
        In review {summary.in_review_exception_count}
      </p>
      <CountBars
        counts={summary.reconciliation_exceptions}
        emptyLabel="No reconciliation exceptions have been recorded."
      />
    </Panel>
  );
}

export function ExceptionsPanel({ summary }: { summary: DashboardSummary }) {
  return (
    <Panel
      id="exceptions-heading"
      title="Open exceptions"
      note="OPEN and IN_REVIEW exceptions, newest first."
    >
      {summary.open_exceptions.length === 0 ? (
        <EmptyState
          title="No open exceptions"
          description="No reconciliation exceptions have been recorded with status OPEN or IN_REVIEW."
        />
      ) : (
        <ul>
          {summary.open_exceptions.map((item) => (
            <li key={item.id} className="border-b border-white/8 py-5">
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <Link className="text-base font-medium text-ink" href={`/exceptions/${item.id}`}>
                  {readableLabel(item.exception_type)}
                </Link>
                <EnumBadge value={item.severity} kind="severity" />
              </div>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-ink-muted">{item.message}</p>
              <p className="mt-2 text-xs text-ink-muted">
                <EnumBadge value={item.status} kind="status" />
                <span className="ml-2">
                  {item.invoice_number ? `Invoice ${item.invoice_number}` : "No invoice reference"}
                  {item.po_number ? ` · PO ${item.po_number}` : ""}
                  {item.grn_number ? ` · GRN ${item.grn_number}` : ""}
                  {" · "}
                  {formatTimestamp(item.created_at)}
                </span>
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function RiskPanel({ summary }: { summary: DashboardSummary }) {
  return (
    <Panel id="risk-heading" title="Risk intelligence" note={summary.risk_note}>
      <h3 className="text-sm font-medium text-ink">Latest risk profiles by band</h3>
      <div className="mt-2">
        <CountBars
          counts={summary.risk_profiles}
          emptyLabel="No risk profiles have been persisted."
        />
      </div>
      <h3 className="mt-5 text-sm font-medium text-ink">Anomaly signals by severity</h3>
      <p className="mt-1 text-xs text-ink-muted">
        Persisted anomaly signals. These are not risk scores and not fraud determinations.
      </p>
      <div className="mt-2">
        <CountBars
          counts={summary.anomaly_signals}
          emptyLabel="No anomaly signals have been recorded."
        />
      </div>
      {summary.latest_risk_profiles.length === 0 ? null : (
        <ul className="mt-5 divide-y divide-line">
          {summary.latest_risk_profiles.map((profile) => (
            <li key={profile.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <div>
                <p className="text-sm text-ink">
                  {readableLabel(profile.entity_type)} · score {profile.score}
                </p>
                <p className="text-xs text-ink-muted">
                  as of {profile.as_of} · {profile.signal_count}{" "}
                  {profile.signal_count === 1 ? "signal" : "signals"} · {profile.score_version}
                </p>
              </div>
              {isRiskBand(profile.risk_band) ? <RiskBandBadge band={profile.risk_band} /> : profile.risk_band}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function DocumentsPanel({ summary }: { summary: DashboardSummary }) {
  return (
    <Panel id="documents-heading" title="Document processing" note={summary.document_note}>
      <CountBars
        counts={summary.documents}
        emptyLabel="No documents have been recorded."
      />
    </Panel>
  );
}

function secondsLabel(value: string | null, sampleCount: number): string {
  if (value == null || sampleCount === 0) {
    return "Not calculated";
  }
  return `${value} seconds · ${sampleCount} ${sampleCount === 1 ? "job" : "jobs"}`;
}

export function ReviewPanel({ summary }: { summary: DashboardSummary }) {
  const age = summary.review_age;
  return (
    <Panel id="review-heading" title="Human review" note={summary.review_note}>
      <p className="mb-3 text-sm text-ink">
        Open review tasks {age.open_count}
        <span className="mx-2 text-ink-muted">·</span>
        0–2 days {age.days_0_to_2}
        <span className="mx-2 text-ink-muted">·</span>
        3–7 days {age.days_3_to_7}
        <span className="mx-2 text-ink-muted">·</span>
        8+ days {age.days_8_plus}
      </p>
      <CountBars
        counts={summary.review_tasks}
        emptyLabel="No review tasks have been recorded."
      />
      {summary.pending_reviews.length === 0 ? null : (
        <ul className="mt-4 divide-y divide-line">
          {summary.pending_reviews.map((task) => (
            <li key={task.id} className="py-3">
              <div className="flex flex-wrap items-center gap-2">
                <EnumBadge value={task.status} kind="status" />
                <EnumBadge value={task.priority} kind="severity" />
              </div>
              <p className="mt-2 text-sm text-ink">{task.document_filename}</p>
              <p className="mt-1 text-xs text-ink-muted">
                {task.reason ?? "No reason recorded"} · {formatTimestamp(task.created_at)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function ActivityPanel({ summary }: { summary: DashboardSummary }) {
  return (
    <Panel
      id="activity-heading"
      title="Recent activity"
      note="Newest persisted workflow records. This is not a complete audit log."
    >
      {summary.recent_activity.length === 0 ? (
        <EmptyState
          title="No activity recorded"
          description="Activity appears when documents, exceptions, reviews, anomaly signals, risk profiles, or resolution audit events are stored."
        />
      ) : (
        <ul className="divide-y divide-line">
          {summary.recent_activity.map((item) => (
            <li key={`${item.kind}-${item.record_id}`} className="py-3 first:pt-0">
              <p className="text-xs font-medium tracking-wide text-ink-muted uppercase">
                {readableLabel(item.kind)}
              </p>
              <p className="mt-1 text-sm text-ink">{item.title}</p>
              <p className="mt-1 text-sm text-ink-muted">{item.detail}</p>
              <p className="mt-1 text-xs text-ink-muted">{formatTimestamp(item.occurred_at)}</p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function ExecutiveAnalytics({ summary }: { summary: DashboardSummary }) {
  const population = summary.invoice_population;
  const latency = summary.job_latency;
  return (
    <>
      <Panel id="invoice-population-heading" title="Authoritative invoices" note={summary.reconciliation_note}>
        <p className="text-sm text-ink">
          Matched {population.matched_count}
          <span className="mx-2 text-ink-muted">·</span>
          Exception {population.exception_count}
          <span className="mx-2 text-ink-muted">·</span>
          Received {population.received_count}
        </p>
        <p className="mt-2 text-sm text-ink-muted">
          {population.match_rate == null
            ? "Match rate is not calculated. No invoice is matched or in exception."
            : `Match rate ${population.match_rate}%.`}
        </p>
        <div className="mt-4">
          <CountBars counts={summary.invoices} emptyLabel="No authoritative invoices have been recorded." />
        </div>
      </Panel>
      <Panel id="monthly-totals-heading" title="Invoice totals by month" note={summary.monthly_total_note}>
        {summary.monthly_invoice_totals.length === 0 ? (
          <EmptyState
            title="No invoice totals in this window"
            description="Authoritative invoices with a stored date and currency in the trailing 12 months will appear here."
          />
        ) : (
          <ul>
            {summary.monthly_invoice_totals.map((row) => (
              <li
                key={`${row.month}-${row.currency}`}
                className="flex flex-wrap justify-between gap-3 border-b border-white/8 py-3 text-sm"
              >
                <span className="text-ink">
                  {row.month} · {row.currency}
                </span>
                <span className="tabular-nums text-ink">
                  {row.total_amount} · {row.invoice_count}{" "}
                  {row.invoice_count === 1 ? "invoice" : "invoices"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel id="exception-breakdown-heading" title="Exceptions by type" note={summary.impact_note}>
        {summary.exception_breakdown.length === 0 ? (
          <EmptyState
            title="No exceptions recorded"
            description="Exception categories appear after reconciliation stores them."
          />
        ) : (
          <ul>
            {summary.exception_breakdown.map((row) => (
              <li key={`${row.exception_type}-${row.severity}`} className="border-b border-white/8 py-3 text-sm">
                <span className="text-ink">{readableLabel(row.exception_type)}</span>
                <span className="ml-2">
                  <EnumBadge value={row.severity} kind="severity" />
                </span>
                <p className="mt-1 text-ink-muted">
                  Open {row.open_count}
                  <span className="mx-2">·</span>
                  Resolved {row.resolved_count}
                </p>
              </li>
            ))}
          </ul>
        )}
        {summary.open_exception_impact.length === 0 ? (
          <p className="mt-4 text-sm text-ink-muted">
            No calculated financial impact is stored for open exceptions.
          </p>
        ) : (
          <ul className="mt-4">
            {summary.open_exception_impact.map((row) => (
              <li key={row.currency} className="text-sm text-ink">
                {row.amount} {row.currency}
                <span className="ml-2 text-ink-muted">
                  across {row.exception_count} open {row.exception_count === 1 ? "exception" : "exceptions"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel id="jobs-heading" title="Processing jobs" note={summary.job_latency_note}>
        <CountBars counts={summary.processing_jobs} emptyLabel="No processing jobs have been recorded." />
        <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs uppercase text-ink-muted">Queue wait</dt>
            <dd className="mt-1 text-ink">
              {secondsLabel(latency.median_queue_wait_seconds, latency.queue_wait_sample_count)}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase text-ink-muted">Processing</dt>
            <dd className="mt-1 text-ink">
              {secondsLabel(latency.median_processing_seconds, latency.processing_sample_count)}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase text-ink-muted">End to end</dt>
            <dd className="mt-1 text-ink">
              {secondsLabel(latency.median_end_to_end_seconds, latency.end_to_end_sample_count)}
            </dd>
          </div>
        </dl>
      </Panel>
      <Panel id="resolution-heading" title="Resolution and policy" note={summary.policy_note}>
        <h3 className="text-sm font-medium text-ink">Resolution plans</h3>
        <div className="mt-2">
          <CountBars counts={summary.resolution_plans} emptyLabel="No resolution plans have been stored." />
        </div>
        <h3 className="mt-5 text-sm font-medium text-ink">Action executions</h3>
        <div className="mt-2">
          <CountBars counts={summary.action_executions} emptyLabel="No action executions have been stored." />
        </div>
        <h3 className="mt-5 text-sm font-medium text-ink">Policy explanations</h3>
        <div className="mt-2">
          <CountBars
            counts={summary.policy_explanations}
            emptyLabel="No policy explanations have been stored."
          />
        </div>
      </Panel>
    </>
  );
}
