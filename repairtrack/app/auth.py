"""Установление личности сотрудника и проверка ролей (D-01)."""

import time
from collections.abc import Callable

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Employee, EmployeeRole, EmployeeSession
from app.security import hash_token

_bearer = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Требуется вход сотрудника",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_employee(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Employee:
    """Определяет сотрудника по серверной записи сессии, а не по данным клиента."""
    if credentials is None:
        raise _unauthorized()

    session = db.scalar(
        select(EmployeeSession).where(
            EmployeeSession.token_hash == hash_token(credentials.credentials)
        )
    )
    if session is None or not session.is_active or session.expires_at <= int(time.time()):
        raise _unauthorized()

    employee = db.get(Employee, session.employee_id)
    if employee is None or not employee.is_active:
        raise _unauthorized()
    return employee


def require_roles(*roles: EmployeeRole) -> Callable[..., Employee]:
    """Разрешает действие только указанным ролям; роль берётся из учётной записи."""

    def dependency(employee: Employee = Depends(get_current_employee)) -> Employee:
        if employee.role not in roles:
            raise HTTPException(status_code=403, detail="Недостаточно прав")
        return employee

    return dependency
