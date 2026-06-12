# -*- coding: utf-8 -*-
"""
Springer Capital - Referral Program Data Pipeline
_______________________________________________________
Author  : HY Carolyne Tso
Purpose : Load, clean, process, and validate referral program data.
          Outputs:
            - referral_report.csv   (46 rows, main output)
            - data_profiling_report.csv
"""

#Import and Setup
import pandas as pd
import numpy as np
from zoneinfo import ZoneInfo
import os

print("Libraries loaded")

# Configuration
# Reads from environment variables so paths can be set at runtime (e.g. via Docker).
# Defaults to ./data and ./output if not set.
DATA_DIR   = os.getenv("DATA_DIR", "./data")      # input CSVs
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./output")  # output CSVs
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Load CSV files
def load_data(data_dir: str) -> dict:
    """Load all CSV source files into a dictionary of DataFrames."""
    files = {
        "user_referrals":        "user_referrals.csv",
        "user_referral_logs":    "user_referral_logs.csv",
        "user_logs":             "user_logs.csv",
        "paid_transactions":     "paid_transactions.csv",
        "referral_rewards":      "referral_rewards.csv",
        "user_referral_statuses":"user_referral_statuses.csv",
        "lead_logs":             "lead_log.csv",
    }
    dfs = {}
    for key, fname in files.items():
        path = os.path.join(data_dir, fname)
        dfs[key] = pd.read_csv(path)
        print(f"  Loaded {key}: {dfs[key].shape}")
    return dfs

# Data Profiling
def profile_tables(dfs: dict) -> pd.DataFrame:
    """
    Profile each table: null count, null %, distinct count, sample value.
    Saves result to data_profiling_report.csv.
    """
    rows = []
    for table_name, df in dfs.items():
        for col in df.columns:
            s = df[col]
            null_count = int(s.isna().sum())
            rows.append({
                "Table":          table_name,
                "Column":         col,
                "Data Type":      str(s.dtype),
                "Total Rows":     len(df),
                "Null Count":     null_count,
                "Null %":         f"{null_count / len(df) * 100:.1f}%",
                "Distinct Count": int(s.nunique(dropna=False)),
                "Sample Value":   str(s.dropna().iloc[0]) if null_count < len(df) else "ALL NULL",
            })
    return pd.DataFrame(rows)

# Data Cleaning

def parse_timestamps(dfs: dict) -> dict:
    """Parse ISO-8601 string columns into timezone-aware UTC Timestamps."""
    ts_map = {
        "user_referrals":        ["referral_at", "updated_at"],
        "user_referral_logs":    ["created_at"],
        "paid_transactions":     ["transaction_at"],
        "lead_logs":             ["created_at"],
    }
    for table, cols in ts_map.items():
        for col in cols:
            dfs[table][col] = pd.to_datetime(dfs[table][col], utc=True, errors="coerce")

    # membership_expired_date is a date-only field; parse without timezone
    dfs["user_logs"]["membership_expired_date"] = pd.to_datetime(
        dfs["user_logs"]["membership_expired_date"], errors="coerce"
    )
    return dfs


def clean_tables(dfs: dict) -> dict:
    """
    - Deduplicate user_logs (multiple rows per user_id; keep latest).
    - Deduplicate user_referral_logs (keep rewarded row or latest per referral).
    - Extract numeric reward days from referral_rewards.
    """
    # user_logs: keep one row per user_id (latest id = most recent snapshot)
    dfs["user_logs"] = (
        dfs["user_logs"]
        .sort_values("id")
        .drop_duplicates(subset="user_id", keep="last")
        .copy()
    )

    # user_referral_logs: prefer is_reward_granted=True, then latest created_at
    url = dfs["user_referral_logs"].sort_values(
        ["user_referral_id", "is_reward_granted", "created_at"],
        ascending=[True, False, False],
    )
    url = url.drop_duplicates(subset="user_referral_id", keep="first").copy()
    # Capture the timestamp at which the reward was granted (NaT if not granted)
    url["reward_granted_at"] = url.apply(
        lambda r: r["created_at"] if r["is_reward_granted"] else pd.NaT, axis=1
    )
    dfs["user_referral_logs"] = url

    # referral_rewards: extract numeric days from "X days" string
    dfs["referral_rewards"]["num_reward_days"] = (
        dfs["referral_rewards"]["reward_value"].str.extract(r"(\d+)").astype(int)
    )
    return dfs

