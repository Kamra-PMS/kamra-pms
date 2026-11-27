/* Hybrid extends the native Frappe theme picker and its per-user save flow. */
(() => {
	"use strict";
	const Native = window.frappe?.ui?.ThemeSwitcher;
	if (!Native || Native.kamraHybridTheme) return;

	frappe.ui.ThemeSwitcher = class extends Native {
		static kamraHybridTheme = true;

		setup_dialog() {
			super.setup_dialog();
			this.body.addClass("kamra-theme-grid");
		}

		async fetch_themes() {
			await super.fetch_themes();
			if (!this.themes.some((theme) => theme.name === "hybrid")) {
				this.themes.push({
					name: "hybrid",
					label: __("Hybrid"),
					info: __("Dark sidebar and header, light content"),
				});
			}
			return this.themes;
		}

		get_preview_html(theme) {
			const preview = super.get_preview_html(theme);
			preview.attr("data-kamra-theme", theme.name);
			const button = preview.is("button") ? preview : preview.find("button").first();
			button.attr("aria-pressed", String(this.current_theme === theme.name));
			// Frappe v16.25 uses clickable divs; keep native buttons on newer builds.
			if (!preview.is("button") && !preview.find("button").length) {
				preview.attr({
					role: "button",
					tabindex: "0",
					"aria-label": theme.label,
					"aria-pressed": String(this.current_theme === theme.name),
				});
				preview.on("keydown.kamra-theme", (event) => {
					if (event.key !== "Enter" && event.key !== " ") return;
					event.preventDefault();
					event.stopPropagation();
					preview.trigger("click");
				});
			}
			return preview;
		}

		toggle_theme(theme) {
			const result = super.toggle_theme(theme);
			for (const item of this.themes) {
				const preview = item.$html;
				const control = preview?.attr("role") === "button"
					? preview : preview?.find("button").first();
				control?.attr("aria-pressed", String(this.current_theme === item.name));
			}
			return result;
		}
	};
})();
