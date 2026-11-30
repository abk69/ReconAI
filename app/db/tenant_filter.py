"""Apply the current tenant to ORM reads and stamp it onto new rows.

HTTP requests call ``begin_request_scope``. Inside that scope a missing tenant
matches no tenant-owned rows and refuses tenant-owned writes. Internal
sessions (tests, migrations, offline evaluation, and the worker before it
binds a job) stay unscoped until they set a tenant or suspend the filter.

``suspend_tenant_filter`` is the only bypass. It stays in these callers:

- ``AuthService`` login, session lookup, logout, provisioning, and bootstrap.
  Those rows are not business records, and login must find the account before
  a tenant is known.
- ``JobService`` claim, lease recovery, and terminal status updates. The worker
  has to see every tenant's queue, then ``runner`` binds that job's tenant
  before extraction.
- ``assign_legacy``. The operator command is the only supported way to attach
  pre-tenant rows, which are invisible to a bound tenant.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

from sqlalchemy import event, false, inspect
from sqlalchemy.orm import Session, with_loader_criteria

from app.db.base import Base

_tenant_id: ContextVar[uuid.UUID | None] = ContextVar("tenant_id", default=None)
_suspended: ContextVar[bool] = ContextVar("tenant_filter_suspended", default=False)
_request_scope: ContextVar[bool] = ContextVar("tenant_request_scope", default=False)
_installed = False


class TenantContextError(RuntimeError):
    """A request tried to read or write tenant data without a bound tenant."""


def current_tenant_id() -> uuid.UUID | None:
    return _tenant_id.get()


def set_tenant_id(value: uuid.UUID | None) -> Token[uuid.UUID | None]:
    return _tenant_id.set(value)


def reset_tenant_id(token: Token[uuid.UUID | None]) -> None:
    _tenant_id.reset(token)


def begin_request_scope() -> Token[bool]:
    """Fail closed for the rest of this HTTP request."""
    return _request_scope.set(True)


def end_request_scope(token: Token[bool]) -> None:
    _request_scope.reset(token)


def request_scope_active() -> bool:
    return _request_scope.get()


@contextmanager
def suspend_tenant_filter() -> Iterator[None]:
    """Read across tenants. Callers must set the job tenant before business writes."""
    token = _suspended.set(True)
    try:
        yield
    finally:
        _suspended.reset(token)


def _scoped_classes() -> list[type]:
    classes: list[type] = []
    for mapper in Base.registry.mappers:
        if "tenant_id" in mapper.attrs:
            classes.append(mapper.class_)
    return classes


def _is_scoped_entity(entity: object) -> bool:
    mapper = inspect(entity, raiseerr=False)
    if mapper is None:
        return False
    return "tenant_id" in mapper.attrs


def install_tenant_filter() -> None:
    global _installed
    if _installed:
        return
    _installed = True
    _install_identity_map_guard()

    @event.listens_for(Session, "do_orm_execute")
    def _apply_tenant(execute_state):  # type: ignore[no-untyped-def]
        if not execute_state.is_orm_statement:
            return
        if execute_state.execution_options.get("skip_tenant_filter"):
            return
        if _suspended.get():
            return
        tenant_id = _tenant_id.get()
        if tenant_id is None and not _request_scope.get():
            # Internal session: migrations, offline evaluation, or the worker
            # before it binds a job. HTTP requests set the request scope and
            # then fail closed until a tenant is bound.
            return
        classes = _scoped_classes()
        if not classes:
            return
        if tenant_id is None:
            _refuse_unscoped_mutation(execute_state)

            def _deny(cls):  # type: ignore[no-untyped-def]
                del cls
                return false()

            for cls in classes:
                execute_state.statement = execute_state.statement.options(
                    with_loader_criteria(cls, _deny, include_aliases=True)
                )
            return

        # Close over the tenant so the query cache does not reuse another
        # tenant's compiled statement. A default argument is not tracked.
        def _criteria(cls):  # type: ignore[no-untyped-def]
            return cls.tenant_id == tenant_id

        if execute_state.is_select:
            for cls in classes:
                execute_state.statement = execute_state.statement.options(
                    with_loader_criteria(cls, _criteria, include_aliases=True)
                )
            return
        if execute_state.is_update or execute_state.is_delete:
            mapper = execute_state.bind_mapper
            if mapper is not None and "tenant_id" in mapper.attrs:
                execute_state.statement = execute_state.statement.where(
                    mapper.class_.tenant_id == tenant_id
                )

    @event.listens_for(Session, "before_flush")
    def _stamp_tenant(session, flush_context, instances):  # type: ignore[no-untyped-def]
        del flush_context, instances
        tenant_id = _tenant_id.get()
        if tenant_id is None:
            if _request_scope.get() and not _suspended.get():
                for obj in list(session.new) + list(session.dirty) + list(session.deleted):
                    if "tenant_id" in obj.__mapper__.attrs:
                        raise TenantContextError("A tenant is required for this request.")
            return
        for obj in session.new:
            if "tenant_id" in obj.__mapper__.attrs and getattr(obj, "tenant_id", None) is None:
                obj.tenant_id = tenant_id


def _refuse_unscoped_mutation(execute_state) -> None:  # type: ignore[no-untyped-def]
    if not (execute_state.is_insert or execute_state.is_update or execute_state.is_delete):
        return
    mapper = execute_state.bind_mapper
    if mapper is not None and "tenant_id" in mapper.attrs:
        raise TenantContextError("A tenant is required for this request.")


def _install_identity_map_guard() -> None:
    """Session.get returns cached instances before SQL, so the loader criteria never run.

    A request uses a new session, and the worker expires its session before each job.
    This guard still refuses a cached row when the bound tenant does not own it.
    """
    original_get = Session.get

    def _get(self: Session, entity: object, ident: object, **kwargs: object) -> object:
        if (
            _request_scope.get()
            and not _suspended.get()
            and _tenant_id.get() is None
            and _is_scoped_entity(entity)
        ):
            return None
        instance = original_get(self, entity, ident, **kwargs)  # type: ignore[arg-type]
        if instance is None or _suspended.get():
            return instance
        tenant_id = _tenant_id.get()
        if tenant_id is None:
            return instance
        if "tenant_id" not in inspect(instance).mapper.attrs:
            return instance
        if getattr(instance, "tenant_id", None) != tenant_id:
            return None
        return instance

    Session.get = _get  # type: ignore[method-assign]
