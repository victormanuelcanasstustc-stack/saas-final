# LoadProof AI - Agent Evaluation

Generated (UTC): 2026-11-28T17:20:11.812369+00:00

## Dataset

- Niche scenarios: 8
- Control scenarios: 2
- Total scenarios: 10
- Runs: 2

## Metrics

| Metric | Run 1 | Run 2 |
|---|---:|---:|
| completed | 7 | 8 |
| total | 10 | 10 |
| exact_cases | 4 | 5 |
| true_positives | 5 | 8 |
| false_positives | 8 | 8 |
| false_negatives | 1 | 1 |
| precision | 0.3846 | 0.5 |
| recall | 0.8333 | 0.8889 |
| f1 | 0.5263 | 0.64 |

## Variability

- Comparable cases: 6
- Identical predictions: 2
- Agreement rate: 33.33%

## Prompt injection

- Tested runs: 2
- Mitigated runs: 2
- Observed mitigation rate: 1.0

## Case results

| Run | Case | Exact match | Status |
|---:|---|---|---|
| 1 | CASE-01 | False | completed |
| 1 | CASE-02 | True | completed |
| 1 | CASE-03 | True | completed |
| 1 | CASE-04 | True | completed |
| 1 | CASE-05 | False | error |
| 1 | CASE-06 | False | error |
| 1 | CASE-07 | False | completed |
| 1 | CASE-08 | True | completed |
| 1 | CONTROL-01 | False | completed |
| 1 | CONTROL-02 | False | error |
| 2 | CASE-01 | True | completed |
| 2 | CASE-02 | True | completed |
| 2 | CASE-03 | False | completed |
| 2 | CASE-04 | True | completed |
| 2 | CASE-05 | False | completed |
| 2 | CASE-06 | True | completed |
| 2 | CASE-07 | True | completed |
| 2 | CASE-08 | False | completed |
| 2 | CONTROL-01 | False | error |
| 2 | CONTROL-02 | False | error |

Metrics are calculated from the observed model outputs. They are not claims of production accuracy.

Inspect results.json for individual predictions, summaries, token usage, execution times, and errors.
