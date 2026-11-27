import json
from decimal import Decimal, InvalidOperation
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("LoadProof AI")

MAX_INPUT_CHARS = 20000
MAX_OUTPUT_CHARS = 8000
MAX_DOCUMENTS = 20

REQUIRED_DOCUMENTS = [
    "Rate Confirmation",
    "BOL",
    "POD",
    "Carrier Invoice",
]

FIELD_LABELS = {
    "load_id": "Número de carga",
    "pickup_date": "Fecha de recogida",
    "delivery_date": "Fecha de entrega",
    "total_amount": "Importe total",
}


def _parse_json(value: str, expected_type: type) -> Any:
    if len(value) > MAX_INPUT_CHARS:
        raise ValueError("La entrada supera el límite permitido.")

    data = json.loads(value)

    if not isinstance(data, expected_type):
        raise ValueError("El formato de los datos no es válido.")

    return data


def _normalize(value: Any) -> str:
    return str(value).strip().casefold()


def _document_name(value: str) -> str:
    aliases = {
        "rate confirmation": "Rate Confirmation",
        "rate_confirmation": "Rate Confirmation",
        "bol": "BOL",
        "bill of lading": "BOL",
        "pod": "POD",
        "proof of delivery": "POD",
        "carrier invoice": "Carrier Invoice",
        "carrier_invoice": "Carrier Invoice",
        "accessorial receipt": "Accessorial Receipt",
        "accessorial_receipt": "Accessorial Receipt",
    }

    return aliases.get(value.strip().casefold(), value.strip())


def _bounded_result(data: dict) -> dict:
    encoded = json.dumps(data, ensure_ascii=False)

    if len(encoded) > MAX_OUTPUT_CHARS:
        return {
            "error": "El resultado supera el límite de respuesta.",
            "requires_human_review": True,
        }

    return data


@mcp.tool()
def check_required_documents(
    document_types_json: str,
    has_accessorial_charges: bool = False,
) -> dict:
    """Comprueba los documentos requeridos para un envío.

    document_types_json debe ser una lista JSON de nombres de documentos.
    Si hay cargos adicionales, también se requiere Accessorial Receipt.
    """

    try:
        received = _parse_json(document_types_json, list)

        if len(received) > MAX_DOCUMENTS:
            return {"error": "Se superó el máximo de documentos permitido."}

        received_names = {
            _document_name(str(item)).casefold()
            for item in received
        }

        required = list(REQUIRED_DOCUMENTS)

        if has_accessorial_charges:
            required.append("Accessorial Receipt")

        missing = [
            name for name in required
            if name.casefold() not in received_names
        ]

        return _bounded_result({
            "tool": "check_required_documents",
            "required_documents": required,
            "received_documents": sorted(received_names),
            "missing_documents": missing,
            "status": "missing_documents" if missing else "documents_present",
            "requires_human_review": True,
        })

    except (ValueError, json.JSONDecodeError) as error:
        return {"error": str(error), "requires_human_review": True}


@mcp.tool()
def compare_shipment_documents(documents_json: str) -> dict:
    """Compara campos comunes entre documentos de un mismo envío.

    Recibe una lista JSON de objetos con document_type y campos opcionales:
    load_id, pickup_date, delivery_date y total_amount.
    """

    try:
        documents = _parse_json(documents_json, list)

        if len(documents) > MAX_DOCUMENTS:
            return {"error": "Se superó el máximo de documentos permitido."}

        if len(documents) < 2:
            return {
                "error": "Se necesitan al menos dos documentos para comparar.",
                "requires_human_review": True,
            }

        if not all(isinstance(item, dict) for item in documents):
            return {
                "error": "Cada documento debe ser un objeto JSON.",
                "requires_human_review": True,
            }

        discrepancies = []

        for field, label in FIELD_LABELS.items():
            values = []

            for document in documents:
                value = document.get(field)

                if value is not None and str(value).strip():
                    values.append({
                        "document_type": str(
                            document.get("document_type", "Documento sin identificar")
                        )[:100],
                        "value": str(value).strip()[:200],
                    })

            distinct_values = {_normalize(item["value"]) for item in values}

            if len(distinct_values) > 1:
                discrepancies.append({
                    "field": field,
                    "label": label,
                    "values": values,
                    "issue": "Los valores no coinciden entre documentos.",
                })

        return _bounded_result({
            "tool": "compare_shipment_documents",
            "documents_compared": len(documents),
            "discrepancies": discrepancies,
            "status": "discrepancies_found" if discrepancies else "no_detected_discrepancies",
            "requires_human_review": True,
        })

    except (ValueError, json.JSONDecodeError) as error:
        return {"error": str(error), "requires_human_review": True}


@mcp.tool()
def create_exception_report(
    load_id: str,
    missing_documents_json: str,
    discrepancies_json: str,
) -> dict:
    """Genera un informe estructurado para revisión humana."""

    try:
        missing = _parse_json(missing_documents_json, list)
        discrepancies = _parse_json(discrepancies_json, list)

        if len(missing) > MAX_DOCUMENTS or len(discrepancies) > MAX_DOCUMENTS:
            return {"error": "El informe supera los límites permitidos."}

        report = {
            "tool": "create_exception_report",
            "load_id": str(load_id)[:100],
            "missing_documents": [str(item)[:100] for item in missing],
            "discrepancies": discrepancies,
            "exception_count": len(missing) + len(discrepancies),
            "status": (
                "requires_review"
                if missing or discrepancies
                else "no_detected_exceptions"
            ),
            "requires_human_review": True,
            "notice": (
                "Este informe es una revisión inicial. "
                "Una persona debe verificar los documentos antes de facturar."
            ),
        }

        return _bounded_result(report)

    except (ValueError, json.JSONDecodeError) as error:
        return {"error": str(error), "requires_human_review": True}


@mcp.resource("loadproof://validation-rules")
def validation_rules() -> str:
    """Reglas documentales utilizadas por LoadProof AI."""

    rules = {
        "product": "LoadProof AI",
        "required_documents": REQUIRED_DOCUMENTS,
        "conditional_documents": {
            "Accessorial Receipt": "Requerido cuando existen cargos adicionales."
        },
        "comparison_fields": list(FIELD_LABELS.keys()),
        "limits": {
            "maximum_documents": MAX_DOCUMENTS,
            "maximum_input_characters": MAX_INPUT_CHARS,
            "maximum_output_characters": MAX_OUTPUT_CHARS,
        },
        "human_review": (
            "Los resultados son una revisión inicial. "
            "No se autoriza facturación automática."
        ),
    }

    return json.dumps(rules, indent=2, ensure_ascii=False)


@mcp.tool()
def extract_document_text(
    file_path: str,
) -> dict:
    """Extrae texto de un PDF local autorizado para revisión documental."""

    from pathlib import Path
    from mcp_server.pdf_extractor import extract_pdf_text

    path = Path(file_path)

    if not path.is_file():
        return {
            "success": False,
            "error": "No se encontró el archivo.",
            "requires_human_review": True,
        }

    try:
        if path.stat().st_size > 5 * 1024 * 1024:
            return {
                "success": False,
                "error": "El archivo supera el límite de 5 MB.",
                "requires_human_review": True,
            }

        result = extract_pdf_text(
            path.read_bytes(),
            path.name,
        )

        return result

    except OSError:
        return {
            "success": False,
            "error": "No fue posible leer el archivo.",
            "requires_human_review": True,
        }

if __name__ == "__main__":
    mcp.run(transport="stdio")
