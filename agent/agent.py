import asyncio
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from groq import Groq
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

MAX_AGENT_SECONDS = int(os.getenv("MAX_AGENT_SECONDS", "60"))
MAX_AGENT_CALLS = int(os.getenv("MAX_AGENT_CALLS", "5"))
MAX_INPUT_CHARS = 15000

MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")


class AgentReport(BaseModel):
    load_id: str
    status: Literal["requires_review", "no_detected_exceptions"]
    summary: str = Field(max_length=1000)
    missing_documents: list[str] = Field(default_factory=list)
    discrepancies: list[dict] = Field(default_factory=list)
    requires_human_review: Literal[True] = True


def validate_input(load_id, documents, has_accessorial_charges):
    if not isinstance(load_id, str) or not load_id.strip():
        raise ValueError("El número de carga es obligatorio.")

    if not isinstance(documents, list) or not documents:
        raise ValueError("Se necesita una lista de documentos.")

    if len(documents) > 20:
        raise ValueError("Se permiten como máximo 20 documentos.")

    if not isinstance(has_accessorial_charges, bool):
        raise ValueError("El indicador de cargos adicionales debe ser booleano.")

    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("Cada documento debe ser un objeto.")

        if not isinstance(document.get("document_type"), str):
            raise ValueError("Cada documento necesita document_type.")

    serialized = json.dumps(documents, ensure_ascii=False)

    if len(serialized) > MAX_INPUT_CHARS:
        raise ValueError("Los datos superan el límite de entrada.")

    return serialized


def read_tool_result(result) -> dict:
    if getattr(result, "isError", False):
        details = [
            item.text
            for item in (getattr(result, "content", None) or [])
            if hasattr(item, "text")
        ]
        raise RuntimeError(
            "La herramienta MCP devolvió un error: "
            + " | ".join(details)
        )

    structured = getattr(result, "structuredContent", None)

    if structured is not None:
        if isinstance(structured, dict):
            return structured
        raise RuntimeError("La respuesta estructurada MCP no es un objeto.")

    texts = [
        item.text
        for item in (getattr(result, "content", None) or [])
        if hasattr(item, "text")
    ]

    if not texts:
        raise RuntimeError("La herramienta MCP no devolvió contenido.")

    try:
        data = json.loads("\n".join(texts))
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "La respuesta MCP no contiene JSON válido."
        ) from error

    if not isinstance(data, dict):
        raise RuntimeError("La respuesta MCP no es un objeto JSON.")

    return data


def validate_tool_payload(data: dict, tool_name: str) -> dict:
    if not isinstance(data, dict):
        raise RuntimeError(f"Respuesta inválida de {tool_name}.")

    if data.get("error"):
        raise RuntimeError(
            f"{tool_name}: {str(data['error'])[:500]}"
        )

    return data


def fallback_summary(missing_documents, discrepancies):
    parts = []

    if missing_documents:
        parts.append(
            "Documentos faltantes: " + ", ".join(missing_documents) + "."
        )

    if discrepancies:
        labels = [
            str(item.get("label") or item.get("field") or "campo no identificado")
            for item in discrepancies
        ]
        parts.append(
            "Discrepancias detectadas: " + ", ".join(labels) + "."
        )

    if not parts:
        parts.append(
            "No se detectaron documentos faltantes ni discrepancias "
            "en los datos recibidos."
        )

    parts.append("Se requiere revisión humana antes de cualquier facturación.")

    return " ".join(parts)[:1000]


async def generate_summary(
    client,
    load_id,
    missing_documents,
    discrepancies,
):
    facts = {
        "load_id": load_id,
        "missing_documents": missing_documents,
        "discrepancies": discrepancies,
        "human_review_required": True,
    }

    response = await asyncio.to_thread(
        client.chat.completions.create,
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "You write concise summaries for a freight document "
                    "validation report. Use only the verified JSON facts "
                    "provided by the application. Do not add, remove, or "
                    "reinterpret missing documents or discrepancies. "
                    "Do not authorize payment or billing. Human review "
                    "is always required. Return only a short summary."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(facts, ensure_ascii=False),
            },
        ],
        max_completion_tokens=300,
    )

    usage = getattr(response, "usage", None)
    tokens = int(getattr(usage, "total_tokens", 0) or 0) if usage else 0

    content = response.choices[0].message.content

    if not content or not content.strip():
        raise RuntimeError("Groq devolvió un resumen vacío.")

    return content.strip()[:1000], tokens


