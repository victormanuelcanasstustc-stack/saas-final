import asyncio
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.agent import analyze_shipment


async def main():
    documents = [
        {
            "document_type": "Rate Confirmation",
            "load_id": "DEMO-100",
            "pickup_date": "2026-11-25",
            "total_amount": "1500.00",
        },
        {
            "document_type": "BOL",
            "load_id": "DEMO-100",
            "pickup_date": "2026-11-25",
        },
        {
            "document_type": "POD",
            "load_id": "DEMO-100",
            "total_amount": "1500.00",
        },
    ]

    try:
        print("Iniciando demostración de LoadProof AI...", flush=True)

        result = await analyze_shipment(
            load_id="DEMO-100",
            documents=documents,
            has_accessorial_charges=False,
        )

        print(json.dumps(result, indent=2, ensure_ascii=False))

    except Exception as error:
        print("\nLa demostración no pudo completarse.", flush=True)
        print("Tipo de error:", type(error).__name__)
        print("Detalle:", str(error))
        print("\n===== TRAZA COMPLETA DEL ERROR =====")
        traceback.print_exception(
            type(error),
            error,
            error.__traceback__,
        )


if __name__ == "__main__":
    asyncio.run(main())
