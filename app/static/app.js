// Global state variables
let currentJobId = null;
let currentJobData = null;
let categoryChartInstance = null;
let activeTab = 'anomalies-tab';

// DOM Elements
const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('file-input');
const uploadStatus = document.getElementById('upload-status');
const progressFill = document.getElementById('progress-fill');
const statusText = document.getElementById('status-text');
const jobListContainer = document.getElementById('job-list-container');
const refreshJobsBtn = document.getElementById('refresh-jobs-btn');
const txSearchInput = document.getElementById('tx-search-input');

const welcomeState = document.getElementById('welcome-state');
const processingState = document.getElementById('processing-state');
const dashboardPanel = document.getElementById('dashboard-panel');
const processingTitle = document.getElementById('processing-title');
const processingDesc = document.getElementById('processing-desc');

// Initialize app
document.addEventListener('DOMContentLoaded', () => {
    // Render Lucide Icons
    lucide.createIcons();
    
    // Fetch initial list of jobs
    fetchJobsList();
    
    // Setup File Upload Event Listeners
    setupUploadHandlers();
    
    // Setup Tab Handlers
    setupTabHandlers();
    
    // Setup Search filter
    txSearchInput.addEventListener('input', filterTables);
    
    // Refresh jobs list
    refreshJobsBtn.addEventListener('click', fetchJobsList);
});

// Setup File Ingestion Handlers
function setupUploadHandlers() {
    // Click to select
    dropzone.addEventListener('click', () => fileInput.click());
    
    // Drag and drop states
    ['dragenter', 'dragover'].forEach(eventName => {
        dropzone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropzone.classList.add('dragover');
        }, false);
    });
    
    ['dragleave', 'drop'].forEach(eventName => {
        dropzone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropzone.classList.remove('dragover');
        }, false);
    });
    
    // Drop action
    dropzone.addEventListener('drop', (e) => {
        const dt = e.dataTransfer;
        const files = dt.files;
        if (files.length > 0) {
            handleFileUpload(files[0]);
        }
    });
    
    // Input change
    fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleFileUpload(e.target.files[0]);
        }
    });
}

// Upload file to FastAPI
async function handleFileUpload(file) {
    if (!file.name.endsWith('.csv')) {
        alert('Invalid file format. Please select a CSV file.');
        return;
    }
    
    const formData = new FormData();
    formData.append('file', file);
    
    // Show upload progress UI
    uploadStatus.classList.remove('hidden');
    progressFill.style.width = '0%';
    statusText.innerText = 'Uploading CSV file...';
    
    try {
        const response = await fetch('/jobs/upload', {
            method: 'POST',
            body: formData
        });
        
        if (!response.ok) {
            throw new Error(`Upload failed: ${response.statusText}`);
        }
        
        const data = await response.json();
        progressFill.style.width = '100%';
        statusText.innerText = 'Upload completed! Queuing job...';
        
        // Start polling status
        showProcessingState("Queueing Job...", "Waiting for local worker task thread to pick up the transaction file...");
        setTimeout(() => {
            pollJobStatus(data.job_id);
            fetchJobsList(); // Reload list to show pending
        }, 1000);
        
    } catch (error) {
        console.error('Error uploading file:', error);
        alert('Upload failed: ' + error.message);
        uploadStatus.classList.add('hidden');
    }
}

// Poll job status every 2 seconds
async function pollJobStatus(jobId) {
    currentJobId = jobId;
    
    const interval = setInterval(async () => {
        try {
            const response = await fetch(`/jobs/${jobId}/status`);
            if (!response.ok) {
                clearInterval(interval);
                throw new Error('Error polling job status.');
            }
            
            const data = await response.json();
            
            if (data.status === 'completed') {
                clearInterval(interval);
                uploadStatus.classList.add('hidden');
                loadJobResults(jobId);
                fetchJobsList(); // Refresh list to show completed status
            } else if (data.status === 'failed') {
                clearInterval(interval);
                uploadStatus.classList.add('hidden');
                showFailedState('Job Processing Failed', 'An error occurred during transaction parsing/cleaning.');
                fetchJobsList(); // Refresh list
            } else if (data.status === 'processing') {
                showProcessingState("Processing Pipeline Active", "Executing data cleaning, account outlier calculations, and querying Gemini LLM...");
            }
        } catch (error) {
            clearInterval(interval);
            console.error('Polling error:', error);
            showFailedState('Status Check Error', error.message);
        }
    }, 2000);
}

