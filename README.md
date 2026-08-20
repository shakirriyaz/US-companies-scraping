# GovCon Lead Generator

Pulls leads from official, free US government data sources:

1. **SAM.gov Contract Opportunities API** — open solicitations you could bid/sub on.
2. **USASpending.gov Award Search API** — companies that recently won a federal
   contract in your target NAICS codes (potential subcontracting/vendor clients).
3. **SAM.gov Entity Management API** — the broader universe of SAM-registered
   small businesses in your NAICS codes.

## Setup

1. Get a free SAM.gov API key (sam.gov -> Account Details -> Request Public API Key)
   and `export SAM_API_KEY="your-key"`.
2. `pip install -r requirements.txt`
3. Edit `config.json` to set your NAICS codes and keywords (see `naics_reference.md`).
4. Run:
   ```
   python3 govcon_leads.py --profile software
   python3 govcon_leads.py --profile civil_engineering --small-business-only --include-entities
   python3 govcon_leads.py --naics 541511,236220 --keywords "software,IT"
   python3 govcon_leads.py --list-naics
   ```

Output CSVs land in `./output/`.

## Scheduling

Linux/Mac cron (weekdays at 7am):
```
0 7 * * 1-5 cd /path/to/leadgen && /usr/bin/python3 govcon_leads.py --profile software >> run.log 2>&1
```
Windows: same command via Task Scheduler.

## Contact enrichment (LinkedIn etc.)

This script deliberately does not scrape LinkedIn or fabricate emails —
see the outreach/ notes for the recommended, ToS-compliant way to turn a
company name into a real contact.
