import azure.functions as func
import logging
import json
import pandas as pd
import anthropic
import os
from io import StringIO
from azure.storage.blob import BlobServiceClient

app = func.FunctionApp()

CONN_STRING = os.environ["AZURE_STORAGE_CONNECTION"]
ANTHROPIC_KEY = os.environ["ANTHROPIC_API_KEY"]

# PII column patterns
SENSITIVE_PATTERNS = [
    'name', 'email', 'phone', 'mobile',
    'address', 'pan', 'aadhar', 'account',
    'password', 'salary', 'card',
    'ssn', 'dob', 'birth', 'gender'
]

# Financial column patterns
FINANCIAL_PATTERNS = [
    'budget', 'revenue', 'sales', 'profit',
    'loss', 'cost', 'price', 'invoice',
    'payment', 'transaction', 'balance',
    'commission', 'bonus', 'tax', 'gst',
    'amount'
]


@app.function_name(name="DQPipeline")
@app.route(route="dqpipeline", auth_level=func.AuthLevel.ANONYMOUS)
def main(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("DQ Pipeline triggered")
    try:
        # 1. Get blob name from ADF request
        req_body = req.get_json()
        blob_name = req_body.get('blob_name')
        logging.info(f"Processing: {blob_name}")

        # 2. Read CSV from Blob Storage
        blob_service = BlobServiceClient.from_connection_string(
            CONN_STRING
        )
        blob_client = blob_service.get_blob_client(
            container="raw-data",
            blob=blob_name
        )
        content = blob_client.download_blob().readall().decode('utf-8')
        df = pd.read_csv(StringIO(content))
        logging.info(f"Loaded {len(df)} rows, {len(df.columns)} columns")

        # 3. Detect PII and Financial columns
        pii_columns = detect_pii_columns(df.columns.tolist())
        financial_columns = detect_financial_columns(
            df.columns.tolist()
        )
        logging.info(f"PII columns detected: {pii_columns}")
        logging.info(f"Financial columns detected: {financial_columns}")

        # 4. Run DQ checks (PII and financial aware)
        dq_results = run_dq_checks(df, pii_columns, financial_columns)

        # 5. Get Claude AI Report (no PII sent!)
        ai_report = get_claude_report(
            dq_results,
            df.columns.tolist(),
            pii_columns,
            financial_columns,
            blob_name
        )

        # 6. Save report to dq-reports container
        report_name = blob_name.replace('.csv', '_report.txt')
        report_client = blob_service.get_blob_client(
            container="dq-reports",
            blob=report_name
        )
        report_client.upload_blob(ai_report, overwrite=True)
        logging.info(f"Report saved: {report_name}")

        # 7. Return success to ADF
        return func.HttpResponse(
            json.dumps({
                "status": "success",
                "report": report_name,
                "total_rows": len(df),
                "total_nulls": int(df.isnull().sum().sum()),
                "pii_columns_detected": pii_columns,
                "financial_columns_detected": financial_columns
            }),
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.error(f"Pipeline failed: {str(e)}")
        return func.HttpResponse(
            json.dumps({
                "status": "error",
                "message": str(e)
            }),
            status_code=500
        )


def detect_pii_columns(columns):
    """Auto detect PII columns by name patterns"""
    pii_cols = []
    for col in columns:
        if any(p in col.lower() for p in SENSITIVE_PATTERNS):
            pii_cols.append(col)
    return pii_cols


def detect_financial_columns(columns):
    """Auto detect financial columns by name patterns"""
    fin_cols = []
    for col in columns:
        if any(p in col.lower() for p in FINANCIAL_PATTERNS):
            fin_cols.append(col)
    return fin_cols


def bucket_financial_value(value):
    """Convert real amounts to ranges — never send actual values to AI"""
    try:
        val = float(value)
        if val < 0:           return "negative_value"
        elif val < 10000:     return "very_low_range"
        elif val < 100000:    return "low_range"
        elif val < 1000000:   return "medium_range"
        elif val < 10000000:  return "high_range"
        else:                 return "very_high_range"
    except:
        return "non_numeric"


def mask_financial_column(col_data):
    """For financial columns send distribution only"""
    bucketed = col_data.apply(bucket_financial_value)
    return {
        "column_type": "financial",
        "null_count": int(col_data.isnull().sum()),
        "null_percent": round(col_data.isnull().mean() * 100, 2),
        "data_type": str(col_data.dtype),
        "value_distribution": bucketed.value_counts().to_dict(),
        "note": "Financial column — actual values bucketed for privacy"
    }


def run_dq_checks(df, pii_columns, financial_columns):
    """
    Run comprehensive DQ checks
    PII columns   → statistics only (no values)
    Financial cols → bucketed ranges only
    Standard cols  → full analysis
    """
    results = {}

    for col in df.columns:
        col_data = df[col]

        if col in pii_columns:
            # PII — statistics only, no actual values!
            results[col] = {
                "column_type": "PII",
                "null_count": int(col_data.isnull().sum()),
                "null_percent": round(
                    col_data.isnull().mean() * 100, 2
                ),
                "data_type": str(col_data.dtype),
                "unique_count": int(col_data.nunique()),
                "note": "PII column — values masked for privacy"
            }

        elif col in financial_columns:
            # Financial — bucketed ranges only
            results[col] = mask_financial_column(col_data)

        else:
            # Standard — full analysis
            results[col] = {
                "column_type": "standard",
                "null_count": int(col_data.isnull().sum()),
                "null_percent": round(
                    col_data.isnull().mean() * 100, 2
                ),
                "unique_count": int(col_data.nunique()),
                "data_type": str(col_data.dtype),
                "duplicate_count": int(col_data.duplicated().sum())
            }

            # Extra numeric stats
            if col_data.dtype in ['int64', 'float64']:
                results[col]["min"] = float(col_data.min())
                results[col]["max"] = float(col_data.max())
                results[col]["mean"] = round(
                    float(col_data.mean()), 2
                )

    # Overall summary
    results["_summary"] = {
        "total_rows": len(df),
        "total_columns": len(df.columns),
        "total_nulls": int(df.isnull().sum().sum()),
        "duplicate_rows": int(df.duplicated().sum()),
        "pii_columns": pii_columns,
        "financial_columns": financial_columns,
        "pii_columns_count": len(pii_columns),
        "financial_columns_count": len(financial_columns)
    }

    return results


def get_claude_report(
    dq_results, columns, pii_columns,
    financial_columns, filename
):
    """
    Claude AI generates DQ report
    Only receives statistics — no PII or financial values!
    """
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

    prompt = f"""
    You are a senior Data Engineer reviewing data quality.
    File: {filename}

    PRIVACY NOTE:
    - PII columns {pii_columns} are masked — only stats sent
    - Financial columns {financial_columns} are bucketed — 
      only ranges sent
    - No actual customer or financial data was shared

    Analyze and provide:
    1. EXECUTIVE SUMMARY (2-3 lines)
    2. DATA QUALITY SCORE (out of 100)
    3. PII COMPLIANCE STATUS
    4. CRITICAL ISSUES (if any)
    5. COLUMN ANALYSIS (key findings per column)
    6. FIX RECOMMENDATIONS with SQL or Python code
    7. PIPELINE ACTION: PASS or FAIL

    Statistics (no real values):
    {json.dumps(dq_results, indent=2)}

    All columns: {columns}
    """

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}]
    )

    return response.content[0].text