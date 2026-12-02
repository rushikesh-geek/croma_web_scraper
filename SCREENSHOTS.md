# Output Screenshots

Captured output screenshots from executing the Croma LED TV scraper and verifying the stored MongoDB collection.

## 1. Terminal Execution Output (`python main.py`)

Full catalog pagination (17 pages, 352 LED TVs), concurrent product-level enrichment (352/352), idempotent MongoDB upserts, and brand distribution summary:

![Terminal Execution Output](screenshots/terminal_execution.png)

## 2. MongoDB Collection Verification (`croma_led_tv_db.led_tv_products`)

Verification of total document count (352), indexes (`uniq_product_id`, `idx_catalog_ranking`, `idx_brand`, `idx_price`), zero missing core fields, and a full document preview:

![MongoDB Collection Verification](screenshots/mongodb_verification.png)

## 3. Sample JSON Export (`sample_output.json`)

Preview of the exported MongoDB record schema including `other_details.specifications`:

![Sample JSON Export Preview](screenshots/sample_output_preview.png)

<!-- Add additional screenshots (for example, MongoDB Compass UI views) below as needed -->
