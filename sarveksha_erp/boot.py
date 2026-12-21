import frappe

FINANCE_ROLES = {"Accounts Manager", "Accounts Clerk", "Accounts User", "System Manager", "Administrator"}
PROCUREMENT_ONLY_ROLES = {"PO Generator", "PO Verifier", "PO Approver"}
PROCUREMENT_ROLES = PROCUREMENT_ONLY_ROLES | {
	"Purchase User",
	"Purchase Manager",
	"Vendor & Equipment Manager",
	"System Manager",
	"Administrator",
}
USER_MANAGEMENT_LABELS = {"User Management", "User Creation"}


def extend_bootinfo(bootinfo):
	"""Hide desk sections a user's roles do not allow.

	1. User Management links are shown only to System Managers.
	2. Payment Tracking is shown only to finance users. A user holding any PO role
	   (PO Generator / Verifier / Approver) never sees it, even with an Accounts role,
	   matching the Payment Entry permission rules in ``sarveksha_erp.permissions``.
	3. Asset Management is shown only to procurement users.

	Frappe 16.65+ builds the desk from ``module_sidebars``, ``dock``, ``app_data[].dock``,
	``canonical_shell``, ``workspaces`` and (on the icon grid) ``desktop_icons``; each is
	filtered here. Server-side permission checks remain the real access control.
	"""
	user = frappe.session.user
	if user == "Administrator":
		return

	roles = set(frappe.get_roles(user))
	is_system_manager = "System Manager" in roles
	if is_system_manager:
		return

	is_finance_user = bool(roles & FINANCE_ROLES) and not (roles & PROCUREMENT_ONLY_ROLES)
	is_procurement_user = bool(roles & PROCUREMENT_ROLES)

	_remove_sidebar_items(bootinfo, lambda item: item.get("link_to") == "User" or item.get("label") in USER_MANAGEMENT_LABELS)

	if not is_finance_user:
		_remove_shell(bootinfo, "Payment Tracking")

	if not is_procurement_user:
		_remove_shell(bootinfo, "Asset Management")
		_remove_sidebar_items(
			bootinfo, lambda item: item.get("link_to") == "Received Asset" or item.get("label") == "Asset Management"
		)


def _get(bootinfo, key):
	return bootinfo.get(key) if hasattr(bootinfo, "get") else getattr(bootinfo, key, None)


def _names_entry(entry, name):
	if isinstance(entry, str):
		return entry == name
	if isinstance(entry, dict):
		return name in (entry.get("name"), entry.get("title"), entry.get("label"), entry.get("link_to"))
	return False


def _remove_sidebar_items(bootinfo, should_remove):
	"""Drop matching link items from every module sidebar."""
	sidebars = _get(bootinfo, "module_sidebars")
	if isinstance(sidebars, dict):
		for sidebar in sidebars.values():
			if isinstance(sidebar, dict) and isinstance(sidebar.get("items"), list):
				sidebar["items"] = [i for i in sidebar["items"] if not (isinstance(i, dict) and should_remove(i))]


def _remove_shell(bootinfo, name):
	"""Remove a sidebar/workspace called ``name`` from every boot payload that names it."""
	sidebars = _get(bootinfo, "module_sidebars")
	if isinstance(sidebars, dict):
		sidebars.pop(name, None)
		# Links to the hidden sidebar from other sidebars
		_remove_sidebar_items(
			bootinfo, lambda item: item.get("link_type") == "Sidebar" and item.get("link_to") == name
		)

	dock = _get(bootinfo, "dock")
	if isinstance(dock, dict):
		for app, entries in dock.items():
			if isinstance(entries, list):
				dock[app] = [e for e in entries if not _names_entry(e, name)]

	for app in _get(bootinfo, "app_data") or []:
		if isinstance(app, dict) and isinstance(app.get("dock"), list):
			app["dock"] = [e for e in app["dock"] if not _names_entry(e, name)]

	# Entities that would open inside the hidden shell fall back to the home shell instead.
	shells = _get(bootinfo, "canonical_shell")
	if isinstance(shells, dict):
		for kind, mapping in shells.items():
			if isinstance(mapping, dict):
				shells[kind] = {entity: shell for entity, shell in mapping.items() if shell != name}

	workspaces = _get(bootinfo, "workspaces")
	if isinstance(workspaces, dict) and isinstance(workspaces.get("pages"), list):
		workspaces["pages"] = [p for p in workspaces["pages"] if not _names_entry(p, name)]

	for key in ("desktop_icons", "allowed_workspaces"):
		entries = _get(bootinfo, key)
		if isinstance(entries, list):
			bootinfo[key] = [e for e in entries if not _names_entry(e, name)]
