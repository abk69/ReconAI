"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { useSignedInRole } from "@/components/auth/use-signed-in-role";
import { DocumentActions } from "@/components/documents/document-actions";
import { Lifecycle, buildLifecycle } from "@/components/documents/lifecycle";
import { FlowRail } from "@/components/ui/flow-rail";
import { RecordState } from "@/components/procurement/record-state";
import { loadAside, resourceError, useResource } from "@/components/procurement/use-resource";
import { DataTable } from "@/components/ui/data-table";
import { getLlmUnderstanding, getProcessingJob, getRawExtraction, getUnderstanding, requestAiExtraction, retryProcessingJob, understandDocument, type ProcessingJob } from "@/lib/api/documents";
import { isApiError } from "@/lib/api/errors";
import { getWorkerHealth } from "@/lib/api/health";
import { getDocument, getInvoice, getVendor, listExceptions, listGoodsReceipts, listInvoices, listPurchaseOrders, runReconciliation, type ReconciliationRun } from "@/lib/api/procurement";
import { listReviewTasks, requestReview } from "@/lib/api/workflow";
import { canProcessDocuments } from "@/lib/access";
import { invoiceStatusWords, relatedInvoiceSummary } from "@/lib/documents/next-action";
import { formatTimestamp } from "@/lib/labels";
import type {
  FieldDiff,
  FieldEvidence,
  LlmUnderstanding,
  UnderstandingResult,
  ValidationResult,
} from "@/types/documents";
import type { DocumentItem, ExceptionList, InvoiceListItem, Vendor } from "@/types/procurement";
import type { ReviewTask } from "@/types/workflow";

type Bundle = {
  document: DocumentItem;
  understanding: UnderstandingResult | null;
  understandingError: string | null;
  llm: LlmUnderstanding | null;
  llmError: string | null;
  review: ReviewTask | null;
  vendor: Vendor | null;
  exceptions: ExceptionList | null;
  purchaseOrderReady: boolean;
  goodsReceiptReady: boolean;
  invoiceReady: boolean;
  invoiceNumber: string | null;
  reconciliationStatus: string | null;
  relatedInvoices: InvoiceListItem[];
  relatedInvoiceSummary: string | null;
};

function isScalar(value: unknown): value is string | number | boolean | null {
  return value === null || ["string", "number", "boolean"].includes(typeof value);
}

function Section({
  title,
  kicker,
  tone,
  children,
}: {
  title: string;
  kicker?: string;
  tone?: "ai" | "authoritative";
  children: ReactNode;
}) {
  const toneClass =
    tone === "ai"
      ? "surface-ai rounded-md px-5 py-5"
      : tone === "authoritative"
        ? "surface-authoritative rounded-md px-5 py-5"
        : "border-t border-white/8 pt-8";
  return (
    <section className={toneClass}>
      {kicker ? <p className="text-xs font-medium tracking-wide text-ink-muted uppercase">{kicker}</p> : null}
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      <div className="mt-3 space-y-3 text-sm leading-6">{children}</div>
    </section>
  );
}

