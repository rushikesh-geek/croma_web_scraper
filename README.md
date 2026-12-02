# Croma LED TV Web Scraper

Modular Python scraper for extracting Croma's complete LED TV catalog (`https://www.croma.com/televisions-accessories/led-tvs/c/392`), enriching each item from its product detail page, and storing deduplicated records in MongoDB.

## Features

- **Complete Catalog Pagination**: Automatically iterates across all catalog pages (`currentPage=0` through `totalPages - 1`), capturing every LED TV with its 1-based `catalog_ranking` and `page_number`.
- **Product-Level Scraping**: Visits each product's individual URL to extract the full plain-text `product_description`, grouped technical `specifications`, `key_features`, `model_number`, `ean`, `images`, and customer rating metrics.
- **MongoDB Storage & Deduplication**: Uses a unique index (`uniq_product_id`) on `product_id` and performs idempotent `update_one(..., upsert=True)` operations so re-runs update existing records without creating duplicates.
- **Resilient Error Handling**: Handles HTTP throttling/transient failures (`403`, `408`, `429`, `5xx`) with session re-warmup, exponential backoff retries, and per-product error isolation.
- **Dual Logging**: Prints concise progress and summary metrics to the terminal while recording detailed request/response logs to `logs/scraper.log`.

## Project Structure

```text
croma_scraping/
├── config.py                              # Catalog endpoints, HTTP settings, MongoDB & path configuration
├── scraper.py                             # Croma catalog pagination, product page enrichment, HTML/JSON parsing
├── storage.py                             # MongoDB client, unique indexes, upsert logic, JSON sample exporter
├── main.py                                # CLI entrypoint, logging setup, pipeline orchestration & summary
├── requirements.txt                       # Python package dependencies
├── sample_output.json                     # Sample exported documents from MongoDB (top 15 by ranking)
├── croma_led_tv_db.led_tv_products.json   # Full MongoDB collection export (352 LED TV documents)
└── README.md                              # Setup and execution guide
```

## Prerequisites

- **Python** 3.10+
- **MongoDB** running locally on `mongodb://localhost:27017/` (or set `MONGO_URI`)
- **MongoDB Compass** (optional GUI to inspect `croma_led_tv_db.led_tv_products`)

## Setup Instructions

1. Clone the repository and enter the project folder:

   ```bash
   git clone https://github.com/rushikesh-geek/croma_web_scraper.git
   cd croma_web_scraper
   ```

2. Install Python dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Verify your local MongoDB service is running on port `27017`.

## Execution Steps

Run the full LED TV catalog and product-detail scrape directly in your terminal:

```bash
python main.py
```

### Optional CLI Arguments

| Flag | Default | Description |
| --- | --- | --- |
| `--limit N` | `None` (all) | Scrape only the first `N` products from the catalog |
| `--workers N` | `3` | Number of concurrent worker threads for product detail pages |
| `--skip-pdp` | `False` | Scrape catalog listings only without visiting individual product pages |
| `--export PATH` | `sample_output.json` | Output file path for exported MongoDB sample JSON |
| `--export-limit N` | `15` | Number of documents to write to the sample JSON export |
| `--db-name NAME` | `croma_led_tv_db` | Target MongoDB database name |
| `--collection NAME` | `led_tv_products` | Target MongoDB collection name |
| `--verbose` | `False` | Show `DEBUG`-level HTTP logs in the terminal |

Environment variables (`MONGO_URI`, `MONGO_DB_NAME`, `MONGO_COLLECTION_NAME`, `CROMA_WORKERS`, `CROMA_REQUEST_DELAY`, `CROMA_REQUEST_TIMEOUT`) can also override defaults in `config.py`.

## Viewing Data in MongoDB Compass

1. Open **MongoDB Compass** and connect to `mongodb://localhost:27017/`.
2. Select the **`croma_led_tv_db`** database.
3. Open the **`led_tv_products`** collection to browse all scraped LED TV documents, query by `brand` or `price`, and inspect indexes (`uniq_product_id`, `idx_catalog_ranking`, `idx_brand`, `idx_price`).

## Stored Document Schema

| Field | Type | Description |
| --- | --- | --- |
| `product_id` | `string` | Unique Croma SKU identifier (enforced via unique index) |
| `product_name` | `string` | Full LED TV product title |
| `brand` | `string` | Manufacturer / brand name |
| `price` | `float` | Current selling price (`INR`) |
| `mrp` | `float \| null` | Maximum retail price (`INR`) |
| `currency` | `string` | Currency code (`"INR"`) |
| `catalog_ranking` | `int` | 1-based position in Croma's LED TV catalog |
| `page_number` | `int` | 1-based catalog page number |
| `product_rating` | `float \| null` | Average customer rating (`null` when unrated) |
| `product_description` | `string` | Detailed product description extracted from the product page |
| `product_url` | `string` | Direct URL to the Croma product page |
| `other_details` | `object` | Key features, grouped `specifications`, model number, EAN, warranty, ratings count, images, and stock flags |
| `created_at` | `datetime` | UTC timestamp when the document was first inserted |
| `scraped_at` | `datetime` | UTC timestamp of the latest scrape/upsert |

## Output Exports

- Sample exported data (top 15 by catalog ranking): [sample_output.json](sample_output.json)
- Full MongoDB collection export (`croma_led_tv_db.led_tv_products`): [croma_led_tv_db.led_tv_products.json](croma_led_tv_db.led_tv_products.json)
