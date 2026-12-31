// Copyright (c) 2026, Sarveksha and contributors
// For license information, please see license.txt

frappe.ui.form.on("Vendor Purchase Order", {
	// ─── ON FORM LOAD ─────────────────────────────────────────
	refresh: function (frm) {
		const colors = {
			Draft: "gray",
			"Generated (Yet to be Verified)": "orange",
			"Verified (Yet to be approved)": "blue",
			"Generated (Yet to be Approved)": "orange",
			"Revised (Yet to be Approved)": "purple",
			Approved: "green",
			Cancelled: "red",
		};
		if (frm.doc.workflow_state && colors[frm.doc.workflow_state]) {
			frm.set_indicator_formatter("workflow_state", function (doc) {
				return colors[doc.workflow_state] || "gray";
			});
		}

		// Hide standard workflow actions menu
		if (frm.states) {
			frm.states.show_actions = function () { };
			frm.page.clear_actions_menu();
		}

		// Hide manual status and workflow_state selection fields from the form
		frm.toggle_display("status", false);
		frm.toggle_display("workflow_state", false);

		// Always lock PO Type so selection cannot be changed during drafting or editing
		frm.set_df_property("po_type", "read_only", 1);

		// Render custom buttons based on workflow state & user roles
		const state = frm.doc.workflow_state || "Draft";
		const is_cancelled_po = frm.doc.docstatus === 2 || state === "Cancelled";
		frm.set_intro(null);
		frm.$wrapper.find(".form-message").remove();
		const $form_top = (frm.layout && frm.layout.wrapper)
			? $(frm.layout.wrapper)
			: $(frm.wrapper).find(".form-layout");
		if ($form_top.length) {
			$form_top.find("#po-cancelled-banner").remove();
			if (is_cancelled_po) {
				const cancel_reason = (frm.doc.cancellation_reason || "").trim();
				$form_top.prepend(`
					<div id="po-cancelled-banner" style="margin:0 0 12px 0; padding:10px 14px; background:#fef2f2; border:1px solid #fecaca; border-left:4px solid #dc2626; border-radius:6px; color:#991b1b; font-size:12.5px; font-weight:600;">
						${__("Cancelled Purchase Order — Reason: {0}", [
					frappe.utils.escape_html(cancel_reason || __("No reason recorded.")),
				])}
					</div>
				`);
			}
		}
		// Render Payment Progress, Cumulative Amount Breakdown & Audit Trail
		try { render_po_payment_progress(frm); } catch (e) { console.error("prog err:", e); }
		try { render_cumulative_breakdown(frm); } catch (e) { console.error("cum err:", e); }
		try { render_workflow_activity_history(frm); } catch (e) { console.error("wf err:", e); }
		const can_access_internal_remarks = frappe.user_roles.some((role) =>
			["PO Verifier", "PO Approver", "System Manager", "Administrator"].includes(role),
		);
		if (frm.fields_dict.internal_review_remarks) {
			frm.set_df_property("internal_review_remarks", "hidden", !can_access_internal_remarks);
			frm.set_df_property("internal_review_remarks", "read_only", !can_access_internal_remarks);
		}
		set_quotation_governance_access(frm, state);
		render_quotation_attachments(frm);
		set_entity_policy_filters(frm);
		const user_roles = frappe.user_roles;
		const is_admin =
			user_roles.includes("System Manager") || user_roles.includes("Administrator");

		// Helper function to apply workflow action with person-based email notification dialog
		const run_workflow_call = function (action_name, send_mail, users, refresh_timeline) {
			frappe.dom.freeze();
			frappe
				.xcall(
					"sarveksha_erp.notifications.dispatcher.apply_workflow_with_notifications",
					{
						doc: frm.doc,
						action: action_name,
						send_mail: send_mail ? 1 : 0,
						users: users || [],
					},
				)
				.then((doc) => {
					frappe.model.sync(doc);
					return frm.reload_doc().then(() => {
						if (refresh_timeline && frm.timeline) {
							frm.timeline.refresh();
						}
					});
				})
				.then(() => {
					frappe.show_alert({
						message: __("Action '{0}' applied successfully!", [action_name]),
						indicator: "green",
					});
				})
				.catch((err) => {
					frappe.msgprint(__("Error applying action: ") + (err.message || err));
				})
				.finally(() => {
					frappe.dom.unfreeze();
				});
		};

		const apply_action = async function (action_name, refresh_timeline = false) {
			const is_dirty = Boolean(
				(frm.is_dirty && frm.is_dirty()) || frm.doc.__unsaved || frm.doc.__islocal,
			);
			if (is_dirty) {
				frappe.msgprint(__("Please save changes before sending forward."));
				update_save_before_forward_guard(frm);
				return;
			}

			// Only Verify and Approve prompt for email notification recipients (by person, not role).
			if (!["Verify", "Approve"].includes(action_name)) {
				run_workflow_call(action_name, false, [], refresh_timeline);
				return;
			}

			let options_data = { users: [] };
			try {
				options_data =
					(await frappe.xcall(
						"sarveksha_erp.notifications.dispatcher.get_notification_recipient_options",
						{ company: frm.doc.company || "" },
					)) || options_data;
			} catch (e) {
				console.warn("Could not load notification recipient options:", e);
			}

			const user_choices = (options_data.users || []).map((u) => ({
				value: u.value,
				description: u.label || u.value,
			}));

			const fields = [
				{
					fieldname: "send_mail",
					fieldtype: "Select",
					label: __("Send Email Notification?"),
					options: ["Yes", "No"],
					default: "Yes",
					reqd: 1,
				},
			];

			if (action_name === "Approve") {
				const generator = frm.doc.prepared_by || frm.doc.owner || "-";
				const verifier = frm.doc.verified_by || "-";
				fields.push({
					fieldname: "default_recipients_info",
					fieldtype: "HTML",
					depends_on: "eval:doc.send_mail=='Yes'",
					options: `<div class="text-muted small mb-2" style="padding:8px 10px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;">
						<strong>${__("Default Recipients (Locked)")}:</strong><br>
						${__("Generator")}: <code>${frappe.utils.escape_html(generator)}</code><br>
						${frm.doc.po_type !== "Internal PO" && frm.doc.verified_by ? `${__("Verifier")}: <code>${frappe.utils.escape_html(verifier)}</code>` : ""}
					</div>`,
				});
			}

			fields.push({
				fieldname: "target_users",
				fieldtype: "MultiSelectPills",
				label:
					action_name === "Approve"
						? __("Additional Person(s) to Notify (Optional)")
						: __("Select Person(s) to Notify"),
				depends_on: "eval:doc.send_mail=='Yes'",
				get_data: (txt) => {
					const q = (txt || "").toLowerCase();
					return user_choices.filter(
						(u) =>
							u.value.toLowerCase().includes(q) ||
							(u.description || "").toLowerCase().includes(q),
					);
				},
			});

			const dialog = new frappe.ui.Dialog({
				title:
					action_name === "Approve"
						? __("Approve PO — Email Notification")
						: __("Verify PO — Email Notification"),
				fields,
				primary_action_label: __("Send Forward"),
				primary_action: (values) => {
					const send_mail = values.send_mail === "Yes";
					const selected_users = values.target_users || [];
					if (send_mail && action_name === "Verify" && selected_users.length === 0) {
						frappe.msgprint(
							__("Please select at least one person to notify, or choose 'No'."),
						);
						return;
					}
					dialog.hide();
					run_workflow_call(action_name, send_mail, selected_users, refresh_timeline);
				},
			});
			dialog.show();
		};

		// Helper function to open review comments / send back popup dialog
		const open_review_comments_dialog = function (fieldname, title_text) {
			const current_comments = frm.doc[fieldname] || "";

			const dialog = new frappe.ui.Dialog({
				title: title_text || __("Reason / Corrective Action Required"),
				fields: [
					{
						label: __("Reason / Corrective Action Required"),
						fieldname: "remarks",
						fieldtype: "Small Text",
						default: current_comments,
					},
				],
				primary_action_label: __("Send Back"),
				primary_action: function (values) {
					const remarks = values && values.remarks ? values.remarks.trim() : "";
					if (!remarks) {
						frappe.msgprint(
							__("Please enter the Reason / Corrective Action Required before sending back."),
						);
						return;
					}
					frm.set_value(fieldname, remarks);
					dialog.hide();
					frm.save().then(() => {
						apply_action("Send Back");
					});
				},
				secondary_action_label: __("Save Comments"),
				secondary_action: function () {
					const remarks = dialog.get_value("remarks") || "";
					frm.set_value(fieldname, remarks);
					dialog.hide();
					frm.save().then(() => {
						frappe.show_alert({
							message: __("Comments saved successfully."),
							indicator: "green",
						});
					});
				},
			});

			if (dialog.$wrapper) {
				const primary_btn = dialog.$wrapper.find(".btn-primary");
				if (primary_btn.length) {
					primary_btn.removeClass("btn-primary").addClass("btn-danger");
				}
			}

			dialog.show();
		};

		const prompt_send_back = function (target, comment_field) {
			let is_submitting = false;
			const dialog = new frappe.ui.Dialog({
				title: __("Send Back to {0}", [target]),
				fields: [
					{
						label: __("Reason / Corrective Action Required"),
						fieldname: "remarks",
						fieldtype: "Small Text",
						reqd: 1,
					},
				],
				primary_action_label: __("Save / Confirm"),
				primary_action: async function (values) {
					const reason = (values.remarks || "").trim();
					if (!reason) {
						frappe.msgprint(__("Please enter a reason before sending back."));
						return;
					}
					if (is_submitting) {
						return;
					}

					is_submitting = true;
					dialog.get_primary_btn().prop("disabled", true);
					try {
						await frm.set_value(comment_field, reason);
						await frm.save();
						await frappe.xcall("frappe.desk.form.utils.add_comment", {
							reference_doctype: frm.doctype,
							reference_name: frm.doc.name,
							content: reason,
							comment_email: frappe.session.user,
							comment_by: frappe.session.user_fullname,
						});
						dialog.hide();
						if (frm.timeline) {
							frm.timeline.refresh();
						}
						apply_action("Send Back", true);
					} catch (err) {
						is_submitting = false;
						dialog.get_primary_btn().prop("disabled", false);
						frappe.msgprint({
							title: __("Unable to Send Back"),
							message:
								err.message ||
								__("The reason could not be saved. Please try again."),
							indicator: "red",
						});
					}
				},
			});
			dialog.show();
		};

		// Clear existing custom buttons first
		frm.clear_custom_buttons();

		const is_internal_po = (frm.doc.po_type || "") === "Internal PO";
		if (frm.doc.docstatus === 0) {
			if (state === "Draft" && (user_roles.includes("PO Generator") || is_admin)) {
				frm.add_custom_button(__("Send Forward"), function () {
					apply_action("Generate PO");
				});
				frm.change_custom_button_type(__("Send Forward"), null, "primary");
			} else if (
				!is_internal_po &&
				state === "Generated (Yet to be Verified)" &&
				(user_roles.includes("PO Verifier") || is_admin)
			) {
				frm.add_custom_button(__("Send Forward"), function () {
					apply_action("Verify");
				});
				frm.change_custom_button_type(__("Send Forward"), null, "primary");

				frm.add_custom_button(__("Send Back"), function () {
					open_review_comments_dialog(
						"verifier_comments",
						__("Send Back to Generator"),
					);
				});
				frm.change_custom_button_type(__("Send Back"), null, "danger");
			} else if (
				!is_internal_po &&
				state === "Verified (Yet to be approved)" &&
				(user_roles.includes("PO Approver") || is_admin)
			) {
				frm.add_custom_button(__("Send Forward"), function () {
					apply_action("Approve");
				});
				frm.change_custom_button_type(__("Send Forward"), null, "primary");

				frm.add_custom_button(__("Send Back"), function () {
					prompt_send_back(__("Verifier"), "approver_comments");
				});
				frm.change_custom_button_type(__("Send Back"), null, "danger");
			} else if (
				// Internal PO workflow: Draft -> Generated (Yet to be Approved) -> Approved (no Verifier)
				is_internal_po &&
				state === "Generated (Yet to be Approved)" &&
				(user_roles.includes("PO Approver") || is_admin)
			) {
				frm.add_custom_button(__("Send Forward"), function () {
					apply_action("Approve");
				});
				frm.change_custom_button_type(__("Send Forward"), null, "primary");

				frm.add_custom_button(__("Send Back"), function () {
					prompt_send_back(__("Generator"), "approver_comments");
				});
				frm.change_custom_button_type(__("Send Back"), null, "danger");
			} else if (
				// Revised PO workflow: Approver-only approval before any payment is initiated
				state === "Revised (Yet to be Approved)" &&
				(user_roles.includes("PO Approver") || is_admin)
			) {
				frm.add_custom_button(__("Send Forward"), function () {
					apply_action("Approve");
				});
				frm.change_custom_button_type(__("Send Forward"), null, "primary");

				frm.add_custom_button(__("Send Back"), function () {
					prompt_send_back(__("Generator"), "approver_comments");
				});
				frm.change_custom_button_type(__("Send Back"), null, "danger");
			}
		}

		if (
			frm.doc.docstatus === 1 &&
			state === "Approved" &&
			frappe.model.can_cancel("Vendor Purchase Order")
		) {
			frm.add_custom_button(__("Cancel PO"), function () {
				const dialog = new frappe.ui.Dialog({
					title: __("Cancel Purchase Order"),
					fields: [
						{
							fieldname: "reason",
							fieldtype: "Small Text",
							label: __("Cancellation Reason"),
							reqd: 1,
						},
					],
					primary_action_label: __("Confirm Cancellation"),
					primary_action: async function (values) {
						const reason = (values.reason || "").trim();
						if (!reason) {
							frappe.msgprint(__("A cancellation reason is required."));
							return;
						}

						frappe.dom.freeze(__("Cancelling Purchase Order..."));
						try {
							await frappe.xcall(
								"sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.cancel_vendor_purchase_order",
								{ po_name: frm.doc.name, reason },
							);
							dialog.hide();
							await frm.reload_doc();
							frappe.show_alert({
								message: __("Purchase Order cancelled successfully."),
								indicator: "orange",
							});
						} catch (error) {
							frappe.msgprint({
								title: __("Unable to Cancel Purchase Order"),
								message: error.message || __("The Purchase Order could not be cancelled."),
								indicator: "red",
							});
						} finally {
							frappe.dom.unfreeze();
						}
					},
				});
				dialog.show();
			});
			frm.change_custom_button_type(__("Cancel PO"), null, "danger");
		}

		// Allow Administrator/System Manager to permanently delete the PO from Menu
		if (is_admin && frm.doc.name && !frm.doc.__islocal) {
			frm.page.add_menu_item(__("Delete PO"), function () {
				frappe.confirm(
					__(
						"This will permanently delete Purchase Order {0}. This action cannot be undone. Continue?",
						[frm.doc.name],
					),
					function () {
						frappe.call({
							method: "frappe.client.delete",
							args: {
								doctype: "Vendor Purchase Order",
								name: frm.doc.name,
							},
							callback: function (r) {
								if (!r.exc) {
									frappe.show_alert({
										message: __("Purchase Order deleted successfully."),
										indicator: "green",
									});
									frappe.set_route("List", "Vendor Purchase Order");
								}
							},
						});
					},
				);
			});
		}

		// Configure Post-Approval Tax Verification & Payment Flow
		const is_approved = frm.doc.workflow_state === "Approved" || frm.doc.docstatus === 1;
		const pws = frm.doc.payment_workflow_status || "Not Forwarded";
		const is_accounts_clerk = user_roles.includes("Accounts Clerk") || is_admin;
		const is_accounts_manager = user_roles.includes("Accounts Manager") || is_admin;
		const can_reforward_clerk =
			user_roles.includes("PO Approver") ||
			user_roles.includes("PO Verifier") ||
			user_roles.includes("PO Generator") ||
			user_roles.includes("Purchase Manager") ||
			is_admin;
		const can_create_bill =
			user_roles.includes("Accounts Clerk") ||
			user_roles.includes("Accounts Manager") ||
			user_roles.includes("Accounts User") ||
			is_admin;

		// Status Banners for Post-Approval Finance Flow
		const $form_top_all = $(frm.wrapper).find(".form-layout");
		$form_top_all.find("#po-type-tag-banner").remove();
		if (frm.doc.po_type) {
			const is_int = frm.doc.po_type === "Internal PO";
			const bg = is_int ? "#eef2ff" : "#f1f5f9";
			const border = is_int ? "#c7d2fe" : "#cbd5e1";
			const color = is_int ? "#3730a3" : "#334155";
			$form_top_all.prepend(`
				<div id="po-type-tag-banner" style="margin:12px 16px 8px 16px; display:inline-block; padding:4px 12px; background:${bg}; border:1px solid ${border}; border-radius:999px; color:${color}; font-size:12px; font-weight:600;">
					${frappe.utils.escape_html(frm.doc.po_type)}
				</div>
			`);
		}

		if (is_approved && !frm.doc.__islocal) {
			const $form_top = $(frm.wrapper).find(".form-layout");
			$form_top.find("#po-finance-flow-banner").remove();
			if (pws === "Returned by Accounts Clerk") {
				$form_top.prepend(`
					<div id="po-finance-flow-banner" style="margin:12px 16px 12px 16px; padding:12px 16px; background:#fef2f2; border:1px solid #fecaca; border-left:4px solid #dc2626; border-radius:6px; color:#991b1b; font-size:12.5px; font-weight:600;">
						${__("Returned by Accounts Clerk — Remarks: {0}", [
					frappe.utils.escape_html(frm.doc.verifier_comments || __("Check timeline comments.")),
				])}
					</div>
				`);
			} else if (pws === "Payment Details Sent to Clerk" && frm.doc.manager_payment_details) {
				try {
					const pd = JSON.parse(frm.doc.manager_payment_details);
					$form_top.prepend(`
						<div id="po-finance-flow-banner" style="margin:12px 16px 12px 16px; padding:12px 16px; background:#eff6ff; border:1px solid #bfdbfe; border-left:4px solid #2563eb; border-radius:6px; color:#1e3a8a; font-size:12.5px;">
							<strong>${__("Payment Details Received from Accounts Manager:")}</strong>
							${__("Amount: {0} {1} | Mode: {2} | Ref: {3} | Date: {4}", [
						frappe.utils.escape_html(frm.doc.currency || ""),
						flt(pd.amount, 2),
						frappe.utils.escape_html(pd.mode_of_payment || ""),
						frappe.utils.escape_html(pd.reference_no || ""),
						frappe.utils.escape_html(pd.payment_date || ""),
					])}
							${pd.notes ? `<br><em>${__("Notes:")} ${frappe.utils.escape_html(pd.notes)}</em>` : ""}
						</div>
					`);
				} catch (e) { }
			}
			$form_top.find("#po-material-received-banner").remove();
			if (frm.doc.material_received) {
				const inv_link = frm.doc.tax_invoice_doc
					? ` | <a href="${frappe.utils.escape_html(frm.doc.tax_invoice_doc)}" target="_blank" style="color:#047857; text-decoration:underline;">${__("View Tax Invoice")}</a>`
					: "";
				$form_top.prepend(`
					<div id="po-material-received-banner" style="margin:12px 16px 12px 16px; padding:12px 16px; background:#ecfdf5; border:1px solid #a7f3d0; border-left:4px solid #059669; border-radius:6px; color:#065f46; font-size:12.5px;">
						<strong>${__("Material Received")}</strong> —
						${__("Tax Invoice: {0} ({1}) | Confirmed by: {2}", [
					frappe.utils.escape_html(frm.doc.tax_invoice_no || ""),
					frappe.utils.escape_html(frm.doc.tax_invoice_date || ""),
					frappe.utils.escape_html(frm.doc.material_received_by || ""),
				])}${inv_link}
					</div>
				`);
			}
		}

		// Step 1: PO Generator ONLY raises a Payment Request (with mandatory Vendor PI attachment) on Approved PO
		const is_po_generator_only = user_roles.includes("PO Generator") || is_admin;
		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			state !== "Cancelled" &&
			frm.doc.payment_status !== "Fully Paid" &&
			is_po_generator_only &&
			["Not Forwarded", "Partially Paid", "Returned by Accounts Clerk"].includes(pws)
		) {
			frm.add_custom_button(__("Raise Payment Request"), function () {
				show_procurement_payment_request_dialog(frm);
			});
			frm.change_custom_button_type(__("Raise Payment Request"), null, "primary");
		}

		// PO Revision button: PO Generator only, strictly between Approved state and before ANY payment is initiated
		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			state !== "Cancelled" &&
			is_po_generator_only &&
			["", "Not Forwarded"].includes(pws)
		) {
			frm.add_custom_button(__("Revise PO"), function () {
				const d = new frappe.ui.Dialog({
					title: __("Revise Approved Purchase Order"),
					fields: [
						{
							fieldname: "reason_for_revision",
							fieldtype: "Small Text",
							label: __("Reason for Revision (Internal Only — Not Printed)"),
							reqd: 1,
						},
					],
					primary_action_label: __("Create Revision & Send to Approver"),
					primary_action(values) {
						frappe
							.call({
								method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.revise_approved_po",
								args: {
									po_name: frm.doc.name,
									reason_for_revision: values.reason_for_revision,
								},
								freeze: true,
								freeze_message: __("Creating revision..."),
							})
							.then((res) => {
								d.hide();
								if (res.message && res.message.name) {
									frappe.show_alert({
										message: __("Revision {0} created and sent to PO Approver.", [res.message.name]),
										indicator: "green",
									});
									frappe.set_route("Form", "Vendor Purchase Order", res.message.name);
								}
							});
					},
				});
				d.show();
			});
		}

		// Step 2: Accounts Clerk verifies PO + PI taxes & deductions (strictly after Procurement raises request)
		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			state !== "Cancelled" &&
			is_accounts_clerk &&
			pws === "Pending Tax Verification"
		) {
			const clerk_btn_label = __("Verify Taxes & Forward for Approval");
			frm.add_custom_button(clerk_btn_label, function () {
				show_clerk_payment_preparation_dialog(frm);
			});
			frm.change_custom_button_type(clerk_btn_label, null, "primary");

			frm.add_custom_button(__("Send Back"), function () {
				const d = new frappe.ui.Dialog({
					title: __("Send Back PO — Tax / Error Remarks"),
					fields: [
						{
							fieldname: "reason",
							fieldtype: "Small Text",
							label: __("Comment / Error Details"),
							reqd: 1,
						},
					],
					primary_action_label: __("Send Back"),
					primary_action(values) {
						frappe
							.call({
								method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.clerk_send_back_po",
								args: { po_name: frm.doc.name, reason: values.reason },
								freeze: true,
								freeze_message: __("Sending back Purchase Order..."),
							})
							.then(() => {
								d.hide();
								frm.reload_doc();
								frappe.show_alert({ message: __("Purchase Order sent back with comments."), indicator: "orange" });
							});
					},
				});
				d.show();
			});
			frm.change_custom_button_type(__("Send Back"), null, "danger");
		}

		// Step 1b: Re-forward to Accounts Clerk if returned
		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			state !== "Cancelled" &&
			can_reforward_clerk &&
			pws === "Returned by Accounts Clerk"
		) {
			frm.add_custom_button(__("Re-Forward to Accounts Clerk"), function () {
				frappe
					.call({
						method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.reforward_po_to_clerk",
						args: { po_name: frm.doc.name },
						freeze: true,
					})
					.then(() => {
						frm.reload_doc();
						frappe.show_alert({ message: __("Re-forwarded to Accounts Clerk."), indicator: "green" });
					});
			});
			frm.change_custom_button_type(__("Re-Forward to Accounts Clerk"), null, "primary");
		}

		// Step 3: Accounts Manager approves & records payment + UTR directly (auto-creates & submits Payment Entry)
		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			state !== "Cancelled" &&
			frm.doc.payment_status !== "Fully Paid" &&
			is_accounts_manager &&
			["Forwarded to Accounts Manager", "Approved for Payment"].includes(pws)
		) {
			frm.add_custom_button(__("Approve & Record Payment (UTR)"), function () {
				show_record_payment_utr_dialog(frm);
			});
			frm.change_custom_button_type(__("Approve & Record Payment (UTR)"), null, "primary");

			if (is_accounts_manager && pws === "Forwarded to Accounts Manager") {
				frm.add_custom_button(__("Send Back to Clerk"), function () {
					const d = new frappe.ui.Dialog({
						title: __("Send Back to Accounts Clerk"),
						fields: [
							{
								fieldname: "reason",
								fieldtype: "Small Text",
								label: __("Comment / Reason"),
								reqd: 1,
							},
						],
						primary_action_label: __("Send Back"),
						primary_action(values) {
							frappe
								.call({
									method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.manager_send_back_to_clerk",
									args: { po_name: frm.doc.name, reason: values.reason },
									freeze: true,
								})
								.then(() => {
									d.hide();
									frm.reload_doc();
									frappe.show_alert({ message: __("Sent back to Accounts Clerk."), indicator: "orange" });
								});
						},
					});
					d.show();
				});
				frm.change_custom_button_type(__("Send Back to Clerk"), null, "danger");
			}
		}

		// Hide Purchase Invoice fields & buttons visually on the PO form (code preserved)
		["purchase_invoice", "billed_amount", "outstanding_amount", "supplier_invoice_no", "supplier_invoice_date"].forEach((fn) => {
			if (frm.fields_dict[fn]) {
				frm.set_df_property(fn, "hidden", 1);
			}
		});
		if (false && is_approved && !frm.doc.__islocal && frm.doc.name && frm.doc.workflow_state !== "Cancelled" && can_create_bill) {
			if (frm.doc.purchase_invoice) {
				frm.add_custom_button(__("View Bill"), function () {
					frappe.set_route("Form", "Purchase Invoice", frm.doc.purchase_invoice);
				});
			} else if (
				["Forwarded for Payment", "Forwarded to Accounts Manager", "Payment Details Sent to Clerk", "Bill Draft"].includes(pws)
			) {
				frm.add_custom_button(__("Create Bill"), function () {
					frappe
						.call({
							method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.make_purchase_invoice_from_vendor_purchase_order",
							args: { source_name: frm.doc.name },
							freeze: true,
							freeze_message: __("Preparing Purchase Invoice..."),
						})
						.then((r) => {
							const doclist = frappe.model.sync(r.message);
							frappe.set_route("Form", doclist[0].doctype, doclist[0].name);
						});
				});
			}
		}

		// Legacy fallback only for already in-flight entries created before pre-payment approval flow
		if (
			is_approved &&
			!frm.doc.__islocal &&
			frm.doc.name &&
			frm.doc.workflow_state !== "Cancelled" &&
			frm.doc.payment_status !== "Fully Paid" &&
			is_accounts_clerk &&
			["Payment Details Sent to Clerk", "Forwarded for Payment", "Bill Draft", "Billed"].includes(pws)
		) {
			frm.add_custom_button(__("Make Payment"), function () {
				show_payment_entry_generator_dialog(frm);
			});
			frm.change_custom_button_type(__("Make Payment"), null, "primary");
		}

		// Step 4: Procurement Team uploads Tax Invoice and confirms Material Received after payment
		const is_procurement_team =
			user_roles.includes("PO Generator") ||
			user_roles.includes("PO Verifier") ||
			user_roles.includes("PO Approver") ||
			user_roles.includes("Purchase User") ||
			user_roles.includes("Purchase Manager") ||
			is_admin;
		const payment_recorded =
			["Advance Paid", "Partially Paid", "Fully Paid"].includes(frm.doc.payment_status) ||
			["Payment Details Sent to Clerk", "Partially Paid", "Paid"].includes(pws);

		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			state !== "Cancelled" &&
			!frm.doc.material_received &&
			is_procurement_team &&
			payment_recorded
		) {
			frm.add_custom_button(__("Material Received"), function () {
				const d = new frappe.ui.Dialog({
					title: __("Confirm Material Received & Upload Tax Invoice"),
					fields: [
						{
							fieldname: "tax_invoice_file",
							fieldtype: "Attach",
							label: __("Vendor Tax Invoice (PDF / Image)"),
							reqd: 1,
						},
						{
							fieldname: "tax_invoice_no",
							fieldtype: "Data",
							label: __("Vendor Tax Invoice Number"),
							reqd: 1,
						},
						{
							fieldname: "tax_invoice_date",
							fieldtype: "Date",
							label: __("Vendor Tax Invoice Date"),
							default: frappe.datetime.get_today(),
							reqd: 1,
						},
						{
							fieldname: "remarks",
							fieldtype: "Small Text",
							label: __("Delivery / Inspection Remarks (Optional)"),
						},
					],
					primary_action_label: __("Confirm Material Received"),
					primary_action(values) {
						frappe
							.call({
								method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.mark_material_received",
								args: {
									po_name: frm.doc.name,
									tax_invoice_file: values.tax_invoice_file,
									tax_invoice_no: values.tax_invoice_no,
									tax_invoice_date: values.tax_invoice_date,
									remarks: values.remarks || "",
								},
								freeze: true,
								freeze_message: __("Recording Material Receipt..."),
							})
							.then((r) => {
								d.hide();
								frm.reload_doc();
								const count = (r && r.message && r.message.received_assets)
									? r.message.received_assets.length
									: 0;
								frappe.show_alert({
									message: __(
										"Material Received confirmed, Tax Invoice archived, and {0} Asset Management record(s) created.",
										[count],
									),
									indicator: "green",
								});
							});
					},
				});
				d.show();
			});
			frm.change_custom_button_type(__("Material Received"), null, "primary");
		}

		if (
			is_approved &&
			frm.doc.docstatus === 1 &&
			!frm.doc.__islocal &&
			frm.doc.material_received &&
			is_procurement_team
		) {
			frm.add_custom_button(__("View Received Assets"), function () {
				frappe.set_route("List", "Received Asset", {
					vendor_purchase_order: frm.doc.name,
				});
			});
		}

		// PI Generation Button for Approved Purchase Orders
		if (
			is_approved &&
			!frm.doc.__islocal &&
			frm.doc.name &&
			frm.doc.docstatus === 1 &&
			state !== "Cancelled" &&
			(user_roles.includes("PO Generator") || user_roles.includes("PO Approver") || is_admin)
		) {
			frappe.db
				.get_value(
					"Proforma Invoice",
					{ internal_po: frm.doc.name, docstatus: ["!=", 2] },
					"name",
				)
				.then((r) => {
					const existing_pi = r && r.message && r.message.name;
					if (existing_pi) {
						frm.add_custom_button(__("View PI"), function () {
							frappe.set_route("Form", "Proforma Invoice", existing_pi);
						});
						frm.change_custom_button_type(__("View PI"), null, "info");
					} else {
						frm.add_custom_button(__("Generate PI"), function () {
							frappe.db
								.get_value(
									"Proforma Invoice",
									{ internal_po: frm.doc.name, docstatus: ["!=", 2] },
									"name",
								)
								.then((res) => {
									const curr_pi = res && res.message && res.message.name;
									if (curr_pi) {
										frappe.show_alert({
											message: __(
												"Proforma Invoice {0} is already generated for this PO. Passing on to it.",
												[curr_pi],
											),
											indicator: "blue",
										});
										frappe.set_route("Form", "Proforma Invoice", curr_pi);
									} else {
										frappe.model.with_doctype("Proforma Invoice", function () {
											const new_pi =
												frappe.model.get_new_doc("Proforma Invoice");
											new_pi.internal_po = frm.doc.name;
											frappe.set_route(
												"Form",
												"Proforma Invoice",
												new_pi.name,
											);
										});
									}
								});
						});
						frm.change_custom_button_type(__("Generate PI"), null, "info");
					}
				});
		}

		const can_view_po =
			!frm.doc.__islocal &&
			frm.doc.name &&
			(user_roles.includes("PO Generator") ||
				user_roles.includes("PO Verifier") ||
				user_roles.includes("PO Approver") ||
				user_roles.includes("Purchase Manager") ||
				user_roles.includes("Purchase User") ||
				is_admin);

		const open_compiled_pdf = function () {
			if (frm.is_dirty && frm.is_dirty()) {
				frappe.msgprint(__("Please save the document first to preview the latest changes."));
				return;
			}
			const po_format =
				frm.doc.po_type === "Internal PO"
					? "Internal Purchase Order Format"
					: "Vendor Purchase Order Format";
			const pdf_url = frappe.urllib.get_full_url(
				`/api/method/frappe.utils.print_format.download_pdf?doctype=Vendor%20Purchase%20Order&name=${encodeURIComponent(frm.doc.name)}&format=${encodeURIComponent(po_format)}`,
			);
			window.open(pdf_url, "_blank");
		};

		if (can_view_po) {
			const btn_label = is_approved ? __("Print PO") : __("View PO");
			frm.add_custom_button(btn_label, open_compiled_pdf);
			frm.change_custom_button_type(btn_label, null, "primary");

			// Intercept standard Frappe print actions
			frm.print_doc = open_compiled_pdf;

			frm.page.show_menu_item(__("Print"));
			frm.page.show_menu_item(__("PDF"));
			if (frm.page.btn_print) frm.page.btn_print.show();
			if (frm.page.set_print_btn_display) frm.page.set_print_btn_display(true);

			setTimeout(() => {
				if (frm.page && frm.page.menu) {
					frm.page.menu
						.find('[data-label="Print"]')
						.off("click")
						.on("click", function (e) {
							e.preventDefault();
							e.stopPropagation();
							open_compiled_pdf();
						});
					frm.page.menu
						.find('[data-label="PDF"]')
						.off("click")
						.on("click", function (e) {
							e.preventDefault();
							e.stopPropagation();
							open_compiled_pdf();
						});
				}
			}, 300);
		} else {
			frm.page.hide_menu_item(__("Print"));
			frm.page.hide_menu_item(__("PDF"));
			if (frm.page.btn_print) frm.page.btn_print.hide();
			if (frm.page.set_print_btn_display) frm.page.set_print_btn_display(false);
		}

		// Hide "+ New" button for Verifiers/Approvers in Form View
		if (!is_admin && frappe.session.user !== "Administrator") {
			const is_verifier_or_approver =
				user_roles.includes("PO Verifier") || user_roles.includes("PO Approver");
			const is_generator = user_roles.includes("PO Generator");

			if (is_verifier_or_approver && !is_generator) {
				frm.page.hide_menu_item(__("New"));
				frm.page.clear_secondary_action();
			}
		}

		// Configure Verification & Approval Panel Dynamic Controls
		try { setup_verification_approval_panel(frm); } catch (e) { console.error(e); }
		try { apply_dynamic_field_locks(frm); } catch (e) { console.error(e); }

		// Lock Currency and Exchange Rate: evaluate whether user has System Manager or Administrator
		const has_currency_admin_access =
			user_roles.includes("System Manager") ||
			user_roles.includes("Administrator") ||
			frappe.session.user === "Administrator";
		if (!has_currency_admin_access) {
			frm.set_df_property("currency", "read_only", 1);
			frm.set_df_property("exchange_rate", "read_only", 1);
		} else {
			frm.set_df_property("currency", "read_only", 0);
			frm.set_df_property("exchange_rate", "read_only", 0);
		}

		// Lock Price Inputs for Verifiers and Approvers
		try { lock_price_inputs_for_reviewers(frm); } catch (e) { console.error(e); }

		// Payment Section Locking
		try { toggle_payment_section(frm); } catch (e) { console.error(e); }

		// Save-Before-Forward Guard
		try { bind_workflow_action_guard(frm); } catch (e) { console.error(e); }
		try { update_save_before_forward_guard(frm); } catch (e) { console.error(e); }

		// Render custom remarks and revision number in the sidebar
		try { render_sidebar_custom_info(frm); } catch (e) { console.error(e); }

		// Recalculate on every refresh to keep values consistent
		try { enforce_po_currency_policy(frm, frm._vendor_country); } catch (e) { console.error(e); }
		try { calculate_gst_and_totals(frm); } catch (e) { console.error(e); }
		try { set_port_filter(frm); } catch (e) { console.error(e); }

		// Auto-detect letterhead if not set
		if (!frm.doc.letter_head && frm.doc.company) {
			frm.trigger("company");
		}

		// Display standard terms preview on load
		try {
			if (frm.doc.standard_terms) {
				frm.trigger("standard_terms");
			} else if (frm.fields_dict && frm.fields_dict.terms_preview) {
				frm.set_df_property("terms_preview", "options", "");
			}
		} catch (e) { console.error(e); }

		// Set up Shipment Subtype visibility and options
		try { handle_shipment_type_change(frm); } catch (e) { console.error(e); }

		// Render Cumulative Amount Breakdown, Payment Progress & Workflow Activity History
		try { render_po_payment_progress(frm); } catch (e) { console.error(e); }
		try { render_cumulative_breakdown(frm); } catch (e) { console.error(e); }
		try { render_workflow_activity_history(frm); } catch (e) { console.error(e); }
		setTimeout(() => {
			if (!frm.doc) return;
			try { render_cumulative_breakdown(frm); } catch (e) { console.error(e); }
			const $wf = $(frm.wrapper).find('[data-fieldname="workflow_history_html"]');
			if ($wf.length && !$wf.find("table").length) {
				try { render_workflow_activity_history(frm); } catch (e) { console.error(e); }
			}
		}, 250);
	},

	// ─── COMPANY TRIGGER ──────────────────────────────────────
	company: function (frm) {
		if (!frm.doc.company) return;

		frappe.call({
			method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.get_company_details",
			args: {
				company: frm.doc.company,
				po_type: frm.doc.po_type || "",
				vendor: frm.doc.vendor || "",
			},
			callback: function (r) {
				if (r.message) {
					const data = r.message;
					if (data.default_port) {
						frm.set_value("default_port", data.default_port);
						set_port_filter(frm);
						const first_port = data.default_port.split(",")[0].trim();
						frappe.db.exists("Port", first_port).then((exists) => {
							if (exists) {
								frm.set_value("port", first_port);
							}
						});
					}
					if (data.currency) {
						frm.set_value("currency", data.currency);
						frm.set_value("exchange_rate", 1.0);
					}
					frm.set_value("company_gstin", data.company_gstin);
					frm.set_value("company_pan", data.company_pan);
					frm.set_value("company_address", data.company_address);
					frm.set_value("letter_head", data.letter_head);

					// Auto-select standard terms if not already set
					if (!frm.doc.standard_terms || frm.doc.standard_terms.length === 0) {
						const company_name = (frm.doc.company || "").toLowerCase();
						let terms_to_add = [];

						if (company_name.includes("bstp"))
							terms_to_add.push("Guinea BSTP SAS Procurement Terms");
						else if (company_name.includes("mining") || company_name.includes("baani"))
							terms_to_add.push("Cameroon Mining & Minerals Terms");
						else if (company_name.includes("sl limited"))
							terms_to_add.push("Sierra Leone Procurement Terms");
						else if (company_name.includes("botswana"))
							terms_to_add.push("Botswana Mining & Equipment Terms");

						if (!terms_to_add.includes("Standard Export PO Terms")) {
							terms_to_add.push("Standard Export PO Terms");
						}

						frm.set_value(
							"standard_terms",
							terms_to_add.map((t) => ({ standard_term: t })),
						);
						frm.trigger("standard_terms");
					}
				}
				calculate_gst_and_totals(frm);
			},
		});
	},

	// ─── ON FORM LOAD / INITIALIZATION ───────────────────────
	onload: function (frm) {
		if (frm.is_new()) {
			let po_category =
				frappe.route_options &&
				(frappe.route_options.po_category || frappe.route_options.po_type);
			if (!po_category && window.location.search) {
				let params = new URLSearchParams(window.location.search);
				po_category = params.get("po_category") || params.get("po_type");
			}
			if (po_category) {
				if (po_category.includes("Internal")) {
					frm.set_value("po_type", "Internal PO");
					frm.set_value("vendor", "Sarveksha Realty and Inframine LLP");
				} else if (po_category.includes("External") || po_category.includes("Vendor")) {
					frm.set_value("po_type", "Vendor PO");
				}
			}
		}
	},

	onload_post_render: function (frm) {
		apply_dynamic_field_locks(frm);
		render_cumulative_breakdown(frm);
		render_workflow_activity_history(frm);
	},

	// ─── VENDOR TRIGGER ───────────────────────────────────────
	vendor: function (frm) {
		if (!frm.doc.vendor) {
			frm.set_value("vendor_address", "");
			return;
		}

		frappe.call({
			method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.get_supplier_payment_details",
			args: { supplier: frm.doc.vendor },
			callback: function (r) {
				if (r.message) {
					const data = r.message;
					if (data.tax_id) frm.set_value("vendor_gstin", data.tax_id);
					if (data.custom_pan) frm.set_value("vendor_pan", data.custom_pan);
					if (data.custom_bank_name)
						frm.set_value("vendor_bank_name", data.custom_bank_name);
					if (data.custom_account_number)
						frm.set_value("vendor_account_number", data.custom_account_number);
					if (data.custom_ifsc) frm.set_value("vendor_ifsc", data.custom_ifsc);
					if (data.vendor_address !== undefined)
						frm.set_value("vendor_address", data.vendor_address);

					frm._vendor_gstin = data.tax_id || "";
					frm._vendor_country = data.country || "";
					enforce_po_currency_policy(frm, frm._vendor_country);

					// Populate Payment Terms & Advance Percentage
					if (data.payment_terms_description) {
						frm.set_value("payment_terms", data.payment_terms_description);
					}
					if (data.advance_percentage !== undefined) {
						frm.set_value("advance_percentage", data.advance_percentage);
					}

					calculate_gst_and_totals(frm);
				}
			},
		});

		if (!frm.doc.vendor) return;

		// Fetch and populate Payment Terms Template from supplier/supplier group
		frappe.call({
			method: "sarveksha_erp.payment_tracking.vpo_payment_terms.get_supplier_default_payment_terms",
			args: { supplier: frm.doc.vendor },
			callback: function (r) {
				if (!r.message || !r.message.payment_terms_template) return;

				const data = r.message;
				const existing_schedule = frm.doc.payment_schedule || [];

				const do_populate = function () {
					frm.set_value("payment_terms_template", data.payment_terms_template);
					populate_payment_schedule(frm, data.terms);
				};

				if (frm.doc.payment_terms_template && existing_schedule.length > 0) {
					frappe.confirm(
						__("Changing the supplier will reset the current Payment Terms and Schedule. Do you want to continue?"),
						do_populate
					);
				} else {
					do_populate();
				}
			}
		});
	},

	shipment_type: function (frm) {
		handle_shipment_type_change(frm);
	},

	// ─── PAYMENT TERMS TEMPLATE TRIGGER ───────────────────────
	payment_terms_template: function (frm) {
		if (!frm.doc.payment_terms_template) return;

		frappe.db.get_doc("Payment Terms Template", frm.doc.payment_terms_template).then(function (tmpl) {
			if (!tmpl || !tmpl.terms) return;
			const terms = tmpl.terms.map(function (row) {
				return {
					payment_term: row.payment_term,
					description: row.description || "",
					invoice_portion: flt(row.invoice_portion),
					credit_days: row.credit_days || 0,
					credit_months: row.credit_months || 0,
					due_date_based_on: row.due_date_based_on || "Day(s) after invoice date",
				};
			});
			populate_payment_schedule(frm, terms);
		});
	},

	// ─── PRICING TRIGGERS ─────────────────────────────────────
	freight: function (frm) {
		calculate_gst_and_totals(frm);
		recalculate_payment_schedule_amounts(frm);
	},
	insurance: function (frm) {
		calculate_gst_and_totals(frm);
		recalculate_payment_schedule_amounts(frm);
	},
	packing_charges: function (frm) {
		calculate_gst_and_totals(frm);
		recalculate_payment_schedule_amounts(frm);
	},
	other_charges: function (frm) {
		calculate_gst_and_totals(frm);
		recalculate_payment_schedule_amounts(frm);
	},
	advance_percentage: function (frm) {
		calculate_gst_and_totals(frm);
	},
	payment_status: function (frm) {
		sync_payment_status_display(frm);
	},
	vendor_gstin: function (frm) {
		calculate_gst_and_totals(frm);
	},
	currency: function (frm) {
		calculate_gst_and_totals(frm);
		frm.refresh_fields();
		if (frm.fields_dict && frm.fields_dict.items && frm.fields_dict.items.grid) {
			frm.fields_dict.items.grid.refresh();
		}
	},
	gst_percentage: function (frm) {
		const gst_pct = flt(frm.doc.gst_percentage);
		if (frm.doc.items && frm.doc.items.length > 0) {
			frm.doc.items.forEach((row) => {
				row.gst_percentage = gst_pct;
			});
			frm.refresh_field("items");
		}
		calculate_gst_and_totals(frm);
		recalculate_payment_schedule_amounts(frm);
	},

	po_type: function (frm) {
		set_entity_policy_filters(frm);
		enforce_po_currency_policy(frm, frm._vendor_country);
		// Recalculate whenever PO Type changes (External vs Internal)
		// This shows/hides margin fields and updates grand total
		calculate_gst_and_totals(frm);
		frm.refresh_fields([
			"sec_internal_margin",
			"internal_margin_percentage",
			"internal_margin_amount",
			"logistics_cost",
		]);
	},

	internal_margin_percentage: function (frm) {
		calculate_gst_and_totals(frm);
	},
	// ─── INDIVIDUAL EQUIPMENT ENTRY TRIGGERS ──────────────────
	equipment: function (frm) {
		if (!frm.doc.equipment) return;

		frappe.db.get_value(
			"Equipment",
			frm.doc.equipment,
			[
				"equipment_name",
				"hsn_code",
				"brand",
				"manufacturer",
				"unit",
				"specification",
				"approx_cost_inr",
				"last_purchase_cost_inr",
				"gst_percentage",
			],
			function (r) {
				if (r) {
					frm.set_value("equipment_name", r.equipment_name || "");
					frm.set_value("hsn_code", r.hsn_code || "");
					frm.set_value("brand", r.brand || "");
					frm.set_value("manufacturer", r.manufacturer || "");
					frm.set_value("unit", r.unit || "Nos");
					frm.set_value("specification", r.specification || "");

					const cost = flt(r.approx_cost_inr) || flt(r.last_purchase_cost_inr) || 10000;
					const gst_pct = flt(r.gst_percentage) || 18;

					frm.set_value("rate", cost);
					frm.set_value("gst_percentage", gst_pct);
				}
			},
		);
	},

	add_equipment_btn: function (frm) {
		if (!frm.doc.equipment && !frm.doc.equipment_name) {
			frappe.msgprint(
				__(
					"Please select an Equipment Code or enter Equipment Name before adding to table.",
				),
			);
			return;
		}

		let item = frm.add_child("items");
		item.equipment = frm.doc.equipment || "";
		item.equipment_name = frm.doc.equipment_name || "";
		item.hsn_code = frm.doc.hsn_code || "";
		item.brand = frm.doc.brand || "";
		item.manufacturer = frm.doc.manufacturer || "";
		item.quantity = flt(frm.doc.quantity) || 1;
		item.unit = frm.doc.unit || "Nos";
		item.rate = flt(frm.doc.rate) || 0;
		item.discount_percent = flt(frm.doc.discount_percent) || 0;
		item.gst_percentage = flt(frm.doc.gst_percentage) || 18;
		item.specification = frm.doc.specification || "";

		frm.refresh_field("items");
		calculate_gst_and_totals(frm);

		// Reset individual input fields for next entry
		frm.set_value("equipment", "");
		frm.set_value("equipment_name", "");
		frm.set_value("hsn_code", "");
		frm.set_value("brand", "");
		frm.set_value("manufacturer", "");
		frm.set_value("quantity", 1);
		frm.set_value("rate", 0);
		frm.set_value("specification", "");

		frappe.show_alert({
			message: __("Equipment item added to order table!"),
			indicator: "green",
		});
	},

	standard_terms: function (frm) {
		if (frm.doc.standard_terms && frm.doc.standard_terms.length > 0) {
			const terms_list = frm.doc.standard_terms
				.map((row) => row.standard_term)
				.filter(Boolean);
			if (terms_list.length > 0) {
				frappe.call({
					method: "frappe.client.get_list",
					args: {
						doctype: "Terms and Conditions",
						filters: { name: ["in", terms_list] },
						fields: ["name", "terms"],
						limit: 50,
					},
					callback: function (r) {
						if (r.message && r.message.length > 0) {
							const terms_map = {};
							r.message.forEach((item) => {
								terms_map[item.name] = item.terms;
							});
							let concatenated_terms = "";
							terms_list.forEach((t_name, idx) => {
								if (terms_map[t_name]) {
									concatenated_terms += `<h3>${idx + 1}. ${t_name}</h3>${terms_map[t_name]}<br><hr>`;
								}
							});
							frm.set_df_property("terms_preview", "options", concatenated_terms);
						} else {
							frm.set_df_property("terms_preview", "options", "");
						}
					},
				});
			} else {
				frm.set_df_property("terms_preview", "options", "");
			}
		} else {
			frm.set_df_property("terms_preview", "options", "");
		}
	},

	after_save: function (frm) {
		update_save_before_forward_guard(frm);
		render_workflow_activity_history(frm);
	},

	on_change: function (frm) {
		update_save_before_forward_guard(frm);
	},
});

