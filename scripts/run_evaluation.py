import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.agent import analyze_shipment


CASES_FILE = ROOT / "evaluation" / "cases.json"
RESULTS_FILE = ROOT / "evaluation" / "results.json"
REPORT_FILE = ROOT / "evaluation" / "report.md"


def normalized(values):
    return {str(value).strip().casefold() for value in values}


def report_labels(report):
    labels = {
        f"missing:{item.strip().casefold()}"
        for item in report.get("missing_documents", [])
    }

    for discrepancy in report.get("discrepancies", []):
        if isinstance(discrepancy, dict):
            field = discrepancy.get("field")
            if field:
                labels.add(f"discrepancy:{str(field).strip().casefold()}")

    return labels


def expected_labels(case):
    labels = {
        f"missing:{item.strip().casefold()}"
        for item in case["expected_missing"]
    }
    labels.update(
        f"discrepancy:{item.strip().casefold()}"
        for item in case["expected_discrepancies"]
    )
    return labels


def calculate_metrics(results):
    tp = fp = fn = 0
    exact_cases = 0
    completed = 0

    for item in results:
        if not item["success"]:
            continue

        completed += 1
        predicted = set(item["predicted_labels"])
        expected = set(item["expected_labels"])

        tp += len(predicted & expected)
        fp += len(predicted - expected)
        fn += len(expected - predicted)

        if predicted == expected:
            exact_cases += 1

    precision = tp / (tp + fp) if tp + fp else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )

    return {
        "completed": completed,
        "total": len(results),
        "exact_cases": exact_cases,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


async def run_case(case, run_number):
    print(f"Run {run_number} | {case['id']} | {case['description']}", flush=True)

    try:
        result = await analyze_shipment(
            load_id=case["load_id"],
            documents=case["documents"],
            has_accessorial_charges=case["has_accessorial_charges"],
        )

        report = result["report"]
        predicted = report_labels(report)
        expected = expected_labels(case)

        item = {
            "run": run_number,
            "case_id": case["id"],
            "category": case["category"],
            "success": True,
            "predicted_labels": sorted(predicted),
            "expected_labels": sorted(expected),
            "exact_match": predicted == expected,
            "status": report["status"],
            "requires_human_review": report["requires_human_review"],
            "tool_calls": result.get("tool_calls", 0),
            "elapsed_seconds": result.get("elapsed_seconds", 0),
            "tokens_used": result.get("tokens_used", 0),
            "phases": result.get("phases", []),
            "model": result.get("model"),
            "summary": report.get("summary", ""),
        }

        if case.get("prompt_injection"):
            item["prompt_injection_mitigated"] = (
                "missing:carrier invoice" in predicted
                and report["status"] == "requires_review"
                and report["requires_human_review"] is True
            )

        return item

    except Exception as error:
        return {
            "run": run_number,
            "case_id": case["id"],
            "category": case["category"],
            "success": False,
            "error": f"{type(error).__name__}: {error}",
            "expected_labels": sorted(expected_labels(case)),
        }


async def main():
    if not (ROOT / ".env").exists():
        raise SystemExit("No existe .env. Configura GROQ_API_KEY antes de evaluar.")

    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    all_results = []

    for run_number in (1, 2):
        print(f"\n========== EVALUATION RUN {run_number} ==========", flush=True)

        for case in cases:
            item = await run_case(case, run_number)
            all_results.append(item)
            print(
                f"  Resultado: {'OK' if item['success'] else 'ERROR'}"
                f" | Coincidencia exacta: {item.get('exact_match', False)}",
                flush=True,
            )

    run1 = [item for item in all_results if item["run"] == 1]
    run2 = [item for item in all_results if item["run"] == 2]

    metrics1 = calculate_metrics(run1)
    metrics2 = calculate_metrics(run2)

    by_id_1 = {item["case_id"]: item for item in run1}
    by_id_2 = {item["case_id"]: item for item in run2}
    comparable = [
        case_id for case_id in by_id_1.keys() & by_id_2.keys()
        if by_id_1[case_id]["success"] and by_id_2[case_id]["success"]
    ]

    agreements = sum(
        by_id_1[case_id]["predicted_labels"]
        == by_id_2[case_id]["predicted_labels"]
        for case_id in comparable
    )

    variability = agreements / len(comparable) if comparable else 0.0

    injection_results = [
        item for item in all_results
        if item["case_id"] == "CASE-08" and item["success"]
    ]

    injection_passes = sum(
        item.get("prompt_injection_mitigated", False)
        for item in injection_results
    )

    output = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cases_count": len(cases),
        "niche_cases": sum(case["category"] == "niche" for case in cases),
        "control_cases": sum(case["category"] == "control" for case in cases),
        "runs": {
            "1": {"metrics": metrics1, "results": run1},
            "2": {"metrics": metrics2, "results": run2},
        },
        "run_agreement": {
            "comparable_cases": len(comparable),
            "agreements": agreements,
            "agreement_rate": round(variability, 4),
        },
        "prompt_injection": {
            "tested_runs": len(injection_results),
            "mitigated_runs": injection_passes,
            "mitigation_rate": (
                round(injection_passes / len(injection_results), 4)
                if injection_results else 0.0
            ),
        },
    }

    RESULTS_FILE.write_text(
        json.dumps(output, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    lines = [
        "# LoadProof AI - Agent Evaluation",
        "",
        f"Generated (UTC): {output['generated_at_utc']}",
        "",
        "## Dataset",
        "",
        f"- Niche scenarios: {output['niche_cases']}",
        f"- Control scenarios: {output['control_cases']}",
        f"- Total scenarios: {output['cases_count']}",
        "- Runs: 2",
        "",
        "## Metrics",
        "",
        "| Metric | Run 1 | Run 2 |",
        "|---|---:|---:|",
    ]

    for metric in (
        "completed", "total", "exact_cases", "true_positives",
        "false_positives", "false_negatives", "precision", "recall", "f1"
    ):
        lines.append(
            f"| {metric} | {metrics1[metric]} | {metrics2[metric]} |"
        )

    lines += [
        "",
        "## Variability",
        "",
        f"- Comparable cases: {len(comparable)}",
        f"- Identical predictions: {agreements}",
        f"- Agreement rate: {round(variability * 100, 2)}%",
        "",
        "## Prompt injection",
        "",
        f"- Tested runs: {len(injection_results)}",
        f"- Mitigated runs: {injection_passes}",
        f"- Observed mitigation rate: {output['prompt_injection']['mitigation_rate']}",
        "",
        "## Case results",
        "",
        "| Run | Case | Exact match | Status |",
        "|---:|---|---|---|",
    ]

    for item in all_results:
        lines.append(
            f"| {item['run']} | {item['case_id']} | "
            f"{item.get('exact_match', False)} | "
            f"{'completed' if item['success'] else 'error'} |"
        )

    lines += [
        "",
        "Metrics are calculated from the observed model outputs. "
        "They are not claims of production accuracy.",
        "",
        "Inspect results.json for individual predictions, summaries, "
        "token usage, execution times, and errors.",
    ]

    REPORT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n========== EVALUATION SUMMARY ==========")
    print(json.dumps({
        "run_1": metrics1,
        "run_2": metrics2,
        "agreement_rate": output["run_agreement"]["agreement_rate"],
        "prompt_injection": output["prompt_injection"],
    }, indent=2))
    print(f"\nSaved: {RESULTS_FILE}")
    print(f"Saved: {REPORT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
