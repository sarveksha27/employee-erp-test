# Changes Since Deployed Baseline (`f71b078`)

This document lists every committed and uncommitted change in `sarveksha_erp` after the deployed baseline commit **`f71b078`** (`upstream/main` at deployment time), up to the current working tree.

---

## 1. Summary of Functional Changes Since `f71b078`

### A. Payment Terms, Milestone Engine & PO-Linked Payment Tracking (Commits `b691994` – `aca333f`)
- **Master Payment Terms & Validation Engine:** Added `Payment Term` and `Payment Terms Template` fixtures, `vpo_payment_terms.py`, and `payment_terms_validator.py` for structured milestone scheduling.
- **PO-Linked Payment Entry Generator (`payment_generator.py`):** Enabled generating Payment Entries directly from Approved Vendor Purchase Orders (advance, milestone, full balance, or custom partial amounts).
- **Live Draft & Cleared Payment Tracking (`payment_entry_events.py`):** Added real-time rollup of both cleared (`docstatus = 1`) and draft (`docstatus = 0`) Payment Entries into `advance_paid`, `balance_due`, `payment_status`, and `payment_tracking_status` on `Vendor Purchase Order`.
- **Vendor Milestone Aging Report:** Added `vendor_milestone_aging` report under Payment Tracking.
- **Payment Receipt Proof PDF:** Automatically generates and attaches `Payment_Proof_<PE>.pdf` to the linked Purchase Order upon Payment Entry submission.

### B. Document Numbering, Date Formats & Period Summary (Commits `16e7627` – `9dd9172`)
- **Year/Date-Aware Reference Formatting:** Updated reference numbering across PO (`SRIPO-` / `SRIPOREF-`), PI (`SRI/PI/YYYY-`), and Payment modules, and added `get_po_generated_amount_summary` period reporting on the PO List View.

### C. Workflow, PDF Handling, Optional Email & Print Formats (Commits `f08359f` – `dd0b568`)
- **Internal PO & Proforma Invoice Workflows:** Allowed PI generation on both Internal and Vendor POs, enabled cancellation with reason and cancelled PO audit printing (`allow_print_for_cancelled = 1`).
- **Inline Local PDF Assets (`pdf_handler.py`):** Added `_inline_local_assets_for_pdf()` so `wkhtmltopdf` renders local `/files/` and `/assets/` images/CSS cleanly inside Docker without `HostNotFoundError`.
- **Removed Mandatory Outgoing Email Blocking:** Workflow transitions and payment notifications no longer block or fail if an outgoing SMTP Email Account is not configured.
- **Company PAN Custom Field & Print Polish:** Added `company_custom_pan` and refined PO/PI HTML print formats.

### D. Currency & Taxation Governance + List-View Controls + Formal Docs (Commit `7f47916`)
- **Strict Currency & Taxation Policy:**
  - **External PO by SRI (India) to Indian Vendors:** Strictly **INR** with GST (`CGST/SGST` or `IGST`).
  - **External PO by SRI (India) to Foreign Vendors:** Strictly **USD** with **0% Tax**.
  - **External PO by Overseas Child Companies:** Strictly **USD** with **0% Tax**.
  - **Internal PO (Child Company $\rightarrow$ SRI):** Strictly **USD** with **0% Tax** and **5% internal margin** (SRI added as an active internal Supplier).
  - Updated `Vendor Purchase Order Item` currency formatting (`$ ` for USD, `₹ ` for INR).
- **List-View Create Buttons Hidden:** Disabled manual `+ Add Payment Entry` and `+ Add Purchase Invoice` buttons in `payment_entry_list.js` and `purchase_invoice_list.js` so vouchers originate strictly from Approved POs.
- **Formal Non-Technical Documentation:** Added `docs/Sarveksha_ERP_Formal_Documentation.tex` and compiled 23-page `docs/Sarveksha_ERP_Formal_Documentation.pdf` with non-technical formal English and clean rectangular/diamond flowcharts.

### E. Post-Approval Tax Verification Flow, Odhav Letterhead & Visual Purchase Invoice Hiding (Commits `8a8cec8` – `ade684f`)
1. **Odhav Holdings Letterhead (`install.py`, `public/files/letterhead_odhav_holdings.png`):**
   - Rendered official letterhead from `datasets-needed/Odhav Holding Letter Head.docx` and linked it as `default_letter_head` on Company `Odhav Holdings`.
