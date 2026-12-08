"""FastAPI application for CoverStore Preorder Tracker."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import (
    IMPORT_STAGES,
    create_preorder,
    delete_preorder,
    get_preorder,
    get_preorder_by_lookup,
    init_db,
    list_preorders,
    update_preorder,
)
from .gmail_sync import (
    get_gmail_config_status,
    link_email_to_preorder,
    list_moveon_emails,
    parse_moveon_email,
    process_and_store_email,
    sync_gmail_moveon_emails,
)
from .inventory_loader import ROOT_DIR, load_inventory
from .order_parser import parse_customer_order_copy

load_dotenv(ROOT_DIR / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"
ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

app = FastAPI(title="CoverStore Preorder Tracker", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


class ParseOrderRequest(BaseModel):
    raw_order_copy: str = ""


class PreorderCreate(BaseModel):
    order_code: str = ""
    customer_name: str = ""
    customer_phone: str = ""
    customer_address: str = ""
    raw_order_copy: str = ""
    product_sku: str = ""
    product_name: str = ""
    phone_model: str = ""
    material: str = ""
    color: str = ""
    quantity: int = Field(default=1, ge=1)
    unit_price: float = Field(default=0.0, ge=0.0)
    advance_paid: float = Field(default=0.0, ge=0.0)
    delivery_charge: float = Field(default=0.0, ge=0.0)
    moveon_order_id: str = ""
    moveon_tracking_no: str = ""
    import_status: str = "Pending Order"
    notes: str = ""


class PreorderUpdate(BaseModel):
    customer_name: str | None = None
    customer_phone: str | None = None
    customer_address: str | None = None
    raw_order_copy: str | None = None
    product_sku: str | None = None
    product_name: str | None = None
    phone_model: str | None = None
    material: str | None = None
    color: str | None = None
    quantity: int | None = None
    unit_price: float | None = None
    advance_paid: float | None = None
    delivery_charge: float | None = None
    moveon_order_id: str | None = None
    moveon_tracking_no: str | None = None
    import_status: str | None = None
    notes: str | None = None
    status_note: str = ""


class GmailSyncRequest(BaseModel):
    gmail_email: str = ""
    gmail_app_password: str = ""
    search_query: str = ""
    limit: int = Field(default=40, ge=1, le=200)


class ManualEmailParseRequest(BaseModel):
    subject: str
    body: str
    sender: str = "noreply@moveon.global"
    received_at: str = ""


class LinkEmailRequest(BaseModel):
    email_id: int
    preorder_id: int


@app.get("/", response_class=HTMLResponse)
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "stages": IMPORT_STAGES,
        "gmail": get_gmail_config_status(),
    }


@app.get("/api/inventory")
def api_inventory(search: str = Query(default="")) -> dict[str, Any]:
    items = load_inventory(search=search)
    return {"items": items, "count": len(items)}


@app.get("/api/product-image")
def api_product_image(path: str = Query(...)) -> FileResponse:
    rel = path.strip().lstrip("/\\")
    candidate = (ROOT_DIR / rel).resolve()
    root_resolved = ROOT_DIR.resolve()
    if root_resolved not in candidate.parents:
        raise HTTPException(status_code=403, detail="Invalid image path")
    if candidate.suffix.lower() not in ALLOWED_IMAGE_EXTS or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(candidate)


@app.post("/api/parse-order")
def api_parse_order(req: ParseOrderRequest) -> dict[str, Any]:
    return parse_customer_order_copy(req.raw_order_copy)


@app.get("/api/preorders")
def api_list_preorders(
    search: str = Query(default=""),
    status: str = Query(default=""),
) -> dict[str, Any]:
    all_items = list_preorders()
    filtered = list_preorders(search=search, status=status) if (search or (status and status != "All")) else all_items

    stage_counts = {stage: 0 for stage in IMPORT_STAGES}
    total_value = 0.0
    total_due = 0.0
    for item in all_items:
        st = item.get("import_status", "Pending Order")
        stage_counts[st] = stage_counts.get(st, 0) + 1
        if st != "Cancelled":
            total_value += float(item.get("total_amount", 0.0))
            total_due += float(item.get("due_amount", 0.0))

    return {
        "items": filtered,
        "total_count": len(all_items),
        "filtered_count": len(filtered),
        "stage_counts": stage_counts,
        "total_value": round(total_value, 2),
        "total_due": round(total_due, 2),
    }


@app.post("/api/preorders", status_code=201)
def api_create_preorder(payload: PreorderCreate) -> dict[str, Any]:
    return create_preorder(payload.model_dump())


@app.get("/api/preorders/{preorder_id}")
def api_get_preorder(preorder_id: int) -> dict[str, Any]:
    item = get_preorder(preorder_id)
    if not item:
        raise HTTPException(status_code=404, detail="Preorder not found")
    return item


@app.patch("/api/preorders/{preorder_id}")
def api_update_preorder(preorder_id: int, payload: PreorderUpdate) -> dict[str, Any]:
    raw_updates = payload.model_dump(exclude_unset=True)
    status_note = raw_updates.pop("status_note", "")
    updated = update_preorder(preorder_id, raw_updates, source="manual", status_note=status_note)
    if not updated:
        raise HTTPException(status_code=404, detail="Preorder not found")
    return updated


@app.delete("/api/preorders/{preorder_id}")
def api_delete_preorder(preorder_id: int) -> dict[str, Any]:
    ok = delete_preorder(preorder_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Preorder not found")
    return {"deleted": True, "id": preorder_id}


@app.get("/api/track/{lookup}")
def api_track_order(lookup: str) -> dict[str, Any]:
    matches = get_preorder_by_lookup(lookup)
    safe_results = []
    for m in matches:
        safe_results.append(
            {
                "order_code": m["order_code"],
                "customer_name": m["customer_name"],
                "product_sku": m["product_sku"],
                "product_name": m["product_name"],
                "phone_model": m["phone_model"],
                "material": m["material"],
                "color": m["color"],
                "quantity": m["quantity"],
                "total_amount": m["total_amount"],
                "advance_paid": m["advance_paid"],
                "due_amount": m["due_amount"],
                "moveon_order_id": m["moveon_order_id"],
                "moveon_tracking_no": m["moveon_tracking_no"],
                "import_status": m["import_status"],
                "created_at": m["created_at"],
                "updated_at": m["updated_at"],
                "history": m.get("history", []),
            }
        )
    return {"matches": safe_results, "count": len(safe_results)}


@app.get("/api/gmail/status")
def api_gmail_status() -> dict[str, Any]:
    return {
        "config": get_gmail_config_status(),
        "emails": list_moveon_emails(),
    }


@app.post("/api/gmail/sync")
def api_gmail_sync(req: GmailSyncRequest) -> dict[str, Any]:
    return sync_gmail_moveon_emails(
        gmail_email=req.gmail_email,
        gmail_app_password=req.gmail_app_password,
        search_query=req.search_query,
        limit=req.limit,
    )


@app.post("/api/gmail/parse-manual")
def api_gmail_parse_manual(req: ManualEmailParseRequest) -> dict[str, Any]:
    parsed = parse_moveon_email(
        subject=req.subject,
        body=req.body,
        sender=req.sender,
        received_at=req.received_at,
    )
    res = process_and_store_email(parsed)
    return res


@app.post("/api/gmail/link")
def api_gmail_link(req: LinkEmailRequest) -> dict[str, Any]:
    updated = link_email_to_preorder(req.email_id, req.preorder_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Email or preorder not found")
    return {"linked": True, "preorder": updated}
