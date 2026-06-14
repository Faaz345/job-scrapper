"""
Job Agent CLI entry point.

Usage:
    python -m job_agent "Backend Developer"
    python -m job_agent "Product Manager in Mumbai" --sources naukri,remoteok
    python -m job_agent "Data Scientist" --output results.csv --pages 5
"""

import argparse
import logging
import sys

from job_agent import config
from job_agent.orchestrator import Orchestrator
from job_agent.csv_writer import write_csv
from job_agent.query_parser import parse_query


def _build_scrapers(sources: set[str]) -> list:
    """Import and instantiate only the requested scrapers."""
    scrapers = []

    if "remoteok" in sources:
        from job_agent.scrapers.remoteok import RemoteOKScraper
        scrapers.append(RemoteOKScraper())

    if "naukri" in sources:
        from job_agent.scrapers.naukri import NaukriScraper
        scrapers.append(NaukriScraper())

    # Wellfound scraper — not yet implemented
    if "wellfound" in sources:
        try:
            from job_agent.scrapers.wellfound import WellfoundScraper
            scrapers.append(WellfoundScraper())
        except ImportError:
            logging.getLogger(__name__).warning(
                "Wellfound scraper not yet implemented — skipping"
            )

    return scrapers


def main() -> None:
    """Parse CLI args and run the job agent."""
    parser = argparse.ArgumentParser(
        prog="job_agent",
        description="Scrape job listings from Naukri, RemoteOK, and Wellfound.",
    )
    parser.add_argument(
        "query",
        help='Job search query, e.g. "Backend Developer" or "PM roles in Mumbai"',
    )
    parser.add_argument(
        "--sources",
        default=None,
        help="Comma-separated list of sources (default: naukri,remoteok; --ai may infer this)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Custom output CSV path (default: auto-generated in output/)",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=None,
        help=f"Max pages to scrape per source (default: {config.MAX_PAGES})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum total jobs to save after deduplication.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run browser-based scrapers without a visible Chrome window.",
    )
    parser.add_argument(
        "--ai",
        action="store_true",
        help="Use DeepSeek to parse the natural-language search intent.",
    )

    args = parser.parse_args()

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL),
        format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    log = logging.getLogger("job_agent")

    # Override max pages if provided
    if args.pages:
        config.MAX_PAGES = args.pages

    if args.limit is not None and args.limit <= 0:
        log.error("--limit must be a positive integer.")
        sys.exit(1)

    if args.headless:
        config.NAUKRI_HEADLESS = True

    parsed = parse_query(args.query)
    ai_intent = None
    if args.ai:
        try:
            from job_agent.ai_parser import parse_query_with_ai

            ai_intent = parse_query_with_ai(args.query)
            parsed = ai_intent.parsed_query
            log.info("AI parser enabled via DeepSeek")
            if ai_intent.confidence is not None:
                log.info(f"AI parser confidence: {ai_intent.confidence:.2f}")
            if ai_intent.expanded_terms:
                log.info(f"AI expanded terms: {', '.join(ai_intent.expanded_terms)}")
        except Exception as exc:
            log.error(f"AI parser failed: {exc}")
            log.error("Fix DEEPSEEK_API_KEY or run again without --ai.")
            sys.exit(1)

    effective_sources = args.sources
    if effective_sources is None and ai_intent and ai_intent.sources:
        effective_sources = ",".join(sorted(ai_intent.sources))
    if effective_sources is None:
        effective_sources = "naukri,remoteok"

    effective_limit = args.limit
    if effective_limit is None and ai_intent and ai_intent.limit:
        effective_limit = ai_intent.limit

    # Parse sources
    requested = {s.strip().lower() for s in effective_sources.split(",") if s.strip()}
    invalid = requested - config.VALID_SOURCES
    if invalid:
        log.error(f"Invalid sources: {invalid}. Valid: {config.VALID_SOURCES}")
        sys.exit(1)

    # Build scrapers
    scrapers = _build_scrapers(requested)
    if not scrapers:
        log.error("No scrapers available for the requested sources.")
        sys.exit(1)

    if not parsed.job_title:
        log.error("Could not parse a job title from the query.")
        sys.exit(1)

    log.info(f'Searching: "{args.query}"')
    log.info(f"Parsed job title: {parsed.job_title}")
    if parsed.location:
        log.info(f"Parsed location: {parsed.location}")
    if effective_limit is not None and effective_limit != args.limit:
        log.info(f"AI parsed limit: {effective_limit}")
    log.info(f"Sources: {', '.join(s.SOURCE for s in scrapers)}")

    # Run orchestrator
    orchestrator = Orchestrator(scrapers)
    jobs = orchestrator.run(parsed.job_title, location=parsed.location, limit=effective_limit)

    if not jobs:
        print("\n[X] No jobs found. Try a different query or check your network.")
        sys.exit(0)

    # Write CSV
    from pathlib import Path
    output_path = Path(args.output) if args.output else None
    csv_path = write_csv(jobs, parsed.search_label, output_path)

    # Summary
    print(f"\n{'='*60}")
    requested = str(effective_limit) if effective_limit is not None else "No explicit limit"
    print(f"Requested limit : {requested}")
    print(f"Fetched jobs    : {orchestrator.last_fetched_count}")
    print(f"Saved jobs      : {len(jobs)}")
    print(f"Saved to        : {csv_path}")
    print(f"{'='*60}")

    # Per-source breakdown
    for source, count in sorted(orchestrator.last_source_counts.items()):
        print(f"  {source:12} -> {count} jobs")


if __name__ == "__main__":
    main()
