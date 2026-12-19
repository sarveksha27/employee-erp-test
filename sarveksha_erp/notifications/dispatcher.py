# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Core notification & email dispatcher with dynamic deep-link resolution.

Provides unified dual-channel delivery (in-app Frappe Bell Notification Log
and queue-safe HTML email via ``frappe.sendmail(..., now=False)``) for all
procurement, finance, and post-payment workflow notifications.
"""

from html import escape as _html_escape

import frappe
from frappe import _
from frappe.utils import cint, escape_html, get_url_to_form


_BADGE_STYLES = {
	"Action Required": {
		"bg": "#eff6ff",
		"border": "#bfdbfe",
		"text": "#1d4ed8",
	},
	"Sent Back for Revision": {
		"bg": "#fef2f2",
		"border": "#fecaca",
		"text": "#b91c1c",
	},
	"Task Completed": {
		"bg": "#ecfdf5",
		"border": "#a7f3d0",
		"text": "#047857",
	},
}


def _safe_escape(value):
	"""Escape HTML special characters safely even if frappe.utils.escape_html is mocked."""
	text = "" if value is None else str(value)
	try:
		return escape_html(text)
	except Exception:
		return _html_escape(text, quote=True)


def _normalize_recipients(recipients):
	"""Convert string/iterable recipients into a deduplicated list excluding Guest/empty values."""
	if not recipients:
		return []

	if isinstance(recipients, str):
		raw_items = recipients.split(",") if "," in recipients else [recipients]
	else:
		raw_items = recipients

	normalized = []
	seen = set()
	for item in raw_items:
		if not isinstance(item, str):
			continue
		user = item.strip()
		if not user or user == "Guest" or user in seen:
			continue
		seen.add(user)
		normalized.append(user)
	return normalized


def _resolve_valid_recipients(recipients, include_actor=False):
	"""Filter recipients to enabled users and exclude the current actor unless requested."""
	candidates = _normalize_recipients(recipients)
	if not candidates:
		return []

	current_actor = getattr(getattr(frappe, "session", None), "user", None)
	valid = []
	for user in candidates:
		if not include_actor and current_actor and user == current_actor:
			continue
		if cint(frappe.db.get_value("User", user, "enabled")) == 1:
			valid.append(user)
	return valid


def _resolve_secondary_links(secondary_links):
	"""Normalize optional secondary links and resolve dynamic form URLs."""
	if not secondary_links:
		return []

	items = []
	if isinstance(secondary_links, dict):
		if "doctype" in secondary_links and "name" in secondary_links:
			items = [secondary_links]
		else:
			items = [{"doctype": dt, "name": dn} for dt, dn in secondary_links.items()]
	else:
		items = list(secondary_links)

	resolved = []
	for entry in items:
		if isinstance(entry, dict):
			dt = entry.get("doctype")
			dn = entry.get("name")
			url = entry.get("url") or (get_url_to_form(dt, dn) if dt and dn else "")
			label = entry.get("label") or (f"Open {dt} ({dn})" if dt and dn else url)
			if url:
				resolved.append({"doctype": dt, "name": dn, "label": label, "url": url})
		elif isinstance(entry, (tuple, list)) and len(entry) >= 2:
			dt, dn = entry[0], entry[1]
			label = entry[2] if len(entry) >= 3 and entry[2] else f"Open {dt} ({dn})"
			if dt and dn:
				resolved.append(
					{
						"doctype": dt,
						"name": dn,
						"label": label,
						"url": get_url_to_form(dt, dn),
					}
				)
	return resolved


def _resolve_status_badge(pending_action, reason=None, status_label=None):
	"""Determine status badge label and inline CSS palette."""
	if status_label:
		label = str(status_label).strip()
	elif reason and str(reason).strip():
		label = "Sent Back for Revision"
	elif not (pending_action or "").strip() or "no further action" in str(pending_action).lower():
		label = "Task Completed"
	else:
		label = "Action Required"

	style = _BADGE_STYLES.get(label)
	if not style:
		if "sent back" in label.lower() or "reject" in label.lower() or "revision" in label.lower():
			style = _BADGE_STYLES["Sent Back for Revision"]
		elif "completed" in label.lower():
			style = _BADGE_STYLES["Task Completed"]
		else:
			style = _BADGE_STYLES["Action Required"]
	return label, style


def render_notification_html(
	subject,
	task_completed,
	pending_action,
	doctype,
	docname,
	primary_url,
	secondary_links=None,
	reason=None,
	status_label=None,
	actor=None,
):
	"""Render a clean, responsive HTML notification card with deep-link CTA and optional remarks."""
	badge_label, badge_style = _resolve_status_badge(pending_action, reason=reason, status_label=status_label)

	safe_subject = _safe_escape(subject)
	safe_doctype = _safe_escape(doctype)
	safe_docname = _safe_escape(docname)
	safe_task = _safe_escape(task_completed)
	safe_pending = _safe_escape(pending_action)
	safe_primary_url = _safe_escape(primary_url)
	safe_actor = _safe_escape(actor) if actor else ""
	reason_text = (reason or "").strip() if reason is not None else ""
	safe_reason = _safe_escape(reason_text)

	actor_row = ""
	if safe_actor:
		actor_row = (
			f"<p style='margin: 6px 0 0 0; font-size: 12px; color: #64748b;'>"
			f"{_safe_escape(_('Performed by'))}: <strong>{safe_actor}</strong></p>"
		)

	reason_block = ""
	if safe_reason:
		reason_block = f"""
		<div style="margin: 16px 0; padding: 12px 14px; background-color: #fef2f2; border-left: 4px solid #dc2626; border-radius: 4px;">
			<div style="font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: #991b1b; margin-bottom: 4px;">
				{_safe_escape(_("Send-Back Remarks"))}
			</div>
			<div style="font-size: 14px; line-height: 1.5; color: #7f1d1d;">
				{safe_reason}
			</div>
		</div>
		"""

	secondary_buttons_html = ""
	if secondary_links:
		link_chips = []
		for item in secondary_links:
			chip_url = _safe_escape(item["url"])
			chip_label = _safe_escape(item["label"])
			link_chips.append(
				f"<a href='{chip_url}' style='display: inline-block; margin: 6px 8px 0 0; padding: 9px 14px; "
				f"background-color: #f8fafc; color: #0f172a; text-decoration: none; font-size: 13px; "
				f"font-weight: 600; border: 1px solid #cbd5e1; border-radius: 6px;'>{chip_label}</a>"
			)
		secondary_buttons_html = (
			"<div style='margin-top: 8px;'>" + "".join(link_chips) + "</div>"
		)

	return f"""