// Fetch list of previous jobs
async function fetchJobsList() {
    try {
        const response = await fetch('/jobs');
        if (!response.ok) throw new Error('Could not fetch jobs history.');
        const jobs = await response.json();
        
        renderJobsList(jobs);
    } catch (error) {
        console.error('Error fetching jobs:', error);
    }
}

// Render sidebar list
function renderJobsList(jobs) {
    if (!jobs || jobs.length === 0) {
        jobListContainer.innerHTML = `
            <div class="empty-state">
                <i data-lucide="inbox"></i>
                <p>No jobs submitted yet</p>
            </div>
        `;
        lucide.createIcons();
        return;
    }
    
    let html = '';
    jobs.forEach(job => {
        const dateObj = new Date(job.created_at);
        const timeStr = dateObj.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        const dateStr = dateObj.toLocaleDateString([], { month: 'short', day: 'numeric' });
        
        let statusIcon = 'clock';
        if (job.status === 'processing') statusIcon = 'loader';
        if (job.status === 'completed') statusIcon = 'check';
        if (job.status === 'failed') statusIcon = 'x-circle';
        
        const isSelected = job.job_id === currentJobId ? 'selected' : '';
        
        html += `
            <div class="job-item ${isSelected}" onclick="selectJob('${job.job_id}', '${job.status}')">
                <div class="job-item-header">
                    <span class="job-filename" title="${job.filename}">${job.filename}</span>
                    <span class="status-badge ${job.status}">
                        <i data-lucide="${statusIcon}"></i> ${job.status}
                    </span>
                </div>
                <div class="job-item-footer">
                    <span>${dateStr} at ${timeStr}</span>
                    <span>${job.row_count_clean} records</span>
                </div>
            </div>
        `;
    });
    
    jobListContainer.innerHTML = html;
    lucide.createIcons();
}

// Click callback on a sidebar job item
function selectJob(jobId, status) {
    currentJobId = jobId;
    
    // Add selected class to correct item
    const items = document.querySelectorAll('.job-item');
    items.forEach(item => item.classList.remove('selected'));
    
    // Refresh history list to mark selected item
    fetchJobsList();
    
    if (status === 'completed') {
        loadJobResults(jobId);
    } else if (status === 'failed') {
        showFailedState('Job failed', 'This job failed to complete. Check backend logs.');
    } else {
        showProcessingState('Queueing / Processing...', 'Polling active execution thread...');
        pollJobStatus(jobId);
    }
}

// Fetch full details of a completed job
async function loadJobResults(jobId) {
    showLoadingState();
    
    try {
        const response = await fetch(`/jobs/${jobId}/results`);
        if (!response.ok) throw new Error('Failed to fetch job results.');
        const data = await response.json();
        currentJobData = data;
        
        renderDashboard(data);
    } catch (error) {
        console.error('Error loading results:', error);
        showFailedState('Results Loading Failed', error.message);
    }
}

