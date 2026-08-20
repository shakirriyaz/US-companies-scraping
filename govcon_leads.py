#!/usr/bin/env python3
"""
govcon_leads.py
================
Pulls leads from three official, free US government data sources and writes
them to CSVs you can sort/filter in Excel or feed into a CRM. All NAICS codes
and keywords are 100% configurable in config.json -- nothing is hardcoded, so
you have full freedom to point this at any industry.

SOURCES
-------
1. SAM.gov Contract Opportunities API
   Open solicitations you (or a team you sub under) could bid on right now.

2. USASpending.gov Award Search API
   Companies that recently WON a federal contract in your target NAICS codes.
   These are potential CLIENTS, not competitors -- a small prime that just
   won an award often has no in-house capacity and needs a subcontractor,
   software vendor, or proposal writer to help deliver it. This script can
   filter to "Small Business" recipients only, and locally scores recipients
   who show up with only 1-2 awards / lower total dollar volume in the pull
   as more likely to be under-resourced and open to subcontracting.

3. SAM.gov Entity Management API (NEW)
   The broader universe of SAM-registered small businesses in your NAICS
   codes -- not just ones that recently won something. This is the closest
   free equivalent to SBA's old "Dynamic Small Business Search" (DSBS),
   which was replaced in July 2025 by SBA's Small Business Search (SBS) at
   https://search.certifications.sba.gov/ -- that site has no public API, so
   for anything the API can't reach, search it manually by NAICS code; it's
   worth doing by hand for your top few NAICS codes even if you never run
   this script.
   NOTE: this API returns company name, UEI, address, and business-type
   flags publicly. Point-of-contact NAME is public; POC EMAIL/PHONE are
   FOUO-restricted and NOT returned by this API. You'll still need to look
   up the actual contact (LinkedIn, company site) for each hit -- this
   script will not fabricate an email for you.

SETUP
-----
1. Get a free SAM.gov API key:
   - Log in at https://sam.gov with a personal account
   - Account Details -> "Request Public API Key"
   - export SAM_API_KEY="your-key-here"
   (USASpending.gov needs NO key at all.)

2. pip install -r requirements.txt

3. Edit config.json -- add/remove NAICS codes and keywords freely, per
   profile, or add a whole new profile. See naics_reference.md for a
   starter list of codes for software, civil engineering, and proposal
   writing, plus how to look up any other code.

4. Run it, e.g.:
       python3 govcon_leads.py --profile software
       python3 govcon_leads.py --profile civil_engineering
       python3 govcon_leads.py --naics 541511,236220 --keywords "software,IT"
       python3 govcon_leads.py --list-naics

5. Output lands in ./output/*.csv

SCHEDULING
----------
Linux/Mac cron (every weekday at 7am):
    crontab -e
    0 7 * * 1-5 cd /path/to/leadgen && /usr/bin/python3 govcon_leads.py --profile software >> run.log 2>&1
Windows: same command via Task Scheduler.
"""

import argparse
import csv
import datetime
import json
import os
import sys
import time
from collections import defaultdict

import requests

SAM_OPPS_API_BASE = "https://api.sam.gov/opportunities/v2/search"
SAM_ENTITY_API_BASE = "https://api.sam.gov/entity-information/v4/entities"
USASPENDING_API_BASE = "https://api.usaspending.gov/api/v2/search/spending_by_award/"

SAM_PAGE_SIZE = 100
SAM_MAX_PAGES = 3
USASPENDING_PAGE_SIZE = 100
USASPENDING_MAX_PAGES = 3
SAM_ENTITY_PAGE_SIZE = 100
SAM_ENTITY_MAX_PAGES = 2


# --------------------------------------------------------------------------
# Config loading
# --------------------------------------------------------------------------

def load_config(path="config.json"):
    with open(path) as f:
        cfg = json.load(f)
    cfg.pop("_comment", None)
    return cfg


def print_naics_reference():
    ref_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "naics_reference.md")
    if os.path.exists(ref_path):
        with open(ref_path) as f:
            print(f.read())
    else:
        print("naics_reference.md not found -- see README for common NAICS codes.")


# --------------------------------------------------------------------------
# SOURCE 1: SAM.gov -- active opportunities you could bid/sub on
# --------------------------------------------------------------------------

