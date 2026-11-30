import { apiRequest } from "@/lib/api/client";
import { withQuery } from "@/lib/api/query";
import type {
  PolicyDocument,
  PolicyList,
  PolicySearchResult,
  PolicyVersion,
  PolicyVersionDetail,
  PolicyVersionList,
} from "@/types/policies";

export function listPolicies(
  params: { version_status?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<PolicyList> {
  return apiRequest(withQuery("/policies", params), { signal });
}

export function getPolicy(id: string, signal?: AbortSignal): Promise<PolicyDocument> {
  return apiRequest(`/policies/${id}`, { signal });
}

export function listPolicyVersions(id: string, signal?: AbortSignal): Promise<PolicyVersionList> {
  return apiRequest(`/policies/${id}/versions`, { signal });
}

export function getPolicyVersion(
  policyId: string,
  versionId: string,
  signal?: AbortSignal,
): Promise<PolicyVersionDetail> {
  return apiRequest(`/policies/${policyId}/versions/${versionId}`, { signal });
}

export type PolicyIngestionResult = {
  policy_id: string;
  version_id: string;
  source_hash: string;
  chunks_created: number;
  status: string;
  message: string | null;
};

export type PolicyEmbedResult = {
  policy_id: string;
  version_id: string;
  chunks_total: number;
  chunks_embedded: number;
  chunks_skipped: number;
  embedding_model: string;
  status: string;
  message: string | null;
};

export function createPolicy(body: {
  name: string;
  description?: string;
}): Promise<PolicyDocument> {
  return apiRequest("/policies", { method: "POST", body });
}

export function createPolicyVersion(
  policyId: string,
  body: {
    version_label: string;
    title?: string;
    status: "DRAFT" | "ACTIVE" | "RETIRED";
    effective_from: string;
    effective_to?: string;
    source_content: string;
  },
): Promise<PolicyVersion> {
  return apiRequest(`/policies/${policyId}/versions`, { method: "POST", body });
}

export function ingestPolicyVersion(
  policyId: string,
  versionId: string,
  file: File,
): Promise<PolicyIngestionResult> {
  const form = new FormData();
  form.append("file", file, file.name);
  return apiRequest(`/policies/${policyId}/versions/${versionId}/ingest`, {
    method: "POST",
    formData: form,
  });
}

export function embedPolicyVersion(
  policyId: string,
  versionId: string,
): Promise<PolicyEmbedResult> {
  return apiRequest(`/policies/${policyId}/versions/${versionId}/embed`, { method: "POST" });
}

export function searchPolicyVersion(
  policyId: string,
  versionId: string,
  body: { query: string; top_k: number },
): Promise<PolicySearchResult> {
  return apiRequest(`/policies/${policyId}/versions/${versionId}/search`, {
    method: "POST",
    body,
  });
}
