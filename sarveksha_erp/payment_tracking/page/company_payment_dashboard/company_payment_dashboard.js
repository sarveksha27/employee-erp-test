// Copyright (c) 2026, Sarveksha and contributors
// For license information, please see license.txt

// Company Payment Dashboard: per paying Sarveksha company, paid / in process / remaining /
// next due date across Approved Vendor Purchase Orders, with a drill-down to the POs and
// vendors behind each company. Finance roles only (Page roles + server-side check).

frappe.pages["company-payment-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Company Payment Dashboard"),
		single_column: true,
	});
	wrapper.company_payment_dashboard = new CompanyPaymentDashboard(page);
};

frappe.pages["company-payment-dashboard"].on_page_show = function (wrapper) {
	if (wrapper.company_payment_dashboard) {
		wrapper.company_payment_dashboard.refresh();
	}
};

const VPD_REALTIME_EVENT = "sarveksha_vendor_fy_payment_history";

const VPD_STATUS_STYLE = {
	Overdue: "background:#fee2e2; color:#991b1b;",
	Due: "background:#fef3c7; color:#92400e;",
	"Not scheduled": "background:#f1f5f9; color:#475569;",
	Paid: "background:#dcfce7; color:#166534;",
};

class CompanyPaymentDashboard {
	constructor(page) {
		this.page = page;
		// Company rows start expanded; only rows the user collapses (this session) stay closed.
		this.collapsed = new Set();
		this.make_filters();
		this.make_layout();
		this.page.set_primary_action(__("Refresh"), () => this.refresh(), "refresh");
		this.page.set_secondary_action(__("Vendor PO Payment Report"), () => {
			const v = (f) => (this.filters[f] && this.filters[f].get_value()) || undefined;
			frappe.set_route("query-report", "Vendor PO Payment Report", { company: v("company"), vendor: v("vendor") });
		});
		frappe.realtime.on(VPD_REALTIME_EVENT, () => {
			if (frappe.get_route_str() === "company-payment-dashboard") this.refresh();
		});
	}

	make_filters() {
		const change = () => this.refresh();
		this.filters = {
			company: this.page.add_field({
				fieldname: "company",
				label: __("Company"),
				fieldtype: "Link",
				options: "Company",
				change,
			}),
			currency: this.page.add_field({
				fieldname: "currency",
				label: __("Currency"),
				fieldtype: "Link",
				options: "Currency",
				change,
			}),
			vendor: this.page.add_field({
				fieldname: "vendor",
				label: __("Vendor"),
				fieldtype: "Link",
				options: "Supplier",
				change,
			}),
			show: this.page.add_field({
				fieldname: "show",
				label: __("Show"),
				fieldtype: "Select",
				options: ["All", "With dues", "Overdue only"].join("\n"),
				default: "All",
				change,
			}),
		};
	}

	make_layout() {
		this.$body = $(`
			<div class="company-payment-dashboard" style="padding: 20px 24px 28px;">
				<div class="vpd-subtitle" style="font-size:12px; color:#64748b; margin-bottom:14px;"></div>
				<div class="vpd-kpis" style="margin-bottom:16px;"></div>
				<div class="vpd-chart-wrap" style="margin:18px 0; padding:16px 20px; background:#fff; border:1px solid #e2e8f0; border-radius:8px;">
					<div class="vpd-chart-title" style="font-weight:600; font-size:12px; color:#1e293b; margin-bottom:8px;"></div>
					<div class="vpd-chart"></div>
				</div>
				<div class="vpd-table"></div>
			</div>
		`).appendTo(this.page.main);
		this.$body.on("click", ".vpd-vendor-history", (e) => {
			e.preventDefault();
			frappe.route_options = { vendor: $(e.currentTarget).attr("data-vendor") };
			frappe.set_route("vendor-payment-history");
		});
	}

	get_filter_values() {
		const v = {};
		Object.entries(this.filters).forEach(([k, f]) => {
			const val = f.get_value();
			if (val) v[k] = val;
		});
		return v;
	}