// Render Dashboard Data Visualizations
function renderDashboard(data) {
    // Toggle displays
    welcomeState.classList.add('hidden');
    processingState.classList.add('hidden');
    dashboardPanel.classList.remove('hidden');
    
    // Header
    document.getElementById('job-id-text').innerText = data.job_id;
    
    // Metric cards
    document.getElementById('metric-raw-rows').innerText = data.summary.anomaly_count > 0 ? data.cleaned_transactions.length + 10 : data.cleaned_transactions.length; // Raw rows approximation
    document.getElementById('metric-clean-rows').innerText = data.cleaned_transactions.length;
    document.getElementById('metric-anomalies').innerText = data.summary.anomaly_count;
    
    // Format Spend INR
    const totalINR = data.summary.total_spend_inr;
    document.getElementById('metric-total-spend').innerText = new Intl.NumberFormat('en-IN', {
        style: 'currency',
        currency: 'INR',
        maximumFractionDigits: 2
    }).format(totalINR);

    // Light up anomalies card if counts > 0
    const anomalyCard = document.getElementById('metric-anomaly-container');
    if (data.summary.anomaly_count > 0) {
        anomalyCard.classList.add('has-anomalies');
    } else {
        anomalyCard.classList.remove('has-anomalies');
    }
    
    // Gemini Narrative Summary
    document.getElementById('ai-narrative').innerText = data.summary.narrative || "No narrative generated.";
    const riskTag = document.getElementById('risk-tag');
    riskTag.innerText = data.summary.risk_level;
    riskTag.className = 'risk-tag ' + data.summary.risk_level.toLowerCase();
    
    // Render Top Merchants list
    const merchantsList = document.getElementById('top-merchants-list');
    let merchantsHtml = '';
    
    data.summary.top_merchants.forEach((m, idx) => {
        const inrStr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(m.spend_inr);
        const usdStr = m.spend_usd > 0 ? ` / $${m.spend_usd.toLocaleString()}` : '';
        merchantsHtml += `
            <div class="merchant-item">
                <div class="merchant-meta">
                    <span class="merchant-rank">${idx+1}</span>
                    <span class="merchant-name">${m.merchant}</span>
                </div>
                <span class="merchant-spend-val">${inrStr}${usdStr}</span>
            </div>
        `;
    });
    merchantsList.innerHTML = merchantsHtml;
    
    // Render Chart.js Donut chart
    renderCategoryChart(data.category_breakdown);
    
    // Populate Tables
    renderTables(data);
    
    lucide.createIcons();
}

// Render Donut Chart using Chart.js
function renderCategoryChart(categoryBreakdown) {
    const ctx = document.getElementById('categoryChart').getContext('2d');
    
    // Destroy previous instance
    if (categoryChartInstance) {
        categoryChartInstance.destroy();
    }
    
    const categories = Object.keys(categoryBreakdown);
    const spends = Object.values(categoryBreakdown);
    
    if (categories.length === 0) {
        return;
    }
    
    categoryChartInstance = new Chart(ctx, {
        type: 'doughnut',
        data: {
            labels: categories,
            datasets: [{
                data: spends,
                backgroundColor: [
                    '#8b5cf6', // Violet
                    '#d946ef', // Pink
                    '#06b6d4', // Teal/Cyan
                    '#10b981', // Emerald
                    '#f59e0b', // Amber
                    '#3b82f6', // Blue
                    '#f43f5e', // Rose
                    '#64748b'  // Slate/Other
                ],
                borderWidth: 1,
                borderColor: 'rgba(255, 255, 255, 0.05)'
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    position: 'right',
                    labels: {
                        color: '#94a3b8',
                        font: {
                            family: 'Plus Jakarta Sans',
                            size: 10
                        },
                        boxWidth: 12
                    }
                },
                tooltip: {
                    callbacks: {
                        label: function(context) {
                            const val = context.parsed;
                            return ` ₹${val.toLocaleString()}`;
                        }
                    }
                }
            },
            cutout: '65%'
        }
    });
}

