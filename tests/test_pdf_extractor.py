from io import BytesIO

from pypdf import PdfWriter

from mcp_server.pdf_extractor import extract_pdf_text


def create_pdf_with_text(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)

    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(50, 200, text)
    pdf.save()

    return buffer.getvalue()


def test_rejects_non_pdf():
    result = extract_pdf_text(b"texto", "documento.txt")

    assert result["success"] is False
    assert "PDF" in result["error"]


def test_rejects_empty_file():
    result = extract_pdf_text(b"", "documento.pdf")

    assert result["success"] is False


def test_rejects_invalid_pdf():
    result = extract_pdf_text(b"%PDF-archivo-invalido", "documento.pdf")

    assert result["success"] is False


def test_rejects_file_over_limit():
    from mcp_server.pdf_extractor import MAX_FILE_SIZE

    result = extract_pdf_text(
        b"%PDF-" + b"x" * MAX_FILE_SIZE,
        "documento.pdf",
    )

    assert result["success"] is False
    assert "5 MB" in result["error"]