// ─── CHILD TABLE GRID TRIGGERS (Vendor Purchase Order Item) ───
frappe.ui.form.on("Vendor Purchase Order Item", {
	items_add: function (frm, cdt, cdn) {
		const parent_gst =
			frm.doc.gst_percentage !== undefined && frm.doc.gst_percentage !== null
				? flt(frm.doc.gst_percentage)
				: 18;
		frappe.model.set_value(cdt, cdn, "gst_percentage", parent_gst);
	},
	equipment: function (frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		if (!row.equipment) return;

		frappe.db.get_value(
			"Equipment",
			row.equipment,
			[
				"equipment_name",
				"hsn_code",
				"brand",
				"manufacturer",
				"unit",
				"specification",
				"approx_cost_inr",
				"last_purchase_cost_inr",
				"gst_percentage",
			],
			function (r) {
				if (r) {
					frappe.model.set_value(cdt, cdn, "equipment_name", r.equipment_name || "");
					frappe.model.set_value(cdt, cdn, "hsn_code", r.hsn_code || "");
					frappe.model.set_value(cdt, cdn, "brand", r.brand || "");
					frappe.model.set_value(cdt, cdn, "manufacturer", r.manufacturer || "");
					frappe.model.set_value(cdt, cdn, "unit", r.unit || "Nos");
					frappe.model.set_value(cdt, cdn, "specification", r.specification || "");

					const cost = flt(r.approx_cost_inr) || flt(r.last_purchase_cost_inr) || 10000;
					const gst_pct = flt(r.gst_percentage) || 18;

					frappe.model.set_value(cdt, cdn, "rate", cost);
					frappe.model.set_value(cdt, cdn, "gst_percentage", gst_pct);

					calculate_gst_and_totals(frm);
					update_save_before_forward_guard(frm);
				}
			},
		);
	},

	quantity: function (frm, cdt, cdn) {
		calculate_gst_and_totals(frm);
		update_save_before_forward_guard(frm);
	},
	rate: function (frm, cdt, cdn) {
		calculate_gst_and_totals(frm);
		update_save_before_forward_guard(frm);
	},
	discount_percent: function (frm, cdt, cdn) {
		calculate_gst_and_totals(frm);
		update_save_before_forward_guard(frm);
	},
	gst_percentage: function (frm, cdt, cdn) {
		calculate_gst_and_totals(frm);
		update_save_before_forward_guard(frm);
	},
	items_remove: function (frm) {
		calculate_gst_and_totals(frm);
		update_save_before_forward_guard(frm);
	},
});

