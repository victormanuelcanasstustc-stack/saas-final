import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, File, Form, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from agent.agent import analyze_shipment
from mcp_server.pdf_extractor import MAX_FILE_SIZE, extract_pdf_text


app = FastAPI(
    title="LoadProof AI",
    description="Document validation for independent freight brokerages.",
    version="0.1.0",
)

@app.get("/", response_class=HTMLResponse)
def landing_page():
    page = Path(__file__).parent / "templates" / "index.html"
    return HTMLResponse(page.read_text(encoding="utf-8"))


security = HTTPBearer(auto_error=False)

PLANS = {
    "starter": {"monthly_limit": 100, "price_usd": 79},
    "professional": {"monthly_limit": 300, "price_usd": 149},
}

TOKEN_HOURS = 12
PASSWORD_ITERATIONS = 240000


def database_path():
    return Path(os.getenv("DATABASE_PATH", "./loadproof.db"))


def get_connection():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    with get_connection() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                plan TEXT NOT NULL DEFAULT 'starter',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS shipments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                load_id TEXT NOT NULL,
                status TEXT NOT NULL,
                report_json TEXT NOT NULL,
                elapsed_seconds REAL NOT NULL,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                phases_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS usage_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE INDEX IF NOT EXISTS idx_shipments_user
            ON shipments(user_id);

            CREATE INDEX IF NOT EXISTS idx_usage_user_date
            ON usage_events(user_id, created_at);
        """)

        # Migración segura para bases de datos creadas anteriormente.
        columns = {
            row["name"]
            for row in db.execute("PRAGMA table_info(shipments)").fetchall()
        }

        if "tokens_used" not in columns:
            db.execute(
                "ALTER TABLE shipments "
                "ADD COLUMN tokens_used INTEGER NOT NULL DEFAULT 0"
            )

        if "phases_json" not in columns:
            db.execute(
                "ALTER TABLE shipments "
                "ADD COLUMN phases_json TEXT NOT NULL DEFAULT '[]'"
            )


def now_utc():
    return datetime.now(timezone.utc)


def hash_password(password, salt):
    result = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PASSWORD_ITERATIONS,
    )
    return result.hex()


def secret_key():
    value = os.getenv("APP_SECRET_KEY", "")
    if len(value) < 32:
        raise RuntimeError(
            "APP_SECRET_KEY debe tener al menos 32 caracteres."
        )
    return value.encode("utf-8")


def encode_token(user_id):
    payload = {
        "sub": user_id,
        "exp": int(time.time()) + TOKEN_HOURS * 3600,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(
        secret_key(), body.encode(), hashlib.sha256
    ).hexdigest()
    return body + "." + signature


def decode_token(token):
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(
            secret_key(), body.encode(), hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(signature, expected):
            raise ValueError("Firma incorrecta.")

        padded = body + "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))

        if payload["exp"] < int(time.time()):
            raise ValueError("Token vencido.")

        return int(payload["sub"])
    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Credenciales inválidas o sesión vencida.",
        )


class RegisterInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    plan: str = Field(default="starter", pattern="^(starter|professional)$")


class LoginInput(BaseModel):
    email: str
    password: str


class AnalyzeInput(BaseModel):
    load_id: str = Field(min_length=1, max_length=100)
    documents: list[dict] = Field(min_length=1, max_length=20)
    has_accessorial_charges: bool = False


def current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
):
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Se requiere iniciar sesión.",
        )

    user_id = decode_token(credentials.credentials)

    with get_connection() as db:
        user = db.execute(
            "SELECT id, email, plan FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    if user is None:
        raise HTTPException(status_code=401, detail="Usuario no encontrado.")

    return dict(user)


def reserve_usage(user_id, plan):
    limit = PLANS[plan]["monthly_limit"]
    current = now_utc()
    month_start = current.strftime("%Y-%m-01T00:00:00+00:00")
    timestamp = current.isoformat()

    with get_connection() as db:
        db.execute("BEGIN IMMEDIATE")

        count = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM usage_events
            WHERE user_id = ?
              AND created_at >= ?
              AND status IN ('reserved', 'completed')
            """,
            (user_id, month_start),
        ).fetchone()["total"]

        if count >= limit:
            raise HTTPException(
                status_code=429,
                detail={
                    "message": "Límite mensual del plan alcanzado.",
                    "plan": plan,
                    "monthly_limit": limit,
                },
            )

        cursor = db.execute(
            """
            INSERT INTO usage_events(user_id, status, created_at)
            VALUES (?, 'reserved', ?)
            """,
            (user_id, timestamp),
        )
        return cursor.lastrowid


def finish_usage(event_id, status):
    with get_connection() as db:
        db.execute(
            "UPDATE usage_events SET status = ? WHERE id = ?",
            (status, event_id),
        )


@app.get("/health")
def health():
    return {"status": "ok", "service": "LoadProof AI"}


