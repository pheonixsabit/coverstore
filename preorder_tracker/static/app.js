const DRAFT_KEY = "coverstore_preorder_draft_v1";
let STAGES = [
  "Pending Order",
  "Ordered on MoveOn",
  "China Warehouse",
  "Air Freight to BD",
  "Arrived in BD",
  "Ready for Delivery",
  "Delivered",
  "Cancelled",
];

let ALL_PREORDERS = [];

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function statusBadgeClass(status) {
  if (status === "Delivered" || status === "Ready for Delivery") return "badge-success";
  if (status === "Arrived in BD" || status === "Air Freight to BD" || status === "China Warehouse") return "badge-info";
  if (status === "Cancelled") return "badge-danger";
  return "badge-warning";
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json();
}

/* ---------- Tabs ---------- */
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

/* ---------- Draft Preservation (Customer Order Input) ---------- */
const DRAFT_FIELDS = [
  "raw-order-copy",
  "f-customer-name",
  "f-customer-phone",
  "f-customer-address",
  "f-product-sku",
  "f-phone-model",
  "f-product-name",
  "f-material",
  "f-color",
  "f-quantity",
  "f-unit-price",
  "f-advance-paid",
  "f-delivery-charge",
  "f-moveon-order-id",
  "f-moveon-tracking-no",
  "f-import-status",
  "f-notes",
];

function saveDraft() {
  const draft = {};
  for (const id of DRAFT_FIELDS) {
    const el = document.getElementById(id);
    if (el) draft[id] = el.value;
  }
  localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
  const ind = document.getElementById("draft-indicator");
  if (ind) ind.textContent = "Draft Saved Locally";
}

function loadDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (!raw) return;
    const draft = JSON.parse(raw);
    for (const id of DRAFT_FIELDS) {
      const el = document.getElementById(id);
      if (el && draft[id] !== undefined) el.value = draft[id];
    }
  } catch (_) {}
}

function clearDraft() {
  localStorage.removeItem(DRAFT_KEY);
  document.getElementById("raw-order-copy").value = "";
  document.getElementById("preorder-form").reset();
  document.getElementById("f-quantity").value = "1";
  showToast("Draft cleared");
}

DRAFT_FIELDS.forEach((id) => {
  const el = document.getElementById(id);
  if (el) el.addEventListener("input", saveDraft);
});

document.getElementById("btn-clear-draft").addEventListener("click", clearDraft);

document.getElementById("btn-copy-raw").addEventListener("click", async () => {
  const text = document.getElementById("raw-order-copy").value;
  if (!text) return showToast("Nothing to copy");
  await navigator.clipboard.writeText(text);
  showToast("Exact customer order copy copied!");
});

document.getElementById("btn-parse-copy").addEventListener("click", async () => {
  const raw = document.getElementById("raw-order-copy").value;
  if (!raw.trim()) return showToast("Paste customer order copy first");
  const parsed = await api("/api/parse-order", {
    method: "POST",
    body: JSON.stringify({ raw_order_copy: raw }),
  });
  // Fill empty fields without touching raw-order-copy!
  const map = {
    "f-customer-name": parsed.customer_name,
    "f-customer-phone": parsed.customer_phone,
    "f-customer-address": parsed.customer_address,
    "f-phone-model": parsed.phone_model,
    "f-color": parsed.color,
    "f-product-sku": parsed.product_sku,
    "f-product-name": parsed.product_name,
    "f-notes": parsed.notes,
  };
  for (const [id, val] of Object.entries(map)) {
    const el = document.getElementById(id);
    if (el && val && !el.value.trim()) el.value = val;
  }
  if (parsed.quantity > 1) document.getElementById("f-quantity").value = parsed.quantity;
  if (parsed.advance_paid > 0) document.getElementById("f-advance-paid").value = parsed.advance_paid;
  saveDraft();
  showToast("Fields auto-filled — original copy preserved!");
});

