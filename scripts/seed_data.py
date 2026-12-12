from pathlib import Path

raw_dir = Path("./data/bronze")
raw_dir.mkdir(parents=True, exist_ok=True)

(raw_dir / "orders_raw.csv").write_text(
    "order_id,customer_id,order_date,amount,status\n"
    "1001,C01,2026-11-01,$120.50,completed\n"
    "1002,C02,11/02/2026,85.00,COMPLETED\n"
    "1003,C99,2026-11-03,N/A,pending\n"
    "1003,C99,2026-11-03,N/A,pending\n"
    "1004,C03,invalid_date,$1,450.00,refunded\n",
    encoding="utf-8",
)

(raw_dir / "customers.csv").write_text(
    "customer_id,segment,country\n"
    "C01,Enterprise,IN\n"
    "C02,SMB,US\n"
    "C03,Enterprise,DE\n",
    encoding="utf-8",
)
print("Seeded dirty CSVs in ./data/bronze")