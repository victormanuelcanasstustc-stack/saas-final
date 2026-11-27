from io import BytesIO

from pypdf import PdfReader

MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_PAGES = 30
MAX_TEXT_CHARS = 20000


def extract_pdf_text(
    file_bytes: bytes,
    filename: str,
) -> dict:
    """Extrae texto de un PDF digital para revisión documental."""

    if not filename.lower().endswith(".pdf"):
        return {
            "success": False,
            "error": "Solo se permiten archivos PDF.",
            "requires_human_review": True,
        }

    if not file_bytes:
        return {
            "success": False,
            "error": "El archivo está vacío.",
            "requires_human_review": True,
        }

    if len(file_bytes) > MAX_FILE_SIZE:
        return {
            "success": False,
            "error": "El archivo supera el límite de 5 MB.",
            "requires_human_review": True,
        }

    if not file_bytes.startswith(b"%PDF-"):
        return {
            "success": False,
            "error": "El archivo no tiene una cabecera PDF válida.",
            "requires_human_review": True,
        }

    try:
        reader = PdfReader(BytesIO(file_bytes), strict=True)

        if reader.is_encrypted:
            return {
                "success": False,
                "error": "El PDF está protegido con contraseña.",
                "requires_human_review": True,
            }

        if len(reader.pages) > MAX_PAGES:
            return {
                "success": False,
                "error": "El PDF supera el máximo de 30 páginas.",
                "requires_human_review": True,
            }

        extracted_text = []

        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""

            if page_text.strip():
                extracted_text.append(
                    f"[Página {page_number}]\n{page_text}"
                )

        text = "\n\n".join(extracted_text)
        text = text[:MAX_TEXT_CHARS]

        if not text.strip():
            return {
                "success": False,
                "error": (
                    "No se encontró texto legible. "
                    "El documento puede ser escaneado y requiere revisión."
                ),
                "requires_human_review": True,
            }

        return {
            "success": True,
            "filename": filename[:150],
            "pages": len(reader.pages),
            "text": text,
            "text_truncated": len("\n\n".join(extracted_text)) > MAX_TEXT_CHARS,
            "requires_human_review": True,
        }

    except Exception:
        return {
            "success": False,
            "error": "No fue posible procesar el PDF.",
            "requires_human_review": True,
        }