/* ---------- Inventory Picker ---------- */
async function searchInventory(q = "") {
  const data = await api(`/api/inventory?search=${encodeURIComponent(q)}`);
  const box = document.getElementById("inventory-results");
  const items = data.items.slice(0, 20);
  if (!items.length) {
    box.innerHTML = `<div class="help-text">No matching products in inventory.csv</div>`;
    return;
  }
  box.innerHTML = items
    .map(
      (item, idx) => `
      <div class="inv-item" data-idx="${idx}">
        ${
          item.local_image_path
            ? `<img class="inv-thumb" src="/api/product-image?path=${encodeURIComponent(item.local_image_path)}" alt="" />`
            : `<div class="inv-thumb"></div>`
        }
        <div class="inv-meta">
          <div class="inv-title">${escapeHtml(item.sku)} — ${escapeHtml(item.phone_model)} (${escapeHtml(item.color)})</div>
          <div class="inv-sub">${escapeHtml(item.material)} • ৳${item.sell_price} • ${escapeHtml(item.product_name)}</div>
        </div>
      </div>`
    )
    .join("");

  box.querySelectorAll(".inv-item").forEach((el) => {
    el.addEventListener("click", () => {
      const item = items[Number(el.dataset.idx)];
      document.getElementById("f-product-sku").value = item.sku;
      document.getElementById("f-phone-model").value = item.phone_model;
      document.getElementById("f-product-name").value = item.product_name;
      document.getElementById("f-material").value = item.material;
      document.getElementById("f-color").value = item.color;
      document.getElementById("f-unit-price").value = item.sell_price;
      saveDraft();
      showToast(`Selected ${item.sku}`);
    });
  });
}

document.getElementById("inventory-search").addEventListener("input", (e) => {
  searchInventory(e.target.value);
});

/* ---------- Create Preorder ---------- */
document.getElementById("preorder-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    raw_order_copy: document.getElementById("raw-order-copy").value,
    customer_name: document.getElementById("f-customer-name").value,
    customer_phone: document.getElementById("f-customer-phone").value,
    customer_address: document.getElementById("f-customer-address").value,
    product_sku: document.getElementById("f-product-sku").value,
    phone_model: document.getElementById("f-phone-model").value,
    product_name: document.getElementById("f-product-name").value,
    material: document.getElementById("f-material").value,
    color: document.getElementById("f-color").value,
    quantity: Number(document.getElementById("f-quantity").value || 1),
    unit_price: Number(document.getElementById("f-unit-price").value || 0),
    advance_paid: Number(document.getElementById("f-advance-paid").value || 0),
    delivery_charge: Number(document.getElementById("f-delivery-charge").value || 0),
    moveon_order_id: document.getElementById("f-moveon-order-id").value,
    moveon_tracking_no: document.getElementById("f-moveon-tracking-no").value,
    import_status: document.getElementById("f-import-status").value,
    notes: document.getElementById("f-notes").value,
  };

  if (!payload.raw_order_copy && !payload.customer_name && !payload.customer_phone) {
    return showToast("Please enter customer order copy or customer details.");
  }

  const created = await api("/api/preorders", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  clearDraft();
  showToast(`Preorder ${created.order_code} saved with preserved copy!`);
  await loadPreorders();
  document.querySelector('[data-tab="board"]').click();
});

