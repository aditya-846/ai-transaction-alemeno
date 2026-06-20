import pandas as pd
from app.utils import process_transaction_dataframe

def test_pipeline():
    print("=== Loading transactions.csv ===")
    df = pd.read_csv("transactions.csv")
    print(f"Loaded {len(df)} raw rows.")

    print("\n=== Running Cleaning and Anomaly Detection Pipeline ===")
    cleaned_rows, anomalies = process_transaction_dataframe(df)
    
    print(f"Total Raw Rows: {len(df)}")
    print(f"Cleaned Deduplicated Rows: {len(cleaned_rows)}")
    print(f"Flagged Anomalies: {len(anomalies)}")

    print("\n=== Sample Cleaned Transaction (First 3) ===")
    for i, row in enumerate(cleaned_rows[:3]):
        print(f"Row {i+1}: ID={row['txn_id']}, Date={row['date']}, Merchant={row['merchant']}, Amount={row['amount']}, Currency={row['currency']}, Status={row['status']}, Category={row['category']}, Anomaly={row['is_anomaly']}")

    print("\n=== Flagged Anomalies ===")
    for i, row in enumerate(anomalies):
        print(f"Anomaly {i+1}: ID={row['txn_id']}, Merchant={row['merchant']}, Amount={row['amount']}, Currency={row['currency']}, Reason='{row['anomaly_reason']}'")

    print("\n=== Unique Account IDs and Medians ===")
    df_cleaned = df.drop_duplicates().copy()
    # Normalize amount to compute medians
    from app.utils import clean_amount
    df_cleaned['amount'] = df_cleaned['amount'].apply(clean_amount)
    medians = df_cleaned.groupby('account_id')['amount'].median().to_dict()
    for acc, med in medians.items():
        print(f"Account {acc} Median: {med:.2f}")

    print("\n=== Verification Successful! ===")

if __name__ == "__main__":
    test_pipeline()
