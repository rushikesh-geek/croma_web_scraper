"""Croma LED TV catalog and product-detail scraper using Requests and lxml."""

from __future__ import annotations

import html as html_lib
import json
import logging
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests
from lxml import etree
from lxml import html as lxml_html

import config

logger = logging.getLogger(__name__)

# Matches JSON string literals or bare JS `undefined` so `undefined` inside text isn't altered.
_JS_UNDEFINED_RE = re.compile(r'"(?:\\.|[^"\\])*"|\bundefined\b')
_RETRYABLE_STATUS_CODES = {403, 408, 429, 500, 502, 503, 504}


def html_to_clean_text(raw_html: str | None) -> str:
    """Convert an HTML fragment into readable plain text."""
    if not raw_html:
        return ""

    text_input = str(raw_html).strip()
    if not text_input:
        return ""

    if "<" not in text_input:
        return re.sub(r"\s+", " ", html_lib.unescape(text_input)).strip()

    try:
        doc = lxml_html.fromstring(f"<div>{text_input}</div>")
        lines = []
        for elem in doc.xpath(".//p | .//li | .//h1 | .//h2 | .//h3 | .//h4"):
            chunk = " ".join(elem.itertext())
            chunk = re.sub(r"\s+", " ", chunk.replace("\xa0", " ")).strip()
            if chunk:
                lines.append(chunk)
        if lines:
            return "\n".join(lines)
        fallback = " ".join(doc.itertext())
        return re.sub(r"\s+", " ", fallback.replace("\xa0", " ")).strip()
    except (etree.LxmlError, ValueError, TypeError):
        cleaned = re.sub(r"<[^>]+>", " ", text_input)
        return re.sub(r"\s+", " ", html_lib.unescape(cleaned)).strip()


def parse_initial_data(page_html: str) -> dict[str, Any] | None:
    """Extract and decode `window.__INITIAL_DATA__` from a Croma SSR HTML page."""
    try:
        tree = lxml_html.fromstring(page_html)
    except (etree.LxmlError, ValueError, TypeError) as exc:
        logger.debug("Failed to parse HTML document: %s", exc)
        return None

    for script_text in tree.xpath("//script/text()"):
        if "window.__INITIAL_DATA__" not in script_text:
            continue
        raw = script_text.split("window.__INITIAL_DATA__=", 1)[1].strip()
        sanitized = _JS_UNDEFINED_RE.sub(
            lambda m: m.group(0) if m.group(0).startswith('"') else "null",
            raw,
        )
        try:
            data, _ = json.JSONDecoder().raw_decode(sanitized)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError as exc:
            logger.warning("Failed to decode window.__INITIAL_DATA__: %s", exc)
            return None
    return None


def _to_float(value: Any) -> float | None:
    """Safely convert numeric or string values to float."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = re.sub(r"[^\d.]", "", str(value))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_specifications(classifications: Any) -> dict[str, dict[str, Any]]:
    """Transform Croma's `classifications` list into a grouped dict."""
    specs: dict[str, dict[str, Any]] = {}
    if not isinstance(classifications, list):
        return specs

    for group in classifications:
        if not isinstance(group, dict):
            continue
        group_name = str(group.get("name") or group.get("code") or "").strip()
        if not group_name:
            continue

        group_features: dict[str, Any] = {}
        for feat in group.get("features") or []:
            if not isinstance(feat, dict):
                continue
            feat_name = str(feat.get("name") or "").strip()
            if not feat_name:
                continue

            raw_values = feat.get("featureValues") or []
            # Preserve order while removing duplicates (e.g., repeated brand strings).
            values = list(
                dict.fromkeys(
                    str(v.get("value")).strip()
                    for v in raw_values
                    if isinstance(v, dict) and v.get("value") is not None and str(v.get("value")).strip()
                )
            )
            if not values:
                continue
            group_features[feat_name] = values[0] if len(values) == 1 else values

        if group_features:
            specs[group_name] = group_features
    return specs