	refresh() {
		const args = this.get_filter_values();
		const req_id = (this.req_id = (this.req_id || 0) + 1);
		frappe.call({
			method: "sarveksha_erp.payment_tracking.company_payment_dashboard.get_company_payment_dashboard",
			args,
			freeze: false,
			callback: (r) => {
				if (req_id !== this.req_id || !r || !r.message) return;
				this.data = r.message;
				this.render();
			},
		});
	}

	render() {
		const d = this.data;
		this.$body
			.find(".vpd-subtitle")
			.text(
				__("Approved Purchase Orders · {0} ({1} – {2}) · as of {3}", [
					d.fy_label,
					frappe.datetime.str_to_user(d.fy_from),
					frappe.datetime.str_to_user(d.fy_to),
					frappe.datetime.str_to_user(d.as_of),
				]),
			);
		this.render_kpis(d.kpis_by_currency || []);
		this.render_chart(d.chart || {});
		this.render_table(d.companies || []);
	}

	render_kpis(kpis) {
		const $k = this.$body.find(".vpd-kpis").empty();
		if (!kpis.length) return;
		kpis.forEach((k) => {
			const card = (label, value, color, sub) => `
				<div style="flex:1 1 150px; padding:10px 14px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px;">
					<div style="color:#64748b; font-size:11px; text-transform:uppercase; letter-spacing:0.3px;">${label}</div>
					<div style="font-weight:700; font-size:16px; color:${color};">${value}</div>
					${sub ? `<div style="color:#64748b; font-size:10px;">${sub}</div>` : ""}
				</div>`;
			const c = k.currency;
			$k.append(`
				<div style="margin-bottom:10px;">
					<div style="font-size:11px; font-weight:700; color:#334155; margin-bottom:6px;">${frappe.utils.escape_html(c)}</div>
					<div style="display:flex; flex-wrap:wrap; gap:10px;">
						${card(__("Total PO Value"), format_currency(k.grand_total, c), "#0f172a", k.company_count === 1 ? __("1 company") : __("{0} companies", [k.company_count]))}
						${card(__("Paid"), format_currency(k.paid, c), "#15803d", __("{0}: {1}", [this.data.fy_label, format_currency(k.fy_paid, c)]))}
						${card(__("In Process"), format_currency(k.in_process, c), "#1d4ed8", __("Draft payments awaiting approval"))}
						${card(__("Remaining"), format_currency(k.remaining, c), k.remaining > 0 ? "#dc2626" : "#15803d", k.companies_with_dues === 1 ? __("1 company with dues") : __("{0} companies with dues", [k.companies_with_dues]))}
						${card(__("Overdue"), format_currency(k.overdue_amount, c), k.overdue_amount > 0 ? "#b91c1c" : "#15803d", "")}
					</div>
				</div>`);
		});
	}

	render_chart(chart) {
		// Compact paid-vs-remaining progress bar per company (calmer than a full bar chart).
		const $wrap = this.$body.find(".vpd-chart-wrap");
		const $c = this.$body.find(".vpd-chart").empty();
		if (!chart.labels || !chart.labels.length) {
			$wrap.hide();
			return;
		}
		$wrap.show();
		this.$body
			.find(".vpd-chart-title")
			.text(__("Payment progress by company ({0})", [chart.currency]));
		const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
		let html = `<div style="display:flex; flex-direction:column; gap:10px; margin-top:10px;">`;
		chart.labels.forEach((label, i) => {
			const paid = flt(chart.paid[i]);
			const remaining = flt(chart.remaining[i]);
			const total = paid + remaining;
			const pct = total > 0 ? Math.round((paid / total) * 100) : 0;
			html += `
				<div style="display:grid; grid-template-columns:minmax(160px, 260px) 1fr auto; align-items:center; gap:12px; font-size:12px;">
					<div style="color:#334155; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${esc(label)}">${esc(label)}</div>
					<div style="height:6px; background:#e2e8f0; border-radius:999px; overflow:hidden;">
						<div style="height:100%; width:${pct}%; background:#64748b;"></div>
					</div>
					<div style="color:#475569; white-space:nowrap; text-align:right; min-width:220px;">
						${__("{0}% paid", [pct])} · <span style="color:#0f172a; font-weight:600;">${format_currency(remaining, chart.currency)}</span> ${__("left")}
					</div>
				</div>`;
		});
		html += `</div>`;
		$c.html(html);
	}

