"""Black-box HTTP checks on a disposable, freshly seeded RepairTrack instance."""
import json
import os

import httpx

client = httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False)
tokens = {}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def probe(role, path, expected, body=None):
    headers = {"Authorization": "Bearer " + tokens[role]} if role else {}
    method = "GET" if body is None else "POST"
    response = client.request(method, path, headers=headers, json=body)
    print(json.dumps(dict(actor=role or "anonymous", method=method, path=path,
                          expected=expected, actual=response.status_code)), flush=True)
    check(response.status_code == expected, "Unexpected HTTP status")
    return response.json()


probe(None, "/health", 200)
probe(None, "/auth/login", 401, dict(username="' OR 1=1 --", password="invalid"))
for name in ("reception", "manager", "engineer1", "engineer2"):
    result = probe(None, "/auth/login", 200,
                   dict(username=name, password=os.environ["REPAIRTRACK_SEED_PASSWORD"]))
    tokens[name] = result["token"]

payload = dict(owner_name="Synthetic", owner_phone="00000", device_type="PC",
               device_model="Demo", serial_number="TEST", problem_description="Demo")
probe(None, "/orders", 401, payload)
probe("manager", "/orders", 403, payload)
probe("reception", "/orders", 422, dict(payload, status="issued"))
order = probe("reception", "/orders", 201, payload)
path = f"/orders/{order['id']}"
probe(None, path, 401)
probe("reception", path + "/assign", 403, dict(engineer_id=2))
check(probe("manager", path, 200)["assigned_engineer_id"] is None, "Unauthorized write")
missing = probe("engineer1", path, 404)
# Fresh seed creates reception, engineer1, engineer2 and manager in that order.
for target, allowed, denied in [(2, "engineer1", "engineer2"), (3, "engineer2", "engineer1")]:
    probe("manager", path + "/assign", 200, dict(engineer_id=target))
    card = probe(allowed, path, 200)
    check(card["assigned_engineer_id"] == target and "retrieval_code_hash" not in card
          and "retrieval_code" not in card, "Unexpected card")
    check(probe(denied, path, 404) == missing, "Different denial")

public = "/public/status"
query = dict(receipt_number=order["receipt_number"], retrieval_code=order["retrieval_code"])
check(probe(None, public, 200, query) == dict(status="accepted", total_cost=None), "Public fields")
wrong = probe(None, public, 404, dict(query, retrieval_code="wrong"))
check(wrong == probe(None, public, 404, dict(query, receipt_number="RT-999999")), "Enumeration")
print(json.dumps(dict(result="PASS", checks=["assignment revocation", "denied write unchanged",
                                            "public allowlist", "equal denial bodies"])))
