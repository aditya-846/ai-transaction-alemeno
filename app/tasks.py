import io
import traceback
import logging
from datetime import datetime
import pandas as pd
from sqlalchemy.orm import Session
from app.worker import celery_app
from app.database import SessionLocal
from app.models import Job, Transaction, JobSummary
from app.utils import process_transaction_dataframe
from app.llm import classify_missing_categories_llm, generate_narrative_summary_llm

logger = logging.getLogger(__name__)

USD_TO_INR_RATE = 83.0  # Safe exchange rate for ranking and totals

@celery_app.task(name="app.tasks.process_transaction_job")
def process_transaction_job(job_id: str, csv_content: str):
    db = SessionLocal()
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        db.close()
        logger.error(f"Job {job_id} not found in database.")
        return False

    try:
        # 1. Update status to processing
        job.status = "processing"
        db.commit()
        
        # 2. Parse CSV
        df = pd.read_csv(io.StringIO(csv_content))
        job.row_count_raw = len(df)
        db.commit()
        
        # 3. Clean and flag anomalies using utils
        cleaned_rows, anomalies = process_transaction_dataframe(df)
        job.row_count_clean = len(cleaned_rows)
        
        # 4. LLM Classification for missing categories
        # Collect rows where category is "Uncategorised"
        missing_cat_rows = []
        for i, row in enumerate(cleaned_rows):
            if row["category"] == "Uncategorised":
                missing_cat_rows.append({
                    "id": str(i),  # Use list index as temporary ID
                    "merchant": row["merchant"],
                    "amount": row["amount"],
                    "currency": row["currency"]
                })
        
        llm_categories = {}
        llm_failed = False
        
        if missing_cat_rows:
            try:
                # LLM Classification call (will retry up to 3 times inside)
                llm_categories = classify_missing_categories_llm(missing_cat_rows)
            except Exception as e:
                logger.error(f"LLM Classification failed: {e}. Defaulting to 'Other'.")
                llm_failed = True
                
        # Apply classifications back to cleaned rows
        for i, row in enumerate(cleaned_rows):
            if row["category"] == "Uncategorised":
                str_idx = str(i)
                if str_idx in llm_categories and not llm_failed:
                    row["category"] = llm_categories[str_idx]
                    row["llm_category"] = llm_categories[str_idx]
                else:
                    row["category"] = "Other"
                    row["llm_category"] = "Other"
                row["llm_failed"] = llm_failed

        # Write Transaction records to DB
        transaction_objs = []
        for row in cleaned_rows:
            tx_obj = Transaction(
                job_id=job_id,
                txn_id=row["txn_id"],
                date=row["date"],
                merchant=row["merchant"],
                amount=row["amount"],
                currency=row["currency"],
                status=row["status"],
                category=row["category"],
                account_id=row["account_id"],
                is_anomaly=row["is_anomaly"],
                anomaly_reason=row["anomaly_reason"],
                llm_category=row["llm_category"],
                llm_failed=row["llm_failed"]
            )
            db.add(tx_obj)
            transaction_objs.append(tx_obj)
            
        db.commit()

        # 5. Narrative Summary LLM call
        # Calculate stats for the summary (exclude failed transactions from total spend sums)
        valid_txs = [tx for tx in transaction_objs if tx.status in ("SUCCESS", "PENDING")]
        
        total_inr = sum(tx.amount for tx in valid_txs if tx.currency == "INR")
        total_usd = sum(tx.amount for tx in valid_txs if tx.currency == "USD")
        anomaly_count = sum(1 for tx in transaction_objs if tx.is_anomaly)
        
        # Calculate top 3 merchants (convert USD to INR for ranking)
        merchant_spend = {}
        for tx in valid_txs:
            merchant = tx.merchant
            spend_inr = tx.amount if tx.currency == "INR" else tx.amount * USD_TO_INR_RATE
            
            if merchant not in merchant_spend:
                merchant_spend[merchant] = {"merchant": merchant, "spend_inr": 0.0, "spend_usd": 0.0, "total_eq_inr": 0.0}
            
            if tx.currency == "INR":
                merchant_spend[merchant]["spend_inr"] += tx.amount
            else:
                merchant_spend[merchant]["spend_usd"] += tx.amount
            merchant_spend[merchant]["total_eq_inr"] += spend_inr

        # Sort merchants by total equivalent INR spend
        sorted_merchants = sorted(merchant_spend.values(), key=lambda x: x["total_eq_inr"], reverse=True)
        top_3 = []
        for m in sorted_merchants[:3]:
            top_3.append({
                "merchant": m["merchant"],
                "spend_inr": round(m["spend_inr"], 2),
                "spend_usd": round(m["spend_usd"], 2)
            })

        stats = {
            "total_spend_inr": round(total_inr, 2),
            "total_spend_usd": round(total_usd, 2),
            "top_merchants": top_3,
            "anomaly_count": anomaly_count
        }

        # LLM Narrative Call (with retry inside)
        summary_result = {}
        try:
            summary_result = generate_narrative_summary_llm(stats)
        except Exception as e:
            logger.error(f"LLM Narrative Summary generation failed: {e}. Generating fallback summary.")
            # Fallback mock summary
            from app.llm import mock_narrative_summary
            summary_result = mock_narrative_summary(stats)

        # Write Job Summary to DB
        summary_obj = JobSummary(
            job_id=job_id,
            total_spend_inr=summary_result.get("total_spend_inr", round(total_inr, 2)),
            total_spend_usd=summary_result.get("total_spend_usd", round(total_usd, 2)),
            top_merchants=summary_result.get("top_merchants", top_3),
            anomaly_count=summary_result.get("anomaly_count", anomaly_count),
            narrative=summary_result.get("narrative", "Summary narrative could not be generated."),
            risk_level=summary_result.get("risk_level", "medium")
        )
        db.add(summary_obj)
        
        # 6. Update job status to completed
        job.status = "completed"
        job.completed_at = datetime.utcnow()
        db.commit()
        logger.info(f"Job {job_id} completed successfully.")
        return True

    except Exception as e:
        db.rollback()
        error_msg = f"{str(e)}\n{traceback.format_exc()}"
        logger.error(f"Error processing job {job_id}: {error_msg}")
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.utcnow()
        db.commit()
        return False
    finally:
        db.close()