	render_table(companies) {
		const $t = this.$body.find(".vpd-table").empty();
		const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
		const th = "padding:8px; border:1px solid #334e68; white-space:nowrap;";
		const td = "padding:7px 8px; border:1px solid #e2e8f0;";
		const num = "text-align:right; white-space:nowrap;";
		const badge = (s) =>
			`<span style="padding:2px 8px; border-radius:10px; font-size:11px; font-weight:600; ${VPD_STATUS_STYLE[s] || ""}">${esc(__(s))}</span>`;
		const date = (v) => (v ? esc(frappe.datetime.str_to_user(v)) : `<span style="color:#94a3b8;">${__("Not scheduled")}</span>`);

		if (!companies.length) {
			$t.html(
				`<div style="padding:24px; text-align:center; color:#64748b; border:1px dashed #cbd5e1; border-radius:8px;">${__("No companies match these filters.")}</div>`,
			);
			return;
		}

		let html = `
			<div class="table-responsive" style="border:1px solid #cbd5e1; border-radius:6px; overflow:hidden;">
			<table class="table table-bordered table-condensed" style="margin:0; background:#fff; font-size:12px; color:#1e293b; width:100%; border-collapse:collapse;">
				<thead>
					<tr style="background:#1e3a5f; color:#fff; font-weight:600;">
						<th style="${th} width:28px;"></th>
						<th style="${th}">${__("Paying Company")}</th>
						<th style="${th}">${__("Currency")}</th>
						<th style="${th} text-align:right;">${__("Vendors")}</th>
						<th style="${th} text-align:right;">${__("POs")}</th>
						<th style="${th} text-align:right;">${__("PO Value")}</th>
						<th style="${th} text-align:right;">${__("Paid")}</th>
						<th style="${th} text-align:right;">${__("In Process")}</th>
						<th style="${th} text-align:right;">${__("Paid ({0})", [esc(this.data.fy_label)])}</th>
						<th style="${th} text-align:right;">${__("Remaining")}</th>
						<th style="${th}">${__("Next Due Date")}</th>
						<th style="${th} text-align:right;">${__("Next Due Amount")}</th>
						<th style="${th}">${__("Status")}</th>
					</tr>
				</thead>
				<tbody>`;

		companies.forEach((v, idx) => {
			const key = `${v.company}||${v.currency}`;
			const open = !this.collapsed.has(key);
			const c = v.currency;
			html += `
				<tr class="vpd-company-row" data-key="${esc(key)}" style="cursor:pointer; background:${idx % 2 ? "#f8fafc" : "#fff"};">
					<td style="${td} text-align:center; color:#64748b;">${open ? "▾" : "▸"}</td>
					<td style="${td} font-weight:600;">${frappe.utils.get_form_link("Company", v.company, true, esc(v.company))}</td>
					<td style="${td}">${esc(c)}</td>
					<td style="${td} ${num}">${v.vendor_count}</td>
					<td style="${td} ${num}">${v.po_count}</td>
					<td style="${td} ${num}">${format_currency(v.grand_total, c)}</td>
					<td style="${td} ${num} color:#15803d;">${format_currency(v.paid, c)}</td>
					<td style="${td} ${num} color:#1d4ed8;">${format_currency(v.in_process, c)}</td>
					<td style="${td} ${num}">${format_currency(v.fy_paid, c)}</td>
					<td style="${td} ${num} font-weight:700; color:${v.remaining > 0 ? "#dc2626" : "#15803d"};">${format_currency(v.remaining, c)}</td>
					<td style="${td} white-space:nowrap;">${v.remaining > 0 ? date(v.next_due_date) : "—"}</td>
					<td style="${td} ${num}">${v.next_due_date ? format_currency(v.next_due_amount, c) : "—"}</td>
					<td style="${td}">${badge(v.status)}${v.overdue_amount > 0 ? `<div style="font-size:10px; color:#b91c1c; margin-top:2px;">${format_currency(v.overdue_amount, c)} ${__("overdue")}</div>` : ""}</td>
				</tr>`;
			if (open) {
				html += `<tr><td colspan="13" style="padding:0 0 0 28px; background:#f1f5f9; border:1px solid #e2e8f0;">${this.po_table(v, esc, date, badge)}</td></tr>`;
			}
		});
		html += `</tbody></table></div>`;
		$t.html(html);

		$t.find(".vpd-company-row").on("click", (e) => {
			if ($(e.target).closest("a").length) return;
			const key = $(e.currentTarget).attr("data-key");
			if (this.collapsed.has(key)) this.collapsed.delete(key);
			else this.collapsed.add(key);
			this.render_table(this.data.companies || []);
		});
	}

