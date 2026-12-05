import json
import pytest

from fastapi.testclient import TestClient

import app.main as main


@pytest.fixture
def client(tmp_path, monkeypatch):
    database = tmp_path / "test_loadproof.db"

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_PATH", str(database))
    monkeypatch.setenv(
        "APP_SECRET_KEY",
        "test-secret-key-with-more-than-32-characters",
    )

    main.init_db()

    with TestClient(main.app) as test_client:
        yield test_client


def create_account(client, email):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": "SecurePassword123"},
    )
    assert response.status_code == 201

    login = client.post(
        "/auth/login",
        json={"email": email, "password": "SecurePassword123"},
    )
    assert login.status_code == 200

    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_register_and_login(client):
    headers = create_account(client, "alice@example.com")

    response = client.get("/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == "alice@example.com"
    assert response.json()["plan"] == "starter"
    assert response.json()["monthly_limit"] == 100


def test_duplicate_registration_is_rejected(client):
    client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "SecurePassword123"},
    )

    response = client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "AnotherPassword123"},
    )

    assert response.status_code == 409


def test_password_is_not_stored_as_plain_text(client):
    client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "SecurePassword123"},
    )

    with main.get_connection() as db:
        user = db.execute(
            "SELECT password_hash, salt FROM users WHERE email = ?",
            ("alice@example.com",),
        ).fetchone()

    assert user["password_hash"] != "SecurePassword123"
    assert len(user["password_hash"]) == 64
    assert user["salt"]


def test_user_cannot_see_another_users_shipment(client):
    alice_headers = create_account(client, "alice@example.com")
    bob_headers = create_account(client, "bob@example.com")

    with main.get_connection() as db:
        cursor = db.execute(
            """
            INSERT INTO shipments(
                user_id, load_id, status, report_json,
                elapsed_seconds, created_at
            )
            SELECT id, 'ALICE-100', 'requires_review', ?, 2.5, ?
            FROM users WHERE email = ?
            """,
            (
                json.dumps({"load_id": "ALICE-100"}),
                main.now_utc().isoformat(),
                "alice@example.com",
            ),
        )
        shipment_id = cursor.lastrowid

    alice_list = client.get("/shipments", headers=alice_headers)
    bob_list = client.get("/shipments", headers=bob_headers)

    assert len(alice_list.json()["shipments"]) == 1
    assert bob_list.json()["shipments"] == []

    bob_detail = client.get(
        f"/shipments/{shipment_id}",
        headers=bob_headers,
    )

    assert bob_detail.status_code == 404


def test_analysis_and_usage_are_saved_for_owner(client, monkeypatch):
    headers = create_account(client, "alice@example.com")

    async def fake_analyze_shipment(**kwargs):
        return {
            "report": {
                "load_id": kwargs["load_id"],
                "status": "requires_review",
                "summary": "Falta Carrier Invoice.",
                "missing_documents": ["Carrier Invoice"],
                "discrepancies": [],
                "requires_human_review": True,
            },
            "tool_calls": 3,
            "elapsed_seconds": 1.25,
            "tokens_used": 321,
            "phases": [
                "input_validation",
                "input_validated",
                "mcp_connected",
                "report_validated",
            ],
            "model": "test-model",
        }

    monkeypatch.setattr(main, "analyze_shipment", fake_analyze_shipment)

    response = client.post(
        "/shipments/analyze",
        headers=headers,
        json={
            "load_id": "TEST-100",
            "documents": [
                {"document_type": "Rate Confirmation", "load_id": "TEST-100"}
            ],
        },
    )

    assert response.status_code == 201
    assert response.json()["report"]["missing_documents"] == ["Carrier Invoice"]
    assert response.json()["tokens_used"] == 321
    assert response.json()["phases"][-1] == "report_validated"

    profile = client.get("/me", headers=headers)
    assert profile.json()["monthly_usage"] == 1

    shipments = client.get("/shipments", headers=headers)
    assert len(shipments.json()["shipments"]) == 1
    saved = shipments.json()["shipments"][0]
    assert saved["tokens_used"] == 321
    assert saved["phases"][-1] == "report_validated"

    detail = client.get(
        f"/shipments/{response.json()['shipment_id']}",
        headers=headers,
    )
    assert detail.status_code == 200
    assert detail.json()["tokens_used"] == 321
    assert detail.json()["phases"] == response.json()["phases"]


def test_monthly_limit_is_enforced_by_server(client):
    headers = create_account(client, "alice@example.com")
    profile = client.get("/me", headers=headers).json()

    with main.get_connection() as db:
        for _ in range(profile["monthly_limit"]):
            db.execute(
                """
                INSERT INTO usage_events(user_id, status, created_at)
                VALUES (?, 'completed', ?)
                """,
                (profile["id"], main.now_utc().isoformat()),
            )

    response = client.post(
        "/shipments/analyze",
        headers=headers,
        json={
            "load_id": "OVER-LIMIT",
            "documents": [{"document_type": "BOL"}],
        },
    )

    assert response.status_code == 429

