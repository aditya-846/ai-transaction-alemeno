# AI-Powered Transaction Processing Pipeline

An asynchronous backend API to ingest, clean, analyze, classify, and summarize raw financial transactions. The system is built with **FastAPI**, **Celery + Redis**, **PostgreSQL**, and integrates **Gemini 1.5 Flash** for classification and narrative summaries.

---

## 1. System Architecture & Flow

```mermaid
flowchart TD
    Client[Client / cURL] -- 1. Upload CSV --> API[FastAPI Web Server]
    API -- 2. Create pending Job --> DB[(PostgreSQL DB)]
    API -- 3. Trigger async task --> Queue[Redis Queue]
    Queue --> Worker[Celery Processing Worker]
    
    subgraph Worker Pipeline
        Worker --> Clean[1. Data Cleaning & Deduplication]
        Clean --> Anomaly[2. Outlier & Mismatch Flagging]
        Anomaly --> LLMClass[3. Batch LLM Category Classification]
        LLMClass --> LLMSum[4. LLM Narrative Risk Summary]
    end

    LLMClass -- Fetch Missing Categories --> Gemini[Gemini 1.5 Flash API]
    LLMSum -- Generate Summary Narrative --> Gemini
    
    Worker -- 5. Update Job, Transactions & Summaries --> DB
    Client -- 6. Poll status & Fetch results --> API
```

### Technical Design Choices:
* **FastAPI**: Exceptionally fast, lightweight, provides automatic Swagger/OpenAPI documentation, and supports asynchronous handlers out-of-the-box.
* **Celery + Redis**: Industrial-strength asynchronous task execution queue to offload heavy calculations and API network overhead from the web server thread.
* **PostgreSQL**: Structured transactional storage with relational constraints, optimized indexes, and UUID tracking keys.
* **Gemini 1.5 Flash**: Lightning-fast, free-tier LLM used with structured JSON schemas for accurate category prediction and narrative reporting.

---

## 2. Setup & Execution

The entire system starts using a single docker command. No manual database setup, migration, or package installations are required on the host system.

