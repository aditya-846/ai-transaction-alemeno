# Project Working Guide: AI-Powered Transaction Processing Pipeline

This guide provides a comprehensive explanation of how the transaction processing pipeline works, detailing the life cycle of a transaction file from the moment it is uploaded in the browser to database persistence and visual rendering.

---

## 1. System Setup & Initialization

When the application starts (either via `docker compose up` or running `python -m uvicorn app.main:app` locally):

1. **Config Ingestion**: [config.py](file:///c:/Users/aditya%20jain/alemeno/app/config.py) loads settings from the environment or parses the local `.env` file (e.g. database URLs, Gemini API keys, execution flags).
2. **Schema Auto-Creation**: 
   * [database.py](file:///c:/Users/aditya%20jain/alemeno/app/database.py) checks if the PostgreSQL host `db` is reachable. If it isn't (indicating a local non-docker run), it falls back to a local SQLite file (`sqlite:///./transactions_db.sqlite`).
   * On startup, the FastAPI application lifespan ([main.py](file:///c:/Users/aditya%20jain/alemeno/app/main.py)) and the Celery worker thread initialization ([worker.py](file:///c:/Users/aditya%20jain/alemeno/app/worker.py)) independently execute `Base.metadata.create_all(bind=engine)`. This ensures tables (`jobs`, `transactions`, and `job_summaries`) exist in the database before any upload takes place, eliminating race conditions.
3. **Static Dashboard Mounting**: FastAPI mounts the `app/static` directory to serve the frontend assets (`index.html`, `style.css`, `app.js`) at the root `/` path.

---

## 2. Ingestion Phase (Uploading CSV)

```
[Browser / cURL]
      │
      ▼  (POST /jobs/upload containing multipart file)
[FastAPI Router]
      │
      ├─► 1. File extension validation (must end with .csv)
      ├─► 2. Read file stream to memory strings
      ├─► 3. Write Job record to Database (status = 'pending')
      │
      ▼  (Dispatch Processing Task)
[Execution Mode Check]
      ├─► Redis/Celery available? ──► [Queue Celery Worker Task]
      └─► Redis unavailable?      ──► [Add to FastAPI BackgroundTasks Thread]
```

The server immediately returns the JSON tracking record containing the `job_id` UUID and `status: "pending"` to the caller within milliseconds, keeping the HTTP thread unblocked.

---

## 3. Background Processing Pipeline (Step-by-Step)

The worker process (Celery or the FastAPI BackgroundTasks thread) takes the `job_id` and the raw CSV content string, and executes these steps sequentially:

### Step A: Status Transition & CSV Parsing
* The database `Job` status is updated to `processing`.
* The CSV text is loaded into a Pandas DataFrame. The raw row count is saved as `row_count_raw`.

### Step B: Data Cleaning & Deduplication
* **Deduplication**: Drops exact duplicates (`df.drop_duplicates()`).
* **Field Cleaning**:
  * Date fields (e.g., `DD-MM-YYYY`, `YYYY/MM/DD`, or `YYYY-MM-DD`) are normalized into standard ISO 8601 strings (`YYYY-MM-DD`).
  * Currency symbols (such as `$`) are removed from amount strings, converting them to numerical floats.
  * Status parameters are capitalized (`SUCCESS`, `FAILED`, `PENDING`).
  * Missing categories are temporarily filled with the string `'Uncategorised'`.
  * Missing `txn_id` fields are filled with `None`/`NULL`.

### Step C: Anomaly Flagging
* **Statistical Outliers**: Computes the median transaction amount for each unique `account_id` present in this specific batch. Any transaction where the `amount > 3 * account_median` is flagged as an outlier (`is_anomaly = True` and a reason is appended).
* **Brand-Currency Mismatch**: Any transaction with currency set to `USD` matching domestic brand names (`Swiggy`, `Ola`, or `IRCTC`) is flagged as an anomaly.
* **Manual Warnings**: Any transaction containing "SUSPICIOUS" inside its notes is flagged.

### Step D: LLM Batch Classification (Missing Categories)
* All transactions whose category is `'Uncategorised'` are identified.
* If any exist, their details (`id`, `merchant`, `amount`, `currency`) are compiled into a JSON array and sent to the LLM (Gemini 1.5 Flash) in a **single batched prompt**:
  * *Prompt Goal*: Classify each transaction into one of: `Food`, `Shopping`, `Travel`, `Transport`, `Utilities`, `Cash Withdrawal`, `Entertainment`, or `Other`, and return a mapping JSON.
* **Retry Wrapper**: If the LLM request fails (e.g., due to rate limits or network issues), it retries up to 3 times with exponential backoff.
* **Fault Tolerance**: If all retries fail, the batch is marked as `llm_failed`, categories default to `Other`, and the pipeline continues rather than crashing the job.
* The cleaned rows are written to the `transactions` table.

### Step E: Analytical Summary & LLM Narrative
* Computes totals for completed/pending transactions:
  * Sums total spend in native `INR`.
  * Sums total spend in native `USD`.
  * Counts total flagged anomalies.
  * Groups and converts spend to INR-equivalent to find the top 3 merchants.
* Precalculated statistics are passed to Gemini 1.5 Flash in a single prompt:
  * *Prompt Goal*: Generate a 2-3 sentence analysis narrative of spending habits/risks, assign a risk level (`low`/`medium`/`high`), and compile them into a unified JSON summary including the precalculated fields.
* If the LLM call fails, the pipeline uses a rule-based mock summary fallback.
* Writes the summary data to the `job_summaries` table.
* Marks the database `Job` status as `completed` and sets `completed_at`.

---

## 4. Polling & Visual Rendering Phase

1. **Status Polling**: The frontend javascript client ([app.js](file:///c:/Users/aditya%20jain/alemeno/app/static/app.js)) issues `GET /jobs/{job_id}/status` requests every 2 seconds.
2. **Load Results**: Once status is `'completed'`, the client fetches `GET /jobs/{job_id}/results`.
3. **Dashboard Update**:
   * **Metrics Cards**: Populates raw row count, cleaned row count, total INR spend, and anomaly count (highlights the card in red if anomalies > 0).
   * **Narrative block**: Displays the Gemini AI report narrative along with the risk level badge.
   * **Donut Chart**: Initializes a `Chart.js` canvas to draw an animated breakdown of spend by category.
   * **Top Merchants**: Renders the ranked top 3 spend items.
   * **Details Grid**: Populates the "Flagged Anomalies" and "Cleaned Transaction Database" tabs.
   * **Interactive Filtering**: Typing in the search bar triggers client-side JavaScript filters that hide table rows matching your query dynamically.
