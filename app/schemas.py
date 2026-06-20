from datetime import datetime
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, ConfigDict

class JobBase(BaseModel):
    id: str
    filename: str
    status: str
    row_count_raw: int
    row_count_clean: int
    created_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TransactionBase(BaseModel):
    txn_id: Optional[str] = None
    date: str
    merchant: str
    amount: float
    currency: str
    status: str
    category: str
    account_id: str
    is_anomaly: bool
    anomaly_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class JobSummaryBase(BaseModel):
    total_spend_inr: float
    total_spend_usd: float
    top_merchants: List[Dict[str, Any]]
    anomaly_count: int
    narrative: Optional[str] = None
    risk_level: str

    model_config = ConfigDict(from_attributes=True)


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    row_count_raw: int
    row_count_clean: int
    summary: Optional[JobSummaryBase] = None

    model_config = ConfigDict(from_attributes=True)


class JobResultsResponse(BaseModel):
    job_id: str
    status: str
    summary: Optional[JobSummaryBase] = None
    cleaned_transactions: List[TransactionBase]
    flagged_anomalies: List[TransactionBase]
    category_breakdown: Dict[str, float]

    model_config = ConfigDict(from_attributes=True)