function RawBlock({ title, value }: { title: string; value: unknown }) {
  return (
    <details className="rounded-md border border-line bg-canvas">
      <summary className="cursor-pointer px-3 py-2 text-sm text-brand">{title}</summary>
      <pre className="max-h-80 overflow-auto p-3 text-xs text-ink">{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}

const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number",
  po_number: "Purchase order",
  grn_number: "Goods receipt",
  vendor_name: "Vendor",
  invoice_date: "Invoice date",
  order_date: "Order date",
  receipt_date: "Received",
  currency: "Currency",
  subtotal: "Subtotal",
  tax_amount: "Tax",
  total_amount: "Total",
};

function CandidateFields({ candidate, heading }: { candidate: Record<string, unknown> | null; heading: string }) {
  if (!candidate) {
    return <p>No candidate was stored.</p>;
  }
  const scalars = Object.entries(candidate).filter(
    ([key, value]) => key !== "lines" && key !== "evidence" && value !== null && value !== "" && isScalar(value),
  );
  const lines = Array.isArray(candidate.lines) ? candidate.lines.filter((line) => line && typeof line === "object") : [];
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-semibold text-ink">{heading}</h3>
      {scalars.length === 0 ? <p className="text-ink-muted">No scalar candidate fields were stored.</p> : (
        <dl className="grid gap-3 sm:grid-cols-2">
          {scalars.map(([key, value]) => (
            <div key={key}>
              <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">{FIELD_LABELS[key] ?? key}</dt>
              <dd className="mt-1 break-words">{value === null ? "null" : String(value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {lines.length > 0 ? (
        <div className="overflow-x-auto">
          <DataTable
            caption="Candidate lines"
            rowKey={(row) => `${String(row.line_number ?? "line")}-${String(row.description ?? "")}`}
            rows={lines as Record<string, unknown>[]}
            columns={[
              { key: "n", header: "Line", cell: (row) => String(row.line_number ?? "—") },
              { key: "item", header: "Item", cell: (row) => String(row.reference ?? "—") },
              { key: "d", header: "Description", cell: (row) => String(row.description ?? "—") },
              { key: "q", header: "Quantity", cell: (row) => String(row.quantity ?? "—") },
              { key: "p", header: "Unit price", cell: (row) => String(row.unit_price ?? "—") },
              { key: "t", header: "Tax rate", cell: (row) => String(row.tax_rate ?? "—") },
            ]}
          />
        </div>
      ) : null}
    </div>
  );
}

function EvidenceList({ items, empty }: { items: FieldEvidence[]; empty: string }) {
  if (items.length === 0) {
    return <p className="text-ink-muted">{empty}</p>;
  }
  return (
    <ul className="space-y-3">
      {items.map((item, index) => (
        <li key={`${item.field_name ?? "field"}-${index}`} className="rounded-md border border-line p-3">
          <p className="font-medium">{item.field_name ?? "Field"}</p>
          <p>Stored value: {item.value === undefined || item.value === null ? "unavailable" : String(item.value)}</p>
          <p>Page: {item.page === null || item.page === undefined ? "unavailable" : item.page}</p>
          <p>Source: {item.source_type ?? item.sheet ?? item.cell ?? "unavailable"}</p>
          {item.sheet ? <p>Sheet: {item.sheet}</p> : null}
          {item.cell ? <p>Cell: {item.cell}</p> : null}
          <p>Snippet: {item.source_text || item.snippet || "unavailable"}</p>
          {item.extraction_method ? <p>Method: {item.extraction_method}</p> : null}
          {item.confidence ? <p>Stored field confidence: {item.confidence}</p> : null}
          {item.reason ? <p>{item.reason}</p> : null}
        </li>
      ))}
    </ul>
  );
}

function ValidationBlock({ validation }: { validation: ValidationResult | null | undefined }) {
  const issues = validation?.issues ?? [];
  return (
    <div className="space-y-2">
      <p>Valid: {validation?.is_valid === undefined ? "unavailable" : validation.is_valid ? "yes" : "no"}</p>
      <p>Requires review: {validation?.requires_review === undefined ? "unavailable" : validation.requires_review ? "yes" : "no"}</p>
      {issues.length === 0 ? <p className="text-ink-muted">No validation issues were stored.</p> : (
        <ul className="space-y-2">
          {issues.map((issue, index) => (
            <li key={`${issue.code ?? "issue"}-${index}`}>
              {issue.severity === "error" ? "Issue" : issue.severity ?? "Issue"}: {issue.message ?? issue.code ?? "Stored validation issue"}
              {issue.field_name ? ` (${issue.field_name})` : ""}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function DiffTable({ title, rows }: { title: string; rows: FieldDiff[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      <div className="overflow-x-auto">
        <DataTable
          caption={title}
          rowKey={(row) => `${row.field_path ?? "field"}-${row.status ?? ""}-${String(row.m4_value ?? "")}`}
          rows={rows}
          columns={[
            { key: "field", header: "Field", cell: (row) => row.field_path ?? "—" },
            { key: "m4", header: "M4 candidate", cell: (row) => String(row.m4_value ?? "—") },
            { key: "m6", header: "AI-assisted candidate", cell: (row) => String(row.gemini_value ?? "—") },
            { key: "status", header: "Stored status", cell: (row) => row.status ?? "—" },
          ]}
        />
      </div>
    </div>
  );
}

function promotedHref(entityType: string, entityId: string): string | null {
  if (entityType === "INVOICE") return `/invoices/${entityId}`;
  if (entityType === "PO") return `/purchase-orders/${entityId}`;
  if (entityType === "GRN") return `/goods-receipts/${entityId}`;
  return null;
}

function RawExtraction({ documentId }: { documentId: string }) {
  const [state, setState] = useState<{ kind: "idle" | "loading" | "ready" | "error"; text: string; value?: unknown }>({
    kind: "idle",
    text: "",
  });

  return (
    <details
      className="rounded-md border border-line bg-canvas"
      onToggle={(event) => {
        if (!event.currentTarget.open || state.kind !== "idle") return;
        setState({ kind: "loading", text: "Loading stored raw extraction." });
        getRawExtraction(documentId)
          .then((payload) => setState({ kind: "ready", text: "", value: payload.raw_extraction }))
          .catch((error: unknown) => setState({ kind: "error", text: resourceError(error, "Raw extraction") }));
      }}
    >
      <summary className="cursor-pointer px-3 py-2 text-sm text-brand">Raw extraction</summary>
      {state.kind === "loading" ? <p className="px-3 pb-3 text-sm">Loading stored raw extraction.</p> : null}
      {state.kind === "error" ? <p className="px-3 pb-3 text-sm">{state.text}</p> : null}
      {state.kind === "ready" ? (
        <pre className="max-h-80 overflow-auto p-3 text-xs text-ink">{JSON.stringify(state.value, null, 2)}</pre>
      ) : null}
    </details>
  );
}

export function DocumentIntelligencePage({ id }: { id: string }) {
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const busyRef = useRef(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [run, setRun] = useState<ReconciliationRun | null>(null);
  const [job, setJob] = useState<ProcessingJob | null>(null);
  const [aiJob, setAiJob] = useState<ProcessingJob | null>(null);
  const [workerNote, setWorkerNote] = useState<string | null>(null);
  const signedIn = useSignedInRole();
  const allowExtraction = signedIn.ready && canProcessDocuments(signedIn.role);
  useEffect(() => {
    if (!job || !["queued", "running", "retry_scheduled"].includes(job.status)) {
      return;
    }
    const timer = window.setInterval(() => {
      void getProcessingJob(job.id)
        .then((next) => {
          setJob(next);
          if (next.status === "succeeded" || next.status === "failed" || next.status === "cancelled") {
            setRevision((value) => value + 1);
          }
        })
        .catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [job]);
  const aiJobId = aiJob?.id ?? null;
  const aiJobStatus = aiJob?.status ?? null;
  useEffect(() => {
    if (!aiJobId || !aiJobStatus || !["queued", "running", "retry_scheduled"].includes(aiJobStatus)) {
      return;
    }
    const timer = window.setInterval(() => {
      void getProcessingJob(aiJobId)
        .then((next) => {
          setAiJob(next);
          if (next.status === "succeeded" || next.status === "failed" || next.status === "cancelled") {
            setRevision((value) => value + 1);
          }
        })
        .catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [aiJobId, aiJobStatus]);
  useEffect(() => {
    if (!aiJobStatus || !["queued", "retry_scheduled"].includes(aiJobStatus)) {
      setWorkerNote(null);
      return;
    }
    const controller = new AbortController();
    void getWorkerHealth(controller.signal)
      .then(() => setWorkerNote(null))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (isApiError(error) && error.status === 503) {
          setWorkerNote(
            "The AI extraction job is stored, and no healthy worker is reporting. It stays queued until a worker runs it. This page does not call the model.",
          );
        }
      });
    return () => controller.abort();
  }, [aiJobId, aiJobStatus]);

  const state = useResource(
    `${id}:${revision}`,
    async (signal) => {
      const document = await getDocument(id, signal);
      const [understandingResult, llmResult, reviewsResult, vendorResult] = await Promise.all([
        loadAside(getUnderstanding(id, signal), "Deterministic extraction"),
        loadAside(getLlmUnderstanding(id, signal), "AI-assisted extraction"),
        loadAside(listReviewTasks({ document_id: id, limit: 5 }, signal), "Review tasks"),
        document.vendor_id
          ? loadAside(getVendor(document.vendor_id, signal), "Vendor")
          : Promise.resolve({ value: null, error: null }),
      ]);
      const understanding = understandingResult.value;
      const llm = llmResult.value;
      const linkedId = document.invoice_id
        ? { invoice_id: document.invoice_id }
        : document.purchase_order_id
          ? { purchase_order_id: document.purchase_order_id }
          : document.goods_receipt_id
            ? { goods_receipt_id: document.goods_receipt_id }
            : null;
      const exceptionsResult = linkedId
        ? await loadAside(listExceptions({ ...linkedId, limit: 10 }, signal), "Exceptions")
        : { value: null, error: null };
      const candidate = understanding?.candidate ?? null;
      const poNumber = typeof candidate?.po_number === "string" ? candidate.po_number.trim() : "";
      let purchaseOrderReady = Boolean(document.purchase_order_id);
      let goodsReceiptReady = Boolean(document.goods_receipt_id);
      let purchaseOrderId = document.purchase_order_id;
      if (poNumber) {
        const ordersResult = await loadAside(
          listPurchaseOrders({ q: poNumber, limit: 20 }, signal),
          "Purchase orders",
        );
        const match = ordersResult.value?.items.find((item) => item.po_number === poNumber);
        if (match) {
          purchaseOrderReady = true;
          purchaseOrderId = match.id;
        }
      }
      if (purchaseOrderId && !goodsReceiptReady) {
        const receiptsResult = await loadAside(
          listGoodsReceipts({ purchase_order_id: purchaseOrderId, limit: 1 }, signal),
          "Goods receipts",
        );
        const receipts = receiptsResult.value;
        goodsReceiptReady = Boolean(receipts && (receipts.total > 0 || receipts.items.length > 0));
      }
      let invoiceReady = Boolean(document.invoice_id);
      let invoiceNumber: string | null = null;
      let reconciliationStatus: string | null = null;
      let relatedInvoices: InvoiceListItem[] = [];
      const recordType = understanding?.detected_type || document.document_type;
      if (document.invoice_id) {
        const invoiceResult = await loadAside(getInvoice(document.invoice_id, signal), "Invoice");
        const invoice = invoiceResult.value;
        if (invoice) {
          invoiceReady = true;
          invoiceNumber = invoice.invoice_number;
          if (invoice.status === "MATCHED" || invoice.status === "EXCEPTION") {
            reconciliationStatus = invoice.status;
          }
        }
      } else if (purchaseOrderId && (recordType === "PO" || recordType === "GRN")) {
        const invoicesResult = await loadAside(
          listInvoices({ purchase_order_id: purchaseOrderId, limit: 50 }, signal),
          "Invoices",
        );
        relatedInvoices = [...(invoicesResult.value?.items ?? [])].sort((left, right) =>
          left.invoice_number.localeCompare(right.invoice_number),
        );
        invoiceReady = relatedInvoices.length > 0;
      }
      return {
        document,
        understanding,
        understandingError: understandingResult.error,
        llm,
        llmError: llmResult.error,
        review: reviewsResult.value?.items[0] ?? null,
        vendor: vendorResult.value,
        exceptions: exceptionsResult.value,
        purchaseOrderReady,
        goodsReceiptReady,
        invoiceReady,
        invoiceNumber,
        reconciliationStatus,
        relatedInvoices,
        relatedInvoiceSummary: relatedInvoiceSummary(relatedInvoices),
      } satisfies Bundle;
    },
    "Document",
  );

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <RecordState state={state} loadingTitle="Loading document" empty={null}>
        {(bundle) => {
          const { document, understanding, understandingError, llm, llmError, review, vendor, exceptions, purchaseOrderReady, goodsReceiptReady, invoiceReady, invoiceNumber, reconciliationStatus, relatedInvoices, relatedInvoiceSummary: invoiceSummary } = bundle;
          async function runAction(name: string, work: () => Promise<unknown>) {
            if (busyRef.current) return;
            busyRef.current = true;
            setBusy(name);
            setActionError(null);
            setRun(null);
            try {
              await work();
              setRevision((value) => value + 1);
            } catch (error) {
              const label =
                name === "understand"
                  ? "Understanding"
                  : name === "ai"
                    ? "AI extraction"
                    : name === "review"
                      ? "Review request"
                      : "Reconciliation";
              setActionError(resourceError(error, label));
            } finally {
              busyRef.current = false;
              setBusy(null);
            }
          }
          const exceptionHref = exceptions?.items[0] ? `/exceptions/${exceptions.items[0].id}` : null;
          const steps = buildLifecycle(document, understanding, review);
          const validationIssues =
            understanding?.outcome === "VALIDATION_FAILED" || understanding?.outcome === "REVIEW_REQUIRED"
              ? (understanding.validation?.issues ?? [])
              : [];
          const ambiguousIssues = validationIssues.filter((issue) => issue.code === "AMBIGUOUS_FIELD");
          const ambiguitySummary = ambiguousIssues
            .map((issue) => issue.message)
            .filter((message): message is string => Boolean(message))
            .join(" ");
          const promotedLink = review?.promoted_entity_id && review.promoted_entity_type
            ? promotedHref(review.promoted_entity_type, review.promoted_entity_id)
            : null;
          return (
            <>
              <div>
                <h1 className="mt-1 text-2xl font-semibold tracking-tight text-ink">{document.original_filename}</h1>
              </div>
              <DocumentActions
                document={document}
                understanding={understanding}
                review={review}
                busy={busy}
                error={actionError}
                run={run}
                purchaseOrderReady={purchaseOrderReady}
                goodsReceiptReady={goodsReceiptReady}
                invoiceReady={invoiceReady}
                invoiceNumber={invoiceNumber}
                reconciliationStatus={reconciliationStatus}
                relatedInvoiceSummary={invoiceSummary}
                ambiguitySummary={ambiguitySummary || null}
                exceptionHref={exceptionHref}
                allowExtraction={allowExtraction}
                onUnderstand={() =>
                  runAction("understand", async () => {
                    const queued = await understandDocument(document.id);
                    setJob(queued);
                  })
                }
                onRequestReview={() => runAction("review", () => requestReview(document.id))}
                onReconcile={() =>
                  runAction("reconcile", async () => {
                    const result = await runReconciliation({
                      invoice_id: document.invoice_id ?? undefined,
                    });
                    setRun(result);
                  })
                }
              />
              <section className="rounded-md border border-line bg-surface p-4" aria-labelledby="ai-extraction-heading">
                <h2 id="ai-extraction-heading" className="text-base font-semibold text-ink">AI extraction</h2>
                <p className="mt-2 text-sm leading-6 text-ink-muted">
                  This queues model assistance for the stored document. The result is a candidate, not an
                  invoice, purchase order, or goods receipt. Opening this page does not call the model
                  or promote extracted fields. Review and promotion stay on the review page.
                </p>
                <button
                  type="button"
                  className="mt-3 min-h-10 rounded-md bg-brand px-3 py-2 text-sm text-on-brand disabled:opacity-60"
                  disabled={
                    !allowExtraction ||
                    busy !== null ||
                    (aiJob !== null && ["queued", "running", "retry_scheduled"].includes(aiJob.status))
                  }
                  title={allowExtraction ? undefined : "This role cannot request AI extraction."}
                  onClick={() =>
                    runAction("ai", async () => {
                      setAiJob(await requestAiExtraction(document.id));
                    })
                  }
                >
                  {busy === "ai" ? "Requesting AI extraction." : "Request AI extraction"}
                </button>
                {aiJob ? (
                  <p className="mt-3 text-sm leading-6" role="status">
                    AI extraction is {aiJob.status.replaceAll("_", " ")}.
                    {aiJob.reused_existing ? " The backend reused the active job." : ""}
                    {aiJob.error_code ? ` ${aiJob.error_code}.` : ""}
                    {aiJob.error_message ? ` ${aiJob.error_message}` : ""}
                    {aiJob.status === "failed" ? (
                      <button
                        type="button"
                        className="ml-2 text-brand underline"
                        disabled={busy !== null}
                        onClick={() =>
                          runAction("ai", async () => {
                            setAiJob(await retryProcessingJob(aiJob.id));
                          })
                        }
                      >
                        Retry AI extraction
                      </button>
                    ) : null}
                  </p>
                ) : null}
                {workerNote ? <p className="mt-2 text-sm leading-6">{workerNote}</p> : null}
              </section>
              {job ? (
                <p className="text-sm leading-6" role="status">
                  Document processing is {job.status.replaceAll("_", " ")}.
                  {job.error_message ? ` ${job.error_message}` : ""}
                  {job.status === "failed" ? (
                    <button
                      type="button"
                      className="ml-2 text-brand underline"
                      onClick={() =>
                        runAction("understand", async () => {
                          setJob(await retryProcessingJob(job.id));
                        })
                      }
                    >
                      Retry
                    </button>
                  ) : null}
                </p>
              ) : null}

              {ambiguousIssues.length > 0 ? (
                <section className="space-y-2">
                  <h2 className="text-base font-semibold text-ink">Ambiguous fields require review</h2>
                  <ul className="space-y-2 text-sm leading-6">
                    {ambiguousIssues.map((issue, index) => (
                      <li key={`${issue.field_name ?? "field"}-${index}`}>{issue.message}</li>
                    ))}
                  </ul>
                </section>
              ) : null}
              {validationIssues.some((issue) => issue.code !== "AMBIGUOUS_FIELD") ? (
                <ul className="space-y-2 text-sm leading-6">
                  {validationIssues
                    .filter((issue) => issue.code !== "AMBIGUOUS_FIELD")
                    .map((issue, index) => (
                      <li key={`${issue.code ?? "issue"}-${index}`}>{issue.message ?? issue.code ?? "A required field failed its check."}</li>
                    ))}
                </ul>
              ) : null}
              {relatedInvoices.length > 0 ? (
                <ul className="space-y-2 text-sm leading-6">
                  {relatedInvoices.map((invoice) => (
                    <li key={invoice.id}>
                      <Link className="text-brand underline" href={`/invoices/${invoice.id}`}>
                        {invoice.invoice_number}
                      </Link>
                      {" — "}
                      {invoiceStatusWords(invoice.status)}
                    </li>
                  ))}
                </ul>
              ) : null}

              {understanding?.candidate ? (
                <CandidateFields candidate={understanding.candidate} heading="Extracted fields" />
              ) : null}

              <details className="border-t border-white/8 pt-6">
                <summary className="cursor-pointer text-sm text-brand">Details</summary>
                <div className="mt-6 space-y-8">
              <FlowRail
                label="Stored document stages"
                steps={[
                  { id: "intake", label: "Intake", stored: true },
                  { id: "extraction", label: "Extraction", stored: understanding !== null },
                  { id: "review", label: "Human review", stored: review !== null },
                  { id: "ai", label: "AI assistance", stored: llm !== null },
                  {
                    id: "record",
                    label: "Authoritative record",
                    stored: Boolean(review?.promoted_entity_id),
                  },
                ]}
              />
              <Lifecycle steps={steps} />

              <Section title="Original document" kicker="1">
                <dl className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">Filename</dt>
                    <dd className="mt-1 break-words">{document.original_filename}</dd>
                  </div>
                  <div>
                    <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">MIME type</dt>
                    <dd className="mt-1">{document.mime_type}</dd>
                  </div>
                  <div>
                    <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">Extension</dt>
                    <dd className="mt-1">{document.file_extension}</dd>
                  </div>
                  <div>
                    <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">Size</dt>
                    <dd className="mt-1">{document.file_size} bytes</dd>
                  </div>
                  <div className="sm:col-span-2">
                    <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">SHA-256</dt>
                    <dd className="mt-1 break-all">{document.sha256}</dd>
                  </div>
                </dl>
                <p className="text-ink-muted">A stored file is associated with this document. Preview is not available from this page.</p>
              </Section>

              <Section title="Extraction candidate" kicker="2">
                {understandingError ? <p role="alert">{understandingError}</p> : null}
                {understanding ? (
                  <>
                    <p>Extraction outcome: {understanding.outcome}</p>
                    <p>Extractor version: {understanding.extractor_version}</p>
                    {understanding.message ? <p>{understanding.message}</p> : null}
                    <CandidateFields candidate={understanding.candidate} heading="Deterministic extraction candidate" />
                    <RawBlock title="Raw candidate" value={understanding.candidate} />
                    {understanding.has_raw_extraction ? <RawExtraction documentId={document.id} /> : <p>No raw extraction was stored.</p>}
                  </>
                ) : understandingError ? null : (
                  <p>No extraction result is stored for this document.</p>
                )}
              </Section>

              <Section title="Validation" kicker="3">
                <p className="text-ink-muted">Validation findings are the stored deterministic results. This page does not add rules.</p>
                {understanding ? <ValidationBlock validation={understanding.validation} /> : <p>No validation result is stored.</p>}
                {understanding ? <RawBlock title="Validation payload" value={understanding.validation} /> : null}
              </Section>

              <Section title="Provenance" kicker="Evidence">
                <EvidenceList
                  items={understanding?.evidence ?? []}
                  empty={understanding ? "No field evidence was stored." : "Provenance is unavailable because no extraction result is stored."}
                />
                {understanding ? <RawBlock title="Evidence payload" value={understanding.evidence} /> : null}
              </Section>

              <Section title="Human review" kicker="4">
                {review ? (
                  <>
                    <p>Stored review status: {review.status}</p>
                    <p>Reviewer: {review.assigned_to ?? "No reviewer is stored."}</p>
                    <p>Created {formatTimestamp(review.created_at)}</p>
                    {review.reason ? <p>Reason: {review.reason}</p> : null}
                    {review.decisions.length === 0 ? <p>No decisions are stored.</p> : (
                      <div className="overflow-x-auto">
                        <DataTable
                          caption="Review decisions"
                          rowKey={(row) => row.id}
                          rows={review.decisions}
                          columns={[
                            { key: "action", header: "Action", cell: (row) => row.action },
                            { key: "reviewer", header: "Reviewer", cell: (row) => row.reviewer ?? "—" },
                            { key: "when", header: "Time", cell: (row) => formatTimestamp(row.created_at) },
                            { key: "reason", header: "Reason", cell: (row) => row.reason ?? "—" },
                          ]}
                        />
                      </div>
                    )}
                    <Link className="text-brand underline" href={`/review/${review.id}`}>Open review</Link>
                  </>
                ) : (
                  <p>No review task exists for this document.</p>
                )}
              </Section>

              <Section title="Promoted authoritative record" kicker="Authoritative record" tone="authoritative">
                {review?.promoted_entity_id ? (
                  <>
                    <p>
                      Promoted {review.promoted_entity_type ?? "record"}
                      {review.promoted_at ? ` at ${formatTimestamp(review.promoted_at)}` : ""}.
                    </p>
                    {promotedLink ? (
                      <Link className="text-brand underline" href={promotedLink}>
                        Open promoted {review.promoted_entity_type} record
                      </Link>
                    ) : (
                      <p>Stored promotion id {review.promoted_entity_id}. No workspace route matches this entity type.</p>
                    )}
                  </>
                ) : (
                  <p>No promotion is stored yet. The extraction candidate remains untrusted.</p>
                )}
              </Section>

              <Section title="Gemini-assisted extraction" kicker="AI-assisted" tone="ai">
                {llmError ? <p role="alert">{llmError}</p> : null}
                {llm ? (
                  <>
                    <p>This stored result is AI-assisted extraction. It is not authoritative procurement data.</p>
                    <p>Provider: {llm.provider}</p>
                    <p>Model: {llm.model}</p>
                    <p>Prompt version: {llm.prompt_version}</p>
                    <p>Invocation status: {llm.invocation_status}</p>
                    <p>
                      Application quality: {llm.application_quality ?? "No application quality value was stored."} This is the stored quality label, not a calibrated confidence score.
                    </p>
                    {llm.quality_reasons.length > 0 ? (
                      <ul className="list-disc pl-5">
                        {llm.quality_reasons.map((reason, index) => (
                          <li key={`${reason}-${index}`}>{reason}</li>
                        ))}
                      </ul>
                    ) : <p>No quality reasons were stored.</p>}
                    {llm.gate_reasons.length > 0 ? (
                      <div>
                        <h3 className="font-semibold">Quality gate reasons</h3>
                        <ul className="list-disc pl-5">
                          {llm.gate_reasons.map((reason, index) => (
                            <li key={`${reason}-${index}`}>{reason}</li>
                          ))}
                        </ul>
                      </div>
                    ) : <p>No quality-gate reasons were stored.</p>}
                    {llm.message ? <p>{llm.message}</p> : null}
                    {llm.error_code ? (
                      <p>
                        Stored error: {llm.error_code}
                        {llm.error_message && llm.error_message !== llm.error_code
                          ? `. ${llm.error_message}`
                          : ""}
                      </p>
                    ) : null}
                    <p>Stored {formatTimestamp(llm.created_at)}</p>
                    {llm.usage ? (
                      <p>
                        Usage tokens: input {llm.usage.input_tokens ?? "unavailable"}, output {llm.usage.output_tokens ?? "unavailable"}, total {llm.usage.total_tokens ?? "unavailable"}.
                      </p>
                    ) : <p>No usage figures were stored.</p>}
                    <p>
                      The fields below are a model candidate. They are not authoritative financial data until a person reviews and promotes them.
                    </p>
                    <CandidateFields candidate={llm.candidate} heading="AI-assisted extraction candidate" />
                    <h3 className="font-semibold">Deterministic extraction vs AI-assisted extraction</h3>
                    {llm.comparison ? (
                      <>
                        <p>Stored comparison only. Disagreement is shown as stored. Neither candidate is marked correct here.</p>
                        {(llm.comparison.agreements ?? []).length > 0 ? (
                          <p>Stored agreements: {llm.comparison.agreements?.join(", ")}</p>
                        ) : <p>No stored agreements.</p>}
                        <DiffTable title="Stored disagreements" rows={llm.comparison.disagreements ?? []} />
                        <DiffTable title="Stored M4-only fields" rows={llm.comparison.m4_only ?? []} />
                        <DiffTable title="Stored AI-only fields" rows={llm.comparison.gemini_only ?? []} />
                        {(llm.comparison.missing ?? []).length > 0 ? <p>Stored missing fields: {llm.comparison.missing?.join(", ")}</p> : null}
                        <RawBlock title="Comparison payload" value={llm.comparison} />
                      </>
                    ) : <p>No comparison was stored.</p>}
                    {llm.evidence_check ? (
                      <p>
                        Evidence check grounded: {llm.evidence_check.is_grounded === undefined ? "unavailable" : llm.evidence_check.is_grounded ? "yes" : "no"}.
                        {(llm.evidence_check.unsupported_fields ?? []).length > 0
                          ? ` Unsupported fields: ${llm.evidence_check.unsupported_fields?.join(", ")}.`
                          : ""}
                      </p>
                    ) : null}
                    <EvidenceList items={llm.evidence ?? []} empty="No AI evidence was stored." />
                    <RawBlock title="AI candidate" value={llm.candidate} />
                  </>
                ) : llmError ? null : (
                  <p>No Gemini-assisted extraction is stored for this document.</p>
                )}
              </Section>

              <Section title="Linked records">
                <ul className="space-y-2">
                  <li>{vendor ? `Vendor ${vendor.name}` : document.vendor_id ? "Vendor id is stored. The vendor record was not found." : "No vendor linked"}</li>
                  <li>{document.purchase_order_id ? <Link className="text-brand underline" href={`/purchase-orders/${document.purchase_order_id}`}>Purchase order</Link> : "No purchase order linked"}</li>
                  <li>{document.goods_receipt_id ? <Link className="text-brand underline" href={`/goods-receipts/${document.goods_receipt_id}`}>Goods receipt</Link> : "No goods receipt linked"}</li>
                  <li>{document.invoice_id ? <Link className="text-brand underline" href={`/invoices/${document.invoice_id}`}>Invoice</Link> : "No invoice linked"}</li>
                  <li>{review ? <Link className="text-brand underline" href={`/review/${review.id}`}>Review task</Link> : "No review task linked"}</li>
                </ul>
                {exceptions && exceptions.items.length > 0 ? (
                  <ul className="space-y-1">
                    {exceptions.items.map((item) => (
                      <li key={item.id}>
                        <Link className="text-brand underline" href={`/reconciliation/${item.id}`}>{item.exception_type}</Link>
                        <span className="text-ink-muted"> · {item.status}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>No reconciliation exceptions reference the linked procurement record.</p>
                )}
              </Section>
                </div>
              </details>
            </>
          );
        }}
      </RecordState>
    </div>
  );
}
