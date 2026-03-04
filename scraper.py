#!/usr/bin/env python3
"""Google Maps business scraper.

Given a search query (e.g. "Tokyo area in Seattle"), this script:
1. Opens Google Maps.
2. Searches the query.
3. Scrolls the results panel to load more businesses.
4. Opens each business and extracts name, website, rating, and review count.
5. Tries to discover a contact email from the business website.
6. Saves results to CSV.
"""

from __future__ import annotations

import argparse
import csv
import re
import time
from dataclasses import dataclass, asdict
from typing import Iterable
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

EMAIL_REGEX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@dataclass
class Business:
    name: str
    email: str
    website: str
    rating: str
    review_count: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrape business details from Google Maps search results")
    parser.add_argument("query", help="Search query, e.g. 'Tokyo area in Seattle'")
    parser.add_argument("--max-results", type=int, default=20, help="Maximum number of businesses to scrape")
    parser.add_argument("--scroll-rounds", type=int, default=20, help="How many scroll attempts to load more results")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode")
    parser.add_argument("--output", default="google_maps_results.csv", help="Output CSV file path")
    parser.add_argument("--request-timeout", type=float, default=8.0, help="Website request timeout in seconds")
    return parser.parse_args()


def extract_emails_from_html(html: str, domain: str | None = None) -> str:
    found = set(EMAIL_REGEX.findall(html))
    if not found:
        return ""

    if domain:
        domain_matches = [email for email in found if email.lower().endswith(domain.lower())]
        if domain_matches:
            return sorted(domain_matches)[0]

    return sorted(found)[0]


def fetch_email_from_website(url: str, timeout: float = 8.0) -> str:
    if not url:
        return ""

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }

    try:
        response = requests.get(url, timeout=timeout, headers=headers)
        response.raise_for_status()
    except requests.RequestException:
        return ""

    base_domain = urlparse(url).hostname or ""

    email = extract_emails_from_html(response.text, domain=base_domain)
    if email:
        return email

    soup = BeautifulSoup(response.text, "html.parser")
    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "")
        if href.startswith("mailto:"):
            return href.replace("mailto:", "").split("?")[0].strip()

    # Try common contact pages quickly
    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "")
        label = (anchor.get_text(strip=True) or "").lower()
        if "contact" not in label and "contact" not in href.lower():
            continue

        if href.startswith("/"):
            contact_url = f"{url.rstrip('/')}{href}"
        elif href.startswith("http"):
            contact_url = href
        else:
            continue

        try:
            page = requests.get(contact_url, timeout=timeout, headers=headers)
            page.raise_for_status()
            email = extract_emails_from_html(page.text, domain=base_domain)
            if email:
                return email
        except requests.RequestException:
            continue

    return ""


def unique_texts(elements: Iterable) -> list[str]:
    seen = set()
    out = []
    for element in elements:
        value = element.inner_text().strip()
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def scrape_google_maps(query: str, max_results: int, scroll_rounds: int, headless: bool, request_timeout: float) -> list[Business]:
    businesses: list[Business] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.goto("https://www.google.com/maps", wait_until="domcontentloaded")

        search_box = page.locator('input#searchboxinput')
        search_box.fill(query)
        page.locator('button#searchbox-searchbutton').click()

        page.wait_for_timeout(3000)
        list_panel = page.locator('div[role="feed"]')
        list_panel.first.wait_for(timeout=15000)

        for _ in range(scroll_rounds):
            list_panel.evaluate("el => { el.scrollTop = el.scrollHeight; }")
            page.wait_for_timeout(1300)

        cards = page.locator('div[role="feed"] a[href*="/maps/place/"]')
        total = cards.count()

        listing_names = unique_texts(cards.all())

        for name in listing_names:
            if len(businesses) >= max_results:
                break

            try:
                page.get_by_role("link", name=name, exact=True).first.click(timeout=5000)
            except PlaywrightTimeoutError:
                continue

            page.wait_for_timeout(2200)

            title = ""
            website = ""
            rating = ""
            review_count = ""

            title_loc = page.locator("h1.DUwDvf")
            if title_loc.count():
                title = title_loc.first.inner_text().strip()

            website_loc = page.locator('a[data-item-id="authority"]')
            if website_loc.count():
                website = website_loc.first.get_attribute("href") or ""

            rating_loc = page.locator('div.F7nice span[aria-hidden="true"]').first
            if rating_loc.count():
                rating = rating_loc.inner_text().strip()

            reviews_loc = page.locator('button[aria-label*="reviews"]').first
            if reviews_loc.count():
                review_text = reviews_loc.inner_text().strip()
                match = re.search(r"([0-9,]+)", review_text)
                if match:
                    review_count = match.group(1).replace(",", "")

            email = fetch_email_from_website(website, timeout=request_timeout) if website else ""

            businesses.append(
                Business(
                    name=title or name,
                    email=email,
                    website=website,
                    rating=rating,
                    review_count=review_count,
                )
            )

            page.wait_for_timeout(700)

        print(f"Loaded {total} visible cards; extracted {len(businesses)} businesses")
        browser.close()

    return businesses


def write_csv(rows: list[Business], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "email", "website", "rating", "review_count"])
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def main() -> None:
    args = parse_args()
    start = time.time()

    rows = scrape_google_maps(
        query=args.query,
        max_results=args.max_results,
        scroll_rounds=args.scroll_rounds,
        headless=args.headless,
        request_timeout=args.request_timeout,
    )

    write_csv(rows, args.output)
    elapsed = time.time() - start
    print(f"Saved {len(rows)} rows to {args.output} in {elapsed:.1f}s")


if __name__ == "__main__":
    main()
