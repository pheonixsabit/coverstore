"""Load CoverStore catalog records from inventory.csv."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INVENTORY_CSV = ROOT_DIR / "inventory.csv"


def load_inventory(csv_path: Path | None = None, search: str = "") -> list[dict[str, Any]]:
    path = csv_path or DEFAULT_INVENTORY_CSV
    if not path.exists():
        return []

    items: list[dict[str, Any]] = []
    needle = search.strip().lower()

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sku = (row.get("Product Code") or "").strip()
            name = (row.get("Product Name") or "").strip()
            seo_title = (row.get("SEO Title") or "").strip()
            model = (row.get("Phone Model") or "").strip()
            material = (row.get("Material") or "").strip()
            color = (row.get("Color") or "").strip()
            image_path = (row.get("Local Image Path") or "").strip().replace("\\", "/")
            link = (row.get("link") or "").strip()
            raw_price = (row.get("sell price") or "0").strip()
            try:
                sell_price = float(raw_price)
            except ValueError:
                sell_price = 0.0

            record = {
                "sku": sku,
                "product_name": name or seo_title,
                "seo_title": seo_title,
                "phone_model": model,
                "material": material,
                "color": color,
                "sell_price": sell_price,
                "local_image_path": image_path,
                "link": link,
            }

            if needle:
                haystack = f"{sku} {name} {seo_title} {model} {material} {color}".lower()
                if needle not in haystack:
                    continue

            items.append(record)

    return items
