// Copyright (c) 2026, HeyKoala and contributors
frappe.ui.form.on("iCal Feed", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.import_url) return;
		frm.add_custom_button(__("Sync now"), () =>
			frappe.call({
				method: "kamra.ical.sync_now",
				args: { feed: frm.doc.name },
				freeze: true,
				callback: () => frm.reload_doc(),
			}),
		);
	},
});
