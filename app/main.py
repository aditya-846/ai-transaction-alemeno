from contextlib import asynccontextmanager
from typing import Optional, List
import os
import socket
from urllib.parse import urlparse
from fastapi import FastAPI, Depends, UploadFile, File, HTTPException, status, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from sqlalchemy import desc

from app.config import settings
from app.database import engine, Base, get_db
import app.models as models
import app.schemas as schemas
from app.tasks import process_transaction_job

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Auto-create tables if they do not exist
    Base.metadata.create_all(bind=engine)
    yield

app = FastAPI(
    title="AI-Powered Transaction Processing Pipeline API",
    description="Asynchronously clean, analyze, classify, and summarize financial transaction CSV exports.",
    version="1.0.0",
    lifespan=lifespan
)

# Serve static files from app/static/
static_dir = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
def read_root():
    """
    Serves the premium single-page dashboard frontend.
    """
    index_path = os.path.join(static_dir, "index.html")
    if not os.path.exists(index_path):
        from fastapi.responses import HTMLResponse
        return HTMLResponse("<h1>Alemeno Dashboard is starting up...</h1><p>Please refresh in a moment.</p>")
    return FileResponse(index_path)

@app.post("/jobs/upload", status_code=status.HTTP_201_CREATED)
async def upload_transactions(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: Session = Depends(get_db)
):
    """
    Accepts a raw financial transactions CSV upload.
    Validates structure, registers a Job tracking entry, enqueues worker pipeline,
    and immediately returns the job UUID.
    """
    if not file.filename.endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only CSV files are allowed."
        )

    # Read CSV file contents
    try:
        content_bytes = await file.read()
        csv_content = content_bytes.decode("utf-8")
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unable to read file: {str(e)}"
        )

    # Create new Job record
    job = models.Job(
        filename=file.filename,
        status="pending",
        row_count_raw=0,
        row_count_clean=0
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Dispatch via Celery if available, otherwise fallback to local BackgroundTasks
    use_celery = settings.USE_CELERY
    if use_celery:
        try:
            parsed = urlparse(settings.REDIS_URL)
            host = parsed.hostname or "redis"
            port = parsed.port or 6379
            s = socket.create_connection((host, port), timeout=0.5)
            s.close()
        except Exception:
            use_celery = False

    if use_celery:
        process_transaction_job.delay(job.id, csv_content)
    else:
        background_tasks.add_task(process_transaction_job, job.id, csv_content)

    return {"job_id": job.id, "status": job.status}


@app.get("/jobs/{job_id}/status", response_model=schemas.JobStatusResponse)
def get_job_status(job_id: str, db: Session = Depends(get_db)):
    """
    Polls the processing status of a job.
    Includes aggregated stats and summary narrative if completed.
    """
    job = db.query(models.Job).filter(models.Job.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with ID {job_id} not found."
        )

    # Prepare response summary if complete
    summary_data = None
    if job.status == "completed" and job.summary:
        summary_data = schemas.JobSummaryBase.model_validate(job.summary)

    return schemas.JobStatusResponse(
        job_id=job.id,
        status=job.status,
        row_count_raw=job.row_count_raw,
        row_count_clean=job.row_count_clean,
        summary=summary_data
    )


@app.get("/jobs/{job_id}/results", response_model=schemas.JobResultsResponse)
def get_job_results(job_id: str, db: Session = Depends(get_db)):
    """
    Retrieves the fully structured output of a completed processing job.
    Includes cleaned transactions list, flagged anomalies, category spend breakdowns, and LLM summary.
    """
    job = db.query(models.Job).filter(models.Job.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with ID {job_id} not found."
        )

    if job.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job results are not ready. Current job status is '{job.status}'."
        )

    # Query transaction rows
    transactions = db.query(models.Transaction).filter(models.Transaction.job_id == job_id).all()
    
    cleaned_txs = []
    anomalies = []
    category_spend = {}

    USD_TO_INR_RATE = 83.0  # Constant to estimate equivalent category totals

    for tx in transactions:
        # Construct schemas
        tx_schema = schemas.TransactionBase(
            txn_id=tx.txn_id,
            date=tx.date.isoformat(),
            merchant=tx.merchant,
            amount=tx.amount,
            currency=tx.currency,
            status=tx.status,
            category=tx.category,
            account_id=tx.account_id,
            is_anomaly=tx.is_anomaly,
            anomaly_reason=tx.anomaly_reason
        )
        cleaned_txs.append(tx_schema)
        
        if tx.is_anomaly:
            anomalies.append(tx_schema)

        # Build category breakdown (convert USD values to INR for a uniform summary)
        if tx.status in ("SUCCESS", "PENDING"):
            spend_inr = tx.amount if tx.currency == "INR" else tx.amount * USD_TO_INR_RATE
            category_spend[tx.category] = category_spend.get(tx.category, 0.0) + spend_inr

    # Clean decimals in category spend
    category_breakdown = {k: round(v, 2) for k, v in category_spend.items()}

    summary_data = schemas.JobSummaryBase.model_validate(job.summary) if job.summary else None

    return schemas.JobResultsResponse(
        job_id=job.id,
        status=job.status,
        summary=summary_data,
        cleaned_transactions=cleaned_txs,
        flagged_anomalies=anomalies,
        category_breakdown=category_breakdown
    )


@app.get("/jobs")
def list_jobs(status: Optional[str] = None, db: Session = Depends(get_db)):
    """
    Lists all transaction processing jobs sorted by submission time.
    Supports filtering by status parameter.
    """
    query = db.query(models.Job)
    if status:
        query = query.filter(models.Job.status == status.strip().lower())
    
    jobs = query.order_by(desc(models.Job.created_at)).all()
    
    results = []
    for job in jobs:
        results.append({
            "job_id": job.id,
            "filename": job.filename,
            "status": job.status,
            "row_count_raw": job.row_count_raw,
            "row_count_clean": job.row_count_clean,
            "created_at": job.created_at.isoformat(),
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            "error_message": job.error_message
        })
    return results