# Data Processing
def join_tables(dfs: dict) -> pd.DataFrame:
    """
    Merge all tables into a single denormalised DataFrame.
    Join order:
      user_referrals
        → user_referral_statuses   (status description)
        → referral_rewards         (reward days)
        → user_referral_logs       (transaction link, reward granted flag)
        → paid_transactions        (transaction details)
        → user_logs                (referrer details)
        → lead_logs                (source category for Lead referrals)
    """
    ur   = dfs["user_referrals"]
    urs  = dfs["user_referral_statuses"]
    rr   = dfs["referral_rewards"]
    url  = dfs["user_referral_logs"]
    pt   = dfs["paid_transactions"]
    ul   = dfs["user_logs"]
    ll   = dfs["lead_logs"]

    df = ur.merge(
        urs.rename(columns={"id": "user_referral_status_id", "description": "referral_status"})[
            ["user_referral_status_id", "referral_status"]
        ],
        on="user_referral_status_id", how="left",
    )

    df = df.merge(
        rr.rename(columns={"id": "referral_reward_id"})[["referral_reward_id", "num_reward_days"]],
        on="referral_reward_id", how="left",
    )

    df = df.merge(
        url[["user_referral_id", "source_transaction_id", "is_reward_granted", "reward_granted_at"]],
        left_on="referral_id", right_on="user_referral_id", how="left",
    )

    df = df.merge(
        pt[["transaction_id", "transaction_status", "transaction_at",
            "transaction_location", "transaction_type", "timezone_transaction"]],
        on="transaction_id", how="left",
    )

    referrer_cols = ul[["user_id", "name", "phone_number", "homeclub",
                         "membership_expired_date", "is_deleted", "timezone_homeclub"]].copy()
    referrer_cols.columns = [
        "referrer_id", "referrer_name", "referrer_phone_number",
        "referrer_homeclub", "membership_expired_date", "referrer_is_deleted",
        "timezone_homeclub",
    ]
    df = df.merge(referrer_cols, on="referrer_id", how="left")

    lead_src = ll[["lead_id", "source_category"]].drop_duplicates("lead_id")
    df = df.merge(lead_src, left_on="referee_id", right_on="lead_id", how="left")

    return df


def add_source_category(df: pd.DataFrame) -> pd.DataFrame:
    """
    Derive referral_source_category:
      'User Sign Up'      → 'Online'
      'Draft Transaction' → 'Offline'
      'Lead'              → source_category from lead_logs
    """
    mapping = {"User Sign Up": "Online", "Draft Transaction": "Offline"}

    def categorise(row):
        if row["referral_source"] in mapping:
            return mapping[row["referral_source"]]
        return row.get("source_category")  # Lead path

    df["referral_source_category"] = df.apply(categorise, axis=1)
    return df


def convert_tz(ts, tz_str):
    """Convert a UTC-aware Timestamp to local naive datetime."""
    if pd.isna(ts):
        return ts
    if pd.isna(tz_str):
        return ts.replace(tzinfo=None)
    try:
        return ts.astimezone(ZoneInfo(str(tz_str))).replace(tzinfo=None)
    except Exception:
        return ts.replace(tzinfo=None)


def localise_timestamps(df: pd.DataFrame) -> pd.DataFrame:
    """
    Convert all UTC timestamps to local time using the timezone columns:
      - referral_at / updated_at  → timezone_homeclub
      - transaction_at            → timezone_transaction
      - reward_granted_at         → timezone_homeclub (fallback: timezone_transaction)
    """
    df["tz"] = df["timezone_transaction"].combine_first(df["timezone_homeclub"])

    df["referral_at"]      = df.apply(lambda r: convert_tz(r["referral_at"],     r["timezone_homeclub"]),    axis=1)
    df["updated_at"]       = df.apply(lambda r: convert_tz(r["updated_at"],      r["tz"]),                   axis=1)
    df["transaction_at"]   = df.apply(lambda r: convert_tz(r["transaction_at"],  r["timezone_transaction"]), axis=1)
    df["reward_granted_at"]= df.apply(lambda r: convert_tz(r["reward_granted_at"],r["tz"]),                  axis=1)
    return df


