import os

# Параметры Argon2id для тестов: логика та же, стоимость ниже (D-04).
os.environ.setdefault("REPAIRTRACK_ARGON2_TIME_COST", "1")
os.environ.setdefault("REPAIRTRACK_ARGON2_MEMORY_COST", "8192")
os.environ.setdefault("REPAIRTRACK_ARGON2_PARALLELISM", "1")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import Employee, EmployeeRole
from app.security import hash_password

ACCOUNTS = {
    "reception": ("Rec-pass-2026", EmployeeRole.RECEPTIONIST),
    "engineer1": ("Eng1-pass-2026", EmployeeRole.ENGINEER),
    "engineer2": ("Eng2-pass-2026", EmployeeRole.ENGINEER),
    "manager": ("Mgr-pass-2026", EmployeeRole.MANAGER),
}


@pytest.fixture()
def engine():
    """Отдельная база SQLite в памяти для каждого теста."""
    test_engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture()
def client(engine):
    """Клиент API, работающий с базой из фикстуры ``engine``."""
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def db_session(engine):
    """Прямой доступ к той же базе для проверок на уровне хранилища."""
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()


@pytest.fixture()
def accounts(db_session):
    """Учебные учётные записи всех ролей: код участника не нужен, это тесты."""
    created = {}
    for username, (password, role) in ACCOUNTS.items():
        employee = Employee(
            username=username,
            password_hash=hash_password(password),
            role=role,
        )
        db_session.add(employee)
        db_session.flush()
        created[username] = {"id": employee.id, "password": password, "role": role}
    db_session.commit()
    return created


@pytest.fixture()
def login(client):
    """Вход сотрудника: возвращает заголовок Authorization с сессионным токеном."""

    def _login(username: str, password: str) -> dict[str, str]:
        response = client.post(
            "/auth/login", json={"username": username, "password": password}
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['token']}"}

    return _login


@pytest.fixture()
def reception_headers(accounts, login):
    return login("reception", accounts["reception"]["password"])


@pytest.fixture()
def order_payload():
    return {
        "owner_name": "Тестовый Клиент",
        "owner_phone": "+70000000000",
        "device_type": "ноутбук",
        "device_model": "Учебная модель X1",
        "serial_number": "SN-TEST-0001",
        "problem_description": "Не включается",
        "accessories": "зарядное устройство",
        "condition_notes": "царапина на крышке",
    }
