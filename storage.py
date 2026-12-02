"""MongoDB persistence layer with unique indexing and idempotent upserts."""

import json
import logging
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, MongoClient
from pymongo.collection import Collection
from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)


class MongoStorage:
    """Manages MongoDB connections, indexes, upserts, and JSON exports."""

    def __init__(self, uri: str, db_name: str, collection_name: str) -> None:
        self.uri = uri
        self.db_name = db_name
        self.collection_name = collection_name
        self.client: MongoClient = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.db = self.client[db_name]
        self.collection: Collection = self.db[collection_name]

    def connect_and_prepare(self) -> None:
        """Verify server connectivity and ensure required indexes exist."""
        self.client.admin.command("ping")
        self.collection.create_index([("product_id", ASCENDING)], unique=True, name="uniq_product_id")
        self.collection.create_index([("catalog_ranking", ASCENDING)], name="idx_catalog_ranking")
        self.collection.create_index([("brand", ASCENDING)], name="idx_brand")
        self.collection.create_index([("price", ASCENDING)], name="idx_price")
        logger.info(
            "Connected to MongoDB (%s.%s) with unique index on product_id",
            self.db_name,
            self.collection_name,
        )

    def upsert_product(self, product: dict[str, Any]) -> str:
        """Insert or update a product keyed by unique product_id.

        Returns 'inserted' when a new document is created or 'updated' otherwise.
        """
        product_id = str(product.get("product_id", "")).strip()
        if not product_id:
            raise ValueError("Cannot store product without a non-empty 'product_id'")

        now = datetime.now(timezone.utc)
        payload = {**product, "product_id": product_id, "scraped_at": now}

        try:
            result = self.collection.update_one(
                {"product_id": product_id},
                {"$set": payload, "$setOnInsert": {"created_at": now}},
                upsert=True,
            )
        except PyMongoError as exc:
            logger.error("MongoDB upsert failed for product_id=%s: %s", product_id, exc)
            raise

        return "inserted" if result.upserted_id is not None else "updated"

    def get_collection_stats(self) -> dict[str, Any]:
        """Return total document count and top brand distribution."""
        total = self.collection.count_documents({})
        pipeline = [
            {"$group": {"_id": "$brand", "count": {"$sum": 1}, "avg_price": {"$avg": "$price"}}},
            {"$sort": {"count": -1, "_id": 1}},
        ]
        brands = list(self.collection.aggregate(pipeline))
        return {"total_documents": total, "brands": brands}

    def export_sample(self, output_path: str, limit: int = 15) -> int:
        """Export up to `limit` documents sorted by catalog_ranking to JSON."""
        cursor = (
            self.collection.find({}, {"_id": 0})
            .sort("catalog_ranking", ASCENDING)
            .limit(limit)
        )
        records = list(cursor)
        with open(output_path, "w", encoding="utf-8") as fh:
            json.dump(
                records,
                fh,
                indent=2,
                ensure_ascii=False,
                default=lambda obj: obj.isoformat() if hasattr(obj, "isoformat") else str(obj),
            )
        logger.info("Exported %d sample records to %s", len(records), output_path)
        return len(records)

    def close(self) -> None:
        """Close the underlying MongoDB client connection."""
        self.client.close()