<div style="max-width: 620px; margin: 0 auto; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; color: #1e293b; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden;">
	<div style="padding: 16px 20px; background-color: #f8fafc; border-bottom: 1px solid #e2e8f0;">
		<span style="display: inline-block; padding: 4px 10px; font-size: 11px; font-weight: 700; letter-spacing: 0.03em; text-transform: uppercase; border-radius: 999px; background-color: {badge_style['bg']}; color: {badge_style['text']}; border: 1px solid {badge_style['border']};">
			{_safe_escape(badge_label)}
		</span>
		<h2 style="margin: 10px 0 4px 0; font-size: 17px; line-height: 1.35; color: #0f172a;">
			{safe_subject}
		</h2>
		<div style="font-size: 12px; color: #64748b;">
			{safe_doctype}: <strong>{safe_docname}</strong>
		</div>
	</div>

	<div style="padding: 20px;">
		<div style="margin-bottom: 16px;">
			<div style="font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; margin-bottom: 4px;">
				{_safe_escape(_("What Happened"))}
			</div>
			<div style="font-size: 14px; line-height: 1.55; color: #1e293b;">
				{safe_task}
			</div>
			{actor_row}
		</div>

		<div style="margin-bottom: 16px; padding: 12px 14px; background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;">
			<div style="font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: #475569; margin-bottom: 4px;">
				{_safe_escape(_("Next Action Required"))}
			</div>
			<div style="font-size: 14px; line-height: 1.55; color: #0f172a;">
				{safe_pending}
			</div>
		</div>

		{reason_block}

		<div style="margin-top: 20px;">
			<a href="{safe_primary_url}" style="display: inline-block; padding: 10px 18px; background-color: #0f766e; color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 600; border-radius: 6px;">
				Open {safe_doctype} ({safe_docname})
			</a>
			{secondary_buttons_html}
		</div>
	</div>

	<div style="padding: 12px 20px; background-color: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 11px; color: #64748b; word-break: break-all;">
		Sarveksha ERP Notification &bull; Direct Link:
		<a href="{safe_primary_url}" style="color: #0f766e;">{safe_primary_url}</a>
	</div>