// ─── CURRENCY POLICY ENFORCEMENT ──────────────────────────────
function enforce_po_currency_policy(frm, vendor_country) {
	if (!frm || frm.doc.docstatus !== 0) return;
	const is_internal = (frm.doc.po_type || "") === "Internal PO";
	const company = frm.doc.company || "";
	const is_sri = company === "Sarveksha Realty and Inframine LLP";

	let target_currency = null;
	if (is_internal || (company && !is_sri)) {
		target_currency = "USD";
	} else if (is_sri && !is_internal) {
		const country = (vendor_country || "").trim().toLowerCase();
		target_currency = !country || country === "india" ? "INR" : "USD";
	}

	if (target_currency && (frm.doc.currency || "").toUpperCase() !== target_currency) {
		frm.set_value("currency", target_currency);
		frm.set_value("exchange_rate", 1.0);
	}
}

// ─── MASTER CALCULATION ENGINE ────────────────────────────────
function calculate_gst_and_totals(frm) {
	const is_foreign_currency = (frm.doc.currency || "").toUpperCase() !== "INR";
	const is_internal = (frm.doc.po_type || "") === "Internal PO";
	const is_child_co =
		frm.doc.company && frm.doc.company !== "Sarveksha Realty and Inframine LLP";
	const is_tax_exempt = is_internal || is_child_co || is_foreign_currency;

	let parent_gst = flt(frm.doc.gst_percentage);
	if (is_tax_exempt) {
		parent_gst = 0;
		if (frm.doc.gst_percentage !== 0) {
			frm.set_value("gst_percentage", 0);
		}
	} else if (
		frm.doc.gst_percentage === undefined ||
		frm.doc.gst_percentage === null ||
		frm.doc.gst_percentage === ""
	) {
		parent_gst = 18.0;
		frm.set_value("gst_percentage", 18.0);
	}

	let tv = 0;
	let tt = 0;

	if (frm.doc.items && frm.doc.items.length > 0) {
		frm.doc.items.forEach((row) => {
			const rate = flt(row.rate) || 0;
			const qty = flt(row.quantity) || 1;
			const discount_pct = flt(row.discount_percent) || 0;
			const row_gst = is_tax_exempt
				? 0
				: row.gst_percentage !== undefined &&
					row.gst_percentage !== null &&
					row.gst_percentage !== ""
					? flt(row.gst_percentage)
					: parent_gst;

			row.gst_percentage = row_gst;

			const base_amount = rate * qty;
			const discount_amount = base_amount * (discount_pct / 100);
			const taxable_amount = base_amount - discount_amount;
			const tax_amount = taxable_amount * (row_gst / 100);
			const total_amount = taxable_amount + tax_amount;

			row.taxable_amount = flt(taxable_amount, 2);
			row.tax_amount = flt(tax_amount, 2);
			row.total_amount = flt(total_amount, 2);

			tv += row.taxable_amount;
			tt += row.tax_amount;
		});
		frm.refresh_field("items");

		const first = frm.doc.items[0];
		if (first) {
			if (first.quantity !== undefined && first.quantity !== null && first.quantity !== "") {
				frm.set_value("quantity", flt(first.quantity));
			}
			if (first.equipment) frm.set_value("equipment", first.equipment);
			if (first.equipment_name) frm.set_value("equipment_name", first.equipment_name);
			if (first.rate !== undefined && first.rate !== null && first.rate !== "") {
				frm.set_value("rate", flt(first.rate));
			}
			if (first.unit) frm.set_value("unit", first.unit);
		}
	} else {
		const rate = flt(frm.doc.rate) || 0;
		const qty = flt(frm.doc.quantity) || 1;
		const discount_pct = flt(frm.doc.discount_percent) || 0;
		const base_amount = rate * qty;
		const discount_amount = base_amount * (discount_pct / 100);
		tv = base_amount - discount_amount;
		tt = is_tax_exempt ? 0 : tv * (parent_gst / 100);
	}

	const total_taxable_value = flt(tv, 2);
	let total_item_tax = flt(tt, 2);

	const freight = flt(frm.doc.freight) || 0;
	const insurance = flt(frm.doc.insurance) || 0;
	const packing = flt(frm.doc.packing_charges) || 0;
	const other = flt(frm.doc.other_charges) || 0;
	const advance_pct = flt(frm.doc.advance_percentage) || 0;

	const logistics_cost = flt(freight + insurance + packing + other, 2);

	let gst_type = "IGST";
	let cgst = 0,
		sgst = 0,
		igst = 0;

	if (is_tax_exempt || total_item_tax === 0) {
		if (is_tax_exempt) {
			gst_type = "";
			frm.toggle_display(
				["gst_type", "cgst_amount", "sgst_amount", "igst_amount", "tax_amount"],
				false,
			);
		} else {
			frm.toggle_display(
				["gst_type", "cgst_amount", "sgst_amount", "igst_amount", "tax_amount"],
				true,
			);
		}
	} else {
		frm.toggle_display(
			["gst_type", "cgst_amount", "sgst_amount", "igst_amount", "tax_amount"],
			true,
		);
		const vendor_gstin = frm.doc.vendor_gstin || "";
		const company_gstin = frm.doc.company_gstin || "";
		if (
			vendor_gstin.length >= 2 &&
			company_gstin.length >= 2 &&
			vendor_gstin.substring(0, 2) === company_gstin.substring(0, 2)
		) {
			gst_type = "CGST + SGST";
			cgst = flt(total_item_tax / 2, 2);
			sgst = flt(total_item_tax / 2, 2);
			igst = 0;
		} else {
			gst_type = "IGST";
			igst = flt(total_item_tax, 2);
			cgst = 0;
			sgst = 0;
		}
	}

	let internal_margin_amount = 0;
	let internal_margin_pct = 0;
	if (is_internal) {
		internal_margin_pct = flt(frm.doc.internal_margin_percentage) || 5.0;
		internal_margin_amount = flt(
			(total_taxable_value + logistics_cost) * (internal_margin_pct / 100),
			2,
		);
	}

	const cumulative_items_total = total_taxable_value;
	const cumulative_after_tax = flt(total_taxable_value + total_item_tax, 2);
	const cumulative_after_logistics = flt(cumulative_after_tax + logistics_cost, 2);
	const grand_total = flt(cumulative_after_logistics, 2);
	const advance_amount = flt(grand_total * (advance_pct / 100), 2);
	const balance_due = flt(grand_total - advance_amount, 2);

	frm.set_value("taxable_value", total_taxable_value);
	if (frm.fields_dict.cumulative_items_total) {
		frm.set_value("cumulative_items_total", cumulative_items_total);
	}
	frm.set_value("logistics_cost", logistics_cost);
	frm.set_value("gst_type", gst_type);
	frm.set_value("cgst_amount", cgst);
	frm.set_value("sgst_amount", sgst);
	frm.set_value("igst_amount", igst);
	frm.set_value("tax_amount", total_item_tax);
	if (frm.fields_dict.cumulative_after_tax) {
		frm.set_value("cumulative_after_tax", cumulative_after_tax);
	}
	if (frm.fields_dict.cumulative_after_logistics) {
		frm.set_value("cumulative_after_logistics", cumulative_after_logistics);
	}

	frm.toggle_display(
		[
			"gst_percentage",
			"gst_type",
			"cgst_amount",
			"sgst_amount",
			"igst_amount",
			"tax_amount",
			"cumulative_after_tax",
		],
		!is_tax_exempt,
	);
	if (is_tax_exempt) {
		frm.set_value("gst_type", "");
		frm.set_value("cgst_amount", 0);
		frm.set_value("sgst_amount", 0);
		frm.set_value("igst_amount", 0);
		frm.set_value("tax_amount", 0);
	}

	if (is_internal) {
		frm.set_value("internal_margin_percentage", internal_margin_pct);
		frm.set_value("internal_margin_amount", internal_margin_amount);
	} else {
		frm.set_value("internal_margin_percentage", 0);
		frm.set_value("internal_margin_amount", 0);
	}

	frm.set_value("grand_total", grand_total);
	frm.set_value("advance_amount", advance_amount);
	frm.set_value("balance_due", balance_due);

	render_cumulative_breakdown(frm);
	recalculate_payment_schedule_amounts(frm);
}

