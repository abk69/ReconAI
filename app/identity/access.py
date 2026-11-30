"""Map an HTTP request to the permission it requires.

Safe methods on a protected router require ``VIEW``. Every mutating route is
listed below. A mutation that is not listed is denied.
"""

from __future__ import annotations

from fastapi import Request

from app.core.config import get_settings
from app.identity.permissions import Permission

_SAFE = frozenset({"GET", "HEAD", "OPTIONS"})

# (method, route template) -> permission. Templates match FastAPI's route.path.
MUTATION_PERMISSIONS: dict[tuple[str, str], Permission] = {
    ("POST", "/vendors"): Permission.OPERATE,
    ("POST", "/purchase-orders"): Permission.OPERATE,
    ("POST", "/goods-receipts"): Permission.OPERATE,
    ("POST", "/invoices"): Permission.OPERATE,
    ("POST", "/documents"): Permission.UPLOAD,
    ("PATCH", "/documents/{document_id}"): Permission.OPERATE,
    ("POST", "/documents/{document_id}/understand"): Permission.UNDERSTAND,
    ("POST", "/documents/{document_id}/llm-understand"): Permission.UNDERSTAND,
    ("POST", "/jobs/{job_id}/retry"): Permission.UNDERSTAND,
    ("POST", "/jobs/{job_id}/cancel"): Permission.UNDERSTAND,
    ("POST", "/review/tasks"): Permission.REQUEST_REVIEW,
    ("POST", "/review/tasks/{task_id}/approve"): Permission.REVIEW,
    ("POST", "/review/tasks/{task_id}/correct"): Permission.REVIEW,
    ("POST", "/review/tasks/{task_id}/reject"): Permission.REVIEW,
    ("POST", "/review/tasks/{task_id}/promote"): Permission.PROMOTE,
    ("POST", "/reconciliation/run"): Permission.RECONCILE,
    ("POST", "/reconciliation/exceptions/{exception_id}/policy-explanation"): Permission.PLAN,
    ("POST", "/reconciliation/exceptions/{exception_id}/resolution-plan"): Permission.PLAN,
    ("POST", "/resolution-plans/{plan_id}/actions/{action_id}/approve"): Permission.APPROVE,
    ("POST", "/resolution-plans/{plan_id}/actions/{action_id}/reject"): Permission.APPROVE,
    ("POST", "/resolution-plans/{plan_id}/actions/{action_id}/execute"): Permission.EXECUTE,
    ("POST", "/policies"): Permission.POLICY,
    ("POST", "/policies/{policy_id}/versions"): Permission.POLICY,
    ("POST", "/policies/{policy_id}/versions/{version_id}/chunks"): Permission.POLICY,
    ("POST", "/policies/{policy_id}/versions/{version_id}/ingest"): Permission.POLICY,
    ("POST", "/policies/{policy_id}/versions/{version_id}/embed"): Permission.POLICY,
    ("POST", "/policies/{policy_id}/versions/{version_id}/search"): Permission.POLICY,
    ("POST", "/anomalies/scans"): Permission.OPERATE,
    ("POST", "/anomalies/scans/{scan_id}/run"): Permission.OPERATE,
    ("POST", "/anomalies/scans/{scan_id}/resume"): Permission.OPERATE,
    ("POST", "/anomalies/scans/{scan_id}/cancel"): Permission.OPERATE,
    ("POST", "/anomalies/detect/invoice/{invoice_id}"): Permission.OPERATE,
    ("POST", "/anomalies/detect/vendor/{vendor_id}"): Permission.OPERATE,
    ("POST", "/anomalies/detect/exception/{exception_id}"): Permission.OPERATE,
    ("POST", "/risk/vendors/{vendor_id}/refresh"): Permission.OPERATE,
    ("POST", "/risk/invoices/{invoice_id}/refresh"): Permission.OPERATE,
    ("POST", "/risk/purchase-orders/{purchase_order_id}/refresh"): Permission.OPERATE,
}


def _without_api_prefix(template: str) -> str:
    prefix = get_settings().api_prefix.rstrip("/")
    if prefix and (template == prefix or template.startswith(prefix + "/")):
        template = template[len(prefix) :] or "/"
    return template


class UnmappedPermissionError(Exception):
    """A protected mutation has no explicit permission."""


def permission_for(request: Request) -> Permission:
    method = request.method.upper()
    if method in _SAFE:
        return Permission.VIEW
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if not isinstance(template, str) or not template:
        raise UnmappedPermissionError("This action is not allowed.")
    template = _without_api_prefix(template)
    permission = MUTATION_PERMISSIONS.get((method, template.rstrip("/") or "/"))
    if permission is None:
        raise UnmappedPermissionError("This action is not allowed.")
    return permission
