import time
import json
import logging
import google.generativeai as genai
from typing import List, Dict, Any, Optional
from app.config import settings

logger = logging.getLogger(__name__)

def retry_with_backoff(retries=3, backoff_in_seconds=2):
    def decorator(func):
        def wrapper(*args, **kwargs):
            attempt = 0
            while True:
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    if attempt >= retries:
                        logger.error(f"LLM call failed after {retries} retries: {e}")
                        raise e
                    sleep_time = backoff_in_seconds * (2 ** attempt)
                    logger.warning(f"LLM call failed: {e}. Retrying in {sleep_time}s...")
                    time.sleep(sleep_time)
                    attempt += 1
        return wrapper
    return decorator

# Setup Gemini Config
if settings.LLM_PROVIDER == "gemini" and settings.GEMINI_API_KEY:
    genai.configure(api_key=settings.GEMINI_API_KEY)
    
def mock_classify(transactions: List[Dict[str, Any]]) -> Dict[str, str]:
    """
    Mock classification based on keywords in merchant names.
    """
    categories = {}
    for tx in transactions:
        m = str(tx.get("merchant", "")).lower()
        tx_id = str(tx.get("id"))
        
        if "swiggy" in m or "zomato" in m:
            categories[tx_id] = "Food"
        elif "amazon" in m or "flipkart" in m:
            categories[tx_id] = "Shopping"
        elif "ola" in m or "uber" in m:
            categories[tx_id] = "Transport"
        elif "irctc" in m or "makemytrip" in m:
            categories[tx_id] = "Travel"
        elif "jio" in m or "recharge" in m:
            categories[tx_id] = "Utilities"
        elif "atm" in m or "hdfc" in m:
            categories[tx_id] = "Cash Withdrawal"
        elif "bookmyshow" in m or "netflix" in m:
            categories[tx_id] = "Entertainment"
        else:
            categories[tx_id] = "Other"
    return categories

def mock_narrative_summary(stats: Dict[str, Any]) -> Dict[str, Any]:
    """
    Mock narrative summary generator.
    """
    total_inr = stats.get("total_spend_inr", 0.0)
    total_usd = stats.get("total_spend_usd", 0.0)
    anomaly_count = stats.get("anomaly_count", 0)
    top_merchants = stats.get("top_merchants", [])
    
    top_merchants_names = [m["merchant"] for m in top_merchants]
    merchants_str = ", ".join(top_merchants_names) if top_merchants_names else "None"
    
    risk_level = "low"
    if anomaly_count > 4:
        risk_level = "high"
    elif anomaly_count > 1:
        risk_level = "medium"
        
    narrative = (
        f"The transaction analysis shows a total spend of {total_inr:.2f} INR and {total_usd:.2f} USD. "
        f"The top merchants by volume/value are {merchants_str}. "
        f"We identified {anomaly_count} potential anomalies, resulting in a {risk_level} overall risk rating."
    )
    
    return {
        "total_spend_inr": total_inr,
        "total_spend_usd": total_usd,
        "top_merchants": top_merchants,
        "anomaly_count": anomaly_count,
        "narrative": narrative,
        "risk_level": risk_level
    }

@retry_with_backoff(retries=3, backoff_in_seconds=2)
def classify_missing_categories_llm(transactions: List[Dict[str, Any]]) -> Dict[str, str]:
    """
    Call Gemini LLM to classify transactions that don't have a category.
    transactions: List of dicts, e.g. [{"id": "1", "merchant": "Amazon", "amount": 100.0}]
    Returns dict mapping str(id) to Category name.
    """
    if not settings.GEMINI_API_KEY or settings.LLM_PROVIDER != "gemini":
        logger.info("Using local mock classifier (no GEMINI_API_KEY provided)")
        return mock_classify(transactions)
        
    prompt = f"""
You are a financial transaction classification assistant.
For each transaction in the list below, assign exactly one of the following categories:
Food, Shopping, Travel, Transport, Utilities, Cash Withdrawal, Entertainment, Other.

Input Transactions (JSON list):
{json.dumps(transactions, indent=2)}

Your response MUST be a JSON object mapping the transaction's string "id" to the assigned category name.
Example:
{{
  "1": "Food",
  "2": "Shopping"
}}
"""
    try:
        model = genai.GenerativeModel('gemini-1.5-flash')
        response = model.generate_content(
            prompt,
            generation_config={"response_mime_type": "application/json"}
        )
        result = json.loads(response.text)
        # Ensure all IDs are string keys
        return {str(k): str(v) for k, v in result.items()}
    except Exception as e:
        logger.error(f"Gemini API error during classification: {e}")
        raise e

@retry_with_backoff(retries=3, backoff_in_seconds=2)
def generate_narrative_summary_llm(stats: Dict[str, Any]) -> Dict[str, Any]:
    """
    Call Gemini LLM to generate narrative summary and risk assessment based on precalculated statistics.
    stats: {"total_spend_inr": float, "total_spend_usd": float, "top_merchants": [...], "anomaly_count": int}
    """
    if not settings.GEMINI_API_KEY or settings.LLM_PROVIDER != "gemini":
        logger.info("Using local mock summary (no GEMINI_API_KEY provided)")
        return mock_narrative_summary(stats)
        
    prompt = f"""
You are a senior financial risk analyst.
Generate a structured JSON summary based on the following precalculated transaction statistics.

Precalculated Stats:
{json.dumps(stats, indent=2)}

Based on these stats, you must:
1. Write a 2-3 sentence spending narrative highlighting main spend patterns or warning signs.
2. Determine the overall risk_level ('low', 'medium', or 'high').
3. Include the precalculated fields ('total_spend_inr', 'total_spend_usd', 'top_merchants', 'anomaly_count') exactly as provided.

Your response MUST be a single JSON object matching this structure:
{{
  "total_spend_inr": <float>,
  "total_spend_usd": <float>,
  "top_merchants": <array of objects matching input>,
  "anomaly_count": <integer>,
  "narrative": "<your 2-3 sentence analysis>",
  "risk_level": "low" | "medium" | "high"
}}
"""
    try:
        model = genai.GenerativeModel('gemini-1.5-flash')
        response = model.generate_content(
            prompt,
            generation_config={"response_mime_type": "application/json"}
        )
        return json.loads(response.text)
    except Exception as e:
        logger.error(f"Gemini API error during summary generation: {e}")
        raise e
