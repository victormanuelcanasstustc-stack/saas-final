import json

from mcp_server.server import (
    check_required_documents,
    compare_shipment_documents,
    create_exception_report,
    validation_rules,
)


def test_detects_missing_documents():
    result = check_required_documents(
        json.dumps(["Rate Confirmation", "BOL"])
    )

    assert result["status"] == "missing_documents"
    assert "POD" in result["missing_documents"]
    assert "Carrier Invoice" in result["missing_documents"]


def test_requires_accessorial_receipt_when_charges_exist():
    result = check_required_documents(
        json.dumps([
            "Rate Confirmation",
            "BOL",
            "POD",
            "Carrier Invoice",
        ]),
        has_accessorial_charges=True,
    )

    assert "Accessorial Receipt" in result["missing_documents"]


def test_detects_different_load_ids():
    documents = [
        {"document_type": "BOL", "load_id": "LOAD-100"},
        {"document_type": "POD", "load_id": "LOAD-200"},
    ]

    result = compare_shipment_documents(json.dumps(documents))

    assert result["status"] == "discrepancies_found"
    assert result["discrepancies"][0]["field"] == "load_id"


def test_accepts_matching_documents():
    documents = [
        {
            "document_type": "BOL",
            "load_id": "LOAD-100",
            "total_amount": "1500.00",
        },
        {
            "document_type": "POD",
            "load_id": "LOAD-100",
            "total_amount": "1500.00",
        },
    ]

    result = compare_shipment_documents(json.dumps(documents))

    assert result["status"] == "no_detected_discrepancies"
    assert result["discrepancies"] == []


def test_generates_exception_report():
    result = create_exception_report(
        "LOAD-100",
        json.dumps(["POD"]),
        json.dumps([{"field": "total_amount"}]),
    )

    assert result["exception_count"] == 2
    assert result["status"] == "requires_review"
    assert result["requires_human_review"] is True


def test_validation_rules_resource():
    rules = json.loads(validation_rules())

    assert "Rate Confirmation" in rules["required_documents"]
    assert rules["limits"]["maximum_documents"] == 20
    assert "human_review" in rules
