# Google Maps Business Scraper

This project scrapes Google Maps search results for:
- Company name
- Company email (best-effort, discovered from website)
- Website URL
- Rating
- Review count

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

## Usage

```bash
python scraper.py "Tokyo area in Seattle" --max-results 30 --scroll-rounds 25 --headless --output seattle_tokyo.csv
```

## Notes

- Email extraction is best-effort and depends on whether the company publishes a visible email.
- Google Maps DOM selectors can change over time, so selectors may need periodic updates.
- Respect Google Maps terms of use and local legal requirements before running scraping jobs.