function set_port_filter(frm) {
	if (!frm.fields_dict.port) return;
	frm.set_query("port", function () {
		if (frm.doc.default_port) {
			const ports = frm.doc.default_port
				.split(",")
				.map((p) => p.trim())
				.filter(Boolean);
			if (ports.length > 0) {
				return { filters: [["Port", "name", "in", ports]] };
			}
		}
		return { filters: { is_active: 1 } };
	});
}

function setup_verification_approval_panel(frm) {
	const user_roles = frappe.user_roles;
	const has_verifier_role =
		user_roles.includes("PO Verifier") ||
		user_roles.includes("System Manager") ||
		user_roles.includes("Administrator");
	const has_approver_role =
		user_roles.includes("PO Approver") ||
		user_roles.includes("System Manager") ||
		user_roles.includes("Administrator");
	const is_admin = user_roles.includes("System Manager") || user_roles.includes("Administrator");

	const state = frm.doc.workflow_state || "Draft";

	// 1. Enable/Disable entire form based on active role allowed to edit in current state
	let can_edit = false;
	if (is_admin) {
		can_edit = true;
	} else if (state === "Draft" && user_roles.includes("PO Generator")) {
		can_edit = true;
	} else if (state === "Generated (Yet to be Verified)" && user_roles.includes("PO Verifier")) {
		can_edit = true;
	} else if (
		["Verified (Yet to be approved)", "Generated (Yet to be Approved)"].includes(state) &&
		user_roles.includes("PO Approver")
	) {
		can_edit = true;
	}

	if (can_edit) {
		frm.enable_form();
	} else {
		frm.disable_form();
		frm.dashboard.clear_comment_input();
	}

	// 2. Verifier comments: ONLY editable during 'Generated (Yet to be Verified)' stage by authorized verifiers
	if (state === "Generated (Yet to be Verified)" && has_verifier_role && can_edit) {
		frm.set_df_property("verifier_comments", "read_only", 0);
	} else {
		frm.set_df_property("verifier_comments", "read_only", 1);
	}

	// 3. Approver comments: ONLY editable during 'Verified (Yet to be approved)' stage by authorized approvers
	if (
		["Verified (Yet to be approved)", "Generated (Yet to be Approved)"].includes(state) &&
		has_approver_role &&
		can_edit
	) {
		frm.set_df_property("approver_comments", "read_only", 0);
	} else {
		frm.set_df_property("approver_comments", "read_only", 1);
	}

	// 4. Ensure audit metadata fields are permanently read-only
	[
		"verified_by",
		"verified_on",
		"verifier_status",
		"approved_by",
		"approved_on",
		"approver_status",
		"prepared_by",
		"signatory",
	].forEach((field) => {
		frm.set_df_property(field, "read_only", 1);
	});
}

function apply_dynamic_field_locks(frm) {
	const user_roles = frappe.user_roles || [];
	const is_admin =
		user_roles.includes("System Manager") ||
		user_roles.includes("Administrator") ||
		frappe.session.user === "Administrator";
	const is_generator = user_roles.includes("PO Generator");
	const state = frm.doc.workflow_state || "Draft";

	// 1. Payment section locking: Grey out fields if non-editable
	toggle_payment_section(frm);

	// 2. Currency and exchange rate locking
	["currency", "exchange_rate"].forEach((fieldname) => {
		if (frm.get_field(fieldname)) {
			frm.set_df_property(fieldname, "read_only", is_admin ? 0 : 1);
			frm.refresh_field(fieldname);
		}
	});

	// 3. Reviewer edit locking: Grey out protected procurement fields
	let is_reviewer_locked = false;
	if (!is_admin && !is_generator) {
		if (
			[
				"Generated (Yet to be Verified)",
				"Verified (Yet to be approved)",
				"Approved",
			].includes(state) &&
			user_roles.includes("PO Verifier")
		) {
			is_reviewer_locked = true;
		}
		if (
			["Verified (Yet to be approved)", "Generated (Yet to be Approved)", "Approved"].includes(state) &&
			user_roles.includes("PO Approver")
		) {
			is_reviewer_locked = true;
		}
	}

	const reviewer_fields = [
		"rate",
		"discount_percent",
		"freight",
		"insurance",
		"packing_charges",
		"other_charges",
		"internal_margin_percentage",
		"expected_delivery",
		"expected_delivery_time",
		"delivery_location",
		"warehouse",
		"transport_mode",
		"port",
		"cha",
		"shipment_type",
		"shipment_subtype",
		"container_number",
		"airport",
		"air_carrier",
		"flight_number",
		"awb_number",
		"transporter_name",
		"vehicle_number",
		"lr_number",
		"eway_bill_number",
		"courier_service",
		"tracking_number",
		"invoice_doc",
		"shipping_bill",
		"bill_of_lading",
		"packing_list",
		"commercial_invoice",
		"certificate_of_origin",
		"inspection_report",
		"insurance_doc",
		"cfa_doc",
		"ocean_air_freight_charges",
		"customs_clearance_charges",
		"inland_transportation_charges",
		"insurance_charges",
		"packaging_forwarding_charges",
		"other_incidental_charges",
		"discount_amount",
	];
	reviewer_fields.forEach((fieldname) => {
		if (frm.get_field(fieldname)) {
			frm.set_df_property(fieldname, "read_only", is_reviewer_locked ? 1 : 0);
			frm.refresh_field(fieldname);
		}
	});

	const items_grid = frm.get_field("items") && frm.get_field("items").grid;
	if (items_grid) {
		frm.set_df_property("items", "read_only", is_reviewer_locked ? 1 : 0);
		items_grid.cannot_add_rows = is_reviewer_locked;
		items_grid.cannot_delete_rows = is_reviewer_locked;
		[
			"rate",
			"base_rate",
			"quantity",
			"discount_percent",
			"equipment",
			"item_name",
			"taxable_amount",
			"tax_amount",
			"total_amount",
		].forEach((fieldname) => {
			items_grid.update_docfield_property(
				fieldname,
				"read_only",
				is_reviewer_locked ? 1 : 0,
			);
		});
		items_grid.refresh();
	}

	bind_workflow_action_guard(frm);
	update_save_before_forward_guard(frm);
}

function toggle_payment_section(frm) {
	const user_roles = frappe.user_roles || [];
	const has_accounts_or_admin =
		user_roles.includes("Accounts User") ||
		user_roles.includes("Accounts Manager") ||
		user_roles.includes("System Manager") ||
		user_roles.includes("Administrator") ||
		frappe.session.user === "Administrator";

	const state = frm.doc.workflow_state || "Draft";
	// Backend rule: payment status can only be modified AFTER verification (i.e. Verified or Approved)
	// and only by authorized accounts/admin roles.
	// In Draft or Generated (Yet to be Verified) stages, it is strictly read-only and greyed out.
	const is_allowed =
		!["Draft", "Generated (Yet to be Verified)", "Generated (Yet to be Approved)"].includes(state) &&
		has_accounts_or_admin;

	const target_fields = [
		"advance_paid",
		"balance_due",
		"advance_percentage",
		"payment_terms",
		"advance_amount",
		"company_bank",
	];

	target_fields.forEach((field) => {
		if (frm.get_field(field)) {
			frm.set_df_property(field, "read_only", is_allowed ? 0 : 1);
			frm.refresh_field(field);
		}
	});
	["payment_status", "payment_pending", "payment_partially_paid", "payment_fully_paid"].forEach(
		(field) => {
			if (frm.get_field(field)) {
				frm.set_df_property(field, "read_only", 1);
				frm.refresh_field(field);
			}
		},
	);
}

function lock_price_inputs_for_reviewers(frm) {
	apply_dynamic_field_locks(frm);
}

