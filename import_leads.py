"""Import a leads CSV and show how many are callable.

Usage:  python import_leads.py data/sample_leads.csv
        python import_leads.py data/karnataka_schools_clean.csv --consent-source "..." --consent-evidence "..."
"""
import argparse

from app import config
from app.leads_db import connect, eligible_leads, import_csv

ap = argparse.ArgumentParser()
ap.add_argument("csv_file")
ap.add_argument("--consent-source", default=None,
                help="where the permission came from, applied to rows with a blank consent_source")
ap.add_argument("--consent-evidence", default=None,
                help="describe the evidence you hold; applied to rows with a blank consent_evidence")
args = ap.parse_args()

conn = connect(config.DB_PATH)
print("Database:", config.DB_PATH)
summary = import_csv(conn, args.csv_file, args.consent_source, args.consent_evidence)
print("Import summary:", summary)

rejects = conn.execute("SELECT row_number, raw_phone, reason FROM import_rejects ORDER BY id DESC LIMIT ?",
                       (summary["rejected"],)).fetchall()
for r in rejects:
    print(f"  rejected row {r['row_number']}: {r['raw_phone']!r} -> {r['reason']}")

total = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
with_evidence = conn.execute(
    "SELECT COUNT(*) FROM leads WHERE TRIM(COALESCE(consent_evidence,'')) <> ''").fetchone()[0]
print(f"Leads in database: {total} | with permission evidence: {with_evidence}")
print(f"Callable right now (inside calling window): {len(eligible_leads(conn, limit=100000))}")

# Everything that could not be imported goes to a file you can fix by hand.
import csv
with open("data/import_rejects.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["csv_row", "raw_phone", "institution_name", "reason"])
    for r in conn.execute("SELECT row_number, raw_phone, institution_name, reason FROM import_rejects"):
        w.writerow(list(r))
print("Unimportable rows saved to data/import_rejects.csv")