def apply_initcap(df: pd.DataFrame) -> pd.DataFrame:
    """Apply Title Case to string columns, excluding club/location names."""
    initcap_cols = [
        "referral_source", "referral_source_category", "referral_status",
        "referrer_name", "referee_name", "transaction_status", "transaction_type",
    ]
    for col in initcap_cols:
        if col in df.columns:
            df[col] = df[col].apply(lambda x: x.title() if isinstance(x, str) else x)
    return df

# Business Logic Validation (Fraud Detection)
def validate_referral(row) -> bool:
    """
    Returns True (valid) or False (potentially fraudulent) for each referral row.

    Valid conditions
    ----------------
    V1 – Reward is granted for a successful, paid, new transaction in the same
         month by a non-deleted referrer whose membership is still active.
    V2 – Pending / failed referrals carry no reward.

    Invalid conditions (fraud signals)
    ------------------------------------
    I1 – Reward exists but status is NOT 'Berhasil'.
    I2 – Reward exists but no transaction linked.
    I3 – No reward, yet a PAID transaction occurred after the referral date.
    I4 – Status is 'Berhasil' but no reward assigned.
    I5 – Transaction predates the referral (temporal anomaly).
    """
    status     = row["referral_status"]
    rwd_days   = row["num_reward_days"]
    txn_id     = row["transaction_id"]
    txn_status = str(row["transaction_status"]).upper() if pd.notna(row["transaction_status"]) else ""
    txn_type   = str(row["transaction_type"]).upper()   if pd.notna(row["transaction_type"])   else ""
    txn_at     = row["_txn_at_utc"]    # original UTC for comparisons
    ref_at     = row["_ref_at_utc"]    # original UTC for comparisons
    mem_exp_ts = row["mem_exp_ts"]     # UTC-aware
    is_del     = row["referrer_is_deleted"]
    is_rwd     = row["is_reward_granted"]

    has_reward  = pd.notna(rwd_days) and rwd_days > 0
    has_txn     = pd.notna(txn_id)
    txn_paid    = txn_status == "PAID"
    txn_new     = txn_type == "NEW"
    txn_after   = pd.notna(txn_at) and pd.notna(ref_at) and txn_at > ref_at
    same_month  = (pd.notna(txn_at) and pd.notna(ref_at) and
                   txn_at.year == ref_at.year and txn_at.month == ref_at.month)
    mem_valid   = pd.isna(mem_exp_ts) or (pd.notna(ref_at) and mem_exp_ts >= ref_at)
    not_deleted = pd.isna(is_del) or not bool(is_del)

    # --- Valid ---
    if (has_reward and status == "Berhasil" and has_txn and txn_paid and txn_new
            and txn_after and same_month and mem_valid and not_deleted and bool(is_rwd)):
        return True

    if status in ("Menunggu", "Tidak Berhasil") and not has_reward:
        return True

    # --- Invalid ---
    if has_reward and status != "Berhasil":        return False   # I1
    if has_reward and not has_txn:                 return False   # I2
    if (not has_reward and has_txn and txn_paid    # I3
            and pd.notna(txn_at) and pd.notna(ref_at) and txn_at > ref_at):
        return False
    if status == "Berhasil" and not has_reward:    return False   # I4
    if (has_txn and pd.notna(txn_at) and pd.notna(ref_at)
            and txn_at < ref_at):                  return False   # I5

    # Remaining rows (e.g. Menunggu/Tidak Berhasil with no reward, no txn)
    return True


