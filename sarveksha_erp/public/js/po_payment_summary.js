// Copyright (c) 2026, Sarveksha and contributors
// For license information, please see license.txt

// Part 3 / Member 1 — Finance Clerk Payment Summary & Installment Breakup on Approved
// Vendor Purchase Orders: Grand Total, agreed advance / milestone %, amount to be paid now,
// live remaining balance preview and the written Payment Summary / Remarks.
// Server logic: sarveksha_erp/payment_tracking/po_payment_summary.py

(function () {
	const API = "sarveksha_erp.payment_tracking.po_payment_summary";
	const VIEW_ROLES = ["Accounts Clerk", "Accounts Manager", "Accounts User", "System Manager"];
	// Pavitra's FY history publishes this on Payment Entry submit / cancel for the vendor.
	const PAYMENT_REALTIME_EVENT = "sarveksha_vendor_fy_payment_history";
	const BUTTON_LABEL = __("Payment Summary");

	function is_finance_user() {
		if (frappe.session.user === "Administrator") return true;
		return (frappe.user_roles || []).some((r) => VIEW_ROLES.includes(r));
	}

	function should_show(frm) {
		const d = frm.doc;
		return d && !d.__islocal && d.docstatus === 1 && d.workflow_state === "Approved" && is_finance_user();
	}

	function esc(v) {
		return frappe.utils.escape_html(v == null ? "" : String(v));
	}

	function round2(v) {
		return Math.round((flt(v) + Number.EPSILON) * 100) / 100;
	}

	// Mirrors calculate_installment() in po_payment_summary.py for the live dialog preview.
	function calculate(grand_total, percent, already_paid) {
		const unpaid = Math.max(round2(grand_total - already_paid), 0);
		const now = Math.min(round2((flt(grand_total) * flt(percent)) / 100), unpaid);
		return {
			balance_before_installment: unpaid,
			amount_to_pay_now: round2(now),
			remaining_balance_preview: Math.max(round2(unpaid - now), 0),
		};
	}

	function get_wrapper(frm) {
		const f = frm.fields_dict && frm.fields_dict.payment_summary_html;
		return f && f.$wrapper ? f.$wrapper : null;
	}

	function source_label(s) {
		const map = {
			"Payment Schedule": __("from Payment Schedule"),
			"Advance %": __("from PO Advance %"),
			"Remaining Balance": __("full remaining balance"),
			"Saved by Finance": __("set by Finance"),
		};
		return map[s.percent_source] || "";
	}

	function build_card(s) {
		const cur = s.currency;
		const money = (v) => format_currency(v, cur);
		const tile = (label, value, color, sub) => `
			<div style="flex:1 1 150px; min-width:140px; padding:10px 12px; border:1px solid #e2e8f0; border-radius:6px; background:#fff;">
				<div style="font-size:11px; color:#64748b; text-transform:uppercase; letter-spacing:.03em;">${label}</div>
				<div style="font-size:17px; font-weight:700; color:${color}; margin-top:2px; white-space:nowrap;">${value}</div>
				${sub ? `<div style="font-size:11px; color:#64748b; margin-top:2px;">${sub}</div>` : ""}
			</div>`;

		const pct = `${flt(s.advance_or_milestone_percent, 2)}%`;
		const pct_sub = [source_label(s), s.milestone ? esc(s.milestone) : ""].filter(Boolean).join(" · ");
		const in_process = flt(s.in_process_amount)
			? `<div style="font-size:11px; color:#b45309; margin-top:6px;">${__("Draft payments in process: {0}", [money(s.in_process_amount)])}</div>`
			: "";

		let remarks;
		if (s.payment_summary_remarks) {
			const stale = !s.saved_summary_is_current
				? `<div style="font-size:11px; color:#b45309; margin-top:4px;">${__("A payment was recorded after these remarks were saved; update the summary for the next installment.")}</div>`
				: "";
			remarks = `
				<div style="white-space:pre-wrap; color:#1e293b;">${esc(s.payment_summary_remarks)}</div>
				<div style="font-size:11px; color:#64748b; margin-top:4px;">
					${__("Saved by {0} on {1}", [esc(s.payment_summary_updated_by), esc(frappe.datetime.str_to_user(s.payment_summary_updated_on))])}
				</div>${stale}`;
		} else {
			remarks = `<div style="color:#94a3b8;">${__("No payment summary recorded yet.")}</div>`;
		}

		return `
			<div class="po-payment-summary-card" style="margin:4px 0 8px 0;">
				<div style="display:flex; flex-wrap:wrap; gap:8px;">
					${tile(__("Grand Total"), money(s.grand_total), "#1e293b")}
					${tile(__("Advance / Milestone %"), pct, "#1d4ed8", pct_sub)}
					${tile(__("Amount to Be Paid Now"), money(s.amount_to_pay_now), "#15803d")}
					${tile(__("Already Paid"), money(s.already_paid), "#475569", __("incl. deductions / TDS"))}
					${tile(__("Remaining Balance After This Installment"), money(s.remaining_balance_preview), "#b91c1c")}
				</div>
				${in_process}
				<div style="margin-top:8px; padding:10px 12px; border:1px solid #e2e8f0; border-radius:6px; background:#f8fafc; font-size:12px;">
					<div style="font-weight:600; color:#334155; margin-bottom:4px;">${__("Payment Summary / Remarks")}</div>
					${remarks}
				</div>
			</div>`;
	}

	function render(frm) {
		const $w = get_wrapper(frm);
		frm.remove_custom_button(BUTTON_LABEL);
		if (!should_show(frm)) {
			if ($w) $w.empty();
			return;
		}
		if (!$w) return;
		const po_name = frm.doc.name;
		frappe.call({
			method: `${API}.get_po_payment_summary`,
			args: { po_name },
			callback(r) {
				if (!r || !r.message || frm.doc.name !== po_name) return;
				const s = r.message;
				$w.html(build_card(s));
				frm.remove_custom_button(BUTTON_LABEL);
				if (s.can_edit && s.balance_before_installment > 0) {
					frm.add_custom_button(BUTTON_LABEL, () => open_dialog(frm, s));
				}
			},
		});
	}

	function open_dialog(frm, s) {
		const cur = s.currency;
		const d = new frappe.ui.Dialog({
			title: __("Payment Summary & Installment Breakup"),
			fields: [
				{
					fieldtype: "HTML",
					fieldname: "header",
					options: `<div style="font-size:12px; color:#475569; margin-bottom:6px;">
						${__("Grand Total")}: <b>${format_currency(s.grand_total, cur)}</b> &nbsp;·&nbsp;
						${__("Already Paid")}: <b>${format_currency(s.already_paid, cur)}</b> &nbsp;·&nbsp;
						${__("Unpaid")}: <b>${format_currency(s.balance_before_installment, cur)}</b>
					</div>`,
				},
				{
					fieldtype: "Percent",
					fieldname: "percent",
					label: __("Agreed Advance / Milestone %"),
					reqd: 1,
					default: s.advance_or_milestone_percent,
					description: s.milestone ? __("Current milestone: {0}", [esc(s.milestone)]) : "",
					onchange: () => update_preview(),
				},
				{ fieldtype: "HTML", fieldname: "preview" },
				{
					fieldtype: "Small Text",
					fieldname: "remarks",
					label: __("Payment Summary / Remarks"),
					reqd: 1,
					default: s.saved_summary_is_current ? s.payment_summary_remarks : "",
					description: __("Explain this installment, e.g. 50% advance as per PI, balance against delivery."),
				},
			],
			primary_action_label: __("Save"),
			primary_action(values) {
				const pct = flt(values.percent);
				if (pct <= 0 || pct > 100) {
					frappe.msgprint(__("Advance / Milestone % must be greater than 0 and at most 100."));
					return;
				}
				frappe.call({
					method: `${API}.save_po_payment_summary`,
					type: "POST",
					args: { po_name: frm.doc.name, percent: pct, remarks: values.remarks },
					freeze: true,
					callback(r) {
						if (!r || r.exc) return;
						d.hide();
						frappe.show_alert({ message: __("Payment Summary saved"), indicator: "green" });
						frm.reload_doc();
					},
				});
			},
		});

		function update_preview() {
			const $in = d.fields_dict.percent.$input;
			const pct = flt($in && $in.val() !== "" ? $in.val() : d.get_value("percent"));
			const c = calculate(s.grand_total, pct, s.already_paid);
			const warn =
				pct < 0 || pct > 100
					? `<div style="color:#b91c1c; margin-top:4px;">${__("Percentage must be between 0 and 100.")}</div>`
					: (flt(s.grand_total) * pct) / 100 > c.balance_before_installment + 0.005
					? `<div style="color:#b45309; margin-top:4px;">${__("Capped at the unpaid balance.")}</div>`
					: "";
			d.fields_dict.preview.$wrapper.html(`
				<div style="display:flex; gap:8px; margin:2px 0 10px 0;">
					<div style="flex:1; padding:8px 10px; border:1px solid #bbf7d0; background:#f0fdf4; border-radius:6px;">
						<div style="font-size:11px; color:#166534;">${__("Amount to Be Paid Now")}</div>
						<div style="font-size:16px; font-weight:700; color:#15803d;">${format_currency(c.amount_to_pay_now, cur)}</div>
					</div>
					<div style="flex:1; padding:8px 10px; border:1px solid #fecaca; background:#fef2f2; border-radius:6px;">
						<div style="font-size:11px; color:#991b1b;">${__("Remaining Balance After This Installment")}</div>
						<div style="font-size:16px; font-weight:700; color:#b91c1c;">${format_currency(c.remaining_balance_preview, cur)}</div>
					</div>
				</div>${warn}`);
		}

		d.show();
		update_preview();
		// Live preview while typing, not only on blur.
		d.fields_dict.percent.$input && d.fields_dict.percent.$input.on("input", () => update_preview());
	}

	function safe_render(frm) {
		try {
			render(frm);
		} catch (e) {
			console.error("PO payment summary:", e);
		}
	}

	// Global "form-refresh" so an error in another refresh handler cannot stop this card.
	if (!frappe.__sarveksha_po_payment_summary_bound) {
		frappe.__sarveksha_po_payment_summary_bound = true;
		$(document).on("form-refresh", function (e, frm) {
			if (frm && frm.doctype === "Vendor Purchase Order") safe_render(frm);
		});
		frappe.realtime.on(PAYMENT_REALTIME_EVENT, (data) => {
			const frm = window.cur_frm;
			if (frm && frm.doctype === "Vendor Purchase Order" && data && frm.doc.vendor === data.vendor) {
				safe_render(frm);
			}
		});
	}
})();