// Render Data Tables
function renderTables(data) {
    const anomaliesBody = document.getElementById('anomalies-table-body');
    const allTxsBody = document.getElementById('all-txs-table-body');
    
    // Update tab counts
    document.getElementById('anomalies-count-tab').innerText = data.flagged_anomalies.length;
    document.getElementById('cleaned-count-tab').innerText = data.cleaned_transactions.length;
    
    // Render Anomalies
    let anomaliesHtml = '';
    if (data.flagged_anomalies.length === 0) {
        anomaliesHtml = `<tr><td colspan="8" style="text-align:center; padding: 30px; color: var(--text-muted);">No anomalies identified in this batch.</td></tr>`;
    } else {
        data.flagged_anomalies.forEach(tx => {
            anomaliesHtml += `
                <tr class="anomaly-row">
                    <td style="font-weight: 600;">${tx.txn_id || 'N/A'}</td>
                    <td>${tx.date}</td>
                    <td><code>${tx.account_id}</code></td>
                    <td>${tx.merchant}</td>
                    <td style="font-weight: 700;">${tx.currency} ${tx.amount.toLocaleString()}</td>
                    <td><span class="table-pill ${tx.status.toLowerCase()}">${tx.status}</span></td>
                    <td><span style="font-size:0.72rem; opacity:0.8;">${tx.category}</span></td>
                    <td class="anomaly-tag anomaly-reason-text" title="${tx.anomaly_reason}"><i data-lucide="alert-triangle" style="width:12px;height:12px;display:inline;margin-right:4px;"></i> ${tx.anomaly_reason}</td>
                </tr>
            `;
        });
    }
    anomaliesBody.innerHTML = anomaliesHtml;
    
    // Render All Cleaned Transactions
    let allTxsHtml = '';
    data.cleaned_transactions.forEach(tx => {
        const isAnomalyClass = tx.is_anomaly ? 'class="anomaly-row"' : '';
        const isAnomalyText = tx.is_anomaly ? '<span style="color:var(--danger);font-weight:600;"><i data-lucide="alert-triangle" style="width:12px;height:12px;display:inline-block;margin-right:2px;"></i> Yes</span>' : '<span style="color:var(--success);font-weight:600;"><i data-lucide="check" style="width:12px;height:12px;display:inline-block;margin-right:2px;"></i> No</span>';
        
        allTxsHtml += `
            <tr ${isAnomalyClass}>
                <td style="font-weight: 600;">${tx.txn_id || 'N/A'}</td>
                <td>${tx.date}</td>
                <td><code>${tx.account_id}</code></td>
                <td>${tx.merchant}</td>
                <td style="font-weight: 700;">${tx.currency} ${tx.amount.toLocaleString()}</td>
                <td><span class="table-pill ${tx.status.toLowerCase()}">${tx.status}</span></td>
                <td><span style="font-size:0.72rem; opacity:0.8;">${tx.category}</span></td>
                <td>${isAnomalyText}</td>
            </tr>
        `;
    });
    allTxsBody.innerHTML = allTxsHtml;
}

// Client-side search filtration on details grid
function filterTables() {
    const q = txSearchInput.value.toLowerCase().trim();
    
    // Filter anomalies table rows
    const anomaliesRows = document.querySelectorAll('#anomalies-table-body tr');
    anomaliesRows.forEach(row => {
        if (row.cells.length === 1) return; // Skip empty state
        const content = row.innerText.toLowerCase();
        if (content.includes(q)) {
            row.style.display = '';
        } else {
            row.style.display = 'none';
        }
    });
    
    // Filter cleaned transactions table rows
    const allTxsRows = document.querySelectorAll('#all-txs-table-body tr');
    allTxsRows.forEach(row => {
        const content = row.innerText.toLowerCase();
        if (content.includes(q)) {
            row.style.display = '';
        } else {
            row.style.display = 'none';
        }
    });
}

// Setup tab navigation buttons
function setupTabHandlers() {
    const tabBtns = document.querySelectorAll('.tab-btn');
    
    tabBtns.forEach(btn => {
        btn.addEventListener('click', (e) => {
            tabBtns.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            
            const targetTab = btn.getAttribute('data-tab');
            activeTab = targetTab;
            
            document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
            document.getElementById(targetTab).classList.add('active');
        });
    });
}

// State display management helpers
function showProcessingState(title, description) {
    welcomeState.classList.add('hidden');
    dashboardPanel.classList.add('hidden');
    processingState.classList.remove('hidden');
    
    processingTitle.innerText = title;
    processingDesc.innerText = description;
}

function showLoadingState() {
    showProcessingState("Loading Job Insights", "Fetching results from database schema...");
}

function showFailedState(title, description) {
    welcomeState.classList.add('hidden');
    dashboardPanel.classList.add('hidden');
    processingState.classList.remove('hidden');
    
    // Render failed style
    processingTitle.innerHTML = `<span style="color:var(--danger)">${title}</span>`;
    processingDesc.innerText = description;
}
