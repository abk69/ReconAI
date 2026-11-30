"""Domain enumerations for procurement documents and exceptions."""

from enum import StrEnum


class DocumentType(StrEnum):
    """Types of procurement documents ingested by ReconAI."""

    PO = "PO"
    GRN = "GRN"
    INVOICE = "INVOICE"
    UNKNOWN = "UNKNOWN"


class DocumentStatus(StrEnum):
    """Lifecycle status for an ingested file document.

    M3 performs intake only. A successfully validated upload becomes
    ``VALIDATED``. M4 advances extraction states; ambiguous results use
    ``REVIEW_REQUIRED``. M5 promotes approved candidates to
    ``READY_FOR_RECONCILIATION`` or marks rejects as ``REVIEW_REJECTED``.
    """

    UPLOADED = "UPLOADED"
    VALIDATED = "VALIDATED"
    EXTRACTION_PENDING = "EXTRACTION_PENDING"
    EXTRACTING = "EXTRACTING"
    EXTRACTED = "EXTRACTED"
    NORMALIZED = "NORMALIZED"
    READY_FOR_RECONCILIATION = "READY_FOR_RECONCILIATION"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REVIEW_REJECTED = "REVIEW_REJECTED"


class FieldConfidence(StrEnum):
    """Deterministic, rule-based confidence for extracted fields (not ML)."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ExtractionOutcome(StrEnum):
    """Outcome of a document-understanding run (separate from DocumentStatus)."""

    READY_FOR_RECONCILIATION = "READY_FOR_RECONCILIATION"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"


class ExceptionType(StrEnum):
    """Classifications of reconciliation exceptions."""

    QUANTITY_MISMATCH = "QUANTITY_MISMATCH"
    PRICE_MISMATCH = "PRICE_MISMATCH"
    TAX_MISMATCH = "TAX_MISMATCH"
    IDENTIFIER_MISMATCH = "IDENTIFIER_MISMATCH"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    DATE_MISMATCH = "DATE_MISMATCH"
    MISSING_DOCUMENT = "MISSING_DOCUMENT"
    OTHER = "OTHER"


class ExceptionSeverity(StrEnum):
    """Severity levels for reconciliation exceptions."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class PurchaseOrderStatus(StrEnum):
    """Lifecycle status for a purchase order."""

    DRAFT = "DRAFT"
    OPEN = "OPEN"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


class GoodsReceiptStatus(StrEnum):
    """Lifecycle status for a goods receipt / GRN."""

    DRAFT = "DRAFT"
    POSTED = "POSTED"
    CANCELLED = "CANCELLED"


class InvoiceEntryOrigin(StrEnum):
    """How an invoice row became authoritative.

    Manual entry is a human write. Promotion copies a reviewed extraction.
    Older rows stay unset.
    """

    MANUAL = "manual"
    PROMOTION = "promotion"


class InvoiceStatus(StrEnum):
    """Lifecycle status for a vendor invoice."""

    DRAFT = "DRAFT"
    RECEIVED = "RECEIVED"
    MATCHED = "MATCHED"
    EXCEPTION = "EXCEPTION"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class ExceptionStatus(StrEnum):
    """Workflow status for a reconciliation exception."""

    OPEN = "OPEN"
    IN_REVIEW = "IN_REVIEW"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"


class ReconciliationStatus(StrEnum):
    """Outcome of a deterministic reconciliation run."""

    MATCHED = "MATCHED"
    EXCEPTIONS_FOUND = "EXCEPTIONS_FOUND"
    INCOMPLETE = "INCOMPLETE"


class ReviewStatus(StrEnum):
    """Lifecycle status for a human review task (M5)."""

    PENDING = "PENDING"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    CORRECTED = "CORRECTED"
    REJECTED = "REJECTED"


class ReviewAction(StrEnum):
    """Field-level or task-level reviewer action."""

    APPROVE = "APPROVE"
    CORRECT = "CORRECT"
    REJECT = "REJECT"