	po_table(v, esc, date, badge) {
		const td = "padding:5px 8px; border:1px solid #e2e8f0;";
		const num = "text-align:right; white-space:nowrap;";
		const c = v.currency;
		let rows = "";
		v.pos.forEach((p) => {
			rows += `
				<tr style="background:#fff;">
					<td style="${td}">${frappe.utils.get_form_link("Vendor Purchase Order", p.po, true, esc(p.po))}${p.ref_number && p.ref_number !== p.po ? `<div style="font-size:10px; color:#64748b;">${esc(p.ref_number)}</div>` : ""}</td>
					<td style="${td}">${frappe.utils.get_form_link("Supplier", p.vendor, true, esc(p.vendor))}
						<div style="font-size:10px;"><a href="#" class="vpd-vendor-history" data-vendor="${esc(p.vendor)}">${__("FY payment history")}</a></div></td>
					<td style="${td} white-space:nowrap;">${p.po_date ? esc(frappe.datetime.str_to_user(p.po_date)) : "—"}</td>
					<td style="${td} ${num}">${format_currency(p.grand_total, c)}</td>
					<td style="${td} ${num} color:#15803d;">${format_currency(p.paid, c)}</td>
					<td style="${td} ${num} color:#1d4ed8;">${format_currency(p.in_process, c)}</td>
					<td style="${td} ${num}">${format_currency(p.fy_paid, c)}</td>
					<td style="${td} ${num} font-weight:600;">${format_currency(p.remaining, c)}</td>
					<td style="${td} white-space:nowrap;">${p.remaining > 0 ? date(p.next_due_date) : "—"}</td>
					<td style="${td} ${num}">${p.next_due_date ? format_currency(p.next_due_amount, c) : "—"}</td>
					<td style="${td}">${badge(p.status)}</td>
				</tr>`;
		});
		return `
			<table class="table table-condensed" style="margin:6px 0; font-size:11.5px; width:100%; border-collapse:collapse;">
				<thead>
					<tr style="background:#e2e8f0; color:#334155; font-weight:600;">
						<th style="${td}">${__("Purchase Order")}</th>
						<th style="${td}">${__("Vendor")}</th>
						<th style="${td}">${__("PO Date")}</th>
						<th style="${td} text-align:right;">${__("PO Value")}</th>
						<th style="${td} text-align:right;">${__("Paid")}</th>
						<th style="${td} text-align:right;">${__("In Process")}</th>
						<th style="${td} text-align:right;">${__("Paid ({0})", [esc(this.data.fy_label)])}</th>
						<th style="${td} text-align:right;">${__("Remaining")}</th>
						<th style="${td}">${__("Next Due Date")}</th>
						<th style="${td} text-align:right;">${__("Next Due Amount")}</th>
						<th style="${td}">${__("Status")}</th>
					</tr>
				</thead>
				<tbody>${rows}</tbody>
			</table>`;
	}
}
