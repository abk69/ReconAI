/** Roles that may upload a document and queue understanding or AI extraction. */
const DOCUMENT_PROCESS_ROLES = new Set(["operator", "reviewer", "admin"]);

export function canProcessDocuments(role: string | null): boolean {
  return role !== null && DOCUMENT_PROCESS_ROLES.has(role);
}
