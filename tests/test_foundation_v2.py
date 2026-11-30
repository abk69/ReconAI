"""Workstream 1: actor identity, tenant isolation, jobs, and local accounts."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.deps import get_db, get_principal
from app.db.models import (
    ActionApproval,
    ActionExecution,
    IdentityAuditEvent,
    Invoice,
    ProcessingJob,
    ReconciliationException,
    Tenant,
    UserSession,
    Vendor,
)
from app.db.tenant_filter import (
    TenantContextError,
    begin_request_scope,
    end_request_scope,
    reset_tenant_id,
    set_tenant_id,
)
from app.domain.enums import (
    ActionType,
    DocumentType,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    InvoiceEntryOrigin,
    JobStatus,
    JobType,
    MembershipRole,
)
from app.identity.access import MUTATION_PERMISSIONS, UnmappedPermissionError, permission_for
from app.identity.permissions import Permission
from app.identity.service import AuthError, AuthService, Principal
from app.main import app
from app.services.job_service import JobService
from app.services.procurement_service import ProcurementService
from app.services.promotion_service import PromotionService
from app.services.resolution_service import ResolutionService
from app.services.review_service import ReviewService
from tests.conftest import TEST_TENANT_ID
from tests.conftest import test_admin_principal as admin_principal
from tests.test_review_m5 import _seed_extraction

_PASSWORD = "correct-horse-1"


@pytest.fixture
def api_client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override
    client = TestClient(app)
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides[get_principal] = lambda: admin_principal()


def _principal_for(user_id: UUID, *, role: str, email: str) -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=TEST_TENANT_ID,
        role=role,
        email=email,
        csrf_token="test-csrf",
    )


def _use(user_id: UUID, *, role: str, email: str) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal_for(
        user_id, role=role, email=email
    )


def _account(session: Session, email: str, role: MembershipRole = MembershipRole.ADMIN):
    return AuthService(session).provision_user(
        email=email,
        password=_PASSWORD,
        role=role,
        tenant_id=TEST_TENANT_ID,
    )


def _plan(session: Session):
    exc = ReconciliationException(
        exception_type=ExceptionType.PRICE_MISMATCH.value,
        severity=ExceptionSeverity.HIGH.value,
        message="Price differs",
        status=ExceptionStatus.OPEN.value,
        evidence={"po_price": "10.00"},
        fingerprint=f"fp-{uuid4()}",
    )
    session.add(exc)
    session.flush()
    plan = ResolutionService(session).create_plan(
        reconciliation_exception_id=exc.id,
        reasoning_summary="foundation",
        actions=[
            {
                "action_type": ActionType.ROUTE_TO_REVIEW,
                "parameters": {"review_queue": "procurement"},
            }
        ],
    )
    return plan


def test_supplied_reviewer_cannot_impersonate(
    api_client: TestClient, db_session: Session
) -> None:
    actor = _account(db_session, "actor@example.com", MembershipRole.REVIEWER)
    _use(actor.id, role=MembershipRole.REVIEWER.value, email=actor.email)
    document, extraction = _seed_extraction(db_session)
    task = ReviewService(db_session).create_review_task(
        document_id=document.id,
        extraction_result_id=extraction.id,
    )
    db_session.commit()
    response = api_client.post(
        f"/review/tasks/{task.id}/approve",
        json={"reviewer": "someone-else@example.com", "reason": "checked"},
    )
    assert response.status_code == 200, response.text
    db_session.refresh(task)
    decision = task.decisions[-1]
    assert decision.reviewer == "actor@example.com"
    assert decision.actor_user_id == actor.id


def test_same_user_cannot_execute_own_approval(
    api_client: TestClient, db_session: Session
) -> None:
    approver = _account(db_session, "approver@example.com")
    executor = _account(db_session, "executor@example.com")
    plan = _plan(db_session)
    action_id = plan.proposed_actions[0].id
    db_session.commit()

    _use(approver.id, role=MembershipRole.ADMIN.value, email=approver.email)
    approved = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/approve",
        json={"reviewer": "executor@example.com", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["reviewer"] == "approver@example.com"
    stored = db_session.scalar(select(ActionApproval))
    assert stored is not None
    assert stored.actor_user_id == approver.id

    rejected = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
        json={"idempotency_key": "own-approval"},
    )
    assert rejected.status_code == 409
    assert db_session.scalar(select(ActionExecution)) is None

    _use(executor.id, role=MembershipRole.ADMIN.value, email=executor.email)
    executed = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
        json={"idempotency_key": "own-approval"},
    )
    assert executed.status_code == 200, executed.text
    replay = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
        json={"idempotency_key": "own-approval"},
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["reused_existing"] is True
    assert replay.json()["execution_id"] == executed.json()["execution_id"]


def test_execute_without_approval_does_not_run(
    api_client: TestClient, db_session: Session
) -> None:
    executor = _account(db_session, "only-exec@example.com")
    plan = _plan(db_session)
    action_id = plan.proposed_actions[0].id
    db_session.commit()
    _use(executor.id, role=MembershipRole.ADMIN.value, email=executor.email)
    response = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
        json={"idempotency_key": "missing-approval"},
    )
    assert response.status_code == 409
    assert db_session.scalar(select(ActionExecution)) is None


def test_missing_tenant_fails_closed(db_session: Session) -> None:
    vendor = Vendor(name="Visible")
    db_session.add(vendor)
    db_session.commit()
    token = set_tenant_id(None)
    scope = begin_request_scope()
    try:
        assert db_session.scalars(select(Vendor)).all() == []
        assert db_session.get(Vendor, vendor.id) is None
        db_session.add(Vendor(name="Should not persist"))
        with pytest.raises(TenantContextError):
            db_session.flush()
    finally:
        db_session.rollback()
        end_request_scope(scope)
        reset_tenant_id(token)


def test_cross_tenant_read_and_update_are_blocked(db_session: Session) -> None:
    vendor = Vendor(name="Tenant A")
    db_session.add(vendor)
    other = Tenant(id=uuid4(), name="Tenant B")
    db_session.add(other)
    db_session.commit()
    vendor_id = vendor.id
    token = set_tenant_id(other.id)
    try:
        assert db_session.get(Vendor, vendor_id) is None
        result = db_session.execute(
            update(Vendor).where(Vendor.id == vendor_id).values(name="stolen")
        )
        assert result.rowcount == 0
        db_session.commit()
    finally:
        reset_tenant_id(token)
    db_session.expire_all()
    stored = db_session.get(Vendor, vendor_id)
    assert stored is not None
    assert stored.name == "Tenant A"


def test_tenant_scoped_uniqueness(db_session: Session) -> None:
    other = Tenant(id=uuid4(), name="Other")
    db_session.add(other)
    db_session.commit()
    first = ReconciliationException(
        exception_type=ExceptionType.PRICE_MISMATCH.value,
        severity=ExceptionSeverity.HIGH.value,
        message="one",
        status=ExceptionStatus.OPEN.value,
        evidence={},
        fingerprint="shared-fp",
        tenant_id=TEST_TENANT_ID,
    )
    second = ReconciliationException(
        exception_type=ExceptionType.PRICE_MISMATCH.value,
        severity=ExceptionSeverity.HIGH.value,
        message="two",
        status=ExceptionStatus.OPEN.value,
        evidence={},
        fingerprint="shared-fp",
        tenant_id=other.id,
    )
    db_session.add_all([first, second])
    db_session.commit()
    db_session.add(
        ReconciliationException(
            exception_type=ExceptionType.PRICE_MISMATCH.value,
            severity=ExceptionSeverity.HIGH.value,
            message="three",
            status=ExceptionStatus.OPEN.value,
            evidence={},
            fingerprint="shared-fp",
            tenant_id=TEST_TENANT_ID,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_unmapped_mutation_is_denied() -> None:
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/not-a-route",
            "raw_path": b"/not-a-route",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 80),
            "route": type("Route", (), {"path": "/not-a-route"})(),
        }
    )
    with pytest.raises(UnmappedPermissionError):
        permission_for(request)
    safe = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/vendors",
            "raw_path": b"/vendors",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 80),
            "route": type("Route", (), {"path": "/vendors"})(),
        }
    )
    assert permission_for(safe) is Permission.VIEW


def test_registered_mutations_are_mapped() -> None:
    public = ("/auth", "/health", "/ready", "/docs", "/redoc", "/openapi.json")
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None) or set()
        if any(path == item or path.startswith(item + "/") for item in public):
            continue
        for method in methods:
            if method in {"POST", "PUT", "PATCH", "DELETE"}:
                assert (method, path) in MUTATION_PERMISSIONS, path


def test_active_job_enqueue_is_reused_and_terminal_job_can_run_again(
    db_session: Session,
) -> None:
    resource_id = uuid4()
    service = JobService(db_session)
    first, reused = service.enqueue(
        job_type=JobType.DOCUMENT_UNDERSTAND,
        resource_type="document",
        resource_id=resource_id,
    )
    assert reused is False
    second, reused_again = service.enqueue(
        job_type=JobType.DOCUMENT_UNDERSTAND,
        resource_type="document",
        resource_id=resource_id,
    )
    assert reused_again is True
    assert second.id == first.id
    first.status = JobStatus.SUCCEEDED.value
    db_session.commit()
    third, reused_third = service.enqueue(
        job_type=JobType.DOCUMENT_UNDERSTAND,
        resource_type="document",
        resource_id=resource_id,
    )
    assert reused_third is False
    assert third.id != first.id
    duplicate = ProcessingJob(
        job_type=third.job_type,
        status=JobStatus.QUEUED.value,
        resource_type="document",
        resource_id=resource_id,
        idempotency_key=third.idempotency_key,
        attempt_count=0,
        max_attempts=3,
        run_after=third.run_after,
        tenant_id=TEST_TENANT_ID,
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_job_queue_reports_retry_and_cancel(api_client: TestClient, db_session: Session) -> None:
    job, _reused = JobService(db_session).enqueue(
        job_type=JobType.DOCUMENT_UNDERSTAND,
        resource_type="document",
        resource_id=uuid4(),
    )
    job.status = JobStatus.FAILED.value
    job.error_code = "stopped"
    job.error_message = "The job failed."
    db_session.commit()
    body = api_client.get("/jobs").json()
    item = next(row for row in body["items"] if row["id"] == str(job.id))
    assert item["retryable"] is True
    assert item["cancellable"] is False
    assert item["error_message"] == "The job failed."


def test_deactivate_blocks_login_and_existing_session(db_session: Session) -> None:
    admin = _account(db_session, "admin-deactivate@example.com")
    target = _account(db_session, "target-deactivate@example.com", MembershipRole.OPERATOR)
    _principal, raw = AuthService(db_session).login("target-deactivate@example.com", _PASSWORD)
    AuthService(db_session).deactivate_user(
        tenant_id=TEST_TENANT_ID,
        actor_user_id=admin.id,
        target_user_id=target.id,
    )
    assert AuthService(db_session).principal_for_token(raw) is None
    with pytest.raises(AuthError):
        AuthService(db_session).login("target-deactivate@example.com", _PASSWORD)
    revoked = db_session.scalar(select(UserSession).where(UserSession.user_id == target.id))
    assert revoked is not None
    assert revoked.revoked_at is not None
    audit = db_session.scalar(
        select(IdentityAuditEvent).where(IdentityAuditEvent.action == "user_deactivated")
    )
    assert audit is not None
    assert audit.actor_user_id == admin.id
    with pytest.raises(AuthError) as same:
        AuthService(db_session).deactivate_user(
            tenant_id=TEST_TENANT_ID,
            actor_user_id=admin.id,
            target_user_id=admin.id,
        )
    assert same.value.code == "self_deactivation"


def test_user_admin_stays_inside_the_caller_tenant(
    api_client: TestClient, db_session: Session
) -> None:
    admin = _account(db_session, "tenant-admin@example.com")
    other = Tenant(id=uuid4(), name="Elsewhere")
    db_session.add(other)
    db_session.commit()
    outsider = AuthService(db_session).provision_user(
        email="outsider@example.com",
        password=_PASSWORD,
        role=MembershipRole.ADMIN,
        tenant_id=other.id,
    )
    _use(admin.id, role=MembershipRole.ADMIN.value, email=admin.email)
    created = api_client.post(
        "/auth/users",
        json={"email": "new-operator@example.com", "password": _PASSWORD, "role": "operator"},
    )
    assert created.status_code == 201, created.text
    assert "password_hash" not in created.text
    listed = api_client.get("/auth/users")
    assert listed.status_code == 200
    emails = {item["email"] for item in listed.json()}
    assert "new-operator@example.com" in emails
    assert "outsider@example.com" not in emails
    missing = api_client.post(f"/auth/users/{outsider.id}/deactivate")
    assert missing.status_code == 404
    viewer = _account(db_session, "viewer-admin@example.com", MembershipRole.VIEWER)
    _use(viewer.id, role=MembershipRole.VIEWER.value, email=viewer.email)
    assert api_client.get("/auth/users").status_code == 403
    assert (
        api_client.post(
            "/auth/users",
            json={"email": "nope@example.com", "password": _PASSWORD, "role": "viewer"},
        ).status_code
        == 403
    )


def test_manual_entry_is_distinct_from_promotion(db_session: Session) -> None:
    actor = _account(db_session, "clerk@example.com", MembershipRole.OPERATOR)
    vendor = ProcurementService(db_session).create_vendor(name="Manual Co")
    invoice = ProcurementService(db_session).create_invoice(
        invoice_number="INV-MANUAL-1",
        vendor_id=vendor.id,
        invoice_date=date(2026, 10, 1),
        currency="USD",
        subtotal=Decimal("10.00"),
        tax_amount=Decimal("0"),
        total_amount=Decimal("10.00"),
        lines=[
            {
                "line_number": 1,
                "description": "Paper",
                "quantity": Decimal("1"),
                "unit_price": Decimal("10.00"),
                "tax_rate": Decimal("0"),
            }
        ],
        entry_origin=InvoiceEntryOrigin.MANUAL.value,
        created_by_user_id=actor.id,
    )
    document, extraction = _seed_extraction(db_session)
    reviews = ReviewService(db_session)
    task = reviews.create_review_task(
        document_id=document.id,
        extraction_result_id=extraction.id,
    )
    reviews.approve(task.id, reviewer=actor.email, actor_user_id=actor.id)
    promoted = PromotionService(db_session).promote(task.id, actor_user_id=actor.id)
    promoted_invoice = db_session.get(Invoice, promoted.promoted_entity_id)
    assert invoice.entry_origin == InvoiceEntryOrigin.MANUAL.value
    assert invoice.created_by_user_id == actor.id
    assert promoted_invoice is not None
    assert promoted_invoice.entry_origin == InvoiceEntryOrigin.PROMOTION.value
    assert promoted_invoice.id != invoice.id
    assert promoted.promoted_entity_type == DocumentType.INVOICE.value


def test_deactivated_cookie_cannot_call_the_api(
    api_client: TestClient, db_session: Session
) -> None:
    admin = _account(db_session, "cookie-admin@example.com")
    target = _account(db_session, "cookie-target@example.com")
    _principal, raw = AuthService(db_session).login("cookie-target@example.com", _PASSWORD)
    app.dependency_overrides.pop(get_principal, None)
    api_client.cookies.set("reconai_session", raw)
    assert api_client.get("/auth/me").status_code == 200
    app.dependency_overrides[get_principal] = lambda: admin_principal()
    AuthService(db_session).deactivate_user(
        tenant_id=TEST_TENANT_ID,
        actor_user_id=admin.id,
        target_user_id=target.id,
    )
    app.dependency_overrides.pop(get_principal, None)
    assert api_client.get("/auth/me").status_code == 401
    app.dependency_overrides[get_principal] = lambda: admin_principal()