/* ---------- Preorder Board ---------- */
async function loadPreorders() {
  const search = document.getElementById("board-search").value;
  const status = document.getElementById("board-status-filter").value;
  const data = await api(
    `/api/preorders?search=${encodeURIComponent(search)}&status=${encodeURIComponent(status)}`
  );
  ALL_PREORDERS = data.items;

  document.getElementById("stat-total").textContent = data.total_count;
  const sc = data.stage_counts || {};
  document.getElementById("stat-transit").textContent =
    (sc["Ordered on MoveOn"] || 0) + (sc["China Warehouse"] || 0) + (sc["Air Freight to BD"] || 0);
  document.getElementById("stat-bd").textContent =
    (sc["Arrived in BD"] || 0) + (sc["Ready for Delivery"] || 0);
  document.getElementById("stat-due").textContent = `৳${Number(data.total_due || 0).toLocaleString()}`;

  const tbody = document.getElementById("preorders-tbody");
  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No preorders found. Create one in "+ New Preorder".</td></tr>`;
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (p) => `
      <tr>
        <td>
          <strong>${escapeHtml(p.order_code)}</strong>
          <div class="inv-sub">${escapeHtml(p.created_at.slice(0, 16).replace("T", " "))}</div>
        </td>
        <td>
          <div>${escapeHtml(p.customer_name || "—")}</div>
          <div class="inv-sub">${escapeHtml(p.customer_phone || "—")}</div>
        </td>
        <td>
          <div>${escapeHtml(p.phone_model || p.product_name || "—")}</div>
          <div class="inv-sub">${escapeHtml(p.product_sku)} ${p.color ? "• " + escapeHtml(p.color) : ""} (×${p.quantity})</div>
        </td>
        <td>
          <div>${escapeHtml(p.moveon_order_id || "—")}</div>
          <div class="inv-sub">${escapeHtml(p.moveon_tracking_no || "")}</div>
        </td>
        <td><span class="badge ${statusBadgeClass(p.import_status)}">${escapeHtml(p.import_status)}</span></td>
        <td>
          <div>৳${p.total_amount}</div>
          <div class="inv-sub">Due: ৳${p.due_amount}</div>
        </td>
        <td>
          <button class="btn btn-secondary btn-sm" onclick="openOrderModal(${p.id})">View / Edit</button>
        </td>
      </tr>`
    )
    .join("");
}

document.getElementById("board-search").addEventListener("input", loadPreorders);
document.getElementById("board-status-filter").addEventListener("change", loadPreorders);
document.getElementById("btn-refresh-board").addEventListener("click", loadPreorders);

/* ---------- Order Detail Modal ---------- */
window.openOrderModal = async function (id) {
  const p = await api(`/api/preorders/${id}`);
  document.getElementById("modal-title").textContent = `${p.order_code} — ${p.customer_name || "Preorder"}`;
  document.getElementById("modal-subtitle").textContent = `Created ${p.created_at} • Updated ${p.updated_at}`;

  const stageOpts = STAGES.map(
    (s) => `<option value="${escapeHtml(s)}" ${s === p.import_status ? "selected" : ""}>${escapeHtml(s)}</option>`
  ).join("");

  const historyHtml = (p.history || [])
    .map(
      (h) => `<li><strong>${escapeHtml(h.status)}</strong> <span class="inv-sub">(${escapeHtml(h.source)} • ${escapeHtml(h.created_at)})</span><div>${escapeHtml(h.note)}</div></li>`
    )
    .join("");

  document.getElementById("modal-body").innerHTML = `
    <div>
      <div class="card-header">
        <h3>Preserved Customer Order Copy</h3>
        <button class="btn btn-secondary btn-sm" id="modal-copy-raw">Copy Verbatim Text</button>
      </div>
      <div class="preserved-box" id="modal-raw-box">${escapeHtml(p.raw_order_copy || "(No raw copy provided)")}</div>
    </div>

    <div class="form-grid mt-16">
      <label>
        Import Status
        <select id="m-status" class="input">${stageOpts}</select>
      </label>
      <label>
        MoveOn Order ID
        <input id="m-moveon-id" class="input" value="${escapeHtml(p.moveon_order_id)}" />
      </label>
      <label>
        MoveOn Tracking No
        <input id="m-tracking" class="input" value="${escapeHtml(p.moveon_tracking_no)}" />
      </label>
      <label>
        Advance Paid (BDT)
        <input id="m-advance" type="number" step="0.01" class="input" value="${p.advance_paid}" />
      </label>
      <label class="full-span">
        Status Update Note
        <input id="m-note" class="input" placeholder="Optional note for timeline" />
      </label>
    </div>

    <div class="btn-row">
      <button class="btn btn-primary" id="modal-save-btn">Save Updates</button>
      <button class="btn btn-secondary" id="modal-copy-summary">Copy Customer Tracking Message</button>
      <button class="btn btn-danger" id="modal-delete-btn">Delete Order</button>
    </div>

    <h3 class="mt-16">Import Status Timeline</h3>
    <ul class="timeline">${historyHtml || "<li>No history yet</li>"}</ul>
  `;

  document.getElementById("modal-copy-raw").addEventListener("click", async () => {
    await navigator.clipboard.writeText(p.raw_order_copy || "");
    showToast("Verbatim customer copy copied!");
  });

  document.getElementById("modal-copy-summary").addEventListener("click", async () => {
    const msg = `CoverStore Preorder Update\nOrder Code: ${p.order_code}\nProduct: ${p.phone_model} ${p.product_name} (${p.color})\nStatus: ${p.import_status}\nMoveOn Tracking: ${p.moveon_tracking_no || "Pending"}\nDue Amount: ৳${p.due_amount}`;
    await navigator.clipboard.writeText(msg);
    showToast("Customer tracking message copied!");
  });

  document.getElementById("modal-save-btn").addEventListener("click", async () => {
    await api(`/api/preorders/${p.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        import_status: document.getElementById("m-status").value,
        moveon_order_id: document.getElementById("m-moveon-id").value,
        moveon_tracking_no: document.getElementById("m-tracking").value,
        advance_paid: Number(document.getElementById("m-advance").value || 0),
        status_note: document.getElementById("m-note").value,
      }),
    });
    showToast("Preorder updated!");
    closeModal();
    await loadPreorders();
  });

  document.getElementById("modal-delete-btn").addEventListener("click", async () => {
    if (!confirm(`Delete preorder ${p.order_code}?`)) return;
    await api(`/api/preorders/${p.id}`, { method: "DELETE" });
    showToast("Preorder deleted");
    closeModal();
    await loadPreorders();
  });

  document.getElementById("detail-modal").classList.remove("hidden");
};

