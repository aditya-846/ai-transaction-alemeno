import re
import pandas as pd
import numpy as np
from datetime import datetime
from typing import List, Dict, Any, Tuple

DOMESTIC_ONLY_BRANDS = {"swiggy", "ola", "irctc"}

def parse_date(date_str: Any) -> datetime:
    if isinstance(date_str, datetime):
        return date_str
    if not isinstance(date_str, str):
        date_str = str(date_str)
    date_str = date_str.strip()
    for fmt in ("%d-%m-%Y", "%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    # Fallback to pandas parsing if it is a strange format
    try:
        return pd.to_datetime(date_str).to_pydatetime()
    except Exception:
        raise ValueError(f"Could not parse date: {date_str}")

def clean_amount(amount_val: Any) -> float:
    if isinstance(amount_val, (int, float)):
        return float(amount_val)
    amount_str = str(amount_val).strip()
    # Strip everything except digits, dots, and minus signs
    cleaned = re.sub(r'[^\d\.\-]', '', amount_str)
    try:
        return float(cleaned)
    except ValueError:
        return 0.0

def clean_status(status_val: Any) -> str:
    if not status_val or pd.isna(status_val):
        return "PENDING"
    status_str = str(status_val).strip().upper()
    if status_str not in ("SUCCESS", "FAILED", "PENDING"):
        return "PENDING"
    return status_str

def clean_currency(currency_val: Any) -> str:
    if not currency_val or pd.isna(currency_val):
        return "INR"
    return str(currency_val).strip().upper()

def process_transaction_dataframe(df: pd.DataFrame) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Cleans raw DataFrame and runs anomaly detection.
    Returns:
        tuple: (cleaned_rows, anomalies_rows)
    """
    # 1. Exact Duplicate Rows Removal
    df_cleaned = df.drop_duplicates().copy()
    
    # 2. Field Cleaning
    df_cleaned['txn_id'] = df_cleaned['txn_id'].apply(lambda x: str(x).strip() if pd.notna(x) and str(x).strip() != "" and str(x) != "nan" else None)
    df_cleaned['date_parsed'] = df_cleaned['date'].apply(parse_date)
    df_cleaned['date'] = df_cleaned['date_parsed'].apply(lambda d: d.date())
    df_cleaned['amount'] = df_cleaned['amount'].apply(clean_amount)
    df_cleaned['currency'] = df_cleaned['currency'].apply(clean_currency)
    df_cleaned['status'] = df_cleaned['status'].apply(clean_status)
    
    # Fill missing categories with 'Uncategorised'
    df_cleaned['category'] = df_cleaned['category'].apply(
        lambda x: str(x).strip() if pd.notna(x) and str(x).strip() != "" and str(x) != "nan" else "Uncategorised"
    )
    
    df_cleaned['merchant'] = df_cleaned['merchant'].apply(lambda x: str(x).strip() if pd.notna(x) else "Unknown")
    df_cleaned['account_id'] = df_cleaned['account_id'].apply(lambda x: str(x).strip() if pd.notna(x) else "Unknown")
    
    # 3. Anomaly Detection
    # Compute median for each account
    account_medians = df_cleaned.groupby('account_id')['amount'].median().to_dict()
    
    cleaned_rows = []
    
    for idx, row in df_cleaned.iterrows():
        is_anomaly = False
        reasons = []
        
        # Outlier anomaly: amount > 3 * account median
        acc_id = row['account_id']
        median = account_medians.get(acc_id, 0.0)
        # Handle case where median is 0 or very small
        if median > 0 and row['amount'] > 3 * median:
            is_anomaly = True
            reasons.append(f"Amount {row['amount']} is statistical outlier (> 3x median of {median:.2f} for account {acc_id})")
            
        # Brand-Currency mismatch: USD for domestic brand (Swiggy, Ola, IRCTC)
        merchant_lower = row['merchant'].lower()
        if row['currency'] == "USD" and merchant_lower in DOMESTIC_ONLY_BRANDS:
            is_anomaly = True
            reasons.append(f"Currency USD used for domestic brand {row['merchant']}")
            
        # Also check notes for "SUSPICIOUS" or similar if we want to log it
        notes = str(row.get('notes', '')).strip() if pd.notna(row.get('notes')) else ""
        if "SUSPICIOUS" in notes.upper():
            is_anomaly = True
            reasons.append("Flagged as suspicious in transaction notes")

        cleaned_row = {
            "txn_id": row['txn_id'],
            "date": row['date'],
            "merchant": row['merchant'],
            "amount": row['amount'],
            "currency": row['currency'],
            "status": row['status'],
            "category": row['category'],
            "account_id": row['account_id'],
            "is_anomaly": is_anomaly,
            "anomaly_reason": "; ".join(reasons) if is_anomaly else None,
            "llm_category": None,
            "llm_raw_response": None,
            "llm_failed": False
        }
        cleaned_rows.append(cleaned_row)
        
    return cleaned_rows, [r for r in cleaned_rows if r["is_anomaly"]]