def fetch_sam_opportunities(naics_codes, keywords, days_back=14, api_key=None):
    api_key = api_key or os.environ.get("SAM_API_KEY")
    if not api_key:
        print("  [SAM.gov Opportunities] Skipped -- no SAM_API_KEY set.", file=sys.stderr)
        return []

    posted_to = datetime.date.today()
    posted_from = posted_to - datetime.timedelta(days=days_back)

    results = []
    for naics in naics_codes:
        for page in range(SAM_MAX_PAGES):
            params = {
                "api_key": api_key,
                "postedFrom": posted_from.strftime("%m/%d/%Y"),
                "postedTo": posted_to.strftime("%m/%d/%Y"),
                "ncode": naics,
                "limit": SAM_PAGE_SIZE,
                "offset": page * SAM_PAGE_SIZE,
                "status": "active",
            }
            try:
                resp = requests.get(SAM_OPPS_API_BASE, params=params, timeout=30)
                resp.raise_for_status()
            except requests.RequestException as e:
                print(f"  [SAM.gov Opportunities] Error for NAICS {naics}: {e}", file=sys.stderr)
                break

            notices = resp.json().get("opportunitiesData", [])
            if not notices:
                break

            for n in notices:
                title = (n.get("title") or "").lower()
                keyword_match = not keywords or any(k.lower() in title for k in keywords)
                results.append({
                    "source": "SAM.gov (open solicitation)",
                    "naics": naics,
                    "title": n.get("title"),
                    "agency": n.get("fullParentPathName"),
                    "notice_type": n.get("type"),
                    "set_aside": n.get("typeOfSetAsideDescription"),
                    "posted_date": n.get("postedDate"),
                    "response_deadline": n.get("responseDeadLine"),
                    "sol_number": n.get("solicitationNumber"),
                    "link": n.get("uiLink"),
                    "keyword_match": keyword_match,
                })

            if len(notices) < SAM_PAGE_SIZE:
                break
            time.sleep(0.5)

    return results


# --------------------------------------------------------------------------
# SOURCE 2: USASpending.gov -- recent award winners, optionally filtered to
# small business, with a local "likely under-resourced" heuristic
# --------------------------------------------------------------------------

def fetch_usaspending_awards(naics_codes, days_back=90, recipient_type_names=None):
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=days_back)

    results = []
    for naics in naics_codes:
        for page in range(1, USASPENDING_MAX_PAGES + 1):
            filters = {
                "naics_codes": {"require": [naics]},
                "award_type_codes": ["A", "B", "C", "D"],
                "time_period": [{"start_date": start_date.isoformat(), "end_date": end_date.isoformat()}],
            }
            if recipient_type_names:
                filters["recipient_type_names"] = recipient_type_names

            body = {
                "filters": filters,
                "fields": [
                    "Award ID", "Recipient Name", "Recipient UEI",
                    "Award Amount", "Start Date", "Awarding Agency",
                    "Awarding Sub Agency", "Place of Performance State Code",
                ],
                "sort": "Award Amount",
                "order": "desc",
                "page": page,
                "limit": USASPENDING_PAGE_SIZE,
            }
            try:
                resp = requests.post(USASPENDING_API_BASE, json=body, timeout=30)
                resp.raise_for_status()
            except requests.RequestException as e:
                print(f"  [USASpending] Error for NAICS {naics}: {e}", file=sys.stderr)
                break

            data = resp.json()
            awards = data.get("results", [])
            if not awards:
                break

            for a in awards:
                results.append({
                    "source": "USASpending.gov (recent award winner)",
                    "naics": naics,
                    "recipient_name": a.get("Recipient Name"),
                    "recipient_uei": a.get("Recipient UEI"),
                    "award_amount": a.get("Award Amount"),
                    "start_date": a.get("Start Date"),
                    "awarding_agency": a.get("Awarding Agency"),
                    "awarding_sub_agency": a.get("Awarding Sub Agency"),
                    "place_of_performance_state": a.get("Place of Performance State Code"),
                    "award_id": a.get("Award ID"),
                })

            if not data.get("page_metadata", {}).get("hasNext", False):
                break
            time.sleep(0.3)

    # Local heuristic: recipients who appear rarely / with lower total $ in
    # THIS pull look more like smaller, less-resourced shops than repeat
    # mega-winners. Not a certified small-business determination -- just a
    # cheap signal to help you prioritize who to call first.
    totals = defaultdict(float)
    counts = defaultdict(int)
    for r in results:
        amt = r.get("award_amount") or 0
        try:
            amt = float(amt)
        except (TypeError, ValueError):
            amt = 0
        totals[r["recipient_name"]] += amt
        counts[r["recipient_name"]] += 1

    for r in results:
        r["recipient_total_pulled_amount"] = round(totals[r["recipient_name"]], 2)
        r["recipient_award_count_pulled"] = counts[r["recipient_name"]]

    return results


