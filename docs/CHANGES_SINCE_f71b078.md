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

### E. Current Working-Tree Changes (Post-`7f47916`, Pending Commit)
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
5. **Purchase Invoice Visually Hidden (Code Preserved) (`vendor_purchase_order.js`, `payment_tracking.json`):**
   - Hidden `Create Bill` / `View Bill` buttons and Purchase Invoice fields on the PO form, and set `"hidden": 1` on `Purchase Invoice` in the Payment Tracking sidebar.

---

## 2. Commit History Since `f71b078`

| Commit | Summary |
| :--- | :--- |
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
