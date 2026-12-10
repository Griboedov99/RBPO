"""RepairTrack — API сервисного центра по учёту техники на ремонте."""

import hashlib
import hmac
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_employee, require_roles
from app.db import Base, engine, get_db
from app.models import (
    Employee,
    EmployeeRole,
    EmployeeSession,
    OrderStatus,
    RepairOrder,
    StatusEvent,
    ensure_append_only,
)
from app.schemas import (
    AssignRequest,
    AssignmentOut,
    LoginRequest,
    LoginResponse,
    OrderCreate,
    OrderCreated,
    OrderOut,
    PublicStatusOut,
    PublicStatusQuery,
)
from app.security import (
    SESSION_TTL_SECONDS,
    dummy_password_hash,
    hash_token,
    issue_token,
    verify_password,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_append_only(engine)
    yield


app = FastAPI(
    title="RepairTrack",
    description="Учёт техники на ремонте. Вход сотрудников, роли и проверка "
    "назначения (D-01, D-04) реализованы; смена статусов и выдача — следующий шаг.",
    version="0.2.0",
    lifespan=lifespan,
)


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@app.get("/health", tags=["service"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/auth/login", response_model=LoginResponse, tags=["auth"])
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    """Вход сотрудника: единый отказ для неизвестного логина и неверного пароля (D-04)."""
    employee = db.scalar(select(Employee).where(Employee.username == payload.username))
    # Проверка выполняется всегда, чтобы время ответа не раскрывало существование логина.
    password_ok = verify_password(
        employee.password_hash if employee is not None else dummy_password_hash(),
        payload.password,
    )
    if employee is None or not employee.is_active or not password_ok:
        raise HTTPException(status_code=401, detail="Неверные учётные данные")

    token = issue_token()
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    db.add(
        EmployeeSession(
            employee_id=employee.id,
            token_hash=hash_token(token),
            expires_at=expires_at,
        )
    )
    db.commit()
    return LoginResponse(
        token=token,
        role=employee.role,
        expires_at=datetime.fromtimestamp(expires_at, tz=timezone.utc),
    )


@app.post(
    "/orders",
    response_model=OrderCreated,
    status_code=status.HTTP_201_CREATED,
    tags=["orders"],
)
def create_order(
    payload: OrderCreate,
    employee: Employee = Depends(require_roles(EmployeeRole.RECEPTIONIST)),
    db: Session = Depends(get_db),
) -> OrderCreated:
    """Приём устройства: создаёт заказ, номер квитанции и код получения (SR-01, SR-02)."""
    retrieval_code = secrets.token_urlsafe(16)  # 128 бит случайности (D-02)
    order = RepairOrder(**payload.model_dump(), retrieval_code_hash=hash_code(retrieval_code))
    db.add(order)
    db.flush()
    order.receipt_number = f"RT-{order.id:06d}"
    db.add(StatusEvent(order_id=order.id, old_status=None, new_status=OrderStatus.ACCEPTED))
    db.commit()
    return OrderCreated(
        id=order.id,
        receipt_number=order.receipt_number,
        retrieval_code=retrieval_code,
        status=order.status,
    )


@app.get("/orders/{order_id}", response_model=OrderOut, tags=["orders"])
def get_order(
    order_id: int,
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> RepairOrder:
    """Карточка заказа: инженер видит только назначенные ему заказы (SR-03)."""
    order = db.get(RepairOrder, order_id)
    if order is None or (
        employee.role == EmployeeRole.ENGINEER and order.assigned_engineer_id != employee.id
    ):
        # Единый ответ не раскрывает существование чужого или неназначенного заказа.
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return order


@app.post("/orders/{order_id}/assign", response_model=AssignmentOut, tags=["orders"])
def assign_engineer(
    order_id: int,
    payload: AssignRequest,
    _manager: Employee = Depends(require_roles(EmployeeRole.MANAGER)),
    db: Session = Depends(get_db),
) -> AssignmentOut:
    """Назначение инженера руководителем: действие другой роли отклоняется (SR-02)."""
    order = db.get(RepairOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    engineer = db.get(Employee, payload.engineer_id)
    if engineer is None or not engineer.is_active or engineer.role != EmployeeRole.ENGINEER:
        raise HTTPException(status_code=400, detail="Инженер не найден")
    order.assigned_engineer_id = engineer.id
    db.commit()
    return AssignmentOut(order_id=order.id, engineer_id=engineer.id)


@app.post("/public/status", response_model=PublicStatusOut, tags=["public"])
def public_status(query: PublicStatusQuery, db: Session = Depends(get_db)) -> PublicStatusOut:
    """Статус заказа для клиента без входа: по номеру квитанции и коду (SR-08)."""
    order = db.scalar(
        select(RepairOrder).where(RepairOrder.receipt_number == query.receipt_number)
    )
    code_ok = order is not None and hmac.compare_digest(
        order.retrieval_code_hash, hash_code(query.retrieval_code)
    )
    if not code_ok:
        # Единый отказ: не раскрывает, существует ли квитанция.
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return PublicStatusOut(status=order.status, total_cost=order.total_cost)
