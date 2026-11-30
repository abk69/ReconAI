"""HTTP golden path for the supported procurement workflow.

Uses the real login, CSRF, routes, and worker. Policy and resolution models
are the existing deterministic fakes. Gemini is not called.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_principal
from app.core.config import Settings
from app.domain.enums import MembershipRole
from app.embeddings.fake import FakeEmbeddingProvider
from app.identity.service import AuthService
from app.main import app
from app.services.llm_understanding_service import LlmUnderstandingService
from app.services.policy_embedding_service import PolicyEmbeddingService
from app.services.policy_grounding_service import PolicyGroundingService
from app.services.policy_retrieval_service import PolicyRetrievalService
from app.services.resolution_planning_service import ResolutionPlanningService
from app.workers.runner import run_available
from tests.test_policy_m74 import PRICE_POLICY_MD, FakeGroundingLLM, _supported_factory
from tests.test_resolution_m83 import FakePlannerLLM, _good_plan_output
from tests.test_validation_workflow import _goods_receipt, _invoice, _make_pdf, _purchase_order

_ADMIN_EMAIL = "golden-admin@example.com"
_EXECUTOR_EMAIL = "golden-executor@example.com"
_ADMIN_PASSWORD = "correct-horse-battery"
_EXECUTOR_PASSWORD = "another-strong-pass"


class _Session:
    def __init__(self, client: TestClient, email: str, password: str) -> None:
        logged_in = client.post("/auth/login", json={"email": email, "password": password})
        assert logged_in.status_code == 200, logged_in.text
        self.client = client
        self.email = logged_in.json()["email"]
        self.user_id = logged_in.json()["user_id"]
        self.csrf = logged_in.cookies.get("reconai_csrf")
        assert self.csrf

    def request(self, method: str, path: str, **kwargs: object) -> object:
        headers = dict(kwargs.pop("headers", {}) or {})
        if method.lower() != "get":
            headers["X-CSRF-Token"] = self.csrf or ""
        return getattr(self.client, method)(path, headers=headers, **kwargs)


def _forbid_live_model(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("live model call")


def _snapshot(summary: dict[str, object]) -> tuple[object, ...]:
    invoices = summary["invoices"]
    population = summary["invoice_population"]
    explanations = summary["policy_explanations"]
    assert isinstance(invoices, dict)
    assert isinstance(population, dict)
    assert isinstance(explanations, dict)
    return (
        invoices["total"],
        population["matched_count"],
        population["exception_count"],
        population["match_rate"],
        summary["open_exception_count"],
        explanations["total"],
        summary["open_exception_impact"],
    )


def _upload(user: _Session, filename: str, text: str) -> str:
    uploaded = user.request(
        "post",
        "/documents",
        files={"file": (filename, _make_pdf(text), "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    return str(uploaded.json()["id"])


def _process(user: _Session, document_id: str, session: Session) -> dict[str, object]:
    before_invoices = user.request("get", "/invoices").json()["total"]
    queued = user.request("post", f"/documents/{document_id}/understand")
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "queued"
    assert run_available(session, worker_id="golden-path") == 1
    job = user.request("get", f"/jobs/{queued.json()['id']}")
    assert job.status_code == 200, job.text
    assert job.json()["status"] == "succeeded"
    counts = user.request("get", "/jobs").json()["counts"]
    reading = user.request("get", f"/documents/{document_id}/understanding")
    assert reading.status_code == 200, reading.text
    document = user.request("get", f"/documents/{document_id}")
    assert document.status_code == 200, document.text
    assert user.request("get", "/invoices").json()["total"] == before_invoices
    assert user.request("get", "/jobs").json()["counts"] == counts
    return reading.json()


def _review_and_promote(user: _Session, document_id: str) -> dict[str, object]:
    created = user.request("post", "/review/tasks", json={"document_id": document_id})
    assert created.status_code == 200, created.text
    task_id = created.json()["id"]
    blocked = user.request("post", f"/review/tasks/{task_id}/promote")
    assert blocked.status_code == 409, blocked.text
    approved = user.request(
        "post",
        f"/review/tasks/{task_id}/approve",
        json={"reviewer": "someone-else@example.com", "reason": "checked"},
    )
    assert approved.status_code == 200, approved.text
    recorded = user.request("get", f"/review/tasks/{task_id}")
    assert recorded.status_code == 200, recorded.text
    reviewers = [item["reviewer"] for item in recorded.json()["decisions"]]
    assert reviewers == [user.email]
    promoted = user.request("post", f"/review/tasks/{task_id}/promote")
    assert promoted.status_code == 200, promoted.text
    return promoted.json()


@pytest.fixture
def storage_root(tmp_path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "documents"
    root.mkdir()
    monkeypatch.setenv("STORAGE_ROOT", str(root))
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


def test_supported_workflow_through_the_api(
    db_session: Session,
    storage_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert storage_root.is_dir()
    monkeypatch.setattr(LlmUnderstandingService, "understand", lambda self, document_id: None)
    monkeypatch.setattr("app.llm.gemini.GeminiProvider.extract_structured", _forbid_live_model)
    monkeypatch.setattr("app.llm.gemini.GeminiProvider.generate_structured", _forbid_live_model)
    monkeypatch.setattr(
        "app.embeddings.gemini.GeminiEmbeddingProvider.embed_texts",
        _forbid_live_model,
    )
    monkeypatch.setattr(
        "app.embeddings.gemini.GeminiEmbeddingProvider.embed_query",
        _forbid_live_model,
    )
    app.dependency_overrides.pop(get_principal, None)

    def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    admin_client = TestClient(app)
    executor_client = TestClient(app)
    try:
        tenant, _admin = AuthService(db_session).bootstrap(
            email=_ADMIN_EMAIL,
            password=_ADMIN_PASSWORD,
            tenant_name="Golden path",
        )
        AuthService(db_session).provision_user(
            email=_EXECUTOR_EMAIL,
            password=_EXECUTOR_PASSWORD,
            role=MembershipRole.ADMIN,
            tenant_id=tenant.id,
        )
        admin = _Session(admin_client, _ADMIN_EMAIL, _ADMIN_PASSWORD)
        executor = _Session(executor_client, _EXECUTOR_EMAIL, _EXECUTOR_PASSWORD)

        empty = admin.request("get", "/dashboard/summary")
        assert empty.status_code == 200, empty.text
        assert empty.json()["invoices"]["total"] == 0
        assert empty.json()["invoice_population"]["match_rate"] is None
        repeated = admin.request("get", "/dashboard/summary")
        assert _snapshot(empty.json()) == _snapshot(repeated.json())

        po_id = _upload(admin, "po.pdf", _purchase_order())
        po_understanding = _process(admin, po_id, db_session)
        assert po_understanding["candidate"]["po_number"] == "PO-5001"
        assert admin.request("get", "/invoices").json()["total"] == 0
        _review_and_promote(admin, po_id)

        grn_id = _upload(admin, "grn.pdf", _goods_receipt())
        _process(admin, grn_id, db_session)
        _review_and_promote(admin, grn_id)

        invoice_text = _invoice("INV-1002", price="13.50", amount="135.00", total="175.00")
        invoice_document_id = _upload(admin, "invoice.pdf", invoice_text)
        invoice_understanding = _process(admin, invoice_document_id, db_session)
        assert invoice_understanding["candidate"]["invoice_number"] == "INV-1002"
        assert admin.request("get", "/invoices").json()["total"] == 0
        ai_job = admin.request("post", f"/documents/{invoice_document_id}/llm-understand")
        assert ai_job.status_code == 202, ai_job.text
        assert run_available(db_session, worker_id="golden-ai") == 1
        finished_ai = admin.request("get", f"/jobs/{ai_job.json()['id']}")
        assert finished_ai.json()["status"] == "succeeded"
        assert admin.request("get", "/invoices").json()["total"] == 0

        promoted = _review_and_promote(admin, invoice_document_id)
        assert promoted["promoted_entity_type"] == "INVOICE"
        invoice_id = promoted["promoted_entity_id"]
        stored_invoice = admin.request("get", f"/invoices/{invoice_id}")
        assert stored_invoice.status_code == 200, stored_invoice.text
        assert stored_invoice.json()["entry_origin"] == "promotion"

        reconciled = admin.request(
            "post",
            "/reconciliation/run",
            json={"invoice_id": invoice_id, "persist": True},
        )
        assert reconciled.status_code == 200, reconciled.text
        price = [
            item
            for item in reconciled.json()["exceptions"]
            if item["exception_type"] == "PRICE_MISMATCH"
        ]
        assert len(price) == 1
        kinds = {item["exception_type"] for item in reconciled.json()["exceptions"]}
        assert "QUANTITY_MISMATCH" not in kinds
        listed = admin.request("get", f"/reconciliation/exceptions?invoice_id={invoice_id}")
        assert listed.status_code == 200, listed.text
        price_row = next(
            item for item in listed.json()["items"] if item["exception_type"] == "PRICE_MISMATCH"
        )
        detail = admin.request("get", f"/reconciliation/exceptions/{price_row['id']}")
        assert detail.status_code == 200, detail.text
        assert Decimal(detail.json()["financial_impact_amount"]) == Decimal("15.0000")
        assert detail.json()["financial_impact_currency"] == "USD"
        assert detail.json()["status"] == "OPEN"
        evidence = detail.json()["evidence"]
        assert Decimal(evidence["expected_unit_price"]) == Decimal("12.00")
        assert Decimal(evidence["billed_unit_price"]) == Decimal("13.50")

        fake_embed = FakeEmbeddingProvider(model="fake-embedding", dimension=768)

        def _embed(session: Session, **_kwargs: object) -> PolicyEmbeddingService:
            return PolicyEmbeddingService(session, provider=fake_embed)

        def _ground(session: Session, **_kwargs: object) -> PolicyGroundingService:
            return PolicyGroundingService(
                session,
                llm=FakeGroundingLLM(_supported_factory()),  # type: ignore[arg-type]
                retrieval=PolicyRetrievalService(session, provider=fake_embed),
                embedding_provider=fake_embed,
                settings=Settings(
                    policy_retrieval_min_similarity=0.01,
                    policy_grounding_top_k=5,
                ),
            )

        def _planner(session: Session, **_kwargs: object) -> ResolutionPlanningService:
            planner = FakePlannerLLM(lambda *_args, **_kwargs: _good_plan_output())
            return ResolutionPlanningService(session, llm=planner)  # type: ignore[arg-type]

        monkeypatch.setattr("app.api.routes.policies.PolicyEmbeddingService", _embed)
        monkeypatch.setattr("app.api.routes.reconciliation.PolicyGroundingService", _ground)
        monkeypatch.setattr("app.api.routes.reconciliation.ResolutionPlanningService", _planner)

        created_policy = admin.request(
            "post",
            "/policies",
            json={"name": "Price variance", "description": "Golden path policy"},
        )
        assert created_policy.status_code == 201, created_policy.text
        policy_id = created_policy.json()["id"]
        created_version = admin.request(
            "post",
            f"/policies/{policy_id}/versions",
            json={
                "version_label": "2026.1",
                "status": "ACTIVE",
                "effective_from": date(2026, 1, 1).isoformat(),
                "source_content": "Pending ingestion.",
            },
        )
        assert created_version.status_code == 201, created_version.text
        version_id = created_version.json()["id"]
        ingested = admin.request(
            "post",
            f"/policies/{policy_id}/versions/{version_id}/ingest",
            files={"file": ("price.md", PRICE_POLICY_MD.encode("utf-8"), "text/markdown")},
        )
        assert ingested.status_code == 200, ingested.text
        embedded = admin.request("post", f"/policies/{policy_id}/versions/{version_id}/embed")
        assert embedded.status_code == 200, embedded.text
        explained = admin.request(
            "post",
            f"/reconciliation/exceptions/{price_row['id']}/policy-explanation",
            json={"policy_version_id": version_id, "persist": True},
        )
        assert explained.status_code == 200, explained.text
        assert explained.json()["status"] == "SUPPORTED"
        assert explained.json()["citations"]
        assert explained.json()["exception_status"] == "OPEN"
        stored_grounding = admin.request(
            "get",
            f"/reconciliation/exceptions/{price_row['id']}/policy-grounding",
        )
        assert stored_grounding.status_code == 200, stored_grounding.text
        assert stored_grounding.json()["count"] == 1
        assert stored_grounding.json()["items"][0]["citations"]
        reread = admin.request(
            "get",
            f"/reconciliation/exceptions/{price_row['id']}/policy-grounding",
        )
        assert reread.json()["count"] == 1

        plan = admin.request(
            "post",
            f"/reconciliation/exceptions/{price_row['id']}/resolution-plan",
        )
        assert plan.status_code == 200, plan.text
        plan_id = plan.json()["plan_id"]
        action_id = plan.json()["actions"][0]["id"]
        approved = admin.request(
            "post",
            f"/resolution-plans/{plan_id}/actions/{action_id}/approve",
            json={"reviewer": executor.email, "comment": "approved"},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["reviewer"] == admin.email
        rejected = admin.request(
            "post",
            f"/resolution-plans/{plan_id}/actions/{action_id}/execute",
            json={"idempotency_key": "golden-execute"},
        )
        assert rejected.status_code == 409, rejected.text
        assert admin.request("get", f"/resolution-plans/{plan_id}/executions").json()["count"] == 0
        executed = executor.request(
            "post",
            f"/resolution-plans/{plan_id}/actions/{action_id}/execute",
            json={"idempotency_key": "golden-execute"},
        )
        assert executed.status_code == 200, executed.text
        assert executed.json()["execution_status"] == "SUCCEEDED"
        assert executed.json()["reused_existing"] is False
        replay = executor.request(
            "post",
            f"/resolution-plans/{plan_id}/actions/{action_id}/execute",
            json={"idempotency_key": "golden-execute"},
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["reused_existing"] is True
        assert replay.json()["execution_id"] == executed.json()["execution_id"]
        approvals = admin.request("get", f"/resolution-plans/{plan_id}/approvals")
        executions = admin.request("get", f"/resolution-plans/{plan_id}/executions")
        assert approvals.json()["items"][0]["actor_user_id"] == admin.user_id
        assert executions.json()["items"][0]["actor_user_id"] == executor.user_id
        assert executions.json()["count"] == 1

        summary = admin.request("get", "/dashboard/summary")
        assert summary.status_code == 200, summary.text
        body = summary.json()
        assert body["invoices"]["total"] == 1
        assert body["invoices"]["counts"]["EXCEPTION"] == 1
        assert body["invoice_population"]["exception_count"] == 1
        assert body["invoice_population"]["matched_count"] == 0
        assert Decimal(body["invoice_population"]["match_rate"]) == Decimal("0")
        assert len(body["open_exception_impact"]) == 1
        assert body["open_exception_impact"][0]["currency"] == "USD"
        assert Decimal(body["open_exception_impact"][0]["amount"]) == Decimal("15.0000")
        assert body["policy_explanations"]["counts"]["SUPPORTED"] == 1
        assert body["action_executions"]["counts"]["SUCCEEDED"] == 1
        again = admin.request("get", "/dashboard/summary")
        assert _snapshot(body) == _snapshot(again.json())
    finally:
        admin_client.cookies.clear()
        executor_client.cookies.clear()
        app.dependency_overrides.pop(get_db, None)
