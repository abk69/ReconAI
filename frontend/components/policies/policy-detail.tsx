"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { RecordState } from "@/components/procurement/record-state";
import { resourceError, useResource } from "@/components/procurement/use-resource";
import { DataTable } from "@/components/ui/data-table";
import { EnumBadge } from "@/components/ui/enum-badge";
import { createPolicyVersion, getPolicy, listPolicyVersions } from "@/lib/api/policies";
import { formatTimestamp } from "@/lib/labels";

export function PolicyDetailPage({ id }: { id: string }) {
  const router = useRouter();
  const [generation, setGeneration] = useState(0);
  const [label, setLabel] = useState("");
  const [title, setTitle] = useState("");
  const [versionStatus, setVersionStatus] = useState<"DRAFT" | "ACTIVE" | "RETIRED">("DRAFT");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const state = useResource(
    `${id}:${generation}`,
    async (signal) => {
      const [policy, versions] = await Promise.all([
        getPolicy(id, signal),
        listPolicyVersions(id, signal),
      ]);
      return { policy, versions };
    },
    "Policy",
  );

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <RecordState state={state} loadingTitle="Loading policy" empty={null}>
        {({ policy, versions }) => (
          <>
            <div>
              <p className="text-xs font-medium tracking-wide text-ink-muted uppercase">Policy document</p>
              <h1 className="mt-1 text-2xl font-semibold text-ink">{policy.name}</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-ink-muted">
                {policy.description || "No description is stored."} Versions stay separate. This page
                does not merge them into one document. A version is created explicitly. There is no
                later status-change route, so the lifecycle state is chosen here.
              </p>
            </div>
            <form
              className="space-y-3 rounded-md border border-line bg-surface p-4"
              onSubmit={(event) => {
                event.preventDefault();
                if (busy) return;
                setBusy(true);
                setFormError(null);
                void createPolicyVersion(id, {
                  version_label: label.trim(),
                  title: title.trim() || undefined,
                  status: versionStatus,
                  effective_from: effectiveFrom,
                  source_content: "Pending ingestion.",
                })
                  .then((created) => {
                    setGeneration((value) => value + 1);
                    router.push(`/policies/${id}/versions/${created.id}`);
                  })
                  .catch((error: unknown) => setFormError(resourceError(error, "Policy version")))
                  .finally(() => setBusy(false));
              }}
            >
              <h2 className="text-base font-semibold text-ink">Create a version</h2>
              <p className="text-sm leading-6 text-ink-muted">
                The placeholder fingerprint is replaced when the first Markdown or PDF upload is
                ingested and the version has no chunks yet.
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  Version label
                  <input
                    required
                    className="min-h-10 rounded-md border border-line bg-canvas px-2 py-2 text-sm text-ink"
                    value={label}
                    onChange={(event) => setLabel(event.target.value)}
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  Title
                  <input
                    className="min-h-10 rounded-md border border-line bg-canvas px-2 py-2 text-sm text-ink"
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  Lifecycle status
                  <select
                    className="min-h-10 rounded-md border border-line bg-canvas px-2 py-2 text-sm text-ink"
                    value={versionStatus}
                    onChange={(event) =>
                      setVersionStatus(event.target.value as "DRAFT" | "ACTIVE" | "RETIRED")
                    }
                  >
                    <option value="DRAFT">DRAFT</option>
                    <option value="ACTIVE">ACTIVE</option>
                    <option value="RETIRED">RETIRED</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  Effective from
                  <input
                    required
                    type="date"
                    className="min-h-10 rounded-md border border-line bg-canvas px-2 py-2 text-sm text-ink"
                    value={effectiveFrom}
                    onChange={(event) => setEffectiveFrom(event.target.value)}
                  />
                </label>
              </div>
              <button
                type="submit"
                className="min-h-10 rounded-md bg-brand px-3 py-2 text-sm text-on-brand disabled:opacity-60"
                disabled={busy || label.trim().length === 0 || effectiveFrom.length === 0}
              >
                {busy ? "Creating version." : "Create version"}
              </button>
              {formError ? (
                <p className="text-sm" role="alert">
                  {formError}
                </p>
              ) : null}
            </form>
            <dl className="grid gap-4 border-t border-white/8 pt-6 sm:grid-cols-2">
              <div>
                <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">Policy id</dt>
                <dd className="mt-1 break-all text-sm">{policy.id}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">Created</dt>
                <dd className="mt-1 text-sm">{formatTimestamp(policy.created_at)}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium tracking-wide text-ink-muted uppercase">Versions</dt>
                <dd className="mt-1 text-sm">{versions.count}</dd>
              </div>
            </dl>
            <section>
              <h2 className="mb-3 text-base font-semibold text-ink">Versions</h2>
              <p className="mb-3 text-sm leading-6 text-ink-muted">
                ACTIVE is a stored version status. Effective dates still determine when a version
                applies. This page does not choose the newest version.
              </p>
              {versions.items.length === 0 ? (
                <p className="text-sm text-ink-muted">No versions are stored for this policy.</p>
              ) : (
                <DataTable
                  caption="Policy versions"
                  rowKey={(row) => row.id}
                  rows={versions.items}
                  columns={[
                    {
                      key: "label",
                      header: "Version",
                      cell: (row) => (
                        <Link className="text-brand underline" href={`/policies/${id}/versions/${row.id}`}>
                          {row.version_label}
                        </Link>
                      ),
                    },
                    {
                      key: "status",
                      header: "Status",
                      cell: (row) => <EnumBadge value={row.status} kind="status" />,
                    },
                    {
                      key: "from",
                      header: "Effective from",
                      cell: (row) => row.effective_from,
                    },
                    {
                      key: "to",
                      header: "Effective to",
                      cell: (row) => row.effective_to ?? "Open",
                    },
                    {
                      key: "source",
                      header: "Source filename",
                      cell: (row) => row.source_filename ?? "Not stored",
                    },
                    {
                      key: "chunks",
                      header: "Chunks",
                      cell: (row) => row.chunk_count ?? 0,
                    },
                  ]}
                />
              )}
            </section>
          </>
        )}
      </RecordState>
    </div>
  );
}