@app.post("/auth/register", status_code=201)
def register(data: RegisterInput):
    email = data.email.strip().lower()

    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Correo inválido.")

    salt = secrets.token_bytes(16).hex()
    password_hash = hash_password(data.password, salt)

    try:
        with get_connection() as db:
            cursor = db.execute(
                """
                INSERT INTO users(email, password_hash, salt, plan, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    email,
                    password_hash,
                    salt,
                    data.plan,
                    now_utc().isoformat(),
                ),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail="Ya existe una cuenta con ese correo.",
        )

    return {
        "message": "Cuenta creada correctamente.",
        "user_id": user_id,
        "email": email,
        "plan": data.plan,
        "monthly_limit": PLANS[data.plan]["monthly_limit"],
        "price_usd": PLANS[data.plan]["price_usd"],
        "billing_note": "Demo: no se realiza ningún cobro.",
    }


@app.get("/plans")
def get_plans():
    return {
        "plans": [
            {
                "name": name,
                "monthly_limit": details["monthly_limit"],
                "price_usd": details["price_usd"],
            }
            for name, details in PLANS.items()
        ],
        "billing_note": "Precios demostrativos; no hay procesamiento de pagos.",
    }


@app.post("/auth/login")
def login(data: LoginInput):
    email = data.email.strip().lower()

    with get_connection() as db:
        user = db.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Correo o contraseña incorrectos.",
        )

    candidate = hash_password(data.password, user["salt"])

    if not hmac.compare_digest(candidate, user["password_hash"]):
        raise HTTPException(
            status_code=401,
            detail="Correo o contraseña incorrectos.",
        )

    return {
        "access_token": encode_token(user["id"]),
        "token_type": "bearer",
        "expires_in": TOKEN_HOURS * 3600,
    }


@app.get("/me")
def me(user=Depends(current_user)):
    with get_connection() as db:
        count = db.execute(
            """
            SELECT COUNT(*) AS total
            FROM usage_events
            WHERE user_id = ?
              AND created_at >= ?
              AND status = 'completed'
            """,
            (
                user["id"],
                now_utc().strftime("%Y-%m-01T00:00:00+00:00"),
            ),
        ).fetchone()["total"]

    plan = user["plan"]

    return {
        "id": user["id"],
        "email": user["email"],
        "plan": plan,
        "monthly_limit": PLANS[plan]["monthly_limit"],
        "monthly_usage": count,
    }


@app.post("/shipments/analyze", status_code=201)
async def analyze(data: AnalyzeInput, user=Depends(current_user)):
    event_id = reserve_usage(user["id"], user["plan"])

    try:
        result = await analyze_shipment(
            load_id=data.load_id,
            documents=data.documents,
            has_accessorial_charges=data.has_accessorial_charges,
        )

        report = result["report"]

        with get_connection() as db:
            cursor = db.execute(
                """
                INSERT INTO shipments(
                    user_id, load_id, status, report_json,
                    elapsed_seconds, tokens_used, phases_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user["id"],
                    data.load_id,
                    report["status"],
                    json.dumps(report, ensure_ascii=False),
                    float(result["elapsed_seconds"]),
                    int(result.get("tokens_used", 0)),
                    json.dumps(result.get("phases", []), ensure_ascii=False),
                    now_utc().isoformat(),
                ),
            )
            shipment_id = cursor.lastrowid

            db.execute(
                "UPDATE usage_events SET status = 'completed' WHERE id = ?",
                (event_id,),
            )

        return {
            "shipment_id": shipment_id,
            "report": report,
            "tool_calls": result["tool_calls"],
            "elapsed_seconds": result["elapsed_seconds"],
            "tokens_used": int(result.get("tokens_used", 0)),
            "phases": result.get("phases", []),
            "model": result["model"],
        }

    except HTTPException:
        finish_usage(event_id, "failed")
        raise
    except Exception:
        finish_usage(event_id, "failed")
        raise HTTPException(
            status_code=502,
            detail="No se pudo completar el análisis. No se guardó un informe.",
        )



