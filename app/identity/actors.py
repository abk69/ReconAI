"""Resolve a session user id only when that account row exists.

The test client can stand in for an administrator that has no ``users`` row.
Production logins always have a row. Callers persist the id only in that case
so the foreign key is never dangling.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import User


def persisted_user_id(session: Session, user_id: UUID) -> UUID | None:
    row = session.get(User, user_id)
    if row is None:
        return None
    return row.id
