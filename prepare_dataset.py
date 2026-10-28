"""Convert Karnataka_Schools_Coloured.xlsx into the CSV format that import_leads.py expects.

Usage:
    pip install pandas openpyxl
    python prepare_dataset.py data/Karnataka_Schools_Coloured.xlsx

Writes:
    data/karnataka_schools_clean.csv   rows with at least one valid phone number
    data/phone_review.csv              rows whose phone could not be read (fix by hand or skip)
"""
import re
import sys
from pathlib import Path

import pandas as pd


def extract_numbers(raw):
    """Pull every valid 10-digit Indian number out of a messy phone cell.

    Handles: '080  25300408', '9901302904', '0484  080-28148554 9972099440',
    '080  25705171  5705172' (two local numbers on one STD code), '+91...' and
    '0 08065700142'. Returns a list of 10-digit national numbers (no +91).
    """
    toks = re.findall(r"\d+", str(raw or ""))
    nums, i = [], 0
    while i < len(toks):
        t = toks[i]
        if len(t) == 12 and t.startswith("91") and t[2] in "6789":
            nums.append(t[2:]); i += 1; continue
        if len(t) == 11 and t.startswith("0"):
            nums.append(t[1:]); i += 1; continue          # 0 + 10 digits
        if len(t) == 10 and t[0] in "6789":
            nums.append(t); i += 1; continue               # mobile, or STD+local without the 0
        if (len(t) == 4 and t[0] in "679" and i + 1 < len(toks)
                and len(toks[i + 1]) == 6):                # mobile split by a space
            nums.append(t + toks[i + 1]); i += 2; continue
        zero_std = t.startswith("0") and 3 <= len(t) <= 5
        bare_std = t[0] == "8" and 2 <= len(t) <= 4        # Karnataka STD codes all start with 8
        if (zero_std or bare_std) and i + 1 < len(toks):
            std, i = (t[1:] if zero_std else t), i + 1     # STD code, then one or more local numbers
            while i < len(toks):
                loc = toks[i]
                if len(std + loc) == 10:
                    nums.append(std + loc); i += 1
                elif len(loc.lstrip("0")) == 10:           # STD repeated inside the local part
                    nums.append(loc.lstrip("0")); i += 1
                else:
                    break
            continue
        i += 1
    seen, out = set(), []
    for n in nums:
        if n not in seen:
            seen.add(n); out.append(n)
    return out


def line_kind(n):
    # 10-digit numbers starting with 8 can be a Karnataka STD+local landline OR a mobile.
    return "mobile" if n[0] in "679" else "landline_or_mobile"


def pick_primary(nums):
    mobiles = [n for n in nums if n[0] in "679"]
    primary = (mobiles or nums)[0]
    alt = next((n for n in nums if n != primary), "")
    return primary, alt


def main(path):
    df = pd.read_excel(path, dtype=str)
    df.columns = [c.strip() for c in df.columns]           # source headers have trailing spaces
    good, review = [], []
    for _, r in df.iterrows():
        nums = extract_numbers(r.get("Phone"))
        base = {
            "institution_name": (r.get("School Name") or "").strip(),
            "institution_type": "School",
            "city": (r.get("District") or "").strip(),
            "state": (r.get("State") or "").strip(),
            "contact_person": (r.get("Principal/Head of School") or "").strip(),
            "language_pref": "en",
            "email": (r.get("Email") or "").strip() if pd.notna(r.get("Email")) else "",
            "source_id": (r.get("Aff No") or "").strip(),
            "notes": f"Level: {(r.get('Status') or '').strip()}",
        }
        if not nums:
            review.append({**base, "raw_phone": r.get("Phone"), "address": r.get("Address")})
            continue
        primary, alt = pick_primary(nums)
        good.append({**base, "phone": primary,
                     "notes": base["notes"] + (f"; alt phone: {alt}" if alt else "")})

    out = Path("data"); out.mkdir(exist_ok=True)
    pd.DataFrame(good).to_csv(out / "karnataka_schools_clean.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(review).to_csv(out / "phone_review.csv", index=False, encoding="utf-8-sig")

    gd = pd.DataFrame(good)
    print(f"Source rows:            {len(df)}")
    print(f"With a valid phone:     {len(good)}  -> data/karnataka_schools_clean.csv")
    print(f"Need manual review:     {len(review)}  -> data/phone_review.csv")
    print(f"Unique phone numbers:   {gd['phone'].nunique()} (duplicates are merged on import)")
    print(f"Email present:          {(gd['email'] != '').sum()}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python prepare_dataset.py <Karnataka_Schools_Coloured.xlsx>")
    main(sys.argv[1])
