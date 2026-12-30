frappe.pages["vendor-payment-history"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Vendor Payment History (Financial Year)"),
		single_column: true,
	});

	// Published by vendor_fy_payment_history.py when a vendor's Payment Entry is submitted / cancelled.
	const REALTIME_EVENT = "sarveksha_vendor_fy_payment_history";

	const $main = $(page.main);
	$main.html(`
		<div class="vph-container" style="padding: 20px 24px 28px;">
			<div class="vph-filters" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:16px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:16px 20px; margin-bottom:20px;">
				<div class="vph-vendor-field"></div>
				<div class="vph-company-field"></div>
				<div class="vph-date-field"></div>
			</div>
			<div class="vph-identity" style="margin-bottom:12px;"></div>
			<div class="vph-kpis" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap:16px; margin-bottom:20px;"></div>
			<div class="vph-tds" style="margin-bottom:20px;"></div>
			<div class="vph-po-wrap" style="margin-bottom:20px;"></div>
			<div class="vph-table-wrap"></div>
		</div>
	`);

	const vendor_ctrl = frappe.ui.form.make_control({
		parent: $main.find(".vph-vendor-field"),
		df: {
			fieldtype: "Link",
			fieldname: "vendor",
			options: "Supplier",
			label: __("Vendor / Supplier"),
			placeholder: __("Select a Vendor..."),
			change: () => load_history(),
		},
		render_input: true,
	});

	const company_ctrl = frappe.ui.form.make_control({
		parent: $main.find(".vph-company-field"),
		df: {
			fieldtype: "Link",
			fieldname: "company",
			options: "Company",
			label: __("Filter by Company (Optional)"),
			placeholder: __("All Companies"),
			change: () => render_current_data(),
		},
		render_input: true,
	});

	const date_ctrl = frappe.ui.form.make_control({
		parent: $main.find(".vph-date-field"),
		df: {
			fieldtype: "Date",
			fieldname: "reference_date",
			label: __("Financial Year Reference Date"),
			default: frappe.datetime.get_today(),
			change: () => load_history(),
		},
		render_input: true,
	});
	date_ctrl.set_value(frappe.datetime.get_today());

	page.set_primary_action(__("Refresh"), () => load_history(), "refresh");
	page.set_secondary_action(__("Vendor PO Payment Report"), () => {
		frappe.set_route("query-report", "Vendor PO Payment Report", {
			vendor: vendor_ctrl.get_value() || undefined,
			company: company_ctrl.get_value() || undefined,
		});
	});

	let last_payload = null;

	const esc = (val) => frappe.utils.escape_html(val == null ? "" : String(val));
	const money = (val, cur) => format_currency(flt(val), cur || "INR");
	const th = (label, right) =>
		`<th style="padding:8px 10px; white-space:nowrap;${right ? " text-align:right;" : ""}">${label}</th>`;
	const td = (html, style) => `<td style="padding:8px 10px;${style || ""}">${html}</td>`;
	const num = (val, cur, color) =>
		td(money(val, cur), ` text-align:right; white-space:nowrap;${color ? ` color:${color}; font-weight:600;` : ""}`);
	const kpi = (label, value, color, note) => `
		<div style="background:#fff; border:1px solid #e2e8f0; border-left:4px solid ${color}; border-radius:8px; padding:12px 14px;">
			<div style="font-size:11px; text-transform:uppercase; color:#64748b; font-weight:700;">${label}</div>
			<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:4px;">${value}</div>
			${note ? `<div style="font-size:11px; color:#64748b; margin-top:2px;">${note}</div>` : ""}
		</div>`;
	const card = (title, right, body) => `
		<div style="background:#fff; border:1px solid #cbd5e1; border-radius:8px; overflow:hidden; box-shadow:0 1px 2px rgba(0,0,0,0.04);">
			<div style="display:flex; justify-content:space-between; align-items:center; gap:12px; padding:10px 14px; background:#f8fafc; border-bottom:1px solid #e2e8f0;">
				<div style="font-size:13px; font-weight:700; color:#0f172a;">${title}</div>
				<div style="font-size:12px; color:#64748b; font-weight:600;">${right || ""}</div>
			</div>
			<div style="overflow-x:auto;">${body}</div>
		</div>`;
	const po_link = (p) => `<a href="/app/vendor-purchase-order/${encodeURIComponent(p)}">${esc(p)}</a>`;

	function load_history() {
		const vendor = vendor_ctrl.get_value();
		const ref_date = date_ctrl.get_value() || frappe.datetime.get_today();
		if (!vendor) {
			last_payload = null;
			$main.find(".vph-identity, .vph-kpis, .vph-tds, .vph-po-wrap").empty();
			$main.find(".vph-table-wrap").html(`
				<div style="text-align:center; padding:40px 20px; background:#fff; border:1px dashed #cbd5e1; border-radius:8px; color:#64748b;">
					<div style="font-size:15px; font-weight:600; color:#334155; margin-bottom:4px;">${__("Select a Vendor to View Financial Year Payment History")}</div>
					<div style="font-size:12.5px;">${__("Shows the vendor's Purchase Orders and every completed payment in the Financial Year (April 1 to March 31): base vs gross values, advances, TDS and deductions, instalments, due dates, paid amount and remaining balance.")}</div>
				</div>
			`);
			return;
		}

		frappe.call({
			method: "sarveksha_erp.payment_tracking.vendor_fy_payment_history.get_vendor_fy_payment_history",
			args: { vendor: vendor, as_of: ref_date },
			freeze: true,
			freeze_message: __("Loading Vendor Payment History..."),
			callback: function (r) {
				last_payload = r.message || null;
				render_current_data();
			},
		});
	}

	function render_identity(p) {
		const linked = (p.linked_suppliers || []).filter((s) => s !== p.vendor);
		const parts = [
			p.pan
				? `${__("PAN")}: <b>${esc(p.pan)}</b>`
				: `<span style="color:#b45309; font-weight:600;">${__("No PAN on this vendor: enter PAN or GSTIN on the Supplier so TDS can be tracked.")}</span>`,
		];
		if (linked.length) {
			parts.push(
				__("Includes other Supplier records with the same PAN/GSTIN: {0}", [
					linked.map((s) => `<a href="/app/supplier/${encodeURIComponent(s)}">${esc(s)}</a>`).join(", "),
				])
			);
		}
		$main.find(".vph-identity").html(`<div style="font-size:12.5px; color:#334155;">${parts.join(" &nbsp;·&nbsp; ")}</div>`);
	}

	function render_tds(p, po_rows) {
		const t = p.tds_position || {};
		const $tds = $main.find(".vph-tds").empty();
		if (!t.applicable) {
			$tds.html(`<div style="font-size:12.5px; color:#64748b;">${__("TDS is not applicable for this vendor (Supplier → TDS Applicable is off).")}</div>`);
			return;
		}
		const cur = (po_rows[0] && po_rows[0].currency) || "INR";
		const threshold = flt(t.threshold);
		const used_pct = threshold > 0 ? Math.min((flt(t.fy_base_total) / threshold) * 100, 100) : 100;
		const bar_color = t.threshold_exhausted || threshold <= 0 ? "#dc2626" : "#2563eb";
		$tds.html(
			card(
				__("TDS Threshold Position — {0}", [esc(p.financial_year_label || "")]),
				`${__("Rate")}: ${flt(t.rate)}% · ${__("Threshold")}: ${threshold > 0 ? money(threshold, cur) : __("None (all base is taxable)")}`,
				`<div style="padding:12px 14px; font-size:12.5px;">
					<div style="height:10px; background:#e2e8f0; border-radius:6px; overflow:hidden; margin-bottom:10px;">
						<div style="height:100%; width:${used_pct}%; background:${bar_color};"></div>
					</div>
					<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(170px, 1fr)); gap:10px;">
						<div>${__("FY base value (pre-GST, approved POs)")}<br><b>${money(t.fy_base_total, cur)}</b></div>
						<div>${__("Threshold remaining")}<br><b>${money(t.threshold_remaining, cur)}</b>${t.threshold_exhausted ? ` <span style="color:#dc2626;">(${__("exhausted")})</span>` : ""}</div>
						<div>${__("Taxable base above threshold")}<br><b>${money(t.taxable_base_total, cur)}</b></div>
						<div>${__("TDS due (FY)")}<br><b style="color:#b45309;">${money(t.tds_due_total, cur)}</b></div>
						<div>${__("TDS withheld so far")}<br><b style="color:#b45309;">${money(t.tds_deducted_total, cur)}</b></div>
					</div>
				</div>`
			)
		);
	}

	function render_pos(p, po_rows) {
		const $wrap = $main.find(".vph-po-wrap").empty();
		const body_rows = po_rows.length
			? po_rows
					.map((r) => {
						const sched = (r.schedule || [])
							.map((s) => `${esc(s.term)}: ${money(s.amount, r.currency)}${s.due_date ? ` (${__("due")} ${esc(s.due_date)})` : ""}`)
							.join("<br>");
						return `<tr${r.is_current_po ? ' style="background:#eff6ff;"' : ""}>
							${td(`${po_link(r.po_name)}<div style="font-size:11px; color:#64748b;">${esc(r.ref_number !== r.po_name ? r.ref_number : "")}</div>`)}
							${td(esc(r.po_date), " white-space:nowrap;")}
							${td(`${esc(r.workflow_state)}<div style="font-size:11px; color:#64748b;">${esc(r.payment_status)}</div>`)}
							${num(r.base_value, r.currency)}
							${num(r.gst_amount, r.currency)}
							${num(r.gross_value, r.currency)}
							${num(r.advance_amount, r.currency)}
							${td(`${money(r.tds_due, r.currency)}${flt(r.tds_due) > 0 ? `<div style="font-size:11px; color:#64748b;">${flt(r.tds_rate)}% ${__("on")} ${money(r.tds_taxable_base, r.currency)}</div>` : ""}`, " text-align:right; white-space:nowrap; color:#b45309;")}
							${num(r.tds_deducted, r.currency, "#b45309")}
							${num(r.other_deductions, r.currency)}
							${td(`${money(r.gross_paid, r.currency)}${flt(r.pending_approval) > 0 ? `<div style="font-size:11px; color:#d97706;">+ ${money(r.pending_approval, r.currency)} ${__("pending approval")}</div>` : ""}`, " text-align:right; white-space:nowrap; font-weight:600;")}
							${num(r.net_paid, r.currency, "#059669")}
							${num(r.balance, r.currency, flt(r.balance) > 0 ? "#dc2626" : "#059669")}
							${td(`${r.instalments_planned ? __("{0} paid · {1} scheduled", [r.instalments_paid, r.instalments_planned]) : __("{0} paid", [r.instalments_paid])}${r.last_payment_date ? `<div style="font-size:11px; color:#64748b;">${__("last")} ${esc(r.last_payment_date)}</div>` : ""}`, " white-space:nowrap;")}
							${td(`${r.next_due_date ? `<b>${esc(r.next_due_date)}</b>` : "—"}${sched ? `<div style="font-size:11px; color:#64748b; margin-top:2px;">${sched}</div>` : ""}`, " min-width:180px;")}
						</tr>`;
					})
					.join("")
			: `<tr><td colspan="15" style="text-align:center; padding:24px; color:#64748b;">${__("No Purchase Orders for this vendor in {0}.", [esc(p.financial_year_label || "")])}</td></tr>`;

		const totals = {};
		po_rows.forEach((r) => {
			const t = (totals[r.currency] = totals[r.currency] || { count: 0 });
			t.count += 1;
			["base_value", "gst_amount", "gross_value", "advance_amount", "tds_due", "tds_deducted", "other_deductions", "gross_paid", "net_paid", "balance"].forEach(
				(k) => (t[k] = flt(t[k]) + flt(r[k]))
			);
		});
		const foot = Object.entries(totals)
			.map(
				([cur, t]) => `<tr style="background:#f8fafc; font-weight:700;">
					${td(__("Total ({0}, {1} POs)", [esc(cur), t.count]), "")}<td></td><td></td>
					${num(t.base_value, cur)}${num(t.gst_amount, cur)}${num(t.gross_value, cur)}${num(t.advance_amount, cur)}
					${num(t.tds_due, cur, "#b45309")}${num(t.tds_deducted, cur, "#b45309")}${num(t.other_deductions, cur)}
					${num(t.gross_paid, cur)}${num(t.net_paid, cur, "#059669")}${num(t.balance, cur, "#dc2626")}<td></td><td></td>
				</tr>`
			)
			.join("");

		$wrap.html(
			card(
				__("Purchase Orders — {0}", [esc(p.financial_year_label || "")]),
				__("Base = taxable value before GST · Settled = paid + deductions"),
				`<table class="table table-bordered" style="margin:0; font-size:12.5px;">
					<thead><tr style="background:#14365d; color:#fff;">
						${th(__("Purchase Order"))}${th(__("PO Date"))}${th(__("Status"))}
						${th(__("Base Value"), 1)}${th(__("GST"), 1)}${th(__("Gross Value"), 1)}${th(__("Advance"), 1)}
						${th(__("TDS Due"), 1)}${th(__("TDS Withheld"), 1)}${th(__("Other Deductions"), 1)}
						${th(__("Settled"), 1)}${th(__("Paid to Vendor"), 1)}${th(__("Balance"), 1)}
						${th(__("Instalments"))}${th(__("Due Dates"))}
					</tr></thead>
					<tbody>${body_rows}</tbody>
					${foot ? `<tfoot>${foot}</tfoot>` : ""}
				</table>`
			)
		);
	}

	function render_payments(p, rows) {
		const by_currency = {};
		rows.forEach((row) => {
			const cur = row.currency || "INR";
			const c = (by_currency[cur] = by_currency[cur] || { currency: cur, gross: 0, tds: 0, other: 0, net: 0, count: 0 });
			c.gross += flt(row.gross_amount);
			c.tds += flt(row.tds_amount);
			c.other += flt(row.other_deduction_amount ?? flt(row.deduction_amount) - flt(row.tds_amount));
			c.net += flt(row.net_paid_amount);
			c.count += 1;
		});
		const cur_list = Object.values(by_currency);

		const $kpis = $main.find(".vph-kpis").empty();
		cur_list.forEach((c) => {
			$kpis.append(
				kpi(__("Gross Settled ({0})", [esc(c.currency)]), money(c.gross, c.currency), "#14365d", __("{0} completed payment(s)", [c.count])) +
					kpi(__("TDS Withheld ({0})", [esc(c.currency)]), money(c.tds, c.currency), "#d97706") +
					kpi(__("Other Deductions ({0})", [esc(c.currency)]), money(c.other, c.currency), "#94a3b8") +
					kpi(__("Net Paid to Vendor ({0})", [esc(c.currency)]), money(c.net, c.currency), "#059669")
			);
		});

		const body = rows.length
			? rows
					.map((r) => {
						const po_ref = r.po_reference || "";
						const po_links = po_ref ? po_ref.split(",").map((x) => x.trim()).filter(Boolean).map(po_link).join(", ") : "—";
						const voucher = r.voucher_reference || "";
						return `<tr${r.is_current_po ? ' style="background:#eff6ff;"' : ""}>
							${td(esc(r.payment_date), " white-space:nowrap;")}
							${td(voucher ? `<a href="/app/payment-entry/${encodeURIComponent(voucher)}">${esc(voucher)}</a>` : "—")}
							${td(`${esc(r.bank_reference || "—")}${r.mode_of_payment ? `<div style="font-size:11px; color:#64748b;">${esc(r.mode_of_payment)}</div>` : ""}`)}
							${td(po_links)}
							${td(esc(r.company || "—"))}
							${num(r.gross_amount, r.currency)}
							${num(r.tds_amount, r.currency, "#b45309")}
							${num(r.other_deduction_amount, r.currency)}
							${num(r.net_paid_amount, r.currency, "#059669")}
						</tr>`;
					})
					.join("")
			: `<tr><td colspan="9" style="text-align:center; padding:24px; color:#64748b;">${__("No completed payments found for this vendor in {0}.", [esc(p.financial_year_label || "")])}</td></tr>`;

		const foot = cur_list
			.map(
				(c) => `<tr style="background:#f8fafc; font-weight:700;">
					<td colspan="5" style="padding:8px 10px; text-align:right;">${__("Total Paid in {0} ({1}, {2} payments)", [esc(p.financial_year_label || ""), esc(c.currency), c.count])}</td>
					${num(c.gross, c.currency)}${num(c.tds, c.currency, "#b45309")}${num(c.other, c.currency)}${num(c.net, c.currency, "#059669")}
				</tr>`
			)
			.join("");

		$main.find(".vph-table-wrap").html(
			card(
				__("Completed Payments — {0}", [esc(p.financial_year_label || "")]),
				`${esc(p.from_date || "")} &ndash; ${esc(p.to_date || "")}`,
				`<table class="table table-bordered" style="margin:0; font-size:12.5px;">
					<thead><tr style="background:#14365d; color:#fff;">
						${th(__("Payment Date"))}${th(__("Voucher"))}${th(__("Bank Ref / Mode"))}${th(__("Purchase Order"))}${th(__("Company"))}
						${th(__("Gross Settled"), 1)}${th(__("TDS"), 1)}${th(__("Other Deductions"), 1)}${th(__("Net Paid"), 1)}
					</tr></thead>
					<tbody>${body}</tbody>
					${foot ? `<tfoot>${foot}</tfoot>` : ""}
				</table>`
			)
		);
	}

	function render_current_data() {
		$main.find(".vph-identity, .vph-kpis, .vph-tds, .vph-po-wrap, .vph-table-wrap").empty();
		if (!last_payload) return;
		const p = last_payload;
		const company = company_ctrl.get_value();
		const keep = (row) => !company || row.company === company;
		const po_rows = (p.purchase_orders || []).filter(keep);
		const pay_rows = (p.rows || []).filter(keep);

		render_identity(p);
		render_payments(p, pay_rows);
		render_tds(p, po_rows);
		render_pos(p, po_rows);
	}

	// Preload vendor if passed via route options
	const route_opts = frappe.route_options || {};
	if (route_opts.vendor) {
		vendor_ctrl.set_value(route_opts.vendor);
		frappe.route_options = null;
	} else {
		load_history();
	}

	wrapper.vph_apply_route_vendor = function () {
		const opts = frappe.route_options || {};
		if (opts.vendor && opts.vendor !== vendor_ctrl.get_value()) {
			frappe.route_options = null;
			vendor_ctrl.set_value(opts.vendor);
		}
	};

	frappe.realtime.on(REALTIME_EVENT, function (data) {
		const vendor = vendor_ctrl.get_value();
		if (data && vendor && last_payload && (last_payload.linked_suppliers || [vendor]).includes(data.vendor)) {
			load_history();
		}
	});
};

frappe.pages["vendor-payment-history"].on_page_show = function (wrapper) {
	if (wrapper.vph_apply_route_vendor) wrapper.vph_apply_route_vendor();
};
