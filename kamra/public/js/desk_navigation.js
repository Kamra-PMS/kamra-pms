/* Compact Desk navigation. Presentation only: native routes and permissions stay intact. */
(() => {
	"use strict";
	const PANEL_ID = "kamra-desk-navigation";
	const MARKER = "data-kamra-desk-compact";

	function policyFor(boot) {
		const policy = boot && boot.kamra_desk_navigation;
		if (!policy || !["setup", "product"].includes(policy.mode) || !Array.isArray(policy.links)) {
			return null;
		}
		const links = policy.links.filter((link) =>
			link && typeof link.label === "string" && typeof link.url === "string" &&
			/^\/(?!\/)/.test(link.url) && !/[\\\u0000-\u001f\u007f]/.test(link.url)
		);
		return links.length ? { mode: policy.mode, links } : null;
	}

	function makePanel(doc, policy) {
		const panel = doc.createElement("nav");
		panel.id = PANEL_ID;
		panel.className = "kamra-desk-navigation";
		panel.setAttribute("aria-label", "TravigoPMS navigation");
		const title = doc.createElement("strong");
		title.textContent = policy.mode === "setup" ? "TravigoPMS · Setup" : "TravigoPMS";
		panel.append(title);
		for (const link of policy.links) {
			const anchor = doc.createElement("a");
			anchor.textContent = link.label;
			anchor.setAttribute("href", link.url);
			panel.append(anchor);
		}
		return panel;
	}

	function start(win) {
		const doc = win.document;
		let signature = "";
		let queued = false;
		function clear() {
			doc.getElementById(PANEL_ID)?.remove();
			for (const element of doc.querySelectorAll(`[${MARKER}]`)) element.removeAttribute(MARKER);
			signature = "";
		}
		function reconcile() {
			queued = false;
			const policy = policyFor(win.frappe?.boot);
			const main = doc.querySelector(".main-section");
			if (!policy || !main) {
				clear();
				return;
			}
			const nextSignature = JSON.stringify(policy);
			let panel = doc.getElementById(PANEL_ID);
			if (!panel || signature !== nextSignature) {
				panel?.remove();
				panel = makePanel(doc, policy);
				main.prepend(panel);
				signature = nextSignature;
			}
			// Only mark the known v16 DOM after a usable replacement has mounted.
			// Unknown/future markup keeps its native navigation.
			for (const sidebar of doc.querySelectorAll(".body-sidebar-container")) {
				if (sidebar.querySelector(".body-sidebar-top .sidebar-items")) {
					sidebar.setAttribute(MARKER, "sidebar");
				} else {
					sidebar.removeAttribute(MARKER);
				}
			}
			for (const dock of doc.querySelectorAll("#desk-dock")) {
				if (dock.querySelector(".dock-items") && dock.querySelector(".dock-user")) {
					dock.setAttribute(MARKER, "dock");
				} else {
					dock.removeAttribute(MARKER);
				}
			}
			const route = win.frappe?.get_route?.();
			const isDesktop = Array.isArray(route) && route.length === 1 && route[0] === "desktop";
			for (const desktop of doc.querySelectorAll(".desktop-wrapper")) {
				if (isDesktop && desktop.querySelector(".desktop-container .icons-container")) {
					desktop.setAttribute(MARKER, "desktop");
				} else {
					desktop.removeAttribute(MARKER);
				}
			}
		}
		function schedule() {
			if (queued) return;
			queued = true;
			win.requestAnimationFrame(reconcile);
		}
		const observer = new win.MutationObserver(schedule);
		observer.observe(doc.body, { childList: true, subtree: true });
		win.frappe?.router?.on?.("change", schedule);
		if (win.jQuery) win.jQuery(doc).on("app_ready page-change", schedule);
		reconcile();
	}

	if (typeof window !== "undefined" && window.document) {
		if (window.document.readyState === "loading") {
			window.document.addEventListener("DOMContentLoaded", () => start(window), { once: true });
		} else {
			start(window);
		}
	}
})();