### Prerequisites
* [Docker Desktop](https://www.docker.com/products/docker-desktop/) and Docker Compose installed.

### Configuration
1. Clone or navigate to the project directory.
2. Create a `.env` file based on `.env.example`:
   ```bash
   cp .env.example .env
   ```
3. Set your Gemini API key:
   ```env
   GEMINI_API_KEY=your_actual_gemini_api_key_here
   ```
   *Note: If no API key is specified, the system will seamlessly fall back to a rules-based Mock LLM processor, allowing you to test endpoints immediately without a key.*

### Start Stack
Build and run the entire suite (Postgres, Redis, FastAPI web API, and Celery worker):
```bash
docker compose up --build
```
The FastAPI documentation will be available at `http://localhost:8000/docs`.

---

## 3. API Endpoints

### 1. Ingest Transactions
* **Endpoint**: `POST /jobs/upload`
* **Content-Type**: `multipart/form-data`
* **Request**:
  ```bash
  curl -X POST -F "file=@transactions.csv" http://localhost:8000/jobs/upload
  ```
* **Response (201 Created)**:
  ```json
  {
    "job_id": "c71be3eb-bc18-4b77-ad6d-74d306b3bc4f",
    "status": "pending"
  }
  ```

### 2. Poll Job Status
* **Endpoint**: `GET /jobs/{job_id}/status`
* **Request**:
  ```bash
  curl http://localhost:8000/jobs/c71be3eb-bc18-4b77-ad6d-74d306b3bc4f/status
  ```
* **Response (Completed)**:
  ```json
  {
    "job_id": "c71be3eb-bc18-4b77-ad6d-74d306b3bc4f",
    "status": "completed",
    "row_count_raw": 95,
    "row_count_clean": 85,
    "summary": {
      "total_spend_inr": 298139.12,
      "total_spend_usd": 71142.33,
      "top_merchants": [
        { "merchant": "Flipkart", "spend_inr": 185121.21, "spend_usd": 0.00 },
        { "merchant": "Zomato", "spend_inr": 0.00, "spend_usd": 28625.33 },
        { "merchant": "Ola", "spend_inr": 91185.10, "spend_usd": 0.00 }
      ],
      "anomaly_count": 18,
      "narrative": "Transactions reveal significant outlier spends at Flipkart and Ola. Large transactions on 2024-07-15 are flagged for potential audit.",
      "risk_level": "high"
    }
  }
  ```

### 3. Fetch Job Results
* **Endpoint**: `GET /jobs/{job_id}/results`
* **Request**:
  ```bash
  curl http://localhost:8000/jobs/c71be3eb-bc18-4b77-ad6d-74d306b3bc4f/results
  ```
* **Response (200 OK)**:
  ```json
  {
    "job_id": "c71be3eb-bc18-4b77-ad6d-74d306b3bc4f",
    "status": "completed",
    "summary": { ... },
    "cleaned_transactions": [
      {
        "txn_id": "TXN1065",
        "date": "2024-09-04",
        "merchant": "Flipkart",
        "amount": 10882.55,
        "currency": "INR",
        "status": "SUCCESS",
        "category": "Shopping",
        "account_id": "ACC003",
        "is_anomaly": false,
        "anomaly_reason": null
      },
      ...
    ],
    "flagged_anomalies": [
      {
        "txn_id": "TXN2003",
        "date": "2024-07-15",
        "merchant": "IRCTC",
        "amount": 193647.29,
        "currency": "INR",
        "status": "SUCCESS",
        "category": "Travel",
        "account_id": "ACC002",
        "is_anomaly": true,
        "anomaly_reason": "Amount 193647.29 is statistical outlier (> 3x median of 9837.85 for account ACC002)"
      },
      ...
    ],
    "category_breakdown": {
      "Shopping": 185121.21,
      "Food": 2375902.39,
      "Travel": 421110.15
    }
  }
  ```

### 4. List All Jobs
* **Endpoint**: `GET /jobs`
* **Request**:
  ```bash
  curl http://localhost:8000/jobs?status=completed
  ```
* **Response**:
  ```json
  [
    {
      "job_id": "c71be3eb-bc18-4b77-ad6d-74d306b3bc4f",
      "filename": "transactions.csv",
      "status": "completed",
      "row_count_raw": 95,
      "row_count_clean": 85,
      "created_at": "2026-06-20T07:11:00.123Z",
      "completed_at": "2026-06-20T07:12:12.456Z",
      "error_message": null
    }
  ]
  ```

---

## 4. Pipeline Logic Detail

### Data Cleaning
* Normalizes dates from formats like `DD-MM-YYYY`, `YYYY/MM/DD`, and `YYYY-MM-DD` to ISO 8601 (`YYYY-MM-DD`).
* Strips currency symbols (such as `$`) from numerical values (e.g. `$1000.50` -> `1000.50`).
* Deduplicates exact row records.
* Uppercases statuses (`SUCCESS`, `FAILED`, `PENDING`).
* Fills empty categories with `'Uncategorised'` which are subsequently filled by LLM classification.

### Anomaly Flagging
* **Statistical Outlier**: Computes the median transaction amount for each unique `account_id` present in the batch. Any transaction exceeding `3 * median` is flagged as an outlier.
* **Brand-Currency Mismatch**: Any transaction with currency set to `USD` matching domestic brand names (like `Swiggy`, `Ola`, `IRCTC`) is flagged.
* **Note Suspicion**: Transactions containing manual "SUSPICIOUS" notes are flagged.

### LLM Integration & Resiliency
* **Batched Calls**: Groups all rows missing a category and sends them in a single prompt to save API credits and request latency.
* **Retry Wrapper**: Wraps classification and summary endpoints in an exponential backoff decorator retry structure (retrying up to 3 times).
* **Graceful Degradation**: If all LLM retries are exhausted, the worker sets categories to `'Other'`, marks the `llm_failed` column as `true`, and finishes the job successfully rather than crashing the task.
