#!/usr/bin/env python3
"""
linkedin_search_links.py
=========================
Turns a leads CSV (from govcon_leads.py) into a CSV with a ready-to-click
LinkedIn people-search URL for each company, so you can work through the
list fast by hand.

WHY THIS ISN'T A BULK LINKEDIN SCRAPER (ON PURPOSE)
-----------------------------------------------------
LinkedIn's User Agreement prohibits automated scraping/data collection --
bots that log in and pull names, titles, or emails at scale. LinkedIn
actively pursues (and has sued) companies that do this, and it's the kind
of ToS violation that also risks getting the account used for it banned.
So this script does NOT open LinkedIn, log in, or extract anything.

What it DOES do: for each company name in your CSV, it builds the exact
LinkedIn people-search URL you'd type by hand (filtered by company name and
optional title keywords like "founder" or "business development"). You (or
someone on your team) then click through the list and use LinkedIn's own
search normally -- that's just a human using LinkedIn as intended, at a
human pace, which is exactly what LinkedIn's terms allow.

For genuinely AUTOMATED contact discovery at scale (no manual clicking),
the compliant route is a licensed data provider with its own API --
Apollo.io, Clay, Lusha, or Vibe Prospecting all showed up as connectable
tools in this workspace (Settings -> Connectors on claude.ai). Those
companies have their own data-sourcing agreements and don't scrape
LinkedIn live, so using them doesn't carry the same risk. Once one is
connected, I can wire an enrichment step directly into govcon_leads.py's
output.

USAGE
-----
    python3 linkedin_search_links.py output/award_winners_software_2026-08-20.csv
    python3 linkedin_search_links.py output/small_business_registry_software_2026-08-20.csv --title "founder OR owner OR business development"

Output: same filename with _linkedin_links.csv appended, opened in Excel it
gives you one row per company with a clickable search URL column.
"""

import argparse
import csv
import os
import sys
from urllib.parse import quote


def company_name_from_row(row):
    for key in ("recipient_name", "legal_business_name"):
        if row.get(key):
            return row[key]
    return None


def build_linkedin_search_url(company_name, title_keywords=None):
    # Standard LinkedIn people-search URL with company + optional title filter.
    # This mirrors what typing into the LinkedIn search bar produces --
    # no API call, no login, no scraping.
    params = f"keywords={quote(company_name)}"
    if title_keywords:
        params += f"%20{quote(title_keywords)}"
    return f"https://www.linkedin.com/search/results/people/?{params}"


def main():
    parser = argparse.ArgumentParser(description="Build LinkedIn search links for each lead in a CSV")
    parser.add_argument("input_csv")
    parser.add_argument("--title", default="founder OR owner OR president OR \"business development\"",
                         help="Title keywords to bias the search toward decision-makers")
    args = parser.parse_args()

    if not os.path.exists(args.input_csv):
        print(f"File not found: {args.input_csv}", file=sys.stderr)
        sys.exit(1)

    rows = []
    with open(args.input_csv, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        for row in reader:
            name = company_name_from_row(row)
            row["linkedin_search_url"] = build_linkedin_search_url(name, args.title) if name else ""
            rows.append(row)

    out_path = args.input_csv.rsplit(".csv", 1)[0] + "_linkedin_links.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames + ["linkedin_search_url"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows with LinkedIn search links -> {out_path}")
    print("Open in Excel/Sheets, ctrl+click each link, and log the actual contact "
          "you find. This step is intentionally manual -- see the module "
          "docstring for why.")


if __name__ == "__main__":
    main()
