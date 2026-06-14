"""
CSV writer for Job Agent.

Writes normalised JobListing objects to a CSV file in the output directory.
"""

import csv
import re
import logging
from pathlib import Path
from datetime import date

from job_agent.models import JobListing
from job_agent import config

logger = logging.getLogger(__name__)

# CSV column order (matches the schema in docs/context.md)
_COLUMNS = ["title", "company", "location", "salary", "url", "source", "date_posted", "scraped_at"]


def write_csv(
    listings: list[JobListing],
    job_title: str,
    output_path: Path | None = None,
) -> Path:
    """Write job listings to a CSV file.

    Args:
        listings:    List of normalised JobListing objects.
        job_title:   The search query (used in the filename).
        output_path: Optional custom output path. If None, auto-generates
                     a filename in config.OUTPUT_DIR.

    Returns:
        Path to the written CSV file.
    """
    if not listings:
        logger.warning("No listings to write — skipping CSV output.")
        return output_path or config.OUTPUT_DIR / "empty.csv"

    if output_path is None:
        output_path = _build_output_path(job_title)

    # Ensure parent directory exists
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Write with UTF-8 BOM (Excel-friendly)
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=_COLUMNS, extrasaction="ignore")
        writer.writeheader()

        for listing in listings:
            writer.writerow(listing.to_dict())

    logger.info(f"Wrote {len(listings)} jobs to {output_path}")
    return output_path


def _build_output_path(job_title: str) -> Path:
    """Generate a descriptive filename from the job title.

    Example: "Backend Developer" → output/backend_developer_2026-06-10.csv
    """
    slug = re.sub(r"[^a-z0-9]+", "_", job_title.lower()).strip("_")
    today = date.today().isoformat()
    return config.OUTPUT_DIR / f"{slug}_{today}.csv"
