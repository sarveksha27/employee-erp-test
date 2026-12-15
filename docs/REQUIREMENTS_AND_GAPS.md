# Sarveksha ERP — Requirements & Project Gap Analysis

This document provides a detailed audit of missing assets, unconfigured integrations, master data gaps, and operational requirements that must be resolved prior to full enterprise deployment.

---

## 1. Missing Corporate Branding & Letterhead Assets

While the print format engine supports company letterheads, several corporate entities are missing graphical letterheads in the system:

| Company Name | Jurisdiction | Current Letter Head Status | Required Asset |
|---|---|---|---|
| **Odhav Holdings** | Sierra Leone | Present (`letterhead_odhav_holdings.png`) | Asset exists on disk and linked in `install.py`. |
| **Globe Multitrade and Service LLC** | United Arab Emirates | **MISSING** | High-resolution SVG / PNG header image with Dubai / UAE corporate registration details. |
| **Sarveksha Cameroon PLC** | Cameroon | Present (`letterhead_cameroon_plc.png`) | Asset exists on disk. |
| **Sarveksha Mining SARL** | Cameroon | Present (`letterhead_cameroon_mining.png`) | Asset exists on disk. |
| **Baani Minerals** | Cameroon / Sierra Leone | Present (`letterhead_cameroon_baani.png`) | Asset exists on disk. |
| **Sarveksha Botswana Proprietary Limited** | Botswana | Present (`letterhead_botswana.png`) | Asset exists on disk. |
| **Sarveksha BSTP SAS** | Guinea | Present (`letterhead_guinea_bstp.png`) | Asset exists on disk. |
| **Sarveksha SL Limited** | Sierra Leone | Present (`letterhead_sierra_leone.png`) | Asset exists on disk. |
| **Sarveksha Realty and Inframine LLP** | India | Present (`letterhead_sri_india.png`) | Asset exists on disk. |

> [!IMPORTANT]
> To resolve this gap:
> 1. Graphic design team must provide full-page A4 corporate stationery images (2480 x 3508 px at 300 DPI or vector PDF) for *Odhav Holdings* and *Globe Multitrade* containing both corporate header and official registered address footer.
> 2. Upload them to `/files/` and link them to the corresponding `Letter Head` records in ERPNext.

---

## 2. Master Data Incompleteness & Gaps

### 2.1. Customs House Agent (CHA) Master Data
- **Current State**: The `cha` field on `Vendor Purchase Order` links to `Supplier`. Currently, all 24 suppliers in the database are equipment manufacturers or logistics providers (e.g., *Tata Motors*, *Action Construction Equipment*, *Aavya Logistics*).
- **Gap**: There are no dedicated Customs House Agent entities registered.
- **Required**:
  - Register authorized Indian customs brokers (handling Mundra, Nhava Sheva, and Mumbai Air Cargo).
  - Add CHA registration numbers, port authorization licenses, and customs broker badges to the records.

### 2.2. Port Master Data Coverage
- **Current State**: The `Port` doctype contains only 7 ports: `Mumbai`, `Douala`, `Freetown`, `Durban`, `Conakry`, `JNPT`, and `Mundra`.
- **Gap**:
  - Critical transshipment hubs and regional African corridors are missing (e.g., *Tema (Ghana)*, *Lagos / Apapa (Nigeria)*, *Mombasa (Kenya)*, *Walvis Bay (Namibia)*, *Kolkata / Haldia (India)*, *Chennai (India)*).
- **Required**:
  - Populate comprehensive seaports, dry ports (ICDs), and international air cargo terminals with official UN/LOCODE identifiers.

### 2.3. Overseas Child Company & Supplier Bank Master Data
- **Current State**: SRI's domestic and Nostro foreign exchange banking coordinates are hardcoded into `Proforma Invoice`. In `development.localhost`, all 10 `Supplier` records have empty bank fields (`custom_bank_name`, `custom_account_number`, `custom_ifsc`) and the ERPNext `Bank Account` table has 0 records; additionally, `v1_setup_departments_and_permissions.py` marks bank fields as `permlevel = 1` (restricted to `Accounts Manager` / `System Manager`) and masks them in `get_supplier_payment_details`. PO print formats (`Vendor Purchase Order Format` and `Internal Purchase Order Format`) now fall back to `Supplier` and `Bank Account` records automatically once populated.
- **Gap**:
  - Local operational bank accounts for the 8 overseas child companies and vendor bank details on `Supplier` / `Bank Account` records are not yet populated.
- **Required**:
  - Configure the receiving commercial bank accounts for each child company and populate supplier bank details (`custom_bank_name`, `custom_account_number`, `custom_ifsc`) as `Accounts Manager` / `Administrator`.

---

## 3. Communication & Notification Gaps

### 3.1. Outgoing SMTP Email Infrastructure & Notification Compatibility
- **Current State**: In-app Bell alerts (`Notification Log`) are compulsory across PO, Finance, Payment Entry, Material Received, and Purchase Receipt events via `sarveksha_erp/notifications/dispatcher.py`, while outgoing SMTP email remains optional (`has_outgoing_email_account()`). There is **no active outgoing SMTP server** configured in `development.localhost`.
- **Compatibility Gaps (Post-`upstream/manik` Merge)**:
  - **Duplicate Emails When SMTP Enabled**: `Payment Entry` `on_submit` triggers both `post_payment_notifications.notify_procurement_on_payment` and `payment_entry_events.dispatch_procurement_notification`, which would send two emails to the PO creator once SMTP is enabled.
  - **Missing `"Store User"` Role**: `post_payment_notifications.py` targets `"Store User"` (non-existent in `tabRole`) and `"Stock User"` (only `Administrator`), and does not link `Received Asset` records created by `mark_material_received`.
  - **Missing PO Cancel Hook & Currency Fallback**: `Vendor Purchase Order` `on_cancel` has no notification hook, and payment notification helpers default missing currency to `"INR"` instead of `"USD"`.
- **Required**:
  - Configure a production SMTP relay (e.g., Google Workspace SMTP / Amazon SES / SendGrid) with TLS authentication for `erp@sarveksha.com`.
  - Consolidate `Payment Entry` `on_submit` email dispatch and replace `"Store User"` with active procurement/asset roles (`Vendor & Equipment Manager`, `Purchase Manager`, or seed `Store User` if needed).

---

## 4. Digital Signature & Legal Authorization

- **Current State**: The print formats place the logged-in Approver's name (`doc.signatory`) in the signature box.
- **Gap**:
  - There is no cryptographic digital signature (DSC) or verified PNG signature stamp of the authorized signatories.
- **Required**:
  - Store encrypted signature stamps for authorized directors in Frappe private files.
  - Render official corporate seal and authorized signatory stamps on final approved PO and PI print formats.