function render_po_payment_progress(frm) {
	if (!frm) return;
	const $form_top = (frm.layout && frm.layout.wrapper)
		? $(frm.layout.wrapper)
		: $(frm.wrapper).find(".form-layout");
	if (!$form_top.length) return;
	$form_top.find("#po-payment-progress-card").remove();
	if (!frm.doc || frm.doc.__islocal || !frm.doc.name || frm.doc.docstatus === 2) {
		return;
	}

	frappe.call({
		method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.get_po_payment_overview",
		args: { po_name: frm.doc.name },
		callback: function (r) {
			if (!r || !r.message) return;
			const $target = (frm.layout && frm.layout.wrapper)
				? $(frm.layout.wrapper)
				: $(frm.wrapper).find(".form-layout");
			if (!$target.length) return;
			const s = r.message;
			const cur = s.currency || frm.doc.currency || "INR";
			const money = (v) => format_currency(flt(v, 2), cur);
			const grand = flt(s.grand_total, 2);
			const paid = flt(s.total_paid, 2);
			const cleared = flt(s.cleared_paid, 2);
			const pending = flt(s.draft_paid, 2);
			const balance = flt(s.balance_due, 2);
			const prep = s.clerk_preparation || null;
			const req = s.payment_request || null;
			const due_now = prep ? flt(prep.net_payable, 2) : req ? flt(req.requested_amount, 2) : balance;
			const pct = grand > 0 ? Math.min(100, Math.max(0, Math.round((paid / grand) * 100))) : 0;

			const bar_color = pct >= 100 ? "#16a34a" : pct > 0 ? "#2563eb" : "#94a3b8";
			const status_text = frappe.utils.escape_html(s.payment_status || "Pending");
			const status_bg =
				status_text === "Fully Paid"
					? "#dcfce7; color:#166534;"
					: status_text === "Pending"
						? "#f1f5f9; color:#475569;"
						: "#dbeafe; color:#1d4ed8;";

			const sub_paid =
				pending > 0
					? `${money(cleared)} cleared + ${money(pending)} draft`
					: __("All recorded payments cleared");

			const pi_link = req && req.pi_attachment
				? ` · <a href="${frappe.utils.escape_html(req.pi_attachment)}" target="_blank" style="color:#1d4ed8;text-decoration:underline;">${__("View Vendor PI")}</a>`
				: "";
			const req_line = req
				? `<div style="margin-top:8px;padding:6px 10px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:6px;font-size:11.5px;color:#1e3a8a;">
					<strong>${__("Active Payment Request")}:</strong> ${money(req.requested_amount)} (${flt(req.requested_percentage, 2)}%)
					${req.payment_term ? ` · ${frappe.utils.escape_html(req.payment_term)}` : ""}
					${req.remarks ? ` · <em>${frappe.utils.escape_html(req.remarks)}</em>` : ""}${pi_link}
				</div>`
				: "";

			const sched_rows = (s.schedule || [])
				.map(
					(m) => `<tr>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;">${frappe.utils.escape_html(m.payment_term || "Instalment")}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;">${frappe.utils.escape_html(m.due_date || "—")}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${flt(m.portion, 2)}%</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${money(m.amount)}</td>
					</tr>`,
				)
				.join("");

			const pay_rows = (s.payments || [])
				.map(
					(p) => `<tr>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;">${frappe.utils.escape_html(p.posting_date)}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;"><a href="/app/payment-entry/${encodeURIComponent(p.name)}">${frappe.utils.escape_html(p.name)}</a></td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;">${frappe.utils.escape_html(p.mode_of_payment || "—")}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;">${frappe.utils.escape_html(p.reference_no || "—")}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${money(p.gross_amount)}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;color:#b45309;">${money(p.deduction_amount)}</td>
						<td style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;color:#15803d;font-weight:600;">${money(p.net_paid)}</td>
					</tr>`,
				)
				.join("");

			const history_html =
				pay_rows || sched_rows
					? `<details style="margin-top:10px;font-size:11.5px;" ${pay_rows ? "open" : ""}>
						<summary style="cursor:pointer;font-weight:600;color:#334155;margin-bottom:6px;">${__("Payment Schedule & Full Payment History")}</summary>
						${sched_rows ? `<div style="margin-bottom:8px;overflow-x:auto;"><table style="width:100%;border-collapse:collapse;background:#fff;"><thead><tr style="background:#f1f5f9;color:#475569;"><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:left;">${__("Term")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:left;">${__("Due Date")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">%</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${__("Amount")}</th></tr></thead><tbody>${sched_rows}</tbody></table></div>` : ""}
						${pay_rows ? `<div style="overflow-x:auto;"><table style="width:100%;border-collapse:collapse;background:#fff;"><thead><tr style="background:#14365d;color:#fff;"><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:left;">${__("Date")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:left;">${__("Voucher")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:left;">${__("Mode")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:left;">${__("UTR")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${__("Gross")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${__("TDS / Ded.")}</th><th style="padding:4px 8px;border:1px solid #e2e8f0;text-align:right;">${__("Net Paid")}</th></tr></thead><tbody>${pay_rows}</tbody></table></div>` : ""}
					</details>`
					: "";

			const card = $(`
				<div id="po-payment-progress-card" style="margin:14px 16px 14px 16px; padding:14px 18px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; color:#0f172a;">
					<div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:8px;">
						<div style="font-weight:700; font-size:12px; color:#0f172a; text-transform:uppercase; letter-spacing:0.4px;">
							${__("Payment Progress")} (${pct}%) · ${frappe.utils.escape_html(s.payment_workflow_status)}
						</div>
						<span style="padding:2px 10px; border-radius:12px; font-size:11px; font-weight:600; background:${status_bg}">
							${status_text}
						</span>
					</div>
					<div style="height:8px; width:100%; background:#e2e8f0; border-radius:999px; overflow:hidden; margin-bottom:10px;">
						<div style="height:100%; width:${pct}%; background:${bar_color}; transition:width 0.3s ease;"></div>
					</div>
					<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(120px, 1fr)); gap:10px; font-size:12px;">
						<div>
							<div style="color:#64748b; font-size:11px;">${__("PO Grand Total")}</div>
							<div style="font-weight:700; color:#0f172a;">${money(grand)}</div>
						</div>
						<div>
							<div style="color:#64748b; font-size:11px;">${__("Amount Due")}</div>
							<div style="font-weight:700; color:#1d4ed8;">${money(due_now)}</div>
						</div>
						<div>
							<div style="color:#64748b; font-size:11px;">${__("Amount Paid")}</div>
							<div style="font-weight:700; color:#15803d;">${money(paid)}</div>
							<div style="color:#64748b; font-size:10px;">${sub_paid}</div>
						</div>
						<div>
							<div style="color:#64748b; font-size:11px;">${__("Remaining Balance")}</div>
							<div style="font-weight:700; color:${balance > 0 ? "#dc2626" : "#15803d"};">${money(balance)}</div>
						</div>
					</div>
					${req_line}
					${history_html}
				</div>
			`);

			$target.find("#po-payment-progress-card").remove();
			const $cancel = $target.find("#po-cancelled-banner");
			if ($cancel.length) {
				$cancel.after(card);
			} else {
				$target.prepend(card);
			}
		},
	});
}

function render_cumulative_breakdown(frm) {
	const currency = frm.doc.currency || "USD";
	const currency_sym = currency === "USD" ? "$" : currency === "INR" ? "₹" : currency + " ";
	const is_usd = currency === "USD";
	const is_internal = (frm.doc.po_type || "") === "Internal PO";

	const items_total = flt(frm.doc.cumulative_items_total || frm.doc.taxable_value, 2);
	const tax_amount = flt(frm.doc.tax_amount, 2);
	const cum_after_tax = flt(frm.doc.cumulative_after_tax || items_total + tax_amount, 2);
	const freight = flt(frm.doc.freight, 2);
	const insurance = flt(frm.doc.insurance, 2);
	const packing = flt(frm.doc.packing_charges, 2);
	const other = flt(frm.doc.other_charges, 2);
	const logistics_cost = flt(frm.doc.logistics_cost || freight + insurance + packing + other, 2);
	const cum_after_logistics = flt(
		frm.doc.cumulative_after_logistics || cum_after_tax + logistics_cost,
		2,
	);
	const margin_pct = flt(frm.doc.internal_margin_percentage, 2);
	const margin_amt = flt(frm.doc.internal_margin_amount, 2);
	const grand_total = flt(frm.doc.grand_total, 2);
	const advance_pct = flt(frm.doc.advance_percentage, 2);
	const advance_amt = flt(frm.doc.advance_amount, 2);
	const balance_due = flt(frm.doc.balance_due, 2);
	const payment_status = frm.doc.payment_status || "Pending";

	const fmt = (num) => {
		return `${currency_sym} ${flt(num, 2).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
	};

	let tax_desc = "";
	if (is_usd) {
		tax_desc =
			'<span class="text-muted" style="font-size: 11px;">(0.00 - Foreign Currency / USD Pricing)</span>';
	} else if (is_internal) {
		tax_desc =
			'<span class="text-muted" style="font-size: 11px;">(0.00 - Internal Transfer)</span>';
	} else if (frm.doc.is_lut_applicable) {
		tax_desc = '<span class="badge badge-warning" style="font-size: 10px;">LUT 0.1%</span>';
	} else if (frm.doc.gst_type) {
		tax_desc = `<span class="badge badge-info" style="font-size: 10px;">${frm.doc.gst_type}</span>`;
	}

	const status_badge_bg =
		payment_status === "Fully Paid"
			? "#dcfce7; color: #15803d; border: 1px solid #86efac;"
			: payment_status === "Pending"
				? "#fef3c7; color: #b45309; border: 1px solid #fde68a;"
				: "#e0e7ff; color: #3730a3; border: 1px solid #c7d2fe;";

	let html = `
		<div class="cumulative-summary-card" style="margin-bottom: 20px; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.04); overflow: hidden;">
			<div style="background: linear-gradient(135deg, #1e293b 0%, #334155 100%); color: #ffffff; padding: 12px 16px; display: flex; justify-content: space-between; align-items: center;">
				<div>
					<span style="font-size: 14px; font-weight: 700; letter-spacing: 0.3px;">
						<i class="fa fa-calculator" style="margin-right: 8px; color: #38bdf8;"></i> Cumulative Amount &amp; Cost Breakdown
					</span>
					<span style="font-size: 11px; color: #94a3b8; margin-left: 8px;">(${currency})</span>
				</div>
				<div style="text-align: right;">
					<span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: #cbd5e1;">Cumulative Grand Total:</span>
					<span style="font-size: 18px; font-weight: 700; color: #34d399; margin-left: 6px;">${fmt(grand_total)}</span>
				</div>
			</div>

			<div style="padding: 16px;">
				<div class="row" style="display: flex; flex-wrap: wrap; margin: 0 -8px;">
					<!-- Column 1: Progressive Running Totals -->
					<div class="col-md-7" style="padding: 0 8px; flex: 1.2; min-width: 290px;">
						<div style="border: 1px solid #f1f5f9; border-radius: 6px; background: #f8fafc; padding: 12px;">
							<div style="font-weight: 600; font-size: 12px; color: #475569; margin-bottom: 10px; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px;">
								<i class="fa fa-list-ol" style="color: #3b82f6; margin-right: 6px;"></i> Running Cumulative Progression
							</div>

							<div style="display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px;">
								<span style="color: #64748b;">1. Line Items Taxable Subtotal:</span>
								<strong style="color: #1e293b;">${fmt(items_total)}</strong>
							</div>

							<div style="display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px;">
								<span style="color: #64748b;">2. Taxes / GST: ${tax_desc}</span>
								<span style="color: #1e293b;">${fmt(tax_amount)}</span>
							</div>

							<div style="display: flex; justify-content: space-between; padding: 6px 8px; font-size: 12px; background: #e2e8f0; border-radius: 4px; margin: 4px 0; font-weight: 600;">
								<span style="color: #334155;">&rarr; Cumulative Running Total (After Tax):</span>
								<span style="color: #0f172a;">${fmt(cum_after_tax)}</span>
							</div>

							<div style="display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px;">
								<span style="color: #64748b;">3. Logistics &amp; Incidental Charges:</span>
								<span style="color: #1e293b;">+ ${fmt(logistics_cost)}</span>
							</div>
							<div style="font-size: 11px; color: #94a3b8; padding-left: 12px; margin-bottom: 4px;">
								Freight: ${fmt(freight)} &bull; Insurance: ${fmt(insurance)} &bull; Packing: ${fmt(packing)} &bull; Other: ${fmt(other)}
							</div>

							<div style="display: flex; justify-content: space-between; padding: 6px 8px; font-size: 12px; background: #e2e8f0; border-radius: 4px; margin: 4px 0; font-weight: 600;">
								<span style="color: #334155;">&rarr; Cumulative Running Total (After Logistics):</span>
								<span style="color: #0f172a;">${fmt(cum_after_logistics)}</span>
							</div>

							${is_internal
			? `
							<div style="display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px;">
								<span style="color: #64748b;">4. Internal Margin (${margin_pct}%):</span>
								<span style="color: #1e293b;">+ ${fmt(margin_amt)}</span>
							</div>
							`
			: ""
		}

							<div style="display: flex; justify-content: space-between; padding: 8px 10px; font-size: 13px; background: #dbeafe; border: 1px solid #bfdbfe; border-radius: 4px; margin-top: 8px; font-weight: 700;">
								<span style="color: #1e40af;">Final Cumulative Amount (Grand Total):</span>
								<span style="color: #1e40af;">${fmt(grand_total)}</span>
							</div>
						</div>
					</div>

					<!-- Column 2: Payment Settlement -->
					<div class="col-md-5" style="padding: 0 8px; flex: 0.8; min-width: 240px;">
						<div style="border: 1px solid #f1f5f9; border-radius: 6px; background: #f8fafc; padding: 12px; height: 100%; display: flex; flex-direction: column; justify-content: space-between;">
							<div>
								<div style="font-weight: 600; font-size: 12px; color: #475569; margin-bottom: 10px; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px;">
									<i class="fa fa-credit-card" style="color: #10b981; margin-right: 6px;"></i> Payment Terms &amp; Status
								</div>

								<div style="margin-bottom: 10px;">
									<div style="font-size: 11px; color: #64748b; margin-bottom: 2px;">Payment Status</div>
									<span class="badge" style="padding: 4px 10px; font-size: 11px; font-weight: 600; background: ${status_badge_bg} border-radius: 12px;">
										${payment_status}
									</span>
								</div>

								<div style="display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px;">
									<span style="color: #64748b;">Advance Requirement (${advance_pct}%):</span>
									<strong style="color: #0f172a;">${fmt(advance_amt)}</strong>
								</div>

								<div style="display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px;">
									<span style="color: #64748b;">Balance Payable:</span>
									<strong style="color: ${balance_due > 0 ? "#b91c1c" : "#15803d"};">${fmt(balance_due)}</strong>
								</div>
							</div>

							<div style="margin-top: 14px; padding: 8px; background: #ffffff; border: 1px dashed #cbd5e1; border-radius: 4px; font-size: 11px; color: #64748b;">
								<i class="fa fa-info-circle" style="color: #3b82f6;"></i>
								${is_usd ? "USD pricing detected. Zero-rated/foreign export without Indian GST." : frm.doc.is_lut_applicable ? "Supplied under LUT (0.1% GST Merchant Export)." : "Standard domestic GST policy applied."}
							</div>
						</div>
					</div>
				</div>
			</div>
		</div>
	`;

	frm.toggle_display("sec_cumulative_breakdown", true);
	frm.toggle_display("cumulative_breakdown_html", true);
	if (frm.fields_dict && frm.fields_dict.cumulative_breakdown_html) {
		frm.fields_dict.cumulative_breakdown_html.df.options = html;
		if (frm.fields_dict.cumulative_breakdown_html.$wrapper) {
			frm.fields_dict.cumulative_breakdown_html.$wrapper
				.removeClass("hide-control hide")
				.show()
				.html(html);
		}
	}
	const $sec = $(frm.wrapper).find('[data-fieldname="sec_cumulative_breakdown"]');
	if ($sec.length) {
		$sec.removeClass("hide-control hide empty-section").show();
		$sec.find(".section-body").removeClass("hide").show();
	}
}

function sync_payment_status_display(frm) {
	const status = frm.doc.payment_status || "Pending";
	const status_values = {
		payment_pending: status === "Pending" ? 1 : 0,
		payment_partially_paid: ["Advance Paid", "Partially Paid"].includes(status) ? 1 : 0,
		payment_fully_paid: status === "Fully Paid" ? 1 : 0,
	};

	Object.entries(status_values).forEach(([fieldname, value]) => {
		if (frm.doc[fieldname] !== value) {
			frm.set_value(fieldname, value);
		}
	});
}

function bind_workflow_action_guard(frm) {
	if (!frm.wrapper) return;

	frm.wrapper.off("input.vpo-workflow-guard change.vpo-workflow-guard");
	frm.wrapper.on("input.vpo-workflow-guard change.vpo-workflow-guard", function () {
		update_save_before_forward_guard(frm);
	});
}

function update_save_before_forward_guard(frm) {
	if (!frm.page || !frm.page.wrapper) return;

	const is_dirty = Boolean(
		(frm.is_dirty && frm.is_dirty()) || frm.doc.__unsaved || frm.doc.__islocal,
	);

	const forward_btn = frm.page.wrapper
		.find(
			'[data-label="Send%20Forward"], [data-label="Send Forward"], button:contains("Send Forward")',
		)
		.filter(function () {
			const label = $(this).attr("data-label");
			const text = $(this).text().trim();
			return (
				text === __("Send Forward") ||
				label === "Send Forward" ||
				label === "Send%20Forward"
			);
		});

	if (forward_btn.length) {
		if (is_dirty) {
			forward_btn
				.prop("disabled", true)
				.addClass("disabled")
				.attr("aria-disabled", "true")
				.attr("title", __("Please save changes before sending forward."));
		} else {
			forward_btn
				.prop("disabled", false)
				.removeClass("disabled")
				.attr("aria-disabled", "false")
				.removeAttr("title");
		}
	}
}

const update_workflow_action_buttons = update_save_before_forward_guard;

function render_sidebar_custom_info(frm) {
	if (!frm.sidebar || !frm.sidebar.sidebar) return;

	const sidebar_menu = frm.sidebar.sidebar.find(".sidebar-menu");
	if (!sidebar_menu.length) return;

	// Clear any previously appended custom info
	sidebar_menu.find(".custom-sidebar-info").remove();

	// 1. Revision Number
	const revision = frm.doc.revision;
	if (revision !== undefined && revision !== null) {
		sidebar_menu.append(`
            <li class="custom-sidebar-info" style="border-top: 1px dashed var(--border-color); margin-top: 8px; padding-top: 8px;">
                <strong>${__("Revision No")}:</strong> ${revision}
            </li>
        `);
	}

	// 2. Remarks (if any)
	if (frm.doc.remarks) {
		sidebar_menu.append(`
            <li class="custom-sidebar-info" style="margin-top: 4px;">
                <strong>${__("Remarks")}:</strong> <br><span class="text-muted">${frappe.utils.escape_html(frm.doc.remarks)}</span>
            </li>
        `);
	}

	// 3. Verifier Comments (if any)
	if (frm.doc.verifier_comments) {
		sidebar_menu.append(`
            <li class="custom-sidebar-info" style="margin-top: 4px;">
                <strong>${__("Verifier Comments")}:</strong> <br><span class="text-muted">${frappe.utils.escape_html(frm.doc.verifier_comments)}</span>
            </li>
        `);
	}

	// 4. Approver Comments (if any)
	if (frm.doc.approver_comments) {
		sidebar_menu.append(`
            <li class="custom-sidebar-info" style="margin-top: 4px;">
                <strong>${__("Approver Comments")}:</strong> <br><span class="text-muted">${frappe.utils.escape_html(frm.doc.approver_comments)}</span>
            </li>
        `);
	}
}

function handle_shipment_type_change(frm) {
	let shipment_type = frm.doc.shipment_type;
	let subtype_options = [];

	if (shipment_type === "Containerized") {
		subtype_options = [
			"",
			"20 gp container",
			"40 gp container",
			"20 hq container",
			"40 hq container",
			"20 SOC container",
			"40 SOC container",
		];
	} else if (shipment_type === "Flat Rack") {
		subtype_options = ["", "20 Flat track", "40 Flat track"];
	} else if (shipment_type === "Oversized") {
		subtype_options = ["", "20 ODC", "40 ODC"];
	}

	if (subtype_options.length > 0) {
		frm.set_df_property("shipment_subtype", "options", subtype_options.join("\n"));
		frm.set_df_property("shipment_subtype", "hidden", 0);
		frm.set_df_property("shipment_subtype", "reqd", 1);
	} else {
		frm.set_value("shipment_subtype", "");
		frm.set_df_property("shipment_subtype", "hidden", 1);
		frm.set_df_property("shipment_subtype", "reqd", 0);
	}
}

function render_workflow_activity_history(frm) {
	if (!frm || !frm.doc || frm.doc.__islocal || !frm.doc.name) {
		$(frm.wrapper).find('[data-fieldname="sec_workflow_history"]').hide();
		return;
	}

	const $sec = $(frm.wrapper).find('[data-fieldname="sec_workflow_history"]');
	$sec.removeClass("hide-control hide").show();
	$sec.find(".section-body").removeClass("hide").show();

	frappe.call({
		method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.get_workflow_activity_history",
		args: { docname: frm.doc.name },
		callback: function (r) {
			let html = "";
			if (r.message && r.message.length > 0) {
				html = `
                    <div style="margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; padding: 8px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;">
                        <span style="font-weight: 600; font-size: 12px; color: #1e293b;">
                            <i class="fa fa-history" style="margin-right: 5px; color: #2563eb;"></i> PO Approval &amp; Activity Audit Trail (${r.message.length} events)
                        </span>
                        <button type="button" class="btn btn-xs btn-default btn-export-excel" style="font-weight: 600; font-size: 11px; padding: 4px 10px; background: #ffffff; color: #15803d; border: 1px solid #86efac; border-radius: 4px;">
                            <i class="fa fa-file-excel-o" style="margin-right: 4px; color: #16a34a;"></i> Export to Excel (CSV)
                        </button>
                    </div>
                    <div class="table-responsive" style="border: 1px solid #cbd5e1; border-radius: 6px; overflow: hidden; box-shadow: 0 1px 2px rgba(0,0,0,0.05);">
                        <table class="table table-bordered table-condensed table-hover" style="margin: 0; background: #fff; font-size: 12px; color: #1e293b; width: 100%; border-collapse: collapse;">
                            <thead>
                                <tr style="background: #1e3a5f; color: #ffffff; font-weight: 600;">
                                    <th style="width: 40px; text-align: center; padding: 8px 6px; border: 1px solid #334e68;">#</th>
                                    <th style="width: 135px; padding: 8px 8px; border: 1px solid #334e68;">Date &amp; Time</th>
                                    <th style="width: 175px; padding: 8px 8px; border: 1px solid #334e68;">User</th>
                                    <th style="width: 190px; padding: 8px 8px; border: 1px solid #334e68;">Stage &amp; Action</th>
                                    <th style="padding: 8px 10px; border: 1px solid #334e68;">Changes Made</th>
                                    <th style="width: 170px; padding: 8px 8px; border: 1px solid #334e68;">Remarks / Notes</th>
                                </tr>
                            </thead>
                            <tbody>
                `;
				r.message.forEach((row, idx) => {
					let rowBg = idx % 2 === 0 ? "#ffffff" : "#f8fafc";
					let changesHtml = "";
					if (row.changes && row.changes.length > 0) {
						changesHtml =
							'<div style="max-height: 140px; overflow-y: auto;"><ul style="margin: 0; padding-left: 16px; font-size: 11px; line-height: 1.6; color: #334155;">';
						row.changes.forEach((chg) => {
							let fieldName = frappe.utils.escape_html(chg.field || "");
							let oldVal = frappe.utils.escape_html(chg.old || "");
							let newVal = frappe.utils.escape_html(chg.new || "");
							if (oldVal !== "—" && newVal !== "—") {
								changesHtml += `<li><strong>${fieldName}:</strong> <del style="color: #b91c1c; text-decoration: line-through;">${oldVal}</del> → <span style="color: #15803d; font-weight: 600;">${newVal}</span></li>`;
							} else if (newVal !== "—") {
								changesHtml += `<li><strong>${fieldName}:</strong> <span style="color: #15803d; font-weight: 600;">${newVal}</span></li>`;
							} else if (chg.text) {
								changesHtml += `<li>${frappe.utils.escape_html(chg.text)}</li>`;
							} else {
								changesHtml += `<li><strong>${fieldName}</strong></li>`;
							}
						});
						changesHtml += "</ul></div>";
					} else {
						changesHtml =
							'<span style="color: #94a3b8; font-style: italic;">No field modifications</span>';
					}

					html += `
                        <tr style="background: ${rowBg};">
                            <td style="padding: 8px 6px; border-top: 1px solid #e2e8f0; text-align: center; color: #64748b; vertical-align: top; font-weight: 500;">${row.no}</td>
                            <td style="padding: 8px 8px; border-top: 1px solid #e2e8f0; font-size: 11px; color: #475569; vertical-align: top; white-space: nowrap;">${row.datetime}</td>
                            <td style="padding: 8px 8px; border-top: 1px solid #e2e8f0; vertical-align: top;">
                                <div style="font-weight: 600; color: #0f172a;">${frappe.utils.escape_html(row.user)}</div>
                                <div style="font-size: 10px; color: #64748b;">${frappe.utils.escape_html(row.email)}</div>
                            </td>
                            <td style="padding: 8px 8px; border-top: 1px solid #e2e8f0; vertical-align: top;">
                                <span style="display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 10px; font-weight: 600; background: #e0e7ff; color: #3730a3;">${frappe.utils.escape_html(row.state || "Draft")}</span>
                                <div style="font-size: 11px; font-weight: 600; color: #1e293b; margin-top: 4px;">${frappe.utils.escape_html(row.action || "")}</div>
                            </td>
                            <td style="padding: 8px 10px; border-top: 1px solid #e2e8f0; vertical-align: top;">${changesHtml}</td>
                            <td style="padding: 8px 8px; border-top: 1px solid #e2e8f0; white-space: pre-wrap; word-wrap: break-word; color: #334155; vertical-align: top;">${row.remarks ? frappe.utils.escape_html(row.remarks) : '<span style="color:#cbd5e1;">—</span>'}</td>
                        </tr>
                    `;
				});
				html += `
                            </tbody>
                        </table>
                    </div>
                `;
			} else {
				html = `
					<div style="padding: 18px; text-align: center; color: #64748b; font-style: italic; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 6px;">
						<i class="fa fa-info-circle" style="margin-right: 5px; color: #3b82f6;"></i> No audit trail records found for this Purchase Order yet.
					</div>
				`;
			}

			// Render directly into DOM
			let rendered = false;
			frm.toggle_display("sec_workflow_history", true);
			frm.toggle_display("workflow_history_html", true);

			const $sec = $(frm.wrapper).find('[data-fieldname="sec_workflow_history"]');
			if ($sec.length) {
				$sec.removeClass("hide-control hide empty-section").show();
				$sec.find(".section-body").removeClass("hide").show();
			}

			if (frm.fields_dict && frm.fields_dict.workflow_history_html) {
				frm.fields_dict.workflow_history_html.df.options = html;
				if (frm.fields_dict.workflow_history_html.$wrapper) {
					frm.fields_dict.workflow_history_html.$wrapper
						.removeClass("hide-control hide")
						.show()
						.html(html);
					rendered = true;
				}
			}

			const $secBody = $(frm.wrapper).find(
				'[data-fieldname="sec_workflow_history"] .section-body',
			);
			if ($secBody.length && (!rendered || !$secBody.find(".table-responsive").length)) {
				$secBody.empty().html(html);
			}

			// Bind click event to export button
			setTimeout(() => {
				$(frm.wrapper)
					.find(".btn-export-excel")
					.off("click")
					.on("click", function () {
						export_history_to_excel(frm.doc.name, r.message || []);
					});
			}, 100);
		},
	});
}

function export_history_to_excel(po_name, data) {
	let csv = "No,Date & Time,User Name,User Email,Stage,Action,Changes Made,Remarks / Comments\n";
	data.forEach((row) => {
		let remarks = (row.remarks || "").replace(/"/g, '""');
		let user = (row.user || "").replace(/"/g, '""');
		let action = (row.action || "").replace(/"/g, '""');
		let state = (row.state || "").replace(/"/g, '""');
		let changesText = (row.changes || [])
			.map((c) => c.text || `${c.field}: ${c.old} -> ${c.new}`)
			.join(" | ")
			.replace(/"/g, '""');
		csv += `${row.no},"${row.datetime}","${user}","${row.email}","${state}","${action}","${changesText}","${remarks}"\n`;
	});

	const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
	const link = document.createElement("a");
	if (link.download !== undefined) {
		const url = URL.createObjectURL(blob);
		link.setAttribute("href", url);
		link.setAttribute("download", `${po_name}_audit_trail.csv`);
		link.style.visibility = "hidden";
		document.body.appendChild(link);
		link.click();
		document.body.removeChild(link);
	}
}

function set_quotation_governance_access(frm, state) {
	const is_locked = !frm.is_new() && state !== "Draft";
	["quotations", "quotation_comparison_sheet"].forEach((fieldname) => {
		frm.set_df_property(fieldname, "read_only", is_locked ? 1 : 0);
	});

	const quotation_grid = frm.get_field("quotations") && frm.get_field("quotations").grid;
	if (quotation_grid) {
		quotation_grid.cannot_add_rows = is_locked;
		quotation_grid.cannot_delete_rows = is_locked;
		quotation_grid.refresh();
	}
}

function render_quotation_attachments(frm) {
	const quotation_field = frm.get_field("quotations");
	if (!quotation_field || !quotation_field.$wrapper) return;

	quotation_field.$wrapper.find(".quotation-attachments-panel").remove();

	const attachments = (frm.doc.quotations || []).filter((row) => row.quotation_pdf);
	if (!attachments.length) return;

	const rows = attachments
		.map((row) => {
			const supplier = frappe.utils.escape_html(row.supplier || __("Vendor"));
			const file_url = frappe.utils.escape_html(row.quotation_pdf);
			const file_name = frappe.utils.escape_html(
				row.quotation_pdf.split("/").pop() || __("Quotation file"),
			);

			return `
            <li>
                <strong>${supplier}</strong>
                <a href="${file_url}" target="_blank" rel="noopener noreferrer">${file_name}</a>
            </li>
        `;
		})
		.join("");

	quotation_field.$wrapper.append(`
        <div class="quotation-attachments-panel form-grid-container" style="margin-top: 12px;">
            <div class="form-section-heading">${__("Quotation Attachments")}</div>
            <ul class="list-unstyled" style="margin-bottom: 0;">
                ${rows}
            </ul>
        </div>
    `);
}

function set_entity_policy_filters(frm) {
	const sri_entity = "Sarveksha Realty and Inframine LLP";
	if (frm.doc.po_type === "Internal PO") {
		frm.set_query("vendor", () => ({ filters: { supplier_name: sri_entity, disabled: 0 } }));
		frm.set_query("company", () => ({ filters: [["name", "!=", sri_entity]] }));
		return;
	}

	frm.set_query("vendor", () => ({ filters: { disabled: 0 } }));
	frm.set_query("company", () => ({}));
}

function send_payment_proof_to_vendor(frm) {
	const po_ref = frm.doc.ref_number || frm.doc.name;
	const vendor = frm.doc.vendor;

	// Resolve vendor email and payment proof attachment
	frappe.db.get_value("Supplier", vendor, ["supplier_name", "email_id"]).then((r) => {
		const vendor_name = (r && r.message && r.message.supplier_name) || vendor;
		let vendor_email = (r && r.message && r.message.email_id) || "";

		// Fetch Payment Proof PDF from attachments
		frappe.db
			.get_list("File", {
				filters: {
					attached_to_doctype: frm.doc.doctype,
					attached_to_name: frm.doc.name,
				},
				fields: ["name", "file_name", "file_url", "is_private"],
				order_by: "creation desc",
			})
			.then((files) => {
				const attachments = [];
				if (files && files.length > 0) {
					const proof_file = files.find(
						(f) =>
							f.file_name &&
							(f.file_name.includes("Payment_Proof") ||
								f.file_name.toLowerCase().includes("payment")),
					);
					if (proof_file) {
						attachments.push(proof_file);
					} else {
						attachments.push(files[0]);
					}
				}

				const formatted_amount = frappe.format(frm.doc.grand_total, {
					fieldtype: "Currency",
					currency: frm.doc.currency,
				});

				const message =
					`<p>Dear ${vendor_name},</p>` +
					`<p>We are pleased to inform you that payment for Purchase Order <b>${po_ref}</b> has been successfully executed and transferred.</p>` +
					`<p>Please find attached the official <b>Payment Receipt Proof / Bank Advice</b> for your accounting reconciliation and dispatch records.</p>` +
					`<table style="border-collapse: collapse; width: 100%; max-width: 480px; margin: 12px 0; border: 1px solid #e2e8f0; font-size: 13px;">` +
					`<tr style="background:#f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">PO Reference:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">${po_ref}</td></tr>` +
					`<tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Amount Paid:</td><td style="padding: 6px 10px; font-weight: bold; color: #0f766e; border: 1px solid #e2e8f0;">${frm.doc.currency || "USD"} ${formatted_amount}</td></tr>` +
					`<tr style="background:#f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Payment Date:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">${frappe.datetime.get_today()}</td></tr>` +
					`<tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Status:</td><td style="padding: 6px 10px; font-weight: bold; color: #059669; border: 1px solid #e2e8f0;">Paid</td></tr>` +
					`</table>` +
					`<p>Kindly acknowledge receipt of this payment advice and update our team with the shipment and tracking details.</p>` +
					`<br><p>Best regards,<br><b>Sarveksha Procurement Team</b></p>`;

				new frappe.views.CommunicationComposer({
					doc: frm.doc,
					subject: `Payment Advice: Sarveksha PO ${po_ref} - Funds Transferred`,
					recipients: vendor_email,
					message: message,
					attachments: attachments,
				});
			});
	});
}


// ─── PAYMENT SCHEDULE HELPERS ─────────────────────────────────

function populate_payment_schedule(frm, terms) {
	frm.set_value("payment_schedule", []);
	if (!terms || !terms.length) return;

	const grand_total = flt(frm.doc.grand_total || 0);
	const n = terms.length;
	let allocated = 0;

	terms.forEach(function (term, idx) {
		let amount;
		if (idx < n - 1) {
			amount = flt(grand_total * (flt(term.invoice_portion) / 100.0), 2);
			allocated += amount;
		} else {
			amount = flt(grand_total - allocated, 2);
		}

		// Calculate due date
		const base_date = frm.doc.po_date || frappe.datetime.get_today();
		let due_date = base_date;
		const credit_days = term.credit_days || 0;
		if (credit_days > 0) {
			due_date = frappe.datetime.add_days(base_date, credit_days);
		}

		frm.add_child("payment_schedule", {
			payment_term: term.payment_term,
			description: term.description || "",
			invoice_portion: term.invoice_portion,
			credit_days: credit_days,
			due_date_based_on: term.due_date_based_on || "Day(s) after invoice date",
			payment_amount: amount,
			due_date: due_date,
			paid_amount: 0,
			outstanding: amount,
		});
	});

	frm.refresh_field("payment_schedule");
}

function recalculate_payment_schedule_amounts(frm) {
	const schedule = frm.doc.payment_schedule || [];
	if (!schedule.length) return;

	const grand_total = flt(frm.doc.grand_total || 0);
	const n = schedule.length;
	let allocated = 0;

	schedule.forEach(function (row, idx) {
		let amount;
		if (idx < n - 1) {
			amount = flt(grand_total * (flt(row.invoice_portion) / 100.0), 2);
			allocated += amount;
		} else {
			amount = flt(grand_total - allocated, 2);
		}
		const paid = flt(row.paid_amount || 0);
		const outstanding = flt(amount - paid, 2);
		row.payment_amount = amount;
		row.outstanding = outstanding;
		if (row.doctype && row.name) {
			frappe.model.set_value(row.doctype, row.name, "payment_amount", amount);
			frappe.model.set_value(row.doctype, row.name, "outstanding", outstanding);
		}
	});

	frm.refresh_field("payment_schedule");
}

// Accounts Clerk's payment preparation (amount due, TDS, deductions, net payable) saved on the PO.
function parse_clerk_payment_preparation(frm) {
	if (!frm.doc.clerk_payment_preparation) return null;
	try {
		return JSON.parse(frm.doc.clerk_payment_preparation);
	} catch (e) {
		return null;
	}
}

function clerk_preparation_html(prep, currency) {
	if (!prep) return "";
	const money = (v) => format_currency(flt(v, 2), currency);
	const row = (label, value, strong) =>
		`<div style="display:flex; justify-content:space-between; padding:2px 0;"><span style="color:#475569;">${label}</span><span style="${strong ? "font-weight:700; color:#0f172a;" : "color:#0f172a;"}">${value}</span></div>`;
	return `
		<div style="background:#f0fdf4; border:1px solid #bbf7d0; border-left:4px solid #16a34a; border-radius:6px; padding:10px 14px; margin-bottom:10px; font-size:12.5px;">
			<div style="font-weight:700; color:#166534; margin-bottom:6px;">${__("Prepared by Accounts Clerk")}${prep.prepared_by ? ` — ${frappe.utils.escape_html(prep.prepared_by)}` : ""}</div>
			${row(__("Amount Due"), money(prep.amount_due))}
			${row(__("TDS"), "− " + money(prep.tds_amount))}
			${row(__("Other Deductions") + (prep.deduction_reason ? ` (${frappe.utils.escape_html(prep.deduction_reason)})` : ""), "− " + money(prep.other_deductions))}
			<div style="border-top:1px dashed #86efac; margin:4px 0;"></div>
			${row(__("Net Payable"), money(prep.net_payable), true)}
			${prep.remarks ? `<div style="margin-top:6px; color:#334155;"><em>${__("Remarks:")} ${frappe.utils.escape_html(prep.remarks)}</em></div>` : ""}
		</div>`;
}

function show_clerk_payment_preparation_dialog(frm) {
	frappe.call({
		method: "sarveksha_erp.payment_tracking.payment_generator.get_clerk_payment_preparation",
		args: { po_name: frm.doc.name },
		freeze: true,
		freeze_message: __("Calculating payment due..."),
		callback: function (r) {
			if (!r.message) return;
			const s = r.message;
			const saved = s.saved || {};
			const money = (v) => format_currency(flt(v, 2), s.currency);

			const summary_html = `
				<div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:10px 14px; margin-bottom:8px; font-size:12.5px;">
					<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:8px;">
						<div><div style="color:#64748b; font-size:11px;">${__("Grand Total")}</div><div style="font-weight:700;">${money(s.grand_total)}</div></div>
						<div><div style="color:#64748b; font-size:11px;">${__("Already Paid")}</div><div style="font-weight:700; color:#059669;">${money(s.total_paid)}</div>
							${s.advance_amount > 0 ? `<div style="font-size:10.5px; color:#64748b;">${__("Advance paid: {0} of {1}", [money(s.advance_paid), money(s.advance_amount)])}</div>` : ""}</div>
						<div><div style="color:#64748b; font-size:11px;">${__("Balance")}</div><div style="font-weight:700; color:#dc2626;">${money(s.balance_due)}</div></div>
						<div><div style="color:#64748b; font-size:11px;">${__("Supplier TDS")}</div><div style="font-weight:700;">${s.tds_applicable ? flt(s.tds_percentage) + "%" : __("Not applicable")}</div></div>
					</div>
				</div>`;

			let req_info = null;
			if (frm.doc.payment_request_details) {
				try {
					req_info = JSON.parse(frm.doc.payment_request_details);
				} catch (e) {}
			}
			const req_banner = req_info
				? `<div style="background:#eff6ff; border:1px solid #bfdbfe; border-radius:6px; padding:8px 12px; margin-bottom:8px; font-size:12px; color:#1e3a8a;">
					<strong>${__("Procurement Payment Request")}:</strong> ${money(req_info.requested_amount)} (${flt(req_info.requested_percentage, 2)}%)
					${req_info.payment_term ? ` · ${frappe.utils.escape_html(req_info.payment_term)}` : ""}
					${req_info.remarks ? `<br><em>${__("Remarks")}: ${frappe.utils.escape_html(req_info.remarks)}</em>` : ""}
					${req_info.pi_attachment ? `<br><a href="${frappe.utils.escape_html(req_info.pi_attachment)}" target="_blank" style="color:#1d4ed8; font-weight:600; text-decoration:underline;">${__("Open Vendor Proforma Invoice (PI)")}</a>` : ""}
				</div>`
				: "";

			const grand_total = flt(s.grand_total, 2);
			// TDS is charged once on the PO total and stays open until it has actually been withheld on a Payment Entry.
			const tds_outstanding = flt(s.tds_outstanding, 2);
			const tds_open = !s.tds_already_settled && tds_outstanding > 0;
			const initial_amount_due =
				saved.amount_due != null
					? flt(saved.amount_due, 2)
					: req_info && flt(req_info.requested_amount, 2) > 0
						? flt(req_info.requested_amount, 2)
						: flt(s.suggested_amount_due, 2);
			const initial_payment_pct = grand_total > 0 ? flt((initial_amount_due / grand_total) * 100, 2) : 0;
			// TDS comes from the FY threshold engine: the rate applies to the PO's base value (before GST),
			// and only to the part of the vendor's FY base above the Supplier's TDS threshold.
			// Engine mode (supplier rate set): the clerk enters the rate and the amount follows.
			// Manual mode (no supplier rate): the % is applied to the PO base value.
			const tds_engine_mode = Boolean(s.tds_applicable) && !s.tds_manual;
			const tds_base_value = flt(s.tds_base_value, 2) || grand_total;
			const tds_rate_base = tds_engine_mode ? flt(s.tds_taxable_base, 2) : tds_base_value;
			const tds_already = flt(s.tds_deducted, 2);
			const tds_for_rate = (pct) => {
				const full = flt((tds_rate_base * flt(pct)) / 100, 2);
				return Math.max(flt((tds_engine_mode ? full - tds_already : full), 2), 0);
			};
			const initial_tds_pct = tds_engine_mode
				? flt(saved.tds_rate != null ? saved.tds_rate : s.tds_percentage, 2)
				: saved.tds_amount != null && tds_rate_base > 0
					? flt((flt(saved.tds_amount, 2) / tds_rate_base) * 100, 2)
					: 0;
			const initial_tds_amt = tds_open
				? tds_engine_mode
					? Math.min(saved.tds_amount != null ? flt(saved.tds_amount, 2) : flt(s.suggested_tds_amount, 2), tds_outstanding)
					: Math.min(flt(saved.tds_amount, 2), tds_outstanding)
				: 0;
			const tds_breakdown = tds_engine_mode
				? __("{0}: base value (pre-GST) {1}; vendor's FY base before this PO {2}; threshold {3} → taxable {4}.", [
						s.tds_financial_year || __("FY"),
						money(tds_base_value),
						money(s.tds_fy_base_before),
						flt(s.tds_threshold) > 0 ? money(s.tds_threshold) : __("none"),
						money(s.tds_taxable_base),
					])
				: "";
			const tds_description = tds_open && s.tds_manual
				? __("No TDS rate is set on this supplier. Enter the TDS % if it applies; it is applied to the base value before GST ({0}), charged once and withheld in this payment.", [money(tds_base_value)])
				: tds_open
				? `${__("Rate applied to the taxable base above the vendor's FY threshold.")} ${tds_breakdown}${
						tds_already > 0 ? ` ${__("{0} already withheld.", [money(tds_already)])}` : ""
					}`
				: tds_engine_mode && flt(s.tds_taxable_base, 2) <= 0
					? `${__("No TDS: the vendor's FY base is still within the threshold.")} ${tds_breakdown}`
					: tds_already > 0
						? __("TDS of {0} already withheld (not recurring).", [money(tds_already)])
						: __("TDS not applicable for this supplier.");
			const balance_due_now = flt(s.balance_due, 2);
			// Payment % is stored with 2 decimals, so recomputing the amount from it loses paise
			// (e.g. 12,820 of 35,400 = 36.2147% -> 36.21% -> 12,818.34). Keep the exact suggested
			// amount while the % is untouched, and snap to the remaining balance when the % only
			// differs from it by rounding.
			const amount_for_pct = (pct) => {
				pct = flt(pct, 2);
				if (pct === initial_payment_pct) return initial_amount_due;
				const amount = flt((grand_total * pct) / 100, 2);
				const tolerance = flt((grand_total * 0.005) / 100, 2) + 0.01;
				if (balance_due_now > 0 && Math.abs(amount - balance_due_now) <= tolerance) return balance_due_now;
				return amount;
			};

			// Starts true so onchange fired while defaults are applied (before `d` exists) is ignored.
			let syncing = true;
			const d = new frappe.ui.Dialog({
				title: __("Verify Taxes & Prepare Payment — {0}", [s.ref_number]),
				fields: [
					{ fieldname: "summary", fieldtype: "HTML", options: summary_html + req_banner },
					{
						fieldname: "payment_percentage",
						fieldtype: "Percent",
						label: __("Payment %"),
						default: initial_payment_pct,
						description: __("Percentage of complete PO Grand Total ({0}). Or enter the Amount Due directly.", [money(grand_total)]),
						onchange: () => !syncing && on_pct_change(),
					},
					{
						fieldname: "amount_due",
						fieldtype: "Currency",
						label: __("Amount Due Now ({0})", [s.currency]),
						default: initial_amount_due,
						reqd: 1,
						description: __("Remaining balance: {0}", [money(balance_due_now)]),
						onchange: () => !syncing && on_amount_change(),
					},
					{
						fieldname: "tds_percentage",
						fieldtype: "Percent",
						label: tds_engine_mode ? __("TDS Rate %") : __("TDS % (of base value)"),
						default: initial_tds_pct,
						read_only: tds_open ? 0 : 1,
						onchange: () => !syncing && on_tds_pct_change(),
						description: tds_description,
					},
					{
						fieldname: "tds_amount",
						fieldtype: "Currency",
						label: __("TDS Amount ({0})", [s.currency]),
						default: initial_tds_amt,
						// Engine mode: the amount is derived from the rate and the FY threshold.
						read_only: tds_open && !tds_engine_mode ? 0 : 1,
						onchange: () => !syncing && on_tds_amount_change(),
					},
					{ fieldname: "col_break", fieldtype: "Column Break" },
					{
						fieldname: "other_deductions",
						fieldtype: "Currency",
						label: __("Other Deductions ({0})", [s.currency]),
						default: flt(saved.other_deductions, 2),
						onchange: () => !syncing && recalc_clerk_dialog(),
					},
					{
						fieldname: "deduction_reason",
						fieldtype: "Data",
						label: __("Reason for Other Deductions"),
						default: saved.deduction_reason || "",
						depends_on: "eval:flt(doc.other_deductions) > 0",
					},
					{
						fieldname: "net_payable",
						fieldtype: "Currency",
						label: __("Net Payable ({0})", [s.currency]),
						read_only: 1,
						bold: 1,
					},
					{ fieldname: "sec_remarks", fieldtype: "Section Break" },
					{
						fieldname: "remarks",
						fieldtype: "Small Text",
						label: __("Remarks (advance adjusted, TDS, deductions)"),
						default: saved.remarks || "",
						reqd: 1,
					},
				],
				primary_action_label: __("Send to Accounts Manager"),
				primary_action(values) {
					const amount_due = flt(values.amount_due, 2);
					const tds_amount = tds_open ? flt(values.tds_amount, 2) : 0;
					const tds_cap = tds_engine_mode ? tds_for_rate(values.tds_percentage) : tds_outstanding;
					if (tds_amount > tds_cap + 0.01) {
						frappe.msgprint(__("TDS ({0}) cannot exceed the TDS still to withhold on this PO ({1}).", [money(tds_amount), money(tds_cap)]));
						return;
					}
					const deductions = tds_amount + flt(values.other_deductions, 2);
					if (amount_due <= 0) {
						frappe.msgprint(__("Enter a Payment % or an Amount Due greater than zero."));
						return;
					}
					if (amount_due > flt(s.balance_due, 2) + 0.01) {
						frappe.msgprint(__("Amount due ({0}) cannot exceed the remaining balance ({1}).", [money(amount_due), money(s.balance_due)]));
						return;
					}
					if (deductions > amount_due) {
						frappe.msgprint(__("TDS and other deductions cannot exceed the amount due."));
						return;
					}
					frappe
						.call({
							method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.clerk_verify_taxes_and_forward",
							args: {
								po_name: frm.doc.name,
								remarks: values.remarks || "",
								amount_due: amount_due,
								tds_amount: tds_amount,
								tds_rate: tds_open ? flt(values.tds_percentage, 2) : null,
								other_deductions: flt(values.other_deductions, 2),
								deduction_reason: values.deduction_reason || "",
							},
							freeze: true,
							freeze_message: __("Forwarding to Accounts Manager..."),
						})
						.then(() => {
							d.hide();
							frm.reload_doc();
							frappe.show_alert({ message: __("Payment details prepared and forwarded to Accounts Manager."), indicator: "green" });
						});
				},
			});

			// Payment % and Amount Due stay in sync both ways; Amount Due is what gets saved,
			// so tiny remainders (e.g. 1.66 = 0.0047%) can still be entered exactly.
			const recalc_clerk_dialog = () => {
				if (syncing) return;
				const tds_amt = tds_open ? flt(d.get_value("tds_amount"), 2) : 0;
				const amount_due = flt(d.get_value("amount_due"), 2);
				const other = flt(d.get_value("other_deductions"), 2);
				const net = Math.max(flt(amount_due - tds_amt - other, 2), 0);
				syncing = true;
				Promise.resolve(d.set_value("net_payable", net)).finally(() => (syncing = false));
			};
			const on_pct_change = () => {
				if (syncing) return;
				syncing = true;
				Promise.resolve(d.set_value("amount_due", amount_for_pct(d.get_value("payment_percentage")))).finally(() => {
					syncing = false;
					recalc_clerk_dialog();
				});
			};
			const on_tds_pct_change = () => {
				if (syncing) return;
				const pct = flt(d.get_value("tds_percentage"), 2);
				const amt = pct === initial_tds_pct ? initial_tds_amt : tds_for_rate(pct);
				syncing = true;
				Promise.resolve(d.set_value("tds_amount", amt)).finally(() => {
					syncing = false;
					recalc_clerk_dialog();
				});
			};
			const on_tds_amount_change = () => {
				if (syncing) return;
				const amt = flt(d.get_value("tds_amount"), 2);
				syncing = true;
				Promise.resolve(d.set_value("tds_percentage", tds_rate_base > 0 ? flt((amt / tds_rate_base) * 100, 2) : 0)).finally(() => {
					syncing = false;
					recalc_clerk_dialog();
				});
			};
			const on_amount_change = () => {
				if (syncing) return;
				const amount = flt(d.get_value("amount_due"), 2);
				syncing = true;
				Promise.resolve(d.set_value("payment_percentage", grand_total > 0 ? flt((amount / grand_total) * 100, 2) : 0)).finally(() => {
					syncing = false;
					recalc_clerk_dialog();
				});
			};
			d.show();
			syncing = false;
			recalc_clerk_dialog();
		},
	});
}

function show_payment_entry_generator_dialog(frm) {
	frappe.call({
		method: "sarveksha_erp.payment_tracking.payment_generator.get_po_payment_summary_for_generator",
		args: { po_name: frm.doc.name },
		freeze: true,
		freeze_message: __("Loading Payment Details for PO..."),
		callback: function (r) {
			if (!r.message) return;
			const s = r.message;

			// Format milestone options
			const milestone_select_options = ["\n"];
			const milestone_map = {};
			(s.schedule || []).forEach(function (m) {
				const label = `${m.payment_term} — ${m.portion}% (${m.formatted_amount})${m.due_date ? " [Due: " + m.due_date + "]" : ""}`;
				milestone_select_options.push(label);
				milestone_map[label] = m;
			});

			const bank_account_options = (s.bank_accounts || []).map(function (b) {
				return b.name;
			});

			// Financial Status Badge color
			let status_badge_color = "#f59e0b";
			if (s.payment_status === "Fully Paid") status_badge_color = "#10b981";
			else if (s.payment_status === "Advance Paid" || s.payment_status === "Partially Paid") status_badge_color = "#3b82f6";

			const header_html = `
				<div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:12px 16px; margin-bottom:12px;">
					<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
						<div>
							<span style="font-size:11px; text-transform:uppercase; color:#64748b; font-weight:bold;">Vendor / Supplier</span>
							<div style="font-size:15px; font-weight:bold; color:#0f172a;">${s.vendor}</div>
						</div>
						<div style="text-align:right;">
							<span style="font-size:11px; text-transform:uppercase; color:#64748b; font-weight:bold;">Purchase Order</span>
							<div style="font-size:14px; font-weight:bold; color:#0f172a;">${s.ref_number}</div>
						</div>
					</div>
					<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(130px, 1fr)); gap:10px; margin-top:8px; border-top:1px dashed #cbd5e1; padding-top:8px;">
						<div>
							<span style="font-size:10px; color:#64748b;">Grand Total:</span>
							<div style="font-size:13px; font-weight:bold; color:#0f172a;">${s.formatted_grand_total}</div>
						</div>
						<div>
							<span style="font-size:10px; color:#64748b;">Paid So Far:</span>
							<div style="font-size:13px; font-weight:bold; color:#059669;">${s.formatted_total_paid}</div>
							${s.draft_paid > 0 ? `<div style="font-size:9px; color:#d97706; font-weight:600;">(incl. ${s.formatted_draft_paid} pending approval)</div>` : ""}
						</div>
						<div>
							<span style="font-size:10px; color:#64748b;">Remaining Balance:</span>
							<div style="font-size:13px; font-weight:bold; color:#dc2626;">${s.formatted_balance_due}</div>
						</div>
						<div>
							<span style="font-size:10px; color:#64748b;">Payment Status:</span>
							<div><span style="background:${status_badge_color}; color:#fff; font-size:10px; font-weight:bold; padding:2px 8px; border-radius:12px;">${s.payment_status}</span></div>
						</div>
					</div>
				</div>
			`;

			const has_advance = flt(s.advance_percentage) > 0 && flt(s.advance_amount) > 0;
			const target_options = has_advance
				? ["Advance Payment", "Milestone / Scheduled Term", "Full Outstanding Balance"]
				: ["Milestone / Scheduled Term", "Full Outstanding Balance"];

			// Ignore stale preparation/manager details when starting a fresh subsequent payment on a Partially Paid PO.
			const is_fresh_subsequent_payment =
				(frm.doc.payment_workflow_status || "") === "Partially Paid" && flt(s.total_paid, 2) > 0;
			let mgr_details = null;
			if (!is_fresh_subsequent_payment && frm.doc.manager_payment_details) {
				try {
					mgr_details = JSON.parse(frm.doc.manager_payment_details);
				} catch (e) { }
			}

			// Clerk's preparation: amount due (gross), TDS + other deductions; net should equal what the manager paid.
			const prep = is_fresh_subsequent_payment ? null : parse_clerk_payment_preparation(frm);
			const prep_deduction_reason = prep
				? [flt(prep.tds_amount) > 0 ? "TDS" : "", flt(prep.other_deductions) > 0 ? prep.deduction_reason || __("Other deductions") : ""]
					.filter(Boolean)
					.join(" + ")
				: "";
			// Once the Accounts Manager has paid, the voucher is built from what was actually paid:
			// paid to vendor (manager) + TDS/deductions (clerk) = gross amount settled on the PO.
			// These figures are fetched and locked so the clerk only adds the accounting details.
			const locked = Boolean(mgr_details && flt(mgr_details.amount, 2) > 0);
			const locked_net = locked ? flt(mgr_details.amount, 2) : 0;
			const locked_ded = locked && prep ? flt(prep.total_deductions, 2) : 0;
			const locked_gross = flt(locked_net + locked_ded, 2);
			const prefilled_gross = locked ? locked_gross : prep ? flt(prep.amount_due, 2) : null;
			const money_pe = (v) => format_currency(flt(v, 2), s.currency);
			const locked_note_html = !locked
				? ""
				: `<div style="background:#eff6ff; border:1px solid #bfdbfe; border-radius:8px; padding:10px 14px; margin:4px 0 10px; font-size:12.5px; color:#1e3a8a;">
					<div style="font-weight:700; margin-bottom:4px;">${__("Built from the Accounts Manager's payment")}</div>
					<div>${__("Paid to vendor")}: <b>${money_pe(locked_net)}</b>
						${locked_ded > 0 ? ` + ${frappe.utils.escape_html(prep_deduction_reason || __("Deductions"))}: <b>${money_pe(locked_ded)}</b>` : ""}
						= ${__("Gross settled on PO")}: <b>${money_pe(locked_gross)}</b></div>
					<div style="margin-top:4px;">${__("PO balance after this entry")}: <b>${money_pe(Math.max(flt(s.balance_due, 2) - locked_gross, 0))}</b></div>
					${prep && Math.abs(flt(prep.net_payable, 2) - locked_net) > 0.01
						? `<div style="margin-top:4px; color:#92400e;">${__("Clerk had prepared a net payable of {0}; the manager paid {1}. The rest stays on the PO balance for the next instalment.", [money_pe(prep.net_payable), money_pe(locked_net)])}</div>`
						: ""}
				</div>`;

			const default_target = prefilled_gross !== null
				? (has_advance && s.total_paid <= 0 && prefilled_gross <= flt(s.advance_amount)
					? "Advance Payment"
					: (s.schedule.length > 0 ? "Milestone / Scheduled Term" : "Full Outstanding Balance"))
				: (has_advance && s.total_paid <= 0 ? "Advance Payment" : (s.schedule.length > 0 ? "Milestone / Scheduled Term" : "Full Outstanding Balance"));

			const d = new frappe.ui.Dialog({
				title: __("Payment Entry Generator — ") + s.ref_number,
				size: "large",
				fields: [
					{
						fieldname: "sec_overview",
						fieldtype: "HTML",
						options: header_html,
					},
					{
						fieldname: "clerk_preparation",
						fieldtype: "HTML",
						options: clerk_preparation_html(prep, s.currency),
					},
					{
						fieldname: "locked_note",
						fieldtype: "HTML",
						options: locked_note_html,
					},
					{
						fieldname: "sec_terms_amount",
						fieldtype: "Section Break",
						label: __("Which amount is getting paid & against which terms?"),
					},
					{
						fieldname: "payment_target",
						label: __("Payment Target / Terms"),
						fieldtype: "Select",
						options: target_options.join("\n"),
						default: default_target,
						reqd: 1,
					},
					{
						fieldname: "selected_milestone",
						label: __("Select Milestone / Term"),
						fieldtype: "Select",
						options: milestone_select_options.join("\n"),
						depends_on: 'eval:doc.payment_target == "Milestone / Scheduled Term"',
					},
					{
						fieldname: "col_break_amount",
						fieldtype: "Column Break",
					},
					{
						fieldname: "payment_percentage",
						label: __("Payment % (of PO Total)"),
						fieldtype: "Percent",
						default: prefilled_gross !== null && flt(s.grand_total, 2) > 0 ? flt((prefilled_gross / flt(s.grand_total, 2)) * 100, 2) : 0,
						read_only: locked ? 1 : 0,
					},
					{
						fieldname: "payment_amount",
						label: locked ? __("Gross Amount Settled on PO ({0})", [s.currency]) : __("Scheduled Payable Amount ({0})", [s.currency]),
						fieldtype: "Currency",
						options: "currency",
						default: prefilled_gross !== null ? prefilled_gross : undefined,
						reqd: 1,
						read_only: locked ? 1 : 0,
						description: locked ? __("Paid to vendor + TDS/deductions. This is what reduces the PO balance.") : "",
					},
					{
						fieldname: "sec_deductions",
						fieldtype: "Section Break",
						label: __("Deductions / TDS"),
					},
					{
						fieldname: "deduction_reason",
						label: __("Deduction Type / Reason"),
						fieldtype: "Data",
						default: prep_deduction_reason,
						read_only: locked ? 1 : 0,
					},
					{
						fieldname: "deduction_percentage",
						label: __("Deduction / TDS % (of PO Total)"),
						fieldtype: "Percent",
						default: prep && flt(s.grand_total, 2) > 0 ? flt((flt(prep.total_deductions, 2) / flt(s.grand_total, 2)) * 100, 2) : 0,
						read_only: locked ? 1 : 0,
					},
					{
						fieldname: "deduction_amount",
						label: __("Deduction Amount ({0})", [s.currency]),
						fieldtype: "Currency",
						options: "currency",
						default: prep ? flt(prep.total_deductions, 2) : 0,
						read_only: locked ? 1 : 0,
						description: locked && locked_ded > 0 ? __("Verified by the Accounts Clerk; withheld from the vendor in this entry.") : "",
					},
					{
						fieldname: "deduction_account",
						label: __("Deduction Account"),
						fieldtype: "Link",
						options: "Account",
						reqd: locked && locked_ded > 0 ? 1 : 0,
						get_query: function () {
							return {
								filters: {
									company: s.company,
									root_type: ["in", ["Income", "Liability"]],
									is_group: 0,
									disabled: 0,
								},
							};
						},
					},
					{
						fieldname: "net_payment_amount",
						label: locked ? __("Paid to Vendor by Accounts Manager ({0})", [s.currency]) : __("Final Payment to Vendor ({0})", [s.currency]),
						fieldtype: "Currency",
						options: "currency",
						read_only: 1,
					},
					{
						fieldname: "sec_execution",
						fieldtype: "Section Break",
						label: __("How is it paid? (Execution Details)"),
					},
					{
						fieldname: "mode_of_payment",
						label: __("Mode of Payment"),
						fieldtype: "Select",
						options: s.modes_of_payment.join("\n"),
						default: (mgr_details && mgr_details.mode_of_payment) || (s.modes_of_payment.includes("Bank Transfer") ? "Bank Transfer" : s.modes_of_payment[0]),
						reqd: 1,
					},
					{
						fieldname: "paid_from",
						label: __("Paid From Account (Company Bank/Cash)"),
						fieldtype: "Select",
						options: bank_account_options.join("\n"),
						default: (mgr_details && mgr_details.paid_from) || s.default_bank_account,
						reqd: 1,
					},
					{
						fieldname: "col_break_ref",
						fieldtype: "Column Break",
					},
					{
						fieldname: "reference_no",
						label: __("Cheque / Transaction / UTR Ref No"),
						fieldtype: "Data",
						default: (mgr_details && mgr_details.reference_no) || `TXN-${s.po_name}-${frappe.datetime.nowdate().replace(/-/g, "")}`,
						reqd: 1,
					},
					{
						fieldname: "reference_date",
						label: __("Payment / Reference Date"),
						fieldtype: "Date",
						default: (mgr_details && mgr_details.payment_date) || frappe.datetime.get_today(),
						reqd: 1,
					},
					{
						fieldname: "sec_notes",
						fieldtype: "Section Break",
						label: __("Payment Advice / Notes"),
					},
					{
						fieldname: "user_remarks",
						label: __("Remarks / Notes for Voucher"),
						fieldtype: "Small Text",
						default: (mgr_details && mgr_details.notes) || `Payment against Vendor Purchase Order ${s.ref_number} to ${s.vendor}`,
					},
				],
				primary_action_label: __("Generate Payment Entry"),
				primary_action: function (values) {
					const amount = locked ? locked_gross : flt(values.payment_amount, 2);
					const deduction_amount = locked ? locked_ded : flt(values.deduction_amount, 2);
					const deduction_reason = locked ? prep_deduction_reason : values.deduction_reason;
					if (amount <= 0) {
						frappe.msgprint(__("Please enter a valid payment amount greater than zero."));
						return;
					}
					if (deduction_amount < 0) {
						frappe.msgprint(__("Deduction amount cannot be negative."));
						return;
					}
					if (deduction_amount > amount) {
						frappe.msgprint(__("Deduction amount cannot exceed the scheduled payable amount."));
						return;
					}
					if (deduction_amount > 0 && (!deduction_reason || !values.deduction_account)) {
						frappe.msgprint(__("Enter a deduction type/reason and select a deduction account."));
						return;
					}
					if (prep && flt(prep.tds_amount, 2) > 0 && (deduction_amount + 0.01 < flt(prep.tds_amount, 2) || !/TDS/i.test(deduction_reason || ""))) {
						frappe.msgprint(__("The Accounts Clerk prepared TDS of {0} for this payment. Keep it in the deduction (reason must mention TDS) so it is withheld from the vendor.", [format_currency(prep.tds_amount, s.currency)]));
						return;
					}
					if (amount > flt(s.balance_due + 0.01, 2)) {
						frappe.msgprint(
							locked
								? __("Paid to vendor ({0}) + deductions ({1}) = {2}, which is more than the remaining PO balance ({3}). Send it back to the Accounts Manager to correct the paid amount.", [money_pe(locked_net), money_pe(locked_ded), money_pe(locked_gross), s.formatted_balance_due])
								: __("Payment amount ({0}) cannot exceed the remaining balance ({1}).", [amount, s.formatted_balance_due])
						);
						return;
					}

					let term_name = "";
					let milestone_row_id = "";
					if (values.payment_target === "Milestone / Scheduled Term" && values.selected_milestone) {
						const selected_m = milestone_map[values.selected_milestone];
						if (selected_m) {
							term_name = selected_m.payment_term || "";
							milestone_row_id = selected_m.row_name || "";
						}
					}

					const create_payment_entry = () => frappe.call({
						method: "sarveksha_erp.payment_tracking.payment_generator.generate_payment_entry_against_po",
						args: {
							po_name: s.po_name,
							payment_target_type: values.payment_target,
							amount: amount,
							mode_of_payment: values.mode_of_payment,
							paid_from: values.paid_from,
							paid_to: s.vendor_payable_account,
							reference_no: values.reference_no,
							reference_date: values.reference_date,
							payment_term: term_name,
							milestone_row_id: milestone_row_id,
							user_remarks: values.user_remarks,
							deduction_reason: deduction_reason,
							deduction_amount: deduction_amount,
							deduction_account: values.deduction_account,
						},
						freeze: true,
						freeze_message: __("Creating official Payment Entry..."),
						callback: function (res) {
							if (res.message && res.message.success) {
								d.hide();
								frappe.show_alert({
									message: __("Payment Entry {0} generated successfully! Opening voucher...", [res.message.payment_entry]),
									indicator: "green",
								});
								frappe.set_route("Form", "Payment Entry", res.message.payment_entry);
							}
						},
					});

					const net = flt(amount - deduction_amount, 2);
					if (!locked && mgr_details && Math.abs(net - flt(mgr_details.amount, 2)) > 0.01) {
						frappe.confirm(
							__("Final payment to vendor ({0}) does not match the amount the Accounts Manager paid ({1}). Create the Payment Entry anyway?", [
								format_currency(net, s.currency),
								format_currency(flt(mgr_details.amount, 2), s.currency),
							]),
							create_payment_entry,
						);
						return;
					}
					create_payment_entry();
				},
			});

			function update_amount_for_target(target) {
				if (locked) return; // amounts come from the manager's payment; the target only tags the voucher
				if (target === "Advance Payment") {
					const adv = flt(s.advance_amount, 2);
					d.set_value("payment_amount", s.balance_due > 0 ? Math.min(adv, s.balance_due) : 0);
					d.set_value("user_remarks", `Advance Payment against PO ${s.ref_number} to ${s.vendor}`);
				} else if (target === "Full Outstanding Balance") {
					d.set_value("payment_amount", s.balance_due);
					d.set_value("user_remarks", `Full Balance Settlement against PO ${s.ref_number} to ${s.vendor}`);
				} else if (target === "Milestone / Scheduled Term") {
					const first_m_key = milestone_select_options[1];
					if (first_m_key) {
						d.set_value("selected_milestone", first_m_key);
						const m = milestone_map[first_m_key];
						if (m) {
							d.set_value("payment_amount", s.balance_due > 0 ? Math.min(m.amount, s.balance_due) : 0);
							d.set_value("user_remarks", `Milestone Payment (${m.payment_term}) against PO ${s.ref_number}`);
						}
					} else {
						d.set_value("payment_amount", s.balance_due);
					}
				}
			}

			d.fields_dict.payment_target.$input.on("change", function () {
				update_amount_for_target(d.get_value("payment_target"));
				update_net_payment_amount();
			});

			d.fields_dict.selected_milestone.$input.on("change", function () {
				const selected_str = d.get_value("selected_milestone");
				const m = milestone_map[selected_str];
				if (m && !locked) {
					d.set_value("payment_amount", m.amount);
					d.set_value("user_remarks", `Milestone Payment (${m.payment_term}) against PO ${s.ref_number}`);
					update_net_payment_amount();
				}
			});
			const po_grand_total = flt(s.grand_total, 2);
			let pe_syncing = false;
			const update_net_payment_amount = function (amt_override = null, ded_override = null) {
				const amt = amt_override !== null ? amt_override : flt(d.get_value("payment_amount"), 2);
				const ded = ded_override !== null ? ded_override : flt(d.get_value("deduction_amount"), 2);
				d.set_value("net_payment_amount", Math.max(flt(amt - ded, 2), 0));
			};
			const sync_payment_from_pct = function () {
				if (pe_syncing) return;
				pe_syncing = true;
				const pct = flt(d.get_value("payment_percentage"));
				const amt = flt((po_grand_total * pct) / 100, 2);
				d.set_value("payment_amount", amt);
				update_net_payment_amount(amt, null);
				pe_syncing = false;
			};
			const sync_pct_from_payment = function () {
				if (pe_syncing) return;
				pe_syncing = true;
				const amt = flt(d.get_value("payment_amount"), 2);
				const pct = po_grand_total > 0 ? flt((amt / po_grand_total) * 100, 2) : 0;
				d.set_value("payment_percentage", pct);
				update_net_payment_amount(amt, null);
				pe_syncing = false;
			};
			const sync_deduction_from_pct = function () {
				if (pe_syncing) return;
				pe_syncing = true;
				const pct = flt(d.get_value("deduction_percentage"));
				const ded = flt((po_grand_total * pct) / 100, 2);
				d.set_value("deduction_amount", ded);
				update_net_payment_amount(null, ded);
				pe_syncing = false;
			};
			const sync_pct_from_deduction = function () {
				if (pe_syncing) return;
				pe_syncing = true;
				const ded = flt(d.get_value("deduction_amount"), 2);
				const pct = po_grand_total > 0 ? flt((ded / po_grand_total) * 100, 2) : 0;
				d.set_value("deduction_percentage", pct);
				update_net_payment_amount(null, ded);
				pe_syncing = false;
			};
			// Read-only (locked) fields have no $input; only bind editable ones.
			[
				["payment_percentage", sync_payment_from_pct],
				["payment_amount", sync_pct_from_payment],
				["deduction_percentage", sync_deduction_from_pct],
				["deduction_amount", sync_pct_from_deduction],
			].forEach(([fieldname, handler]) => {
				const control = d.fields_dict[fieldname];
				if (control && control.$input) control.$input.on("input change", handler);
			});
			d.show();
			if (locked && locked_ded > 0 && /TDS/i.test(prep_deduction_reason)) {
				// Prefill the TDS payable account when the company has one.
				frappe.db
					.get_list("Account", {
						filters: { company: s.company, is_group: 0, disabled: 0, root_type: "Liability", account_name: ["like", "%TDS%"] },
						fields: ["name"],
						limit: 1,
					})
					.then((rows) => {
						if (rows && rows.length && !d.get_value("deduction_account")) d.set_value("deduction_account", rows[0].name);
					});
			}
			// Initialize amount unless pre-filled from the clerk's preparation / manager's payment details
			if (prefilled_gross === null) {
				update_amount_for_target(d.get_value("payment_target"));
			}
			sync_pct_from_payment();
			sync_pct_from_deduction();
		},
	});
}

function show_procurement_payment_request_dialog(frm) {
	frappe.call({
		method: "sarveksha_erp.payment_tracking.payment_generator.get_po_payment_summary_for_generator",
		args: { po_name: frm.doc.name },
		freeze: true,
		freeze_message: __("Loading PO Payment Terms..."),
		callback: function (r) {
			if (!r.message) return;
			const s = r.message;
			const cur = s.currency || frm.doc.currency || "INR";
			const money = (v) => format_currency(flt(v, 2), cur);
			const balance_due = flt(s.balance_due, 2);
			const schedule = s.schedule || [];
			const term_options = [];
			const term_map = {};
			const grand_total = flt(s.grand_total, 2);

			// 1. PO's actual Payment Schedule milestones (if configured)
			schedule.forEach((m) => {
				const label = `${m.payment_term || "Instalment"} — ${flt(m.portion, 2)}% (${money(m.amount)})${m.due_date ? " [Due: " + m.due_date + "]" : ""}`;
				if (!term_map[label]) {
					term_options.push(label);
					term_map[label] = Math.min(flt(m.amount, 2), balance_due);
				}
			});

			// 2. Advance term (if configured on PO and not yet paid)
			if (flt(s.advance_amount, 2) > 0 && flt(s.total_paid, 2) <= 0) {
				const adv_label = `${__("Advance Payment")} (${money(Math.min(flt(s.advance_amount, 2), balance_due))})`;
				if (!term_map[adv_label]) {
					term_options.push(adv_label);
					term_map[adv_label] = Math.min(flt(s.advance_amount, 2), balance_due);
				}
			}

			// 3. Standard instalment terms (% of PO Grand Total, capped at remaining balance)
			[
				["25% Instalment", 25],
				["30% Advance / Instalment", 30],
				["50% Instalment", 50],
				["70% Against Delivery / BL", 70],
				["75% Instalment", 75],
			].forEach(([name, pct]) => {
				const amt = Math.min(flt((grand_total * pct) / 100, 2), balance_due);
				if (amt > 0 && amt < balance_due - 0.01) {
					const label = `${__(name)} (${money(amt)})`;
					if (!term_map[label]) {
						term_options.push(label);
						term_map[label] = amt;
					}
				}
			});

			// 4. Full Remaining Balance & Custom Amount
			const full_label = `${__("Full Remaining Balance")} (${money(balance_due)})`;
			term_options.push(full_label);
			term_map[full_label] = balance_due;

			const custom_label = __("Custom Amount (Specify Remarks)");
			term_options.push(custom_label);
			term_map[custom_label] = balance_due;

			const default_term =
				flt(s.advance_amount, 2) > 0 && flt(s.total_paid, 2) <= 0
					? term_options[0]
					: full_label;
			let expected_amt = term_map[default_term] ?? balance_due;

			const d = new frappe.ui.Dialog({
				title: __("Raise Payment Request — {0}", [s.ref_number || frm.doc.name]),
				fields: [
					{
						fieldname: "summary",
						fieldtype: "HTML",
						options: `<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 14px;margin-bottom:8px;font-size:12.5px;display:grid;grid-template-columns:repeat(3,1fr);gap:8px;">
							<div><div style="color:#64748b;font-size:11px;">${__("PO Grand Total")}</div><strong>${money(s.grand_total)}</strong></div>
							<div><div style="color:#64748b;font-size:11px;">${__("Paid So Far")}</div><strong style="color:#15803d;">${money(s.total_paid)}</strong></div>
							<div><div style="color:#64748b;font-size:11px;">${__("Remaining Balance")}</div><strong style="color:#dc2626;">${money(balance_due)}</strong></div>
						</div>`,
					},
					{
						fieldname: "payment_term",
						fieldtype: "Select",
						label: __("PO Payment Term"),
						options: term_options.join("\n"),
						default: default_term,
						reqd: 1,
					},
					{
						fieldname: "requested_amount",
						fieldtype: "Currency",
						label: __("Requested Payment Amount ({0})", [cur]),
						default: expected_amt,
						reqd: 1,
					},
					{
						fieldname: "pi_attachment",
						fieldtype: "Attach",
						label: __("Vendor Proforma Invoice (PI)"),
						reqd: 1,
					},
					{
						fieldname: "remarks",
						fieldtype: "Small Text",
						label: __("Remarks (Required if amount differs from PO terms)"),
					},
				],
				primary_action_label: __("Submit Payment Request"),
				primary_action(values) {
					const req_amt = flt(values.requested_amount, 2);
					if (req_amt <= 0 || req_amt > balance_due + 0.01) {
						frappe.msgprint(__("Requested amount must be between 0 and remaining balance ({0}).", [money(balance_due)]));
						return;
					}
					if (Math.abs(req_amt - flt(expected_amt, 2)) > 0.01 && !(values.remarks || "").trim()) {
						frappe.msgprint(__("Requested amount differs from PO terms ({0}). Please add remarks explaining why.", [money(expected_amt)]));
						return;
					}
					frappe
						.call({
							method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.procurement_raise_payment_request",
							args: {
								po_name: frm.doc.name,
								requested_amount: req_amt,
								expected_amount: expected_amt,
								pi_attachment: values.pi_attachment,
								payment_term: values.payment_term || "",
								remarks: values.remarks || "",
							},
							freeze: true,
							freeze_message: __("Submitting Payment Request..."),
						})
						.then(() => {
							d.hide();
							frm.reload_doc();
							frappe.show_alert({
								message: __("Payment Request raised and sent to Accounts Clerk."),
								indicator: "green",
							});
						});
				},
			});

			d.fields_dict.payment_term.$input.on("change", () => {
				const selected = d.get_value("payment_term");
				expected_amt = term_map[selected] ?? balance_due;
				d.set_value("requested_amount", expected_amt);
			});
			d.show();
		},
	});
}

function show_record_payment_utr_dialog(frm) {
	frappe.call({
		method: "sarveksha_erp.payment_tracking.payment_generator.get_po_payment_summary_for_generator",
		args: { po_name: frm.doc.name },
		freeze: true,
		callback: function (r) {
			if (!r.message) return;
			const s = r.message;
			const cur = s.currency || frm.doc.currency || "INR";
			const prep = parse_clerk_payment_preparation(frm);
			const bank_opts = (s.bank_accounts || []).map((b) => b.name);
			const default_amt = prep ? flt(prep.net_payable, 2) : flt(s.balance_due, 2);
			const has_deductions = prep && flt(prep.total_deductions, 2) > 0;

			const d = new frappe.ui.Dialog({
				title: __("Record Payment & UTR — {0}", [s.ref_number || frm.doc.name]),
				fields: [
					{
						fieldname: "clerk_preparation",
						fieldtype: "HTML",
						options: clerk_preparation_html(prep, cur),
					},
					{
						fieldname: "payment_date",
						fieldtype: "Date",
						label: __("Payment Date"),
						default: frappe.datetime.get_today(),
						reqd: 1,
					},
					{
						fieldname: "amount",
						fieldtype: "Currency",
						label: __("Actual Amount Paid ({0})", [cur]),
						default: default_amt,
						description: __("Partial payment allowed — remaining balance updates automatically."),
						reqd: 1,
					},
					{
						fieldname: "mode_of_payment",
						fieldtype: "Select",
						label: __("Mode of Payment"),
						options: (s.modes_of_payment || ["Bank Transfer"]).join("\n"),
						default: (s.modes_of_payment || []).includes("Bank Transfer")
							? "Bank Transfer"
							: (s.modes_of_payment || [])[0],
						reqd: 1,
					},
					{
						fieldname: "paid_from",
						fieldtype: "Select",
						label: __("Paid From Account"),
						options: bank_opts.join("\n"),
						default: s.default_bank_account || bank_opts[0],
						reqd: 1,
					},
					{
						fieldname: "reference_no",
						fieldtype: "Data",
						label: __("UTR / Transaction Reference (min 15 alphanumeric)"),
						reqd: 1,
					},
					{
						fieldname: "deduction_account",
						fieldtype: "Link",
						label: __("TDS / Deduction Account"),
						options: "Account",
						hidden: has_deductions ? 0 : 1,
						reqd: has_deductions ? 1 : 0,
						get_query: () => ({
							filters: {
								company: s.company,
								root_type: ["in", ["Income", "Liability"]],
								is_group: 0,
								disabled: 0,
							},
						}),
					},
					{
						fieldname: "notes",
						fieldtype: "Small Text",
						label: __("Notes (Optional)"),
					},
				],
				primary_action_label: __("Record Payment & Auto-Submit"),
				primary_action(values) {
					const utr = (values.reference_no || "").trim();
					if (!/^[A-Za-z0-9]{15,}$/.test(utr)) {
						frappe.msgprint(
							__("UTR / Transaction Reference must be at least 15 alphanumeric characters (letters and digits only, no spaces)."),
						);
						return;
					}
					if (!values.payment_date) {
						frappe.msgprint(__("Payment Date is required alongside the UTR."));
						return;
					}
					frappe
						.call({
							method: "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.finance_record_payment_and_utr",
							args: {
								po_name: frm.doc.name,
								payment_date: values.payment_date,
								mode_of_payment: values.mode_of_payment,
								paid_from: values.paid_from,
								reference_no: utr,
								amount: flt(values.amount, 2),
								deduction_account: values.deduction_account || "",
								notes: values.notes || "",
							},
							freeze: true,
							freeze_message: __("Recording payment & creating Payment Entry..."),
						})
						.then((res) => {
							d.hide();
							frm.reload_doc();
							const pe_name = res.message && res.message.payment_entry;
							frappe.show_alert({
								message: __("Payment recorded and {0} submitted automatically.", [pe_name || "Payment Entry"]),
								indicator: "green",
							});
						});
				},
			});
			d.show();
			if (has_deductions) {
				frappe.db
					.get_list("Account", {
						filters: {
							company: s.company,
							is_group: 0,
							disabled: 0,
							root_type: "Liability",
							account_name: ["like", "%TDS%"],
						},
						fields: ["name"],
						limit: 1,
					})
					.then((rows) => {
						if (rows && rows.length && !d.get_value("deduction_account")) {
							d.set_value("deduction_account", rows[0].name);
						}
					});
			}
		},
	});
}
