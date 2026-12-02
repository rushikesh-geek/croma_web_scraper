"""CLI entrypoint for scraping Croma LED TVs and storing them in MongoDB."""

import argparse
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler

from pymongo.errors import PyMongoError

import config
from scraper import CromaLEDTVScraper
from storage import MongoStorage


def setup_logging(log_file: str, verbose: bool = False) -> None:
    """Configure console progress output and rotating file logging."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    log_dir = os.path.dirname(log_file)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    # Keep third-party driver heartbeat noise out of scraper.log.
    logging.getLogger("pymongo").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the scraper runner."""
    parser = argparse.ArgumentParser(
        description="Scrape Croma LED TV catalog and store structured records in MongoDB."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of products to scrape (default: full catalog).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=config.DEFAULT_WORKERS,
        help=f"Concurrent workers for product-level scraping (default: {config.DEFAULT_WORKERS}).",
    )
    parser.add_argument(
        "--skip-pdp",
        action="store_true",
        help="Only scrape catalog listing pages without visiting individual product pages.",
    )
    parser.add_argument(
        "--export",
        type=str,
        default=config.DEFAULT_EXPORT_FILE,
        help=f"Path to export sample JSON output from MongoDB (default: {config.DEFAULT_EXPORT_FILE}).",
    )
    parser.add_argument(
        "--export-limit",
        type=int,
        default=15,
        help="Number of records to include in the JSON export (default: 15).",
    )
    parser.add_argument(
        "--db-name",
        type=str,
        default=config.MONGO_DB_NAME,
        help=f"MongoDB database name (default: {config.MONGO_DB_NAME}).",
    )
    parser.add_argument(
        "--collection",
        type=str,
        default=config.MONGO_COLLECTION_NAME,
        help=f"MongoDB collection name (default: {config.MONGO_COLLECTION_NAME}).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug-level HTTP logging in the terminal.",
    )
    return parser.parse_args()


def print_summary(
    elapsed_seconds: float,
    catalog_count: int,
    pdp_failures: int,
    inserted: int,
    updated: int,
    db_failures: int,
    stats: dict,
    db_name: str,
    collection_name: str,
    export_path: str,
    exported_count: int,
) -> None:
    """Print a clean execution summary to the terminal."""
    print("\n" + "=" * 68)
    print("CROMA LED TV SCRAPER - RUN SUMMARY")
    print("=" * 68)
    print(f"Target Category    : LED TVs ({config.CATALOG_PAGE_URL})")
    print(f"MongoDB Namespace  : {db_name}.{collection_name}")
    print(f"Elapsed Time       : {elapsed_seconds:.2f}s")
    print(f"Catalog Scraped    : {catalog_count} products")
    print(f"PDP Enriched       : {catalog_count - pdp_failures}/{catalog_count} (failures: {pdp_failures})")
    print(f"MongoDB Upserts    : {inserted} inserted, {updated} updated, {db_failures} failed")
    print(f"Collection Total   : {stats.get('total_documents', 0)} documents")
    print(f"Sample Export      : {exported_count} records -> {export_path}")
    print("-" * 68)
    print("Brand Distribution in MongoDB:")
    for entry in stats.get("brands", []):
        brand_name = entry.get("_id") or "Unknown"
        count = entry.get("count", 0)
        avg_price = entry.get("avg_price")
        avg_str = f"INR {avg_price:,.0f}" if avg_price else "N/A"
        print(f"  - {brand_name:<18} | Count: {count:>3} | Avg Price: {avg_str}")
    print("=" * 68 + "\n")


def main() -> int:
    """Run the end-to-end scraping and MongoDB storage pipeline."""
    args = parse_args()
    setup_logging(config.LOG_FILE, verbose=args.verbose)
    logger = logging.getLogger("main")

    start_time = time.perf_counter()
    storage = MongoStorage(
        uri=config.MONGO_URI,
        db_name=args.db_name,
        collection_name=args.collection,
    )

    try:
        storage.connect_and_prepare()
    except PyMongoError as exc:
        logger.critical("Could not connect to MongoDB at %s: %s", config.MONGO_URI, exc)
        return 1

    scraper = CromaLEDTVScraper()
    pdp_failures = []
    try:
        logger.info("Starting Croma LED TV catalog scrape (limit=%s)...", args.limit or "ALL")
        products = scraper.scrape_catalog_listings(limit=args.limit)
        logger.info("Catalog pagination complete: %d unique LED TVs collected.", len(products))

        if not args.skip_pdp and products:
            logger.info("Starting product-level detail scraping (workers=%d)...", args.workers)
            products, pdp_failures = scraper.enrich_with_product_pages(
                products, max_workers=args.workers
            )

        inserted = 0
        updated = 0
        db_failures = 0
        for product in products:
            try:
                status = storage.upsert_product(product)
                if status == "inserted":
                    inserted += 1
                else:
                    updated += 1
            except (PyMongoError, ValueError):
                db_failures += 1

        stats = storage.get_collection_stats()
        exported_count = 0
        if args.export:
            exported_count = storage.export_sample(args.export, limit=args.export_limit)

        elapsed = time.perf_counter() - start_time
        print_summary(
            elapsed_seconds=elapsed,
            catalog_count=len(products),
            pdp_failures=len(pdp_failures),
            inserted=inserted,
            updated=updated,
            db_failures=db_failures,
            stats=stats,
            db_name=args.db_name,
            collection_name=args.collection,
            export_path=args.export,
            exported_count=exported_count,
        )
        return 0 if db_failures == 0 else 2
    except (RuntimeError, OSError, PyMongoError):
        logger.exception("Scraper aborted due to unhandled error")
        return 1
    finally:
        storage.close()


if __name__ == "__main__":
    sys.exit(main())