function closeModal() {
  document.getElementById("detail-modal").classList.add("hidden");
}
document.getElementById("modal-close").addEventListener("click", closeModal);
document.getElementById("modal-backdrop").addEventListener("click", closeModal);

/* ---------- Gmail MoveOn Sync ---------- */
async function loadGmailStatus() {
  const data = await api("/api/gmail/status");
  const badge = document.getElementById("gmail-config-badge");
  if (data.config.configured) {
    badge.textContent = `Configured (${data.config.gmail_email})`;
    badge.className = "badge badge-success";
  } else {
    badge.textContent = "Not Configured in .env";
    badge.className = "badge badge-warning";
  }

  const tbody = document.getElementById("emails-tbody");
  if (!data.emails.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">No MoveOn emails synced yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = data.emails
    .map((em) => {
      const linked = em.linked_order_code
        ? `<span class="badge badge-success">${escapeHtml(em.linked_order_code)}</span>`
        : `<span class="badge badge-warning">Unlinked</span>`;

      const linkAction = em.linked_preorder_id
        ? `<button class="btn btn-ghost btn-sm" onclick="openOrderModal(${em.linked_preorder_id})">View Order</button>`
        : `<button class="btn btn-secondary btn-sm" onclick="promptLinkEmail(${em.id})">Link to Order</button>`;

      return `
        <tr>
          <td>
            <strong>${escapeHtml(em.subject)}</strong>
            <div class="inv-sub">${escapeHtml(em.sender)} • ${escapeHtml(em.received_at)}</div>
          </td>
          <td>${escapeHtml(em.parsed_order_id || "—")}</td>
          <td>${escapeHtml(em.parsed_tracking_no || "—")}</td>
          <td><span class="badge ${statusBadgeClass(em.detected_status)}">${escapeHtml(em.detected_status || "Unknown")}</span></td>
          <td>${linked}</td>
          <td>${linkAction}</td>
        </tr>`;
    })
    .join("");
}

window.promptLinkEmail = async function (emailId) {
  if (!ALL_PREORDERS.length) await loadPreorders();
  const code = prompt("Enter CoverStore Order Code (e.g. CS-261208-XXXX) to link this MoveOn email:");
  if (!code) return;
  const match = ALL_PREORDERS.find((p) => p.order_code.toLowerCase() === code.trim().toLowerCase());
  if (!match) return showToast("Order code not found");
  await api("/api/gmail/link", {
    method: "POST",
    body: JSON.stringify({ email_id: emailId, preorder_id: match.id }),
  });
  showToast(`Linked email to ${match.order_code} and updated status!`);
  await Promise.all([loadGmailStatus(), loadPreorders()]);
};

async function runGmailSync() {
  showToast("Syncing Gmail MoveOn emails...");
  const res = await api("/api/gmail/sync", {
    method: "POST",
    body: JSON.stringify({
      gmail_email: document.getElementById("g-email").value,
      gmail_app_password: document.getElementById("g-password").value,
      search_query: document.getElementById("g-query").value,
    }),
  });
  if (res.status === "success") {
    showToast(`Synced ${res.fetched} emails (${res.new_emails} new, ${res.updated_preorders} orders updated)`);
  } else {
    showToast(res.error || "Gmail sync failed");
  }
  await Promise.all([loadGmailStatus(), loadPreorders()]);
}

document.getElementById("btn-gmail-sync").addEventListener("click", runGmailSync);
document.getElementById("btn-quick-sync").addEventListener("click", runGmailSync);
document.getElementById("btn-refresh-emails").addEventListener("click", loadGmailStatus);

document.getElementById("btn-parse-manual-email").addEventListener("click", async () => {
  const subject = document.getElementById("m-subject").value.trim();
  const body = document.getElementById("m-body").value.trim();
  if (!subject || !body) return showToast("Enter both email subject and body");
  const res = await api("/api/gmail/parse-manual", {
    method: "POST",
    body: JSON.stringify({ subject, body }),
  });
  showToast(
    res.updated_preorder_id
      ? "Email parsed & matching preorder status updated!"
      : "Email parsed & saved (link it to a preorder below)"
  );
  await Promise.all([loadGmailStatus(), loadPreorders()]);
});

/* ---------- Customer Tracking Lookup ---------- */
document.getElementById("track-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = document.getElementById("track-input").value.trim();
  if (!q) return;
  const data = await api(`/api/track/${encodeURIComponent(q)}`);
  const box = document.getElementById("track-results");
  if (!data.matches.length) {
    box.innerHTML = `<div class="help-text">No preorder found for "${escapeHtml(q)}".</div>`;
    return;
  }

  const progressOrder = STAGES.filter((s) => s !== "Cancelled");
  box.innerHTML = data.matches
    .map((m) => {
      const idx = progressOrder.indexOf(m.import_status);
      const pills =
        m.import_status === "Cancelled"
          ? `<span class="badge badge-danger">Cancelled</span>`
          : progressOrder
              .map((st, i) => {
                const cls = i < idx ? "done" : i === idx ? "current" : "";
                return `<span class="step-pill ${cls}">${escapeHtml(st)}</span>`;
              })
              .join("");

      const hist = (m.history || [])
        .map((h) => `<li><strong>${escapeHtml(h.status)}</strong> — ${escapeHtml(h.note)} <span class="inv-sub">(${escapeHtml(h.created_at)})</span></li>`)
        .join("");

      return `
        <div class="card">
          <div class="card-header">
            <h3>${escapeHtml(m.order_code)} — ${escapeHtml(m.phone_model)} ${escapeHtml(m.product_name)}</h3>
            <span class="badge ${statusBadgeClass(m.import_status)}">${escapeHtml(m.import_status)}</span>
          </div>
          <div class="inv-sub">Color: ${escapeHtml(m.color || "—")} • Qty: ${m.quantity} • MoveOn Tracking: ${escapeHtml(m.moveon_tracking_no || "Pending")} • Due: ৳${m.due_amount}</div>
          <div class="progress-steps">${pills}</div>
          <ul class="timeline">${hist}</ul>
        </div>`;
    })
    .join("");
});

/* ---------- Init ---------- */
async function init() {
  const health = await api("/api/health");
  STAGES = health.stages || STAGES;

  const filterSel = document.getElementById("board-status-filter");
  const formSel = document.getElementById("f-import-status");
  STAGES.forEach((s) => {
    filterSel.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`);
    formSel.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`);
  });

  loadDraft();
  await Promise.all([loadPreorders(), searchInventory(""), loadGmailStatus()]);
}

init().catch((err) => showToast(err.message));