class CromaLEDTVScraper:
    """Scrapes Croma's LED TV catalog and enriches items via product-level pages."""

    def __init__(
        self,
        timeout: int = config.REQUEST_TIMEOUT,
        max_retries: int = config.MAX_RETRIES,
        backoff_seconds: float = config.RETRY_BACKOFF_SECONDS,
        request_delay: float = config.REQUEST_DELAY_SECONDS,
        channel_code: str = config.DEFAULT_CHANNEL_CODE,
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.request_delay = request_delay
        self.channel_code = channel_code
        self._thread_local = threading.local()

    def _create_session(self) -> requests.Session:
        """Create and warm up a requests Session so edge cookies are initialized."""
        session = requests.Session()
        session.headers.update(config.DEFAULT_HEADERS)
        try:
            resp = session.get(config.WARMUP_URL, timeout=self.timeout)
            logger.debug("Session warmup (%s) -> HTTP %s", config.WARMUP_URL, resp.status_code)
        except requests.RequestException as exc:
            logger.warning("Session warmup failed (continuing anyway): %s", exc)
        return session

    def _get_session(self, reset: bool = False) -> requests.Session:
        """Return a thread-local Session, optionally refreshing it."""
        if reset or not hasattr(self._thread_local, "session"):
            self._thread_local.session = self._create_session()
        return self._thread_local.session

    def _request_with_retry(self, url: str, params: dict[str, Any] | None = None) -> requests.Response:
        """Execute GET with retry, exponential backoff, and session refresh on blocks."""
        last_exc: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            session = self._get_session(reset=(attempt > 1))
            try:
                if self.request_delay > 0:
                    time.sleep(self.request_delay + random.uniform(0, 0.15))

                resp = session.get(url, params=params, timeout=self.timeout)
                if resp.status_code == 200:
                    logger.debug("GET %s -> 200 (%d bytes)", resp.url, len(resp.content))
                    return resp

                if resp.status_code in _RETRYABLE_STATUS_CODES:
                    logger.warning(
                        "Attempt %d/%d for %s returned HTTP %s",
                        attempt,
                        self.max_retries,
                        url,
                        resp.status_code,
                    )
                    last_exc = requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                else:
                    logger.warning("Non-retryable HTTP %s for %s", resp.status_code, url)
                    resp.raise_for_status()
            except requests.HTTPError:
                raise
            except requests.RequestException as exc:
                logger.warning(
                    "Attempt %d/%d failed for %s: %s",
                    attempt,
                    self.max_retries,
                    url,
                    exc,
                )
                last_exc = exc

            if attempt < self.max_retries:
                sleep_for = self.backoff_seconds * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                time.sleep(sleep_for)

        raise RuntimeError(f"Exhausted {self.max_retries} retries for {url}") from last_exc

    def fetch_catalog_page(self, page: int) -> dict[str, Any]:
        """Fetch one paginated JSON slice of Croma's LED TV category.

        Note: Croma's HTML endpoint always renders page 0 in SSR and loads pages 1..N
        via the searchservices API, so querying the API directly covers all pages.
        """
        params = {
            "currentPage": page,
            "query": ":relevance",
            "fields": "FULL",
            "channel": "WEB",
            "channelCode": self.channel_code,
        }
        resp = self._request_with_retry(config.CATALOG_API_URL, params=params)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise RuntimeError(f"Invalid JSON on catalog page {page}") from exc

        if not isinstance(payload, dict):
            raise TypeError(f"Unexpected payload type on catalog page {page}")
        return payload

    def scrape_catalog_listings(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Paginate through the full LED TV catalog and normalize listing records."""
        listings: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        page = 0
        total_pages = 1
        rank = 0

        while page < total_pages:
            payload = self.fetch_catalog_page(page)
            pagination = payload.get("pagination") or {}
            total_pages = int(pagination.get("totalPages") or 0)
            total_results = int(pagination.get("totalResults") or 0)
            products = payload.get("products") or []

            if not products:
                logger.info("No products returned on page %d; stopping pagination.", page)
                break

            logger.info(
                "Fetched catalog page %d/%d (%d items, total catalog=%d)",
                page + 1,
                max(total_pages, 1),
                len(products),
                total_results,
            )

            for item in products:
                rank += 1
                record = self._normalize_listing_item(
                    item=item,
                    catalog_ranking=rank,
                    page_number=page + 1,
                )
                pid = record["product_id"]
                if not pid or pid in seen_ids:
                    continue
                seen_ids.add(pid)
                listings.append(record)
                if limit is not None and len(listings) >= limit:
                    logger.info("Reached requested product limit (%d).", limit)
                    return listings

            page += 1

        return listings

    def _normalize_listing_item(
        self, item: dict[str, Any], catalog_ranking: int, page_number: int
    ) -> dict[str, Any]:
        """Map a raw catalog API product dict into the canonical MongoDB schema."""
        code = str(item.get("code") or "").strip()
        rel_url = str(item.get("url") or "").strip()
        product_url = (
            rel_url if rel_url.startswith("http") else f"{config.BASE_WEB_URL}{rel_url}"
        )

        price_obj = item.get("price") or item.get("pincodePrice") or {}
        mrp_obj = item.get("mrp") or {}
        selling_price = _to_float(price_obj.get("value"))
        mrp_value = _to_float(mrp_obj.get("value"))

        rating_count = int(item.get("numberOfRatings") or 0)
        review_count = int(item.get("numberOfReviews") or 0)
        raw_avg_rating = _to_float(item.get("averageRating"))
        raw_final_rating = _to_float(item.get("finalReviewRating"))

        # Distinguish genuine "no ratings yet" (None) from a numeric customer score.
        if rating_count > 0 or (raw_avg_rating and raw_avg_rating > 0):
            chosen_rating = raw_avg_rating if (raw_avg_rating and raw_avg_rating > 0) else raw_final_rating
            product_rating = round(chosen_rating, 2) if chosen_rating else None
        else:
            product_rating = None

        quick_desc = html_to_clean_text(item.get("quickViewDesc"))
        summary = str(item.get("summary") or "").strip()
        fallback_description = quick_desc or summary

        other_details: dict[str, Any] = {
            "summary": summary or None,
            "key_features": [line.strip() for line in quick_desc.splitlines() if line.strip()] if quick_desc else [],
            "discount_percent": item.get("discountValue") or None,
            "product_message": item.get("productMessage") or None,
            "standard_warranty_months": item.get("standardWarranty") or [],
            "category_codes": {
                "level_0": item.get("categoryL0"),
                "level_1": item.get("categoryL1"),
                "level_2": item.get("categoryL2"),
            },
            "images": [item["plpImage"]] if item.get("plpImage") else [],
            "product_live_date": item.get("productLiveDate") or None,
            "stock_flags": item.get("stockFlag") or [],
            "rating_count": rating_count,
            "review_count": review_count,
            "pdp_scraped": False,
        }

        return {
            "product_id": code,
            "product_name": str(item.get("name") or "").strip(),
            "brand": str(item.get("manufacturer") or "").strip() or None,
            "price": selling_price,
            "mrp": mrp_value,
            "currency": "INR",
            "catalog_ranking": catalog_ranking,
            "page_number": page_number,
            "product_rating": product_rating,
            "product_description": fallback_description,
            "product_url": product_url,
            "other_details": other_details,
        }

    def fetch_product_details(self, product: dict[str, Any]) -> dict[str, Any]:
        """Visit a product's detail page and enrich description, specs, price, and ratings."""
        url = product.get("product_url")
        if not url:
            return product

        resp = self._request_with_retry(url)
        initial_data = parse_initial_data(resp.text)
        if not initial_data:
            raise RuntimeError(f"Missing window.__INITIAL_DATA__ on {url}")

        pdp_data = (initial_data.get("pdpReducer") or {}).get("pdpData") or {}
        if not pdp_data:
            raise RuntimeError(f"Empty pdpData on {url}")

        enriched = {**product, "other_details": {**product["other_details"]}}
        other = enriched["other_details"]

        # Detailed description
        full_desc = html_to_clean_text(pdp_data.get("description"))
        if full_desc:
            enriched["product_description"] = full_desc

        # Price fallback/refresh from PDP price reducer when available
        pdp_price = ((initial_data.get("pdpPriceReducer") or {}).get("pdpPriceData") or {})
        pdp_selling = _to_float((pdp_price.get("sellingPrice") or {}).get("value"))
        pdp_mrp = _to_float((pdp_price.get("mrp") or {}).get("value"))
        if pdp_selling and pdp_selling > 0:
            enriched["price"] = pdp_selling
        if pdp_mrp and pdp_mrp > 0:
            enriched["mrp"] = pdp_mrp

        # Brand fallback from PDP manufacturer or classification specs
        specs = _extract_specifications(pdp_data.get("classifications"))
        pdp_brand = str(pdp_data.get("manufacturer") or "").strip()
        if not enriched.get("brand") and pdp_brand:
            enriched["brand"] = pdp_brand

        # Ratings refresh
        pdp_rating_count = int(pdp_data.get("numberOfRatings") or other.get("rating_count") or 0)
        pdp_review_count = int(pdp_data.get("numberOfReviews") or other.get("review_count") or 0)
        pdp_avg_rating = _to_float(pdp_data.get("averageRating"))
        pdp_final_rating = _to_float(pdp_data.get("finalReviewRating"))
        if pdp_rating_count > 0 or (pdp_avg_rating and pdp_avg_rating > 0):
            chosen = pdp_avg_rating if (pdp_avg_rating and pdp_avg_rating > 0) else pdp_final_rating
            if chosen:
                enriched["product_rating"] = round(chosen, 2)

        key_features = [
            str(pdp_data.get(f"keyFeature{i}")).strip()
            for i in range(1, 7)
            if pdp_data.get(f"keyFeature{i}")
        ]
        if key_features:
            other["key_features"] = key_features

        image_urls = [
            img.get("url")
            for img in (pdp_data.get("imageInfo") or [])
            if isinstance(img, dict) and img.get("url")
        ]
        if image_urls:
            other["images"] = list(dict.fromkeys(image_urls))

        mfg_details = specs.get("Manufacturer Details") or {}
        other.update(
            {
                "ean": pdp_data.get("ean") or None,
                "model_number": mfg_details.get("Model Number"),
                "model_series": mfg_details.get("Model Series"),
                "rating_count": pdp_rating_count,
                "review_count": pdp_review_count,
                "specifications": specs,
                "pdp_scraped": True,
            }
        )
        return enriched

    def enrich_with_product_pages(
        self, products: list[dict[str, Any]], max_workers: int = config.DEFAULT_WORKERS
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        """Concurrently fetch individual product pages, keeping failures isolated per SKU."""
        if not products:
            return [], []

        results: dict[str, dict[str, Any]] = {p["product_id"]: p for p in products}
        failures: list[dict[str, str]] = []
        total = len(products)
        completed = 0

        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            future_map = {
                pool.submit(self.fetch_product_details, prod): prod for prod in products
            }
            for future in as_completed(future_map):
                prod = future_map[future]
                pid = prod["product_id"]
                completed += 1
                try:
                    results[pid] = future.result()
                    if completed % 25 == 0 or completed == total:
                        logger.info("PDP enrichment progress: %d/%d completed", completed, total)
                except (RuntimeError, requests.RequestException, ValueError, TypeError) as exc:
                    logger.error(
                        "Failed PDP scrape for product_id=%s (%s): %s",
                        pid,
                        prod.get("product_url"),
                        exc,
                    )
                    failures.append(
                        {
                            "product_id": pid,
                            "url": str(prod.get("product_url") or ""),
                            "error": str(exc),
                        }
                    )

        ordered = [results[p["product_id"]] for p in products]
        return ordered, failures
