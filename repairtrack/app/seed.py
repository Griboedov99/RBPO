"""Создание учебных учётных записей: python -m app.seed."""

import os
import secrets

from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import Employee, EmployeeRole
from app.security import hash_password

_DEFAULT_EMPLOYEES = (
    ("reception", EmployeeRole.RECEPTIONIST),
    ("engineer1", EmployeeRole.ENGINEER),
    ("engineer2", EmployeeRole.ENGINEER),
    ("manager", EmployeeRole.MANAGER),
)


def main() -> None:
    Base.metadata.create_all(bind=engine)
    shared_password = os.getenv("REPAIRTRACK_SEED_PASSWORD")
    db = SessionLocal()
    created: list[tuple[str, str, str]] = []
    try:
        for username, role in _DEFAULT_EMPLOYEES:
            exists = db.scalar(select(Employee).where(Employee.username == username))
            if exists is not None:
                continue
            password = shared_password or secrets.token_urlsafe(12)
            db.add(Employee(username=username, password_hash=hash_password(password), role=role))
            created.append((username, role.value, password))
        db.commit()
    finally:
        db.close()

    if not created:
        print("Учебные учётные записи уже существуют; ничего не создано.")
        return
    print("Созданы учебные учётные записи (пароли показываются один раз):")
    for username, role, password in created:
        print(f"  {username:10} {role:12} {password}")


if __name__ == "__main__":
    main()