async def analyze_shipment(
    load_id: str,
    documents: list,
    has_accessorial_charges: bool = False,
):
    started = time.monotonic()
    calls = 0
    total_tokens = 0
    phases = ["input_validation"]

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError("No se configuró GROQ_API_KEY.")

    documents_json = validate_input(
        load_id,
        documents,
        has_accessorial_charges,
    )

    phases.append("input_validated")

    if MAX_AGENT_CALLS < 2:
        raise RuntimeError(
            "MAX_AGENT_CALLS debe permitir al menos dos llamadas MCP."
        )

    client = Groq(
        api_key=api_key,
        timeout=MAX_AGENT_SECONDS,
    )

    document_types_json = json.dumps(
        [item["document_type"] for item in documents],
        ensure_ascii=False,
    )

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=str(ROOT),
        env=os.environ.copy(),
    )

    try:
        async with asyncio.timeout(MAX_AGENT_SECONDS):
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    phases.append("mcp_connected")

                    available = {
                        tool.name
                        for tool in (await session.list_tools()).tools
                    }

                    required_tools = {
                        "check_required_documents",
                        "compare_shipment_documents",
                        "create_exception_report",
                    }

                    if not required_tools.issubset(available):
                        raise RuntimeError(
                            "Faltan herramientas MCP necesarias."
                        )

                    # 1. Verificación determinista de documentos obligatorios.
                    calls += 1
                    result = await session.call_tool(
                        "check_required_documents",
                        arguments={
                            "document_types_json": document_types_json,
                            "has_accessorial_charges": has_accessorial_charges,
                        },
                    )

                    document_check = validate_tool_payload(
                        read_tool_result(result),
                        "check_required_documents",
                    )

                    missing_documents = document_check.get("missing_documents")

                    if not isinstance(missing_documents, list):
                        raise RuntimeError(
                            "MCP devolvió una lista de documentos faltantes inválida."
                        )

                    missing_documents = [
                        str(item) for item in missing_documents
                    ]

                    phases.append("tool:check_required_documents")

                    # 2. Comparación determinista de los campos disponibles.
                    discrepancies = []

                    if len(documents) >= 2:
                        calls += 1

                        result = await session.call_tool(
                            "compare_shipment_documents",
                            arguments={
                                "documents_json": documents_json,
                            },
                        )

                        comparison = validate_tool_payload(
                            read_tool_result(result),
                            "compare_shipment_documents",
                        )

                        discrepancies = comparison.get("discrepancies")

                        if not isinstance(discrepancies, list):
                            raise RuntimeError(
                                "MCP devolvió una lista de discrepancias inválida."
                            )

                        phases.append("tool:compare_shipment_documents")
                    else:
                        phases.append(
                            "comparison_skipped_insufficient_documents"
                        )

                    # 3. El informe MCP recibe los resultados verificados.
                    if calls >= MAX_AGENT_CALLS:
                        raise RuntimeError(
                            "Se alcanzó el límite de llamadas MCP."
                        )

                    calls += 1

                    result = await session.call_tool(
                        "create_exception_report",
                        arguments={
                            "load_id": load_id,
                            "missing_documents_json": json.dumps(
                                missing_documents,
                                ensure_ascii=False,
                            ),
                            "discrepancies_json": json.dumps(
                                discrepancies,
                                ensure_ascii=False,
                            ),
                        },
                    )

                    exception_report = validate_tool_payload(
                        read_tool_result(result),
                        "create_exception_report",
                    )

                    phases.append("tool:create_exception_report")

                    # Las listas finales proceden del informe MCP.
                    final_missing = exception_report.get("missing_documents")
                    final_discrepancies = exception_report.get("discrepancies")

                    if not isinstance(final_missing, list):
                        raise RuntimeError(
                            "El informe MCP contiene documentos faltantes inválidos."
                        )

                    if not isinstance(final_discrepancies, list):
                        raise RuntimeError(
                            "El informe MCP contiene discrepancias inválidas."
                        )

                    final_missing = [str(item) for item in final_missing]

                    status = (
                        "requires_review"
                        if final_missing or final_discrepancies
                        else "no_detected_exceptions"
                    )

                    # 4. Groq redacta el resumen, pero no decide los resultados.
                    try:
                        summary, tokens = await generate_summary(
                            client,
                            load_id,
                            final_missing,
                            final_discrepancies,
                        )
                        total_tokens += tokens
                        phases.append("groq_summary_generated")

                    except Exception:
                        summary = fallback_summary(
                            final_missing,
                            final_discrepancies,
                        )
                        phases.append("groq_summary_fallback")

                    report = AgentReport(
                        load_id=load_id,
                        status=status,
                        summary=summary,
                        missing_documents=final_missing,
                        discrepancies=final_discrepancies,
                        requires_human_review=True,
                    )

                    phases.append("report_validated")

                    return {
                        "report": report.model_dump(),
                        "tool_calls": calls,
                        "elapsed_seconds": round(
                            time.monotonic() - started,
                            2,
                        ),
                        "tokens_used": total_tokens,
                        "phases": phases,
                        "model": MODEL,
                    }

    except TimeoutError as error:
        raise RuntimeError(
            "La ejecución superó el tiempo máximo permitido."
        ) from error

    except Exception as error:
        detail = "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )

        raise RuntimeError(
            "Error durante la ejecución del agente/MCP: "
            + detail[-2500:]
        ) from error