class ReviewPriority(StrEnum):
    """Priority for review queue ordering."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ApplicationQuality(StrEnum):
    """Application-computed quality for an LLM-assisted extraction (not model self-score)."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class LlmInvocationStatus(StrEnum):
    """Whether Gemini was invoked for a document understanding run."""

    SKIPPED_M4_SUFFICIENT = "SKIPPED_M4_SUFFICIENT"
    INVOKED = "INVOKED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    EVIDENCE_FAILED = "EVIDENCE_FAILED"
    DISAGREEMENT = "DISAGREEMENT"


class PolicyVersionStatus(StrEnum):
    """Lifecycle status for a policy knowledge-base version (M7.1)."""

    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


class ResolutionPlanStatus(StrEnum):
    """Lifecycle status for an agentic resolution plan (M8).

    Plans propose workflow actions only — they never mutate financial truth.
    """

    PROPOSED = "PROPOSED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    NO_ACTION_RECOMMENDED = "NO_ACTION_RECOMMENDED"


class ProposedActionStatus(StrEnum):
    """Lifecycle status for a single proposed resolution action."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ActionType(StrEnum):
    """Explicitly registered workflow actions (M8.1).

    Financial mutation actions (MODIFY_*, DELETE_*, APPROVE_PAYMENT) are
    intentionally absent and must never be added without a later milestone.
    """

    ROUTE_TO_REVIEW = "ROUTE_TO_REVIEW"
    REQUEST_VENDOR_CLARIFICATION = "REQUEST_VENDOR_CLARIFICATION"
    REQUEST_MISSING_DOCUMENT = "REQUEST_MISSING_DOCUMENT"
    ESCALATE_TO_MANAGER = "ESCALATE_TO_MANAGER"


class ApprovalDecision(StrEnum):
    """Human decision recorded on an ActionApproval row."""

    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ExecutionStatus(StrEnum):
    """Status of an ActionExecution attempt."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class WorkflowRequestStatus(StrEnum):
    """Status for vendor-clarification and missing-document workflow requests (M8.2)."""

    PENDING = "PENDING"
    RESOLVED = "RESOLVED"
    CANCELLED = "CANCELLED"


class EscalationStatus(StrEnum):
    """Status for manager escalation workflow records (M8.2)."""

    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    CANCELLED = "CANCELLED"


class EscalationPriority(StrEnum):
    """Priority for manager escalations."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ResolutionAuditEventType(StrEnum):
    """Append-only resolution lifecycle audit events (M8.6)."""

    PLAN_CREATED = "PLAN_CREATED"
    PLANNER_COMPLETED = "PLANNER_COMPLETED"
    PLANNER_FAILED = "PLANNER_FAILED"
    ACTION_PROPOSED = "ACTION_PROPOSED"
    ACTION_APPROVED = "ACTION_APPROVED"
    ACTION_REJECTED = "ACTION_REJECTED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTION_SUCCEEDED = "EXECUTION_SUCCEEDED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    WORKFLOW_CREATED = "WORKFLOW_CREATED"
    WORKFLOW_REUSED = "WORKFLOW_REUSED"


class ResolutionAuditActorType(StrEnum):
    """Who caused a resolution audit event."""

    SYSTEM = "SYSTEM"
    LLM = "LLM"
    HUMAN = "HUMAN"


class ExceptionReviewRouteStatus(StrEnum):
    """Status for exception → human-review routing records (M8.2)."""

    PENDING = "PENDING"
    IN_REVIEW = "IN_REVIEW"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class MembershipRole(StrEnum):
    """Least privilege increases from viewer to admin."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    REVIEWER = "reviewer"
    APPROVER = "approver"
    ADMIN = "admin"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RETRY_SCHEDULED = "retry_scheduled"
    CANCELLED = "cancelled"


class JobType(StrEnum):
    DOCUMENT_UNDERSTAND = "document_understand"
    LLM_UNDERSTAND = "llm_understand"
