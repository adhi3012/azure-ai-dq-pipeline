# Azure AI Data Quality Pipeline

An Azure Functions-based data quality (DQ) pipeline that automatically validates CSV files from Azure Blob Storage and generates AI-powered reports using Claude (Anthropic). Designed with **privacy-first** principles — PII and financial data are never sent to the AI.

---

## What It Does

1. **Triggered by ADF (Azure Data Factory)** via HTTP request with a blob file name
2. **Reads a CSV** from the `raw-data` container in Azure Blob Storage
3. **Auto-detects PII columns** (name, email, phone, aadhar, etc.) and **financial columns** (amount, salary, revenue, etc.) by pattern matching
4. **Runs data quality checks** — null counts, duplicates, data types, numeric stats — with sensitive columns masked
5. **Sends only statistics** (never raw values) to Claude AI for analysis
6. **Generates a DQ report** with quality score, issues, and fix recommendations
7. **Saves the report** to the `dq-reports` container in Blob Storage

---

## Project Structure

```
azure-ai-dq-pipeline/
├── function_app.py      # Main Azure Function logic
├── host.json            # Azure Functions host config
├── requirements.txt     # Python dependencies
├── test_data.csv        # Sample CSV for testing
└── .vscode/             # VS Code settings
```

---

## Privacy & Security

- **PII columns** (name, email, phone, pan, aadhar, etc.) → only statistics sent to AI, no actual values
- **Financial columns** (amount, salary, revenue, etc.) → values bucketed into ranges (e.g. `low_range`, `high_range`), never sent as-is
- **Standard columns** → full analysis with statistics

---

## Setup

### Prerequisites

- Azure subscription
- Azure Storage Account with `raw-data` and `dq-reports` containers
- Anthropic API key

### Environment Variables

Set these in your Azure Function App settings (or `.env` locally):

```
AZURE_STORAGE_CONNECTION=<your Azure Storage connection string>
ANTHROPIC_API_KEY=<your Anthropic API key>
```

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Deploy

Deploy using Azure Functions Core Tools or VS Code Azure extension:

```bash
func azure functionapp publish <your-function-app-name>
```

---

## Usage

Trigger the function via HTTP POST (e.g. from ADF):

```bash
POST /api/dqpipeline
Content-Type: application/json

{
  "blob_name": "your-file.csv"
}
```

### Sample Response

```json
{
  "status": "success",
  "report": "your-file_report.txt",
  "total_rows": 1000,
  "total_nulls": 42,
  "pii_columns_detected": ["email", "phone"],
  "financial_columns_detected": ["salary", "amount"]
}
```

The full AI-generated report is saved to `dq-reports/your-file_report.txt` in Blob Storage.

---

## Tech Stack

- **Azure Functions** (Python v2)
- **Azure Blob Storage**
- **Azure Data Factory** (as trigger)
- **Anthropic Claude** (AI report generation)
- **Pandas** (data processing)

---

## License

MIT