# --------------------------------------------------------------------------
# SOURCE 3: SAM.gov Entity Management API -- broader small-business universe
# in your NAICS codes, not limited to recent award winners
# --------------------------------------------------------------------------

def fetch_sam_small_entities(naics_codes, api_key=None, business_type_desc="Small Business"):
    api_key = api_key or os.environ.get("SAM_API_KEY")
    if not api_key:
        print("  [SAM.gov Entities] Skipped -- no SAM_API_KEY set.", file=sys.stderr)
        return []

    results = []
    for naics in naics_codes:
        for page in range(SAM_ENTITY_MAX_PAGES):
            params = {
                "api_key": api_key,
                "primaryNaics": naics,
                "businessTypeDesc": business_type_desc,
                "samRegistered": "Yes",
                "size": SAM_ENTITY_PAGE_SIZE,
                "page": page,
            }
            try:
                resp = requests.get(SAM_ENTITY_API_BASE, params=params, timeout=30)
                resp.raise_for_status()
            except requests.RequestException as e:
                print(f"  [SAM.gov Entities] Error for NAICS {naics}: {e}", file=sys.stderr)
                break

            data = resp.json()
            entities = data.get("entityData", [])
            if not entities:
                break

            for e in entities:
                reg = e.get("entityRegistration", {}) or {}
                phys = e.get("coreData", {}).get("physicalAddress", {}) if e.get("coreData") else {}
                poc = e.get("pointsOfContact", {}) or {}
                gov_poc = (poc.get("governmentBusinessPOC") or {})
                results.append({
                    "source": "SAM.gov (registered small business, NAICS match)",
                    "naics": naics,
                    "legal_business_name": reg.get("legalBusinessName"),
                    "uei": reg.get("ueiSAM"),
                    "state": phys.get("stateOrProvinceCode"),
                    "city": phys.get("city"),
                    "registration_status": reg.get("registrationStatus"),
                    "poc_name": " ".join(filter(None, [gov_poc.get("firstName"), gov_poc.get("lastName")])) or None,
                    "poc_note": "Email/phone are FOUO-restricted, not public via this API -- look up via LinkedIn/company site.",
                })

            if len(entities) < SAM_ENTITY_PAGE_SIZE:
                break
            time.sleep(0.5)

    return results


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

def score_opportunity(row):
    score = 0
    if row.get("keyword_match"):
        score += 2
    set_aside = (row.get("set_aside") or "").lower()
    if "small business" in set_aside or "8(a)" in set_aside or "woman" in set_aside:
        score += 1
    return score


