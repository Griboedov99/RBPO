import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.models import OrderStatus, StatusEvent


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_and_read_order(client, accounts, reception_headers, order_payload):
    created = client.post("/orders", json=order_payload, headers=reception_headers)
    assert created.status_code == 201
    body = created.json()
    assert body["receipt_number"] == "RT-000001"
    assert body["status"] == "accepted"
    assert len(body["retrieval_code"]) >= 20

    order = client.get(f"/orders/{body['id']}", headers=reception_headers).json()
    assert order["serial_number"] == order_payload["serial_number"]
    assert order["accessories"] == order_payload["accessories"]
    assert order["assigned_engineer_id"] is None
    assert [e["new_status"] for e in order["events"]] == ["accepted"]
    # Код получения и его хеш не возвращаются в карточке заказа.
    assert "retrieval_code" not in order
    assert "retrieval_code_hash" not in order


def test_create_order_rejects_invalid_input(client, reception_headers, order_payload):
    order_payload["serial_number"] = ""
    response = client.post("/orders", json=order_payload, headers=reception_headers)
    assert response.status_code == 422
    assert client.get("/orders/1", headers=reception_headers).status_code == 404


def test_public_status_with_valid_code(client, reception_headers, order_payload):
    created = client.post("/orders", json=order_payload, headers=reception_headers).json()
    response = client.post(
        "/public/status",
        json={
            "receipt_number": created["receipt_number"],
            "retrieval_code": created["retrieval_code"],
        },
    )
    assert response.status_code == 200
    assert response.json() == {"status": "accepted", "total_cost": None}


def test_public_status_same_refusal_for_wrong_code_and_unknown_receipt(
    client, reception_headers, order_payload
):
    created = client.post("/orders", json=order_payload, headers=reception_headers).json()
    wrong_code = client.post(
        "/public/status",
        json={"receipt_number": created["receipt_number"], "retrieval_code": "wrong"},
    )
    unknown_receipt = client.post(
        "/public/status",
        json={"receipt_number": "RT-999999", "retrieval_code": "wrong"},
    )
    assert wrong_code.status_code == unknown_receipt.status_code == 404
    assert wrong_code.json() == unknown_receipt.json()


def test_status_journal_is_append_only(
    client, db_session, reception_headers, order_payload
):
    """SR-06, D-03: записи журнала нельзя изменить или удалить даже в хранилище."""
    created = client.post("/orders", json=order_payload, headers=reception_headers)
    assert created.status_code == 201

    with pytest.raises(IntegrityError, match="append-only"):
        db_session.execute(update(StatusEvent).values(new_status=OrderStatus.ISSUED))
        db_session.commit()
    db_session.rollback()

    with pytest.raises(IntegrityError, match="append-only"):
        db_session.execute(delete(StatusEvent))
        db_session.commit()
    db_session.rollback()

    events = db_session.scalars(select(StatusEvent)).all()
    assert [event.new_status for event in events] == [OrderStatus.ACCEPTED]


def test_internal_endpoints_require_authentication(
    client, reception_headers, order_payload
):
    """SR-01: без входа внутренние операции недоступны и состояние не меняется."""
    order_id = client.post(
        "/orders", json=order_payload, headers=reception_headers
    ).json()["id"]

    anonymous = (
        client.get(f"/orders/{order_id}"),
        client.post("/orders", json=order_payload),
        client.post(f"/orders/{order_id}/assign", json={"engineer_id": 1}),
    )
    assert [response.status_code for response in anonymous] == [401, 401, 401]

    bad_token = client.get(
        f"/orders/{order_id}", headers={"Authorization": "Bearer unknown-token"}
    )
    assert bad_token.status_code == 401
    # Состояние не изменилось: заказ по-прежнему один и без назначения.
    card = client.get(f"/orders/{order_id}", headers=reception_headers).json()
    assert card["assigned_engineer_id"] is None
    assert client.get("/orders/2", headers=reception_headers).status_code == 404


def test_login_refuses_unknown_user_and_wrong_password_equally(client, accounts):
    """SR-01: отказ не раскрывает, существует ли учётная запись."""
    unknown = client.post(
        "/auth/login", json={"username": "nobody", "password": "whatever"}
    )
    wrong = client.post(
        "/auth/login",
        json={"username": "reception", "password": "wrong-password"},
    )
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


def test_engineer_sees_only_assigned_orders(
    client, accounts, reception_headers, login, order_payload
):
    """SR-03: инженер получает доступ только к назначенному ему заказу."""
    first = client.post("/orders", json=order_payload, headers=reception_headers).json()
    second = client.post("/orders", json=order_payload, headers=reception_headers).json()

    manager = login("manager", accounts["manager"]["password"])
    engineer1 = login("engineer1", accounts["engineer1"]["password"])
    engineer2 = login("engineer2", accounts["engineer2"]["password"])

    assigned = client.post(
        f"/orders/{first['id']}/assign",
        json={"engineer_id": accounts["engineer1"]["id"]},
        headers=manager,
    )
    assert assigned.status_code == 200

    own = client.get(f"/orders/{first['id']}", headers=engineer1)
    assert own.status_code == 200
    assert own.json()["assigned_engineer_id"] == accounts["engineer1"]["id"]

    foreign = client.get(f"/orders/{first['id']}", headers=engineer2)
    unassigned = client.get(f"/orders/{second['id']}", headers=engineer1)
    assert foreign.status_code == unassigned.status_code == 404
    # Единый ответ не раскрывает существование чужого заказа.
    assert foreign.json() == unassigned.json()

    # Приёмщик и руководитель видят оба заказа.
    assert client.get(f"/orders/{second['id']}", headers=reception_headers).status_code == 200
    assert client.get(f"/orders/{second['id']}", headers=manager).status_code == 200


def test_role_actions_are_enforced_server_side(
    client, accounts, reception_headers, login, order_payload
):
    """SR-02: действие другой роли отклоняется, состояние не меняется."""
    order = client.post("/orders", json=order_payload, headers=reception_headers).json()
    engineer = login("engineer1", accounts["engineer1"]["password"])
    manager = login("manager", accounts["manager"]["password"])

    assert client.post("/orders", json=order_payload, headers=engineer).status_code == 403
    assert (
        client.post(
            f"/orders/{order['id']}/assign",
            json={"engineer_id": accounts["engineer1"]["id"]},
            headers=reception_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/orders/{order['id']}/assign",
            json={"engineer_id": accounts["engineer1"]["id"]},
            headers=engineer,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/orders/{order['id']}/assign",
            json={"engineer_id": accounts["reception"]["id"]},
            headers=manager,
        ).status_code
        == 400
    )

    card = client.get(f"/orders/{order['id']}", headers=manager).json()
    assert card["assigned_engineer_id"] is None
    assert client.get("/orders/2", headers=reception_headers).status_code == 404
