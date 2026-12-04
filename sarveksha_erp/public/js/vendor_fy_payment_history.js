// Copyright (c) 2026, Sarveksha and contributors
// For license information, please see license.txt

// Current Financial Year (1 April - 31 March) vendor payment history card on Approved
// Vendor Purchase Orders. Finance roles only. Refreshes when a payment to the same vendor
// is submitted or cancelled (realtime event published by vendor_fy_payment_history.py).

(function () {
	const CARD_ID = "po-vendor-fy-payment-history";
	const REALTIME_EVENT = "sarveksha_vendor_fy_payment_history";
	const FINANCE_ROLES = ["Accounts Clerk", "Accounts Manager", "Accounts User", "System Manager"];

	function is_finance_user() {
		if (frappe.session.user === "Administrator") return true;
		return (frappe.user_roles || []).some((r) => FINANCE_ROLES.includes(r));
	}

	function should_show(frm) {
		const d = frm.doc;
		return (
			d &&
			!d.__islocal &&
			d.name &&
			d.vendor &&
			d.docstatus !== 2 &&
			d.workflow_state === "Approved" &&
			is_finance_user()
		);
	}

	function get_section(frm) {
		const sec = frm.fields_dict && frm.fields_dict.sec_payment;
		return sec && sec.body ? sec : null;
	}

	function remove_card(frm) {
		$(frm.wrapper).find(`#${CARD_ID}`).remove();
	}

	function esc(v) {
		return frappe.utils.escape_html(v == null ? "" : String(v));
	}

	function build_card(data) {
		const rows = data.rows || [];
		const totals = data.totals_by_currency || [];
		const th = "padding:7px 8px; border:1px solid #334e68;";
		const td = "padding:6px 8px; border:1px solid #e2e8f0;";
		const num = "text-align:right; white-space:nowrap;";

		let body = "";
		if (!rows.length) {
			body = `<tr><td colspan="8" style="${td} text-align:center; color:#64748b; padding:14px;">
				${__("No completed payments to this vendor in {0}.", [esc(data.financial_year_label)])}
			</td></tr>`;
		} else {
			rows.forEach((r, idx) => {
				const bg = r.is_current_po ? "#eff6ff" : idx % 2 === 0 ? "#ffffff" : "#f8fafc";
				const po_links = (r.po_reference || "")
					.split(",")
					.map((p) => p.trim())
					.filter(Boolean)
					.map((p) => frappe.utils.get_form_link("Vendor Purchase Order", p, true, esc(p)))
					.join(", ");
				body += `<tr style="background:${bg};">
					<td style="${td} white-space:nowrap;">${esc(frappe.datetime.str_to_user(r.payment_date))}</td>
					<td style="${td}">${frappe.utils.get_form_link("Payment Entry", r.voucher_reference, true, esc(r.voucher_reference))}</td>
					<td style="${td}">${esc(r.bank_reference) || "—"}</td>
					<td style="${td}">${po_links || "—"}${r.is_current_po ? ` <span style="font-size:10px; color:#1d4ed8; font-weight:600;">(${__("this PO")})</span>` : ""}</td>
					<td style="${td}">${esc(r.company)}</td>
					<td style="${td} ${num}">${format_currency(r.gross_amount, r.currency)}</td>
					<td style="${td} ${num} color:#b45309;">${format_currency(r.deduction_amount, r.currency)}</td>
					<td style="${td} ${num} font-weight:600; color:#15803d;">${format_currency(r.net_paid_amount, r.currency)}</td>
				</tr>`;
			});
		}

		let foot = "";
		totals.forEach((t) => {
			foot += `<tr style="background:#f1f5f9; font-weight:700;">
				<td colspan="5" style="${td} text-align:right;">
					${__("Total Paid in {0}", [esc(data.financial_year_label)])} (${esc(t.currency)}, ${t.count} ${t.count === 1 ? __("payment") : __("payments")})
				</td>
				<td style="${td} ${num}">${format_currency(t.gross_amount, t.currency)}</td>
				<td style="${td} ${num} color:#b45309;">${format_currency(t.deduction_amount, t.currency)}</td>
				<td style="${td} ${num} color:#15803d;">${format_currency(t.cumulative_fy_total, t.currency)}</td>
			</tr>`;
		});

		return $(`
			<div id="${CARD_ID}" style="margin:12px 0 4px 0;">
				<div style="display:flex; justify-content:space-between; align-items:center; padding:8px 12px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px 6px 0 0; border-bottom:none;">
					<span style="font-weight:600; font-size:12px; color:#1e293b;">
						${__("Earlier Vendor Payments (Current Financial Year)")} — ${esc(data.financial_year_label)}
					</span>
					<span style="font-size:11px; color:#64748b;">
						${esc(frappe.datetime.str_to_user(data.from_date))} – ${esc(frappe.datetime.str_to_user(data.to_date))}
					</span>
				</div>
				<div class="table-responsive" style="border:1px solid #cbd5e1; border-radius:0 0 6px 6px; overflow:hidden;">
					<table class="table table-bordered table-condensed" style="margin:0; background:#fff; font-size:12px; color:#1e293b; width:100%; border-collapse:collapse;">
						<thead>
							<tr style="background:#1e3a5f; color:#ffffff; font-weight:600;">
								<th style="${th}">${__("Payment Date")}</th>
								<th style="${th}">${__("Voucher")}</th>
								<th style="${th}">${__("Bank Ref")}</th>
								<th style="${th}">${__("Purchase Order")}</th>
								<th style="${th}">${__("Company")}</th>
								<th style="${th} text-align:right;">${__("Gross Amount")}</th>
								<th style="${th} text-align:right;">${__("TDS / Deductions")}</th>
								<th style="${th} text-align:right;">${__("Net Paid")}</th>
							</tr>
						</thead>
						<tbody>${body}</tbody>
						${foot ? `<tfoot>${foot}</tfoot>` : ""}
					</table>
				</div>
			</div>
		`);
	}

	function render(frm) {
		if (!should_show(frm)) {
			remove_card(frm);
			return;
		}
		const sec = get_section(frm);
		if (!sec) return;

		const vendor = frm.doc.vendor;
		const po_name = frm.doc.name;
		frappe.call({
			method: "sarveksha_erp.payment_tracking.vendor_fy_payment_history.get_vendor_fy_payment_history",
			args: { vendor: vendor, po_name: po_name },
			callback: function (r) {
				// Form may have moved on to another document while the call was in flight.
				if (!r || !r.message || frm.doc.name !== po_name || frm.doc.vendor !== vendor) return;
				remove_card(frm);
				$(sec.wrapper).removeClass("hide-control hide").show();
				sec.body.removeClass("hide").show();
				sec.body.append(build_card(r.message));
			},
		});
	}

	function bind_realtime_once() {
		if (frappe.__sarveksha_vendor_fy_history_bound) return;
		frappe.__sarveksha_vendor_fy_history_bound = true;
		frappe.realtime.on(REALTIME_EVENT, (data) => {
			const frm = window.cur_frm;
			if (!frm || frm.doctype !== "Vendor Purchase Order" || !data) return;
			if (frm.doc && frm.doc.vendor === data.vendor) {
				safe_render(frm);
			}
		});
	}

	function safe_render(frm) {
		try {
			render(frm);
		} catch (e) {
			console.error("vendor FY payment history:", e);
		}
	}

	// Render on Frappe's global "form-refresh" event instead of a form "refresh" handler:
	// form handlers run in one serial chain, so an error in another refresh handler for this
	// doctype would stop this card from ever rendering.
	if (!frappe.__sarveksha_vendor_fy_history_form_bound) {
		frappe.__sarveksha_vendor_fy_history_form_bound = true;
		$(document).on("form-refresh", function (e, frm) {
			if (frm && frm.doctype === "Vendor Purchase Order") {
				safe_render(frm);
			}
		});
	}
	bind_realtime_once();

	frappe.ui.form.on("Vendor Purchase Order", {
		vendor: function (frm) {
			remove_card(frm);
		},
	});
})();