def score_award(row, max_recipient_pulled_total=10_000_000):
    amt = row.get("award_amount") or 0
    try:
        amt = float(amt)
    except (TypeError, ValueError):
        amt = 0
    score = 0
    if 100_000 <= amt <= 20_000_000:
        score += 2
    # Fewer awards + lower total pulled volume = looks like a smaller,
    # more reachable shop rather than an incumbent mega-contractor.
    if row.get("recipient_award_count_pulled", 99) <= 2:
        score += 1
    if row.get("recipient_total_pulled_amount", float("inf")) <= max_recipient_pulled_total:
        score += 1
    return score


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def write_csv(rows, path, fieldnames):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="Pull leads from SAM.gov and USASpending.gov")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--profile", default=None, help="Profile name from config.json")
    parser.add_argument("--naics", help="Comma-separated NAICS codes (overrides profile/config entirely)")
    parser.add_argument("--keywords", help="Comma-separated keywords (used with --naics)")
    parser.add_argument("--small-business-only", action="store_true", default=None,
                         help="Force small-business-only filtering regardless of config")
    parser.add_argument("--include-entities", action="store_true",
                         help="Also pull the broader SAM.gov small-business universe (Source 3)")
    parser.add_argument("--days-back-solicitations", type=int, default=14)
    parser.add_argument("--days-back-awards", type=int, default=90)
    parser.add_argument("--outdir", default="output")
    parser.add_argument("--list-naics", action="store_true", help="Print the NAICS reference sheet and exit")
    args = parser.parse_args()

    if args.list_naics:
        print_naics_reference()
        return

    recipient_type_names = None
    max_recipient_pulled_total = 10_000_000

    if args.naics:
        naics_codes = [c.strip() for c in args.naics.split(",") if c.strip()]
        keywords = [k.strip() for k in args.keywords.split(",")] if args.keywords else []
        profile_name = "custom"
        if args.small_business_only:
            recipient_type_names = ["Small Business"]
    else:
        cfg = load_config(args.config)
        if not args.profile:
            print(f"Specify --profile (available: {', '.join(cfg.keys())}) or --naics")
            sys.exit(1)
        if args.profile not in cfg:
            print(f"Unknown profile '{args.profile}'. Available: {', '.join(cfg.keys())}")
            sys.exit(1)
        p = cfg[args.profile]
        naics_codes = p["naics"]
        keywords = p.get("keywords", [])
        profile_name = args.profile
        recipient_type_names = p.get("recipient_type_names")
        max_recipient_pulled_total = p.get("max_recipient_pulled_total", 10_000_000)
        if args.small_business_only:
            recipient_type_names = ["Small Business"]

    print(f"Profile: {profile_name}  NAICS: {naics_codes}  Small-business filter: {recipient_type_names}")

    print("Fetching open solicitations from SAM.gov ...")
    solicitations = fetch_sam_opportunities(naics_codes, keywords, days_back=args.days_back_solicitations)
    for row in solicitations:
        row["score"] = score_opportunity(row)
    solicitations.sort(key=lambda r: r["score"], reverse=True)

    print("Fetching recent award winners from USASpending.gov ...")
    awards = fetch_usaspending_awards(naics_codes, days_back=args.days_back_awards,
                                       recipient_type_names=recipient_type_names)
    for row in awards:
        row["score"] = score_award(row, max_recipient_pulled_total=max_recipient_pulled_total)
    awards.sort(key=lambda r: r["score"], reverse=True)

    entities = []
    if args.include_entities:
        print("Fetching SAM.gov small-business registry (broader universe) ...")
        entities = fetch_sam_small_entities(naics_codes)

    today = datetime.date.today().isoformat()

    sol_path = os.path.join(args.outdir, f"solicitations_{profile_name}_{today}.csv")
    write_csv(solicitations, sol_path,
              fieldnames=["score", "title", "agency", "notice_type", "set_aside",
                          "posted_date", "response_deadline", "sol_number", "naics",
                          "keyword_match", "link", "source"])

    award_path = os.path.join(args.outdir, f"award_winners_{profile_name}_{today}.csv")
    write_csv(awards, award_path,
              fieldnames=["score", "recipient_name", "award_amount",
                          "recipient_award_count_pulled", "recipient_total_pulled_amount",
                          "start_date", "awarding_agency", "awarding_sub_agency",
                          "place_of_performance_state", "naics", "award_id",
                          "recipient_uei", "source"])

    print(f"\nDone.")
    print(f"  {len(solicitations)} open solicitations  -> {sol_path}")
    print(f"  {len(awards)} recent award winners        -> {award_path}")

    if args.include_entities:
        entity_path = os.path.join(args.outdir, f"small_business_registry_{profile_name}_{today}.csv")
        write_csv(entities, entity_path,
                  fieldnames=["legal_business_name", "uei", "city", "state",
                              "registration_status", "poc_name", "naics", "poc_note", "source"])
        print(f"  {len(entities)} registered small businesses -> {entity_path}")

    print("\nNext step: for the top-scored rows in award_winners and (if pulled) "
          "small_business_registry, look up the company on LinkedIn to find the "
          "actual founder/BD contact -- this script deliberately does not guess "
          "at emails.")


if __name__ == "__main__":
    main()
