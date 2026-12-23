frappe.pages["vendor-payment-history"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Vendor Payment History (Current FY)"),
		single_column: true,
	});

	const $main = $(page.main);
	$main.html(`
		<div class="vph-container" style="padding: 20px 24px 28px;">
			<div class="vph-filters" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:16px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:16px 20px; margin-bottom:20px;">
				<div class="vph-vendor-field"></div>
				<div class="vph-company-field"></div>
				<div class="vph-date-field"></div>
			</div>
			<div class="vph-kpis" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap:16px; margin-bottom:20px;"></div>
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

	let last_payload = null;

	function esc(val) {
		return frappe.utils.escape_html(val == null ? "" : String(val));
	}

	function money(val, cur) {
		return format_currency(flt(val), cur || "USD");
	}

	function load_history() {
		const vendor = vendor_ctrl.get_value();
		const ref_date = date_ctrl.get_value() || frappe.datetime.get_today();
		if (!vendor) {
			last_payload = null;
			$main.find(".vph-kpis").empty();
			$main.find(".vph-table-wrap").html(`
				<div style="text-align:center; padding:40px 20px; background:#fff; border:1px dashed #cbd5e1; border-radius:8px; color:#64748b;">
					<div style="font-size:15px; font-weight:600; color:#334155; margin-bottom:4px;">${__("Select a Vendor to View Financial Year Payment History")}</div>
					<div style="font-size:12.5px;">${__("Displays all completed payments across all Purchase Orders in the active Financial Year (April 1 to March 31) with cumulative payouts.")}</div>
				</div>
			`);
			return;
		}

		frappe.call({
			method: "sarveksha_erp.payment_tracking.vendor_fy_payment_history.get_vendor_fy_payment_history",
			args: {
				vendor: vendor,
				reference_date: ref_date,
			},
			freeze: true,
			freeze_message: __("Loading Vendor Payment History..."),
			callback: function (r) {
				last_payload = r.message || null;
				render_current_data();
			},
		});
	}

	function render_current_data() {
		const $kpis = $main.find(".vph-kpis").empty();
		const $wrap = $main.find(".vph-table-wrap").empty();
		if (!last_payload) return;

		const company_filter = company_ctrl.get_value();
		const all_rows = last_payload.rows || [];
		const rows = company_filter
			? all_rows.filter((row) => row.company === company_filter)
			: all_rows;

		// Aggregate totals per currency from filtered rows
		const by_currency = {};
		rows.forEach((row) => {
			const cur = row.currency || "USD";
			if (!by_currency[cur]) {
				by_currency[cur] = { currency: cur, gross: 0, tds: 0, net: 0, count: 0 };
			}
			by_currency[cur].gross += flt(row.gross_amount);
			by_currency[cur].tds += flt(row.deduction_amount ?? row.tds_amount);
			by_currency[cur].net += flt(row.net_paid_amount);
			by_currency[cur].count += 1;
		});

		const cur_list = Object.values(by_currency);
		if (cur_list.length) {
			cur_list.forEach((c) => {
				$kpis.append(`
					<div style="background:#fff; border:1px solid #e2e8f0; border-left:4px solid #14365d; border-radius:8px; padding:12px 14px;">
						<div style="font-size:11px; text-transform:uppercase; color:#64748b; font-weight:700;">${__("Gross Paid ({0})", [esc(c.currency)])}</div>
						<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:4px;">${money(c.gross, c.currency)}</div>
						<div style="font-size:11px; color:#64748b; margin-top:2px;">${__("{0} completed payment(s)", [c.count])}</div>
					</div>
					<div style="background:#fff; border:1px solid #e2e8f0; border-left:4px solid #d97706; border-radius:8px; padding:12px 14px;">
						<div style="font-size:11px; text-transform:uppercase; color:#64748b; font-weight:700;">${__("TDS / Deductions ({0})", [esc(c.currency)])}</div>
						<div style="font-size:18px; font-weight:700; color:#b45309; margin-top:4px;">${money(c.tds, c.currency)}</div>
					</div>
					<div style="background:#fff; border:1px solid #e2e8f0; border-left:4px solid #059669; border-radius:8px; padding:12px 14px;">
						<div style="font-size:11px; text-transform:uppercase; color:#64748b; font-weight:700;">${__("Net Cumulative Payout ({0})", [esc(c.currency)])}</div>
						<div style="font-size:18px; font-weight:700; color:#047857; margin-top:4px;">${money(c.net, c.currency)}</div>
					</div>
				`);
			});
		}

		const fy_label = last_payload.financial_year_label || last_payload.fy_label || "";
		const fy_from = last_payload.from_date || last_payload.fy_from || "";
		const fy_to = last_payload.to_date || last_payload.fy_to || "";
		const header_html = `
			<div style="background:#fff; border:1px solid #cbd5e1; border-radius:8px; overflow:hidden; box-shadow:0 1px 2px rgba(0,0,0,0.04);">
				<div style="display:flex; justify-content:space-between; align-items:center; padding:10px 14px; background:#f8fafc; border-bottom:1px solid #e2e8f0;">
					<div style="font-size:13px; font-weight:700; color:#0f172a;">
						${__("Earlier Vendor Payments (Current Financial Year) — {0}", [esc(fy_label)])}
					</div>
					<div style="font-size:12px; color:#64748b; font-weight:600;">
						${esc(fy_from)} &ndash; ${esc(fy_to)}
					</div>
				</div>
				<div style="overflow-x:auto;">
					<table class="table table-bordered" style="margin:0; font-size:12.5px;">
						<thead>
							<tr style="background:#14365d; color:#fff;">
								<th style="padding:8px 10px;">${__("Payment Date")}</th>
								<th style="padding:8px 10px;">${__("Voucher")}</th>
								<th style="padding:8px 10px;">${__("Bank Ref")}</th>
								<th style="padding:8px 10px;">${__("Purchase Order")}</th>
								<th style="padding:8px 10px;">${__("Company")}</th>
								<th style="padding:8px 10px; text-align:right;">${__("Gross Amount")}</th>
								<th style="padding:8px 10px; text-align:right;">${__("TDS / Deductions")}</th>
								<th style="padding:8px 10px; text-align:right;">${__("Net Paid")}</th>
							</tr>
						</thead>
						<tbody>
							${
								rows.length
									? rows
											.map((r) => {
												const voucher = r.voucher_reference || r.payment_entry || "";
												const bank_ref = r.bank_reference || r.reference_no || "";
												const po_ref = r.po_reference || r.po_ref || r.po_name || "";
												const po_links = po_ref
													? po_ref
															.split(",")
															.map((p) => p.trim())
															.filter(Boolean)
															.map((p) => `<a href="/app/vendor-purchase-order/${encodeURIComponent(p)}">${esc(p)}</a>`)
															.join(", ")
													: "—";
												const tds_amt = flt(r.deduction_amount ?? r.tds_amount);
												return `
								<tr>
									<td style="padding:8px 10px; white-space:nowrap;">${esc(r.payment_date)}</td>
									<td style="padding:8px 10px;">${voucher ? `<a href="/app/payment-entry/${encodeURIComponent(voucher)}">${esc(voucher)}</a>` : "—"}</td>
									<td style="padding:8px 10px;">${esc(bank_ref || "—")}</td>
									<td style="padding:8px 10px;">${po_links}</td>
									<td style="padding:8px 10px;">${esc(r.company || "—")}</td>
									<td style="padding:8px 10px; text-align:right; font-weight:600;">${money(r.gross_amount, r.currency)}</td>
									<td style="padding:8px 10px; text-align:right; color:#b45309; font-weight:600;">${money(tds_amt, r.currency)}</td>
									<td style="padding:8px 10px; text-align:right; color:#059669; font-weight:700;">${money(r.net_paid_amount, r.currency)}</td>
								</tr>
							`;
											})
											.join("")
									: `<tr><td colspan="8" style="text-align:center; padding:24px; color:#64748b;">${__("No completed payments found for this vendor in {0}.", [esc(fy_label)])}</td></tr>`
							}
						</tbody>
						${
							cur_list.length
								? `<tfoot>
								${cur_list
									.map(
										(c) => `
									<tr style="background:#f8fafc; font-weight:700;">
										<td colspan="5" style="padding:8px 10px; text-align:right;">
											${__("Total Paid in {0} ({1}, {2} payments)", [esc(fy_label), esc(c.currency), c.count])}
										</td>
										<td style="padding:8px 10px; text-align:right;">${money(c.gross, c.currency)}</td>
										<td style="padding:8px 10px; text-align:right; color:#b45309;">${money(c.tds, c.currency)}</td>
										<td style="padding:8px 10px; text-align:right; color:#059669;">${money(c.net, c.currency)}</td>
									</tr>
								`
									)
									.join("")}
							</tfoot>`
								: ""
						}
					</table>
				</div>
			</div>
		`;
		$wrap.html(header_html);
	}

	// Preload vendor if passed via query/route options
	const route_opts = frappe.route_options || {};
	if (route_opts.vendor) {
		vendor_ctrl.set_value(route_opts.vendor);
		frappe.route_options = null;
	} else {
		load_history();
	}

	frappe.realtime.on("vendor_fy_payment_history_updated", function (data) {
		if (data && data.vendor && data.vendor === vendor_ctrl.get_value()) {
			load_history();
		}
	});
};