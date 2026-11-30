"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  ActivityPanel,
  DocumentsPanel,
  ExceptionsPanel,
  ExecutiveAnalytics,
  KpiRow,
  ReconciliationPanel,
  ReviewPanel,
  RiskPanel,
} from "@/components/dashboard/panels";
import { ErrorState, LoadingState } from "@/components/ui/state";
import { resourceError } from "@/components/procurement/use-resource";
import { getDashboardSummary } from "@/lib/api/dashboard";
import { formatTimestamp } from "@/lib/labels";
import type { DashboardSummary } from "@/types/dashboard";

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; summary: DashboardSummary; refreshedAt: string }
  | { kind: "error"; message: string; summary: DashboardSummary | null };

export function DashboardScreen() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [refreshing, setRefreshing] = useState(false);
  const requestRef = useRef<AbortController | null>(null);

  const load = useCallback((replace: boolean) => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    if (!replace) {
      setRefreshing(true);
    }
    getDashboardSummary(controller.signal)
      .then((summary) => {
        if (controller.signal.aborted) {
          return;
        }
        setState({ kind: "ready", summary, refreshedAt: new Date().toISOString() });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setState((current) => ({
          kind: "error",
          message: resourceError(error, "Dashboard"),
          summary:
            current.kind === "ready"
              ? current.summary
              : current.kind === "error"
                ? current.summary
                : null,
        }));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setRefreshing(false);
        }
      });
  }, []);

  useEffect(() => {
    load(true);
    return () => requestRef.current?.abort();
  }, [load]);

  const summary = state.kind === "ready" ? state.summary : state.kind === "error" ? state.summary : null;

  return (
    <div className="mx-auto max-w-6xl space-y-12">
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="max-w-3xl">
          <p className="text-[11px] font-medium tracking-[0.2em] text-ink-faint uppercase">ReconAI</p>
          <h1 className="mt-3 text-4xl font-semibold tracking-tight text-ink sm:text-5xl">
            Every stored procurement signal, in one workspace.
          </h1>
          <p className="mt-4 max-w-2xl text-base leading-7 text-ink-muted">
            Documents, reconciliation exceptions, policy evidence, and risk signals from persisted
            records. Counts, match rate, and currency totals come from the API. This page does not
            calculate financial totals.
          </p>
          {state.kind === "ready" ? (
            <p className="mt-2 text-xs text-ink-muted">
              Last refreshed {formatTimestamp(state.refreshedAt)}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          className="min-h-10 rounded-lg border border-line bg-elevated px-3 py-2 text-sm font-medium text-ink transition-colors duration-150 hover:bg-hover disabled:opacity-60"
          disabled={state.kind === "loading" || refreshing}
          onClick={() => load(false)}
        >
          {refreshing ? "Refreshing" : "Refresh"}
        </button>
      </div>

      {state.kind === "loading" ? (
        <LoadingState
          title="Loading dashboard"
          description="Reading stored procurement counts."
        />
      ) : null}

      {state.kind === "error" ? (
        <ErrorState title="Dashboard data unavailable" description={state.message} />
      ) : null}

      {summary ? (
        <>
          <KpiRow summary={summary} />
          <ExecutiveAnalytics summary={summary} />
          <div>
            <ExceptionsPanel summary={summary} />
            <div className="mt-10 grid gap-x-16 lg:grid-cols-2">
              <ReconciliationPanel summary={summary} />
              <RiskPanel summary={summary} />
              <DocumentsPanel summary={summary} />
            </div>
          </div>
          <ReviewPanel summary={summary} />
          <ActivityPanel summary={summary} />
        </>
      ) : null}
    </div>
  );
}
