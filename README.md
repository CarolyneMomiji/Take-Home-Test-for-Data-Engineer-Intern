# Springer Capital — Referral Program Data Pipeline

## Overview
This pipeline processes seven CSV source files from the referral program, profiles
them, cleans and joins the data, converts UTC timestamps to local time, applies
business logic to flag potentially fraudulent referrals, and produces a final report.

## Project Structure
```
.
├── pipeline.py                  # Main pipeline script
├── requirements.txt             # Python dependencies
├── Dockerfile                   # Container definition
├── README.md                    # This file
└── data/                        # Input CSV files
    ├── lead_log.csv
    ├── paid_transactions.csv
    ├── referral_rewards.csv
    ├── user_logs.csv
    ├── user_referral_logs.csv
    ├── user_referral_statuses.csv
    └── user_referrals.csv
```

## Output Files

| File | Description | Rows |
|------|-------------|------|
| `referral_report.csv` | Final report with fraud detection flag `is_business_logic_valid` | 46 |
| `data_profiling_report.csv` | Null counts, distinct counts, and sample values per column across all source tables | 44 |

---

## Option A — Google Colab

### Prerequisites
- A Google account with access to [Google Colab](https://colab.research.google.com)
- All 7 CSV source files
- `pipeline.py`

### Steps

**1. Open a new Colab notebook**

Go to [colab.research.google.com](https://colab.research.google.com) and create a new notebook.

**2. Upload `pipeline.py` to the Colab session**

In the Files panel on the left, click the upload icon and upload `pipeline.py`.
Alternatively, run this cell:
```python
from google.colab import files
files.upload()  # select pipeline.py from your local machine
```

**3. Run the pipeline**

Open `pipeline.py` in Colab and click **Run All** (Runtime → Run All), or run each cell sequentially from top to bottom.

When prompted by the file upload dialog, select **all 7 CSV files at once**:
- `lead_log.csv`
- `paid_transactions.csv`
- `referral_rewards.csv`
- `user_logs.csv`
- `user_referral_logs.csv`
- `user_referral_statuses.csv`
- `user_referrals.csv`

The pipeline will load, process, and validate the data automatically.

**5. Download the output files**

Once the pipeline finishes, the output files will be saved to `/content/output/`.
Find them in the Files panel and right-click to download:
- `referral_report.csv`
- `data_profiling_report.csv`

Or download them programmatically:
```python
from google.colab import files
files.download('/content/output/referral_report.csv')
files.download('/content/output/data_profiling_report.csv')
```

---

## Option B — Docker

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows/Mac)
  or Docker Engine (Linux)

### 1. Place your CSV files in the `data/` folder
```
project/
├── data/
│   ├── lead_log.csv
│   ├── paid_transactions.csv
│   └── ... (all 7 CSV files)
├── pipeline.py
├── requirements.txt
└── Dockerfile
```

> **Note:** Before building, update the `DATA_DIR` and `OUTPUT_DIR` values in
> `pipeline.py` to use environment variables so paths can be passed in at runtime:
> ```python
> DATA_DIR   = os.getenv("DATA_DIR", "./data")
> OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./output")
> ```
> Also remove the `from google.colab import files` and `files.upload()` lines
> as these are Colab-specific and not needed in Docker.

### 2. Build the Docker image
```bash
docker build -t springercap-pipeline .
```

### 3. Run the container
The `output/` folder will be created automatically in your current directory
and will contain the two output CSV files after the run.

```bash
# Linux / macOS
docker run --rm \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/output:/app/output" \
  springercap-pipeline

# Windows PowerShell
docker run --rm `
  -v "${PWD}/data:/app/data" `
  -v "${PWD}/output:/app/output" `
  springercap-pipeline
```

### 4. Retrieve the output files
```bash
ls output/
# referral_report.csv
# data_profiling_report.csv
```

---

## Business Logic Summary

Each row in `referral_report.csv` has an `is_business_logic_valid` flag:

| Value | Meaning |
|-------|---------|
| `True` | Referral passes all business rules — no fraud detected |
| `False` | Potential fraud detected — requires review |

### Valid conditions
- **V1** — Reward > 0, status = Berhasil, transaction is PAID + NEW, occurred after
  referral in the same month, referrer is active and not deleted, reward granted.
- **V2** — Status is Menunggu (Pending) or Tidak Berhasil (Failed) with no reward assigned.

### Invalid conditions (fraud signals)
- **I1** — Reward assigned but referral status is not Berhasil.
- **I2** — Reward assigned but no transaction linked.
- **I3** — No reward assigned, yet a PAID transaction occurred after the referral date.
- **I4** — Status is Berhasil but no reward assigned.
- **I5** — Transaction timestamp predates the referral creation timestamp.
