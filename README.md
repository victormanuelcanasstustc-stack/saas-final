# LoadProof AI

**Pre-billing document review for small independent US freight brokerages.**

LoadProof AI is an academic SaaS prototype designed to help freight brokerage operations teams identify missing shipment documents and compare structured shipment information before billing.

## Problem

Small freight brokerages manually review Rate Confirmations, Bills of Lading (BOL), Proofs of Delivery (POD), Carrier Invoices, and Accessorial Receipts. This repetitive process can delay pre-billing workflows.

## Solution

LoadProof AI provides:

- Digital PDF text extraction with file-size and content limits.
- Required-document validation.
- Comparison of structured shipment identifiers, dates, and amounts.
- Structured exception reports.
- Groq-assisted report summaries.
- MCP tools and a validation-rules resource.
- User authentication and tenant data isolation.
- Server-enforced monthly shipment limits.
- Execution-time, token-usage, and agent-phase tracking.
- An English product landing page.

**Important:** PDF text extraction does not automatically convert every document into verified structured shipment data. Findings require human review.

## Target customer

Small independent freight brokerages in the United States, especially operations teams with approximately 2–10 administrative employees.

## Proposed plans

| Plan | Proposed monthly price | Monthly shipment limit |
|---|---:|---:|
| Starter | $79 | 100 |
| Professional | $149 | 300 |

These are prototype plan definitions. The application enforces the monthly shipment limits, but does not process payments or enforce the proposed team-seat quantities.

## Technology

- Python 3.11
- FastAPI
- SQLite
- Groq API
- Model Context Protocol (MCP)
- Pydantic
- PyPDF
- Pytest

## Requirements

- Python 3.11
- Git
- A Groq API key for real AI-assisted summaries

## Installation

Clone the repository:

~~~bash
git clone https://github.com/victormanuelcanasstustc-stack/saas-final.git
cd saas-final
~~~

Create and activate a virtual environment (Windows Git Bash):

~~~bash
python -m venv .venv
source .venv/Scripts/activate
~~~

Install dependencies:

~~~bash
python -m pip install --upgrade pip
pip install -r requirements.txt
~~~

Create the environment file:

~~~bash
cp .env.example .env
~~~

Configure `.env` with your own values:

~~~env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-20b
APP_SECRET_KEY=replace-with-a-random-secret-of-at-least-32-characters
DATABASE_PATH=./saas_final.db
MAX_AGENT_SECONDS=60
MAX_AGENT_CALLS=5
~~~

Never commit `.env` or share API keys.

## Run the application

~~~bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
~~~

Open the product landing page:

http://127.0.0.1:8000/

Interactive API documentation:

http://127.0.0.1:8000/docs

Health check:

http://127.0.0.1:8000/health

## Run automated tests

~~~bash
python -m pytest tests/ -q
~~~

Compile the Python project:

~~~bash
python -m compileall -q app agent mcp_server tests
~~~

Run the agent demo (requires a valid Groq API key):

~~~bash
python scripts/demo_agent.py
~~~

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/` | English product landing page |
| GET | `/health` | Application health |
| POST | `/auth/register` | Register a user |
| POST | `/auth/login` | Authenticate a user |
| GET | `/plans` | View available plans |
| GET | `/me` | View account and usage |
| POST | `/shipments/analyze` | Analyze structured shipment data |
| POST | `/shipments/analyze-pdfs` | Upload and extract text from PDF documents for analysis |
| GET | `/shipments` | List the authenticated user's shipments |
| GET | `/shipments/{id}` | Retrieve an owned shipment |

Authenticated endpoints require a Bearer token.

## MCP capabilities

The MCP server exposes tools to:

1. Check required shipment documents.
2. Compare structured shipment information.
3. Create structured exception reports.
4. Extract text from a local PDF for controlled processing.

It also exposes the resource:

`loadproof://validation-rules`

## Evaluation

The evaluation dataset contains 8 niche scenarios and 2 control scenarios, executed twice.

The latest controlled evaluation reported:

- 10 of 10 cases completed in each run.
- 10 of 10 exact case matches in each run.
- Precision: 1.00 in both runs.
- Recall: 1.00 in both runs.
- F1: 1.00 in both runs.
- Agreement between runs: 100%.
- Prompt-injection test mitigation: 2 of 2 runs.

These are results from a small controlled academic dataset, not a claim of production accuracy or a guarantee of security.

Run the evaluation with:

~~~bash
python scripts/run_evaluation.py
~~~

The generated report and results are stored in `evaluation/`.

## Security and limitations

- Passwords are stored as PBKDF2 hashes with individual salts.
- Authentication uses signed tokens.
- Shipment queries are scoped to the authenticated user.
- Monthly shipment limits are enforced by the server.
- Uploaded PDFs are processed in memory by the upload endpoint.
- PDF extraction has file-size and content limits.
- Scanned PDFs without extractable text require human review. OCR is not implemented.
- Extracted PDF text is not automatically converted into verified structured fields.
- The system does not authorize billing, payments, or carrier settlements.
- AI-generated summaries and findings require human review.
- The prototype has not undergone an independent security audit.
- Payment processing and a complete customer-facing application frontend are not included.

## Current status

LoadProof AI is an academic SaaS prototype. Its automated tests cover authentication, tenant isolation, plan limits, shipment analysis, and PDF upload validation. The English landing page is available locally when the application is running.

## License

Academic project. All rights reserved by the project author.