def test_plans_endpoint_exposes_both_options(client):
    response = client.get("/plans")

    assert response.status_code == 200

    plans = {
        item["name"]: item
        for item in response.json()["plans"]
    }

    assert plans["starter"]["monthly_limit"] == 100
    assert plans["starter"]["price_usd"] == 79
    assert plans["professional"]["monthly_limit"] == 300
    assert plans["professional"]["price_usd"] == 149


def test_professional_registration_uses_professional_limit(client):
    response = client.post(
        "/auth/register",
        json={
            "email": "pro@example.com",
            "password": "SecurePassword123",
            "plan": "professional",
        },
    )

    assert response.status_code == 201
    assert response.json()["plan"] == "professional"
    assert response.json()["monthly_limit"] == 300

    headers = create_account(client, "starter@example.com")
    starter = client.get("/me", headers=headers)

    assert starter.json()["monthly_limit"] == 100


def test_invalid_plan_is_rejected(client):
    response = client.post(
        "/auth/register",
        json={
            "email": "invalid@example.com",
            "password": "SecurePassword123",
            "plan": "enterprise",
        },
    )

    assert response.status_code == 422



def make_test_pdf():
    from io import BytesIO
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(72, 750, "Load ID: PDF-100")
    pdf.drawString(72, 730, "Rate Confirmation")
    pdf.drawString(72, 710, "Total amount: 1500 USD")
    pdf.save()
    return buffer.getvalue()


def fake_agent_result(load_id):
    return {
        "report": {
            "load_id": load_id,
            "status": "requires_review",
            "summary": "Revisión documental completada.",
            "missing_documents": ["Carrier Invoice"],
            "discrepancies": [],
            "requires_human_review": True,
        },
        "tool_calls": 3,
        "elapsed_seconds": 1.5,
        "tokens_used": 250,
        "phases": [
            "input_validation",
            "input_validated",
            "mcp_connected",
            "report_validated",
        ],
        "model": "test-model",
    }


def test_pdf_upload_analyzes_and_saves_shipment(client, monkeypatch):
    headers = create_account(client, "pdf-user@example.com")

    async def fake_analyze_shipment(**kwargs):
        assert kwargs["load_id"] == "PDF-100"
        assert kwargs["documents"][0]["document_type"] == "Rate Confirmation"
        assert "Rate Confirmation" in kwargs["documents"][0]["text"]
        return fake_agent_result(kwargs["load_id"])

    monkeypatch.setattr(main, "analyze_shipment", fake_analyze_shipment)

    response = client.post(
        "/shipments/analyze-pdfs",
        headers=headers,
        data={
            "load_id": "PDF-100",
            "document_types": json.dumps(["Rate Confirmation"]),
            "has_accessorial_charges": "false",
        },
        files=[
            ("files", ("rate-confirmation.pdf", make_test_pdf(), "application/pdf"))
        ],
    )

    assert response.status_code == 201, response.text
    body = response.json()

    assert body["report"]["load_id"] == "PDF-100"
    assert body["report"]["missing_documents"] == ["Carrier Invoice"]
    assert body["tokens_used"] == 250
    assert body["documents"][0]["filename"] == "rate-confirmation.pdf"
    assert body["documents"][0]["document_type"] == "Rate Confirmation"

    shipments = client.get("/shipments", headers=headers)
    assert shipments.status_code == 200
    assert len(shipments.json()["shipments"]) == 1
    assert shipments.json()["shipments"][0]["load_id"] == "PDF-100"


def test_pdf_upload_rejects_invalid_pdf(client, monkeypatch):
    headers = create_account(client, "invalid-pdf@example.com")

    async def fake_analyze_shipment(**kwargs):
        pytest.fail("El agente no debe ejecutarse con un PDF inválido.")

    monkeypatch.setattr(main, "analyze_shipment", fake_analyze_shipment)

    response = client.post(
        "/shipments/analyze-pdfs",
        headers=headers,
        data={
            "load_id": "PDF-BAD",
            "document_types": json.dumps(["BOL"]),
        },
        files=[
            ("files", ("document.pdf", b"esto no es un PDF", "application/pdf"))
        ],
    )

    assert response.status_code == 422


def test_pdf_upload_requires_authentication(client):
    response = client.post(
        "/shipments/analyze-pdfs",
        data={
            "load_id": "PDF-UNAUTH",
            "document_types": json.dumps(["BOL"]),
        },
        files=[
            ("files", ("document.pdf", make_test_pdf(), "application/pdf"))
        ],
    )

    assert response.status_code == 401


def test_pdf_upload_rejects_document_type_count_mismatch(client):
    headers = create_account(client, "mismatch@example.com")

    response = client.post(
        "/shipments/analyze-pdfs",
        headers=headers,
        data={
            "load_id": "PDF-MISMATCH",
            "document_types": json.dumps([]),
        },
        files=[
            ("files", ("document.pdf", make_test_pdf(), "application/pdf"))
        ],
    )

    assert response.status_code == 422