</div>
""".strip()


def has_outgoing_email_account():
	"""Return True when a default outgoing Email Account is configured on the site."""
	return bool(frappe.db.exists("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}))


def _resolve_email_addresses(users):
	"""Resolve valid email addresses for enabled User IDs, preserving order."""
	emails = []
	seen = set()
	for user in users:
		email = frappe.db.get_value("User", user, "email")
		if not email and "@" in user:
			email = user
		if isinstance(email, str):
			email = email.strip()
		if email and "@" in email and email not in seen:
			seen.add(email)
			emails.append(email)
	return emails


def notify_users(
	recipients,
	subject,
	task_completed,
	pending_action,
	doctype,
	docname,
	secondary_links=None,
	reason=None,
	include_actor=False,
	status_label=None,
	attachments=None,
	send_email=False,
	minimal=False,
):
	"""Send in-app Bell alerts (Notification Log) and queue-safe HTML emails with deep links.

	Args:
		recipients: User ID or iterable of User IDs to notify.
		subject: Concise notification/email subject line.
		task_completed: Description of the transition/event that occurred.
		pending_action: Explicit call-to-action for the recipient(s).
		doctype: Primary Frappe DocType name.
		docname: Primary document name.
		secondary_links: Optional secondary documents as ``[(doctype, docname), ...]``,
			``[{"doctype": ..., "name": ..., "label": ...}]``, or ``{doctype: docname}``.
		reason: Optional send-back/rejection remarks rendered in a callout box.
		include_actor: When False (default), excludes ``frappe.session.user`` from recipients.
		status_label: Optional override for the status badge label.
		attachments: Optional list of attachments forwarded to ``frappe.sendmail``.
		send_email: Optional email delivery toggle (default True). Even when True,
			email is only queued if an outgoing ``Email Account`` is configured;
			in-app Bell ``Notification Log`` alerts remain compulsory.

	Returns:
		dict: Summary with ``notified_users``, ``notification_logs``, ``email_queued``,
			``email_skipped_reason``, ``email_recipients``, ``primary_url``, and
			``secondary_links``.
	"""
	primary_url = get_url_to_form(doctype, docname)
	resolved_secondary = _resolve_secondary_links(secondary_links)
	valid_users = _resolve_valid_recipients(recipients, include_actor=include_actor)

	if not valid_users:
		return {
			"notified_users": [],
			"notification_logs": [],
			"email_queued": False,
			"email_skipped_reason": "no_valid_recipients",
			"email_recipients": [],
			"primary_url": primary_url,
			"secondary_links": resolved_secondary,
		}

	actor = getattr(getattr(frappe, "session", None), "user", None)
	html_message = render_notification_html(
		subject=subject,
		task_completed=task_completed,
		pending_action=pending_action,
		doctype=doctype,
		docname=docname,
		primary_url=primary_url,
		secondary_links=resolved_secondary,
		reason=reason,
		status_label=status_label,
		actor=actor,
	)

	notification_logs = []
	for user in valid_users:
		try:
			notif = frappe.new_doc("Notification Log")
			notif.type = "Alert"
			notif.document_type = doctype
			notif.document_name = docname
			notif.for_user = user
			if actor:
				notif.from_user = actor
			notif.subject = subject
			notif.email_content = html_message
			notif.insert(ignore_permissions=True)
			notification_logs.append(notif.name)
		except Exception:
			frappe.log_error(
				title="Notification Log Error",
				message=frappe.get_traceback(),
				reference_doctype=doctype,
				reference_name=docname,
			)

	email_recipients = []
	email_queued = False
	email_skipped_reason = None
	if not send_email:
		email_skipped_reason = "email_disabled_by_caller"
	else:
		email_recipients = _resolve_email_addresses(valid_users)
		if not email_recipients:
			email_skipped_reason = "no_email_recipients"
		elif not has_outgoing_email_account():
			email_skipped_reason = "no_outgoing_email_account"
		else:
			email_message = html_message
			if minimal:
				email_message = (
					f'<div style="font-family:sans-serif;font-size:13px;color:#1f2937;">'
					f'<p style="margin:0 0 8px 0;">{_safe_escape(task_completed)}</p>'
					f'<p style="margin:0 0 10px 0;">{_safe_escape(pending_action)}</p>'
					f'<p style="margin:0;"><a href="{_safe_escape(primary_url)}">Open {_safe_escape(doctype)} ({_safe_escape(docname)})</a></p>'
					f"</div>"
				)
			try:
				sendmail_kwargs = {
					"recipients": email_recipients,
					"subject": subject,
					"message": email_message,
					"reference_doctype": doctype,
					"reference_name": docname,
					"now": False,
				}
				if attachments:
					sendmail_kwargs["attachments"] = attachments
				frappe.sendmail(**sendmail_kwargs)
				email_queued = True
			except Exception:
				email_skipped_reason = "sendmail_error"
				frappe.log_error(
					title="Notification Dispatch Error",
					message=frappe.get_traceback(),
					reference_doctype=doctype,
					reference_name=docname,
				)

	return {
		"notified_users": valid_users,
		"notification_logs": notification_logs,
		"email_queued": email_queued,
		"email_skipped_reason": email_skipped_reason,
		"email_recipients": email_recipients,
		"primary_url": primary_url,
		"secondary_links": resolved_secondary,
	}


def get_users_by_role(role_name, company=None):
	"""Return active User IDs holding ``role_name`` (or any role in an iterable).

	If ``company`` is provided, users restricted by ``User Permission`` (``allow='Company'``)
	are included only when permitted for ``company``; users without Company restrictions
	remain eligible.
	"""
	if not role_name:
		return []

	if isinstance(role_name, str):
		roles = [role_name.strip()] if role_name.strip() else []
	else:
		roles = [r.strip() for r in role_name if isinstance(r, str) and r.strip()]

	if not roles:
		return []

	role_filter = roles[0] if len(roles) == 1 else ["in", roles]
	role_users = frappe.get_all(
		"Has Role",
		filters={"role": role_filter, "parenttype": "User"},
		pluck="parent",
	)
	candidates = _normalize_recipients(role_users)
	if not candidates:
		return []

	active_users = frappe.get_all(
		"User",
		filters={"name": ["in", candidates], "enabled": 1},
		pluck="name",
	)
	active_set = set(active_users or [])
	ordered_active = [u for u in candidates if u in active_set]
	if not ordered_active or not company:
		return ordered_active

	company_perms = frappe.get_all(
		"User Permission",
		filters={"user": ["in", ordered_active], "allow": "Company"},
		fields=["user", "for_value"],
	)
	if not company_perms:
		return ordered_active

	allowed_by_user = {}
	for perm in company_perms:
		user_id = perm.get("user") if isinstance(perm, dict) else getattr(perm, "user", None)
		for_value = perm.get("for_value") if isinstance(perm, dict) else getattr(perm, "for_value", None)
		if user_id:
			allowed_by_user.setdefault(user_id, set()).add(for_value)

	return [
		user
		for user in ordered_active
		if user not in allowed_by_user or company in allowed_by_user[user]
	]


def _get_workflow_notification_override():
	"""Safely read frappe.flags.workflow_notification_override even when LocalProxy is unbound."""
	try:
		flags = getattr(frappe, "flags", None)
		override = getattr(flags, "workflow_notification_override", None) if flags is not None else None
		return override if isinstance(override, dict) else None
	except Exception:
		return None


def resolve_override_recipients(default_recipients):
	"""Return (recipients, send_email, include_actor) applying any active UI dialog override.

	Automatic emails are disabled by default; emails are sent only when explicitly opted in
	via the Send Forward dialog, targeting selected person(s) (not roles).
	"""
	override = _get_workflow_notification_override()
	if not override:
		return default_recipients, False, False

	send_email = bool(override.get("send_mail", False))
	if not send_email:
		return default_recipients, False, False

	selected_users = _normalize_recipients(override.get("users"))
	if not selected_users:
		return default_recipients, False, False

	return selected_users, True, True


@frappe.whitelist()
def get_notification_recipient_options(company=None):
	"""Return active System Users for the person-based Send Forward notification picker."""
	enabled_users = frappe.get_all(
		"User",
		filters={"enabled": 1, "name": ["!=", "Guest"], "user_type": "System User"},
		fields=["name", "full_name"],
		order_by="full_name asc, name asc",
	)
	if company and enabled_users:
		user_ids = [u.name for u in enabled_users]
		company_perms = frappe.get_all(
			"User Permission",
			filters={"user": ["in", user_ids], "allow": "Company"},
			fields=["user", "for_value"],
		)
		if company_perms:
			allowed_by_user = {}
			for perm in company_perms:
				allowed_by_user.setdefault(perm.user, set()).add(perm.for_value)
			enabled_users = [
				u for u in enabled_users if u.name not in allowed_by_user or company in allowed_by_user[u.name]
			]

	users = [
		{
			"value": u.name,
			"label": f"{u.full_name} ({u.name})" if u.full_name and u.full_name != u.name else u.name,
		}
		for u in enabled_users
	]
	return {"users": users}


@frappe.whitelist()
def apply_workflow_with_notifications(doc, action, send_mail=0, users=None):
	"""Apply a Frappe workflow action while passing user-selected email recipients."""
	import json
	from frappe.model.workflow import apply_workflow

	if isinstance(doc, str):
		doc = json.loads(doc)
	if isinstance(users, str):
		users = json.loads(users) if users.strip() else []

	frappe.flags.workflow_notification_override = {
		"send_mail": cint(send_mail) == 1,
		"users": users or [],
	}
	try:
		return apply_workflow(doc=doc, action=action)
	finally:
		frappe.flags.workflow_notification_override = None