def run_business_logic(df: pd.DataFrame, dfs_raw: dict) -> pd.DataFrame:
    """
    Attach UTC originals as helper columns, run validation row-by-row,
    then drop the helper columns.
    """
    # Re-parse UTC timestamps from raw sources for accurate comparisons
    ur_raw = dfs_raw["user_referrals"].copy()
    ur_raw["referral_at_utc"] = pd.to_datetime(ur_raw["referral_at"], utc=True, errors="coerce")
    pt_raw = dfs_raw["paid_transactions"].copy()
    pt_raw["transaction_at_utc"] = pd.to_datetime(pt_raw["transaction_at"], utc=True, errors="coerce")

    df = df.merge(ur_raw[["referral_id", "referral_at_utc"]], on="referral_id", how="left")
    df = df.merge(pt_raw[["transaction_id", "transaction_at_utc"]], on="transaction_id", how="left", suffixes=("", "_pt"))

    df["_ref_at_utc"] = df["referral_at_utc"]
    df["_txn_at_utc"] = df["transaction_at_utc"]

    # membership_expired_date → UTC-aware for comparison
    df["mem_exp_ts"] = pd.to_datetime(
        dfs_raw["user_logs"].drop_duplicates("user_id").set_index("user_id")
        .reindex(df["referrer_id"])["membership_expired_date"].values,
        errors="coerce",
    ).tz_localize("UTC")

    df["is_business_logic_valid"] = df.apply(validate_referral, axis=1)

    # Drop helper columns
    df = df.drop(columns=["referral_at_utc", "transaction_at_utc",
                           "_ref_at_utc", "_txn_at_utc", "mem_exp_ts"], errors="ignore")
    return df

# General Final Report
def build_report(df: pd.DataFrame) -> pd.DataFrame:
    """Select and rename columns to match the required output schema."""
    df = df.reset_index(drop=True)
    df["referral_details_id"] = df.index + 1

    def fmt(s):
        if pd.isna(s) or s is None:
            return None
        try:
            return s.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return None

    return pd.DataFrame({
        "referral_details_id":      df["referral_details_id"],
        "referral_id":              df["referral_id"],
        "referral_source":          df["referral_source"],
        "referral_source_category": df["referral_source_category"],
        "referral_at":              df["referral_at"].apply(fmt),
        "referrer_id":              df["referrer_id"],
        "referrer_name":            df["referrer_name"],
        "referrer_phone_number":    df["referrer_phone_number"],
        "referrer_homeclub":        df["referrer_homeclub"],
        "referee_id":               df["referee_id"],
        "referee_name":             df["referee_name"],
        "referee_phone":            df["referee_phone"],
        "referral_status":          df["referral_status"],
        "num_reward_days":          df["num_reward_days"],
        "transaction_id":           df["transaction_id"],
        "transaction_status":       df["transaction_status"],
        "transaction_at":           df["transaction_at"].apply(fmt),
        "transaction_location":     df["transaction_location"],
        "transaction_type":         df["transaction_type"],
        "updated_at":               df["updated_at"].apply(fmt),
        "reward_granted_at":        df["reward_granted_at"].apply(fmt),
        "is_business_logic_valid":  df["is_business_logic_valid"],
    })

# Main
def main():
    print("=== Springer Capital Referral Pipeline ===\n")

    print("[1] Loading data...")
    dfs = load_data(DATA_DIR)
    # Keep a raw copy for UTC comparisons in business logic
    dfs_raw = {k: v.copy() for k, v in dfs.items()}

    print("\n[2] Profiling tables...")
    profile = profile_tables(dfs)
    profile_path = os.path.join(OUTPUT_DIR, "data_profiling_report.csv")
    profile.to_csv(profile_path, index=False)
    print(f"    Saved → {profile_path}")

    print("\n[3] Cleaning data...")
    dfs = parse_timestamps(dfs)
    dfs = clean_tables(dfs)

    print("\n[4] Processing data...")
    df = join_tables(dfs)
    df = add_source_category(df)
    df = localise_timestamps(df)
    df = apply_initcap(df)

    print("\n[5] Running business logic validation...")
    df = run_business_logic(df, dfs_raw)
    valid   = df["is_business_logic_valid"].sum()
    invalid = (~df["is_business_logic_valid"]).sum()
    print(f"    Total rows : {len(df)}")
    print(f"    Valid      : {valid}")
    print(f"    Invalid    : {invalid}")

    print("\n[6] Generating report...")
    report = build_report(df)
    report_path = os.path.join(OUTPUT_DIR, "referral_report.csv")
    report.to_csv(report_path, index=False)
    print(f"    Saved → {report_path}")

    print("\n=== Pipeline complete ===")


if __name__ == "__main__":
    main()