@app.post("/shipments/analyze-pdfs", status_code=201)
async def analyze_pdfs(
    load_id: str = Form(..., min_length=1, max_length=100),
    document_types: str = Form(...),
    files: list[UploadFile] = File(...),
    has_accessorial_charges: bool = Form(False),
    user=Depends(current_user),
):
    """Recibe PDFs, extrae texto en memoria y analiza el envío."""

    if not load_id.strip():
        raise HTTPException(status_code=422, detail="El número de carga es obligatorio.")

    if not files or len(files) > 20:
        raise HTTPException(
            status_code=422,
            detail="Debes adjuntar entre 1 y 20 archivos PDF.",
        )

    try:
        parsed_types = json.loads(document_types)
    except (TypeError, json.JSONDecodeError):
        raise HTTPException(
            status_code=422,
            detail="document_types debe ser una lista JSON válida.",
        )

    if (
        not isinstance(parsed_types, list)
        or len(parsed_types) != len(files)
        or not all(isinstance(item, str) for item in parsed_types)
    ):
        raise HTTPException(
            status_code=422,
            detail="Debes indicar un tipo documental por cada PDF.",
        )

    accepted_types = {
        "rate confirmation": "Rate Confirmation",
        "bol": "BOL",
        "bill of lading": "BOL",
        "pod": "POD",
        "proof of delivery": "POD",
        "carrier invoice": "Carrier Invoice",
        "accessorial receipt": "Accessorial Receipt",
    }

    normalized_types = []
    for item in parsed_types:
        normalized = accepted_types.get(item.strip().casefold())
        if normalized is None:
            raise HTTPException(
                status_code=422,
                detail=f"Tipo documental no permitido: {item[:80]}",
            )
        normalized_types.append(normalized)

    documents = []
    extracted_files = []
    total_bytes = 0
    total_text_chars = 0
    max_total_bytes = 25 * 1024 * 1024
    max_total_text_chars = 12000

    for upload, document_type in zip(files, normalized_types):
        raw_filename = upload.filename or ""
        filename = Path(raw_filename.replace("\\", "/")).name

        if not filename.lower().endswith(".pdf"):
            await upload.close()
            raise HTTPException(
                status_code=415,
                detail="Solo se permiten archivos PDF.",
            )

        content = await upload.read(MAX_FILE_SIZE + 1)
        await upload.close()

        total_bytes += len(content)

        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail=f"El archivo {filename[:100]} supera el límite de 5 MB.",
            )

        if total_bytes > max_total_bytes:
            raise HTTPException(
                status_code=413,
                detail="La carga total supera el límite de 25 MB.",
            )

        extracted = extract_pdf_text(content, filename)

        if not extracted["success"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "filename": filename[:100],
                    "message": extracted["error"],
                    "requires_human_review": True,
                },
            )

        text_content = extracted["text"]
        total_text_chars += len(text_content)

        if total_text_chars > max_total_text_chars:
            raise HTTPException(
                status_code=413,
                detail="El texto combinado supera el límite de análisis de 12.000 caracteres.",
            )

        documents.append({
            "document_type": document_type,
            "filename": filename[:150],
            "text": text_content,
        })

        extracted_files.append({
            "filename": filename[:150],
            "document_type": document_type,
            "pages": extracted["pages"],
            "text_truncated": extracted["text_truncated"],
        })

    event_id = reserve_usage(user["id"], user["plan"])

    try:
        result = await analyze_shipment(
            load_id=load_id.strip(),
            documents=documents,
            has_accessorial_charges=has_accessorial_charges,
        )

        report = result["report"]

        with get_connection() as db:
            cursor = db.execute(
                """
                INSERT INTO shipments(
                    user_id, load_id, status, report_json,
                    elapsed_seconds, tokens_used, phases_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user["id"],
                    load_id.strip(),
                    report["status"],
                    json.dumps(report, ensure_ascii=False),
                    float(result["elapsed_seconds"]),
                    int(result.get("tokens_used", 0)),
                    json.dumps(result.get("phases", []), ensure_ascii=False),
                    now_utc().isoformat(),
                ),
            )
            shipment_id = cursor.lastrowid

            db.execute(
                "UPDATE usage_events SET status = 'completed' WHERE id = ?",
                (event_id,),
            )

        return {
            "shipment_id": shipment_id,
            "report": report,
            "documents": extracted_files,
            "tool_calls": result["tool_calls"],
            "elapsed_seconds": result["elapsed_seconds"],
            "tokens_used": int(result.get("tokens_used", 0)),
            "phases": result.get("phases", []),
            "model": result["model"],
        }

    except HTTPException:
        finish_usage(event_id, "failed")
        raise
    except Exception:
        finish_usage(event_id, "failed")
        raise HTTPException(
            status_code=502,
            detail="No se pudo completar el análisis. No se guardó un informe.",
        )


@app.get("/shipments")
def list_shipments(user=Depends(current_user)):
    with get_connection() as db:
        rows = db.execute(
            """
            SELECT id, load_id, status, elapsed_seconds,
                   tokens_used, phases_json, created_at
            FROM shipments
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user["id"],),
        ).fetchall()

    shipments = []

    for row in rows:
        item = dict(row)
        item["phases"] = json.loads(item.pop("phases_json"))
        shipments.append(item)

    return {"shipments": shipments}


@app.get("/shipments/{shipment_id}")
def get_shipment(shipment_id: int, user=Depends(current_user)):
    with get_connection() as db:
        row = db.execute(
            """
            SELECT id, load_id, status, report_json,
                   elapsed_seconds, tokens_used, phases_json, created_at
            FROM shipments
            WHERE id = ? AND user_id = ?
            """,
            (shipment_id, user["id"]),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Envío no encontrado.")

    result = dict(row)
    result["report"] = json.loads(result.pop("report_json"))
    result["phases"] = json.loads(result.pop("phases_json"))
    return result


@app.on_event("startup")
def startup():
    init_db()