2. **Post-Approval Accounts Clerk Tax Verification & Accounts Manager Payment Flow (`vendor_purchase_order.py`, `vendor_purchase_order.js`, `vendor_purchase_order.json`):**
   - **Accounts Clerk:** Verifies PO taxes on Approved POs (both Internal and External, no supplier invoice required) via **Verify Taxes & Send Forward**, or returns with a mandatory comment via **Send Back** (`Returned by Accounts Clerk`).
   - **Accounts Manager:** Records external bank payment details via **Record Payment Details & Send to Clerk** (`Payment Details Sent to Clerk`) or sends back to Clerk.
   - **Accounts Clerk:** Clicks **Make Payment** (pre-filled with the Manager's payment details) to initiate the Payment Entry ticket.
3. **Advance Payment `0%` / `30%` Fix (`vendor_purchase_order.js`):**
   - Removed the `30%` (`0.3`) fallback and removed the **Advance Payment** option from the Payment Entry Generator modal when `advance_percentage` / `advance_amount` is `0%`.
4. **Purchase Invoice Currency Lock & PO–Payment Entry Sync (`vendor_purchase_order.py`, `purchase_invoice.js`, `payment_entry_events.py`):**
   - Enforced that PO-linked Purchase Invoices strictly lock and inherit the exact PO currency and price list currency without currency conflicts.
   - Fixed `recalculate_po_payment_status` to preserve post-approval `payment_workflow_status` states, prevent double-counting of directly linked Payment Entries, and keep `payment_tracking_status` strictly valid (`Pending` / `Partially Paid` / `Paid`).
5. **Purchase Invoice Visually Hidden & Payment-Gated Receipts (`vendor_purchase_order.js`, `payment_tracking.json`, `purchase_receipt_events.py`):**
   - Hidden `Create Bill` / `View Bill` buttons and Purchase Invoice fields on the PO form, and set `"hidden": 1` on `Purchase Invoice` in the Payment Tracking sidebar while preserving all backend code.
   - Gated `Purchase Receipt` `before_submit` behind paid linked invoices and an attached Payment Entry receipt (`purchase_receipt_events.py`).

### F. Asset Management Module, Internal PO Print Format & Bank Fallbacks (Commit `638504c`)
- **Separate `Asset Management` Module (`asset_management/`):** Registered `Asset Management` in `modules.txt` and created the **`Received Asset`** DocType (`tabReceived Asset`), workspace, sidebar, and dock/desktop icon (`boot.py`, `install.py`, `dock/sarveksha_erp/sarveksha_erp.json`).
- **Material Received → `Received Asset` Integration (`vendor_purchase_order.py`, `vendor_purchase_order.js`):** Confirming **Material Received** on an approved & paid PO now creates `Received Asset` rows per equipment line item (storing receiving `company`, `vendor`, `vendor_purchase_order`, `equipment`, quantities, totals, tax invoice proof, and warranty expiry) and exposes a **View Received Assets** button.
- **Internal PO Print Format & Bank Detail Fallbacks (`internal_purchase_order_format`, `vendor_purchase_order_format`, `pdf_handler.py`):** Added dedicated `Internal Purchase Order Format` and updated both PO print formats to fall back to `Supplier` (`custom_bank_name`, `custom_account_number`, `custom_ifsc`) and `Bank Account` when PO-level bank fields are empty.

### G. Unified Notification Dispatcher & Workflow Notifications (`upstream/manik`: `49f48b5` – `d9eda6d`)
- **Core Dispatcher (`notifications/dispatcher.py`):** Unified dual-channel delivery with compulsory Bell alerts (`Notification Log`) and optional queue-safe HTML emails (`frappe.sendmail(..., now=False)`) guarded by `has_outgoing_email_account()`, plus company-aware `get_users_by_role()`.
- **PO & Finance Workflow Notifications (`po_workflow_notifications.py`, `payment_workflow_notifications.py`, `post_payment_notifications.py`, `hooks.py`):** Hooked `Vendor Purchase Order` (`on_update`, `on_submit`), `Payment Entry` (`after_insert`, `on_update`, `on_submit`, `on_cancel`), `Purchase Receipt` (`after_insert`, `on_submit`), and Finance/Material Received actions in `vendor_purchase_order.py` to dispatch role-targeted notifications.
- **Multi-Company PO Regex Fix (`payment_entry_events.py`):** Expanded PO extraction regex to match any company prefix (`[A-Z0-9]+(?:R?POREF|R?PO)-\d+(?:-\d+)?`) and removed duplicate `Notification Log` creation from `dispatch_procurement_notification`.

### H. Known Compatibility Issues Between `main` and `upstream/manik`
1. **Duplicate Email Delivery on `Payment Entry` `on_submit`:** `hooks.py` invokes both `post_payment_notifications.notify_procurement_on_payment` (via `dispatcher.notify_users`, without PDF attachment) and `payment_entry_events.on_payment_submit` (`dispatch_procurement_notification` with `Payment_Proof_<PE>.pdf` attached + `dispatch_finance_audit_notification`). When an outgoing `Email Account` is active, PO creators receive duplicate emails, and `notify_procurement_on_payment` runs *before* `on_payment_submit` attaches the PDF proof.
2. **Non-Existent `"Store User"` Role & Asset Management Mismatch in `post_payment_notifications.py`:** `notify_material_received` and `notify_on_purchase_receipt` query role `"Store User"` (which does not exist in `tabRole`) and `"Stock User"` (only assigned to `Administrator`). `notify_material_received` also omits links (`secondary_links`) to the newly created `Received Asset` documents (`created_assets`) and does not target `Vendor & Equipment Manager` / `Purchase Manager`, instead directing users to ERPNext `Purchase Receipt`.
3. **Default Fallback Currency (`"INR"` vs `"USD"`):** `_pe_amount_display` (`payment_workflow_notifications.py`) and `notify_procurement_on_payment` (`post_payment_notifications.py`) fall back to `"INR"` when account currency fields are unset on `Payment Entry`, whereas 8 of 9 Sarveksha companies and all overseas/internal POs use `"USD"`.
4. **`Vendor Purchase Order` `on_submit` Queue Assumption & Missing `on_cancel` Hook:** `on_vpo_submit` notifies `Accounts Clerk` immediately upon PO approval (`docstatus = 1`) as `"Pending Tax Verification & Payment Prep"`, even when `payment_workflow_status` starts at `"Not Forwarded"`. `hooks.py` also has no `on_cancel` notification hook for `Vendor Purchase Order`.
5. **Unit Test Location:** `test_dispatcher.py` and `test_workflow_notifications.py` sit under `sarveksha_erp/notifications/` (with mocked `frappe` stubs) rather than `sarveksha_erp/tests/`, and must be run via `python -m unittest sarveksha_erp.notifications.test_dispatcher sarveksha_erp.notifications.test_workflow_notifications`.

---

## 2. Commit History Since `f71b078`

| Commit | Summary |
| :--- | :--- |
| `d9eda6d` | `feat(notifications): complete Task 10 PO, finance, post-payment & receipt notifications` |
| `83c0c42` | `feat(notifications): make outgoing email optional while keeping bell alerts compulsory` |
| `49f48b5` | `feat(notifications): add core notification dispatcher and role-to-user helper (Task 10 M1)` |
| `638504c` | `feat(asset): add Asset Management module, Material Received asset creation, and PO print bank fallbacks` |
| `ade684f` | `chore: company-based naming series, internal PO margin/remarks updates, and cleanup` |
| `85288c6` | `internal po` |
| `8a8cec8` | `feat(payment): gate Purchase Receipt submission behind paid invoice and receipt attachment` |
| `7f47916` | `feat(docs,po,ui): add formal ERP documentation, enforce currency/tax rules, and hide manual list-view Add buttons` |
| `5a45e97` | `Delete docs/Sarveksha_ERP_Operations_Workbook.tex` |
| `a727b1a` | `Delete docs/Sarveksha_ERP_Operations_Workbook.pdf` |
| `dd0b568` | `fix(po,pi,pdf,docs): PO-linked PI/payment/cancel UI, inline PDF assets, optional email & updated docs` |
| `abbb8c8` | `Merge branch 'Kshitij' into umesh` |
| `af6ff3e` | `fix: allow all users to create purchase orders` |
| `f08359f` | `feat: update Internal PO and Proforma Invoice workflows` |
| `aca333f` | `feat(po,payment,docs): PO-linked payments, draft advance balance sync, simple numbering, period filter & visual operations workbook` |
| `f0517c8` | `Merge pull request #42 from sarveksha27/pavitra-task` |
| `ab7a200` | `Merge remote-tracking branch 'origin/main' into pavitra-task` |
| `ca8d57f` | `payment task` |
| `4560c7c` | `Master Payment Terms, Templates, and Validation Engine` |
| `300710c` | `Add validated vendor payment terms` |
| `2463af1` | `feat(payment_tracking): implement member 2 supplier linking and dynamic PO payment schedule ingestion` |
| `b5e91c9` | `Merge pull request #40 from sarveksha27/umesh` |
| `9dd9172` | `feat(naming): update reference number format to include DD-MM-YYYY across PO, PI, and payment modules` |
| `16e7627` | `feat(vendor_management): include year in PO autoname and implement PO amount summary by period` |
| `36c006e` | `Merge pull request #39 from sarveksha27/umesh` |
| `b691994` | `feat(payment_tracking): implement member 3 bill schedule mapper and milestone validation` |
