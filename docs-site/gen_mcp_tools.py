#!/usr/bin/env python3
"""Generate docs-site/mcp-tools.md from kamra.mcp_tools.

Run from docs-site/:  python3 gen_mcp_tools.py
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from kamra.mcp_tools import (  # noqa: E402
	READ,
	SENSITIVE_WRITE,
	TOOL_COUNT,
	TOOLS,
	WRITE,
	classification,
)

LABEL = {READ: "Read", WRITE: "Write", SENSITIVE_WRITE: "Sensitive write"}

OUT = os.path.join(HERE, "mcp-tools.md")


def _ascii_dashes(text: str) -> str:
	"""Docs CI rejects Unicode em/en dashes in published markdown."""
	return (
		text.replace("\u2014", " - ")
		.replace("\u2013", "-")
		.replace(" — ", " - ")
		.replace("—", " - ")
		.replace(" – ", " - ")
		.replace("–", "-")
	)


def main() -> None:
	groups: dict[str, list] = defaultdict(list)
	for spec in TOOLS:
		groups[spec.group].append(spec)

	lines = [
		"# MCP tool reference",
		"",
		f"Kamra exposes **{TOOL_COUNT} governed tools** on the hosted MCP",
		"endpoint (`/mcp`) and the stdio sidecar (`mcp/kamra_mcp.py`). Every",
		"call runs as the connected user - **role** permissions apply, tools",
		"are further filtered by the property's **enabled modules**, prices",
		"come from the pricing engine, and each action is recorded in the",
		"activity ledger.",
		"",
		"This page is generated from `kamra/mcp_tools.py`. Re-run",
		"`python3 gen_mcp_tools.py` in `docs-site/` when the registry changes.",
		"",
		"## Classification",
		"",
		"Every tool is one of three kinds. MCP clients get it in each tool's",
		"`_meta` as `kamra/classification` (`read`, `write` or `sensitive_write`)",
		"next to the standard annotations (`readOnlyHint`, `destructiveHint`,",
		"`openWorldHint`).",
		"",
		"- **Read**: looks only, changes nothing. A read-only connection",
		"  (OAuth scope `kamra.mcp.read`) lists and runs these tools only.",
		"- **Write**: makes a change in Kamra. A tool that reads and writes is",
		"  a write.",
		"- **Sensitive write**: a write that can't simply be undone, reaches",
		"  someone outside Kamra (a message or payment link to the guest), or",
		"  records or moves money (payments, refunds, deposits, waivers). A",
		"  client should ask before every use.",
		"",
		"| Kind | Tools |",
		"| --- | --- |",
	]
	counts = {k: sum(1 for t in TOOLS if classification(t) == k) for k in LABEL}
	for kind, label in LABEL.items():
		lines.append(f"| {label} | {counts[kind]} |")
	lines.append("")
	order = [
		"Front desk",
		"Ops",
		"Housekeeping",
		"Billing",
		"Revenue",
		"Briefings",
		"Night audit",
		"Groups",
		"Banquets",
		"F&B",
		"Laundry",
		"Onboarding",
		"Channels",
		"Agents",
	]
	# a group missing above still gets its section, after the others
	order += sorted(set(groups) - set(order))
	for group in order:
		specs = groups.get(group) or []
		if not specs:
			continue
		lines.append(f"## {group}")
		lines.append("")
		for spec in specs:
			args = ", ".join(spec.parameters)
			sig = f"`{spec.name}({args})`" if args else f"`{spec.name}()`"
			lines.append(f"### {sig}")
			lines.append("")
			lines.append(_ascii_dashes(spec.description))
			lines.append("")
			lines.append(f"Endpoint: `kamra.{spec.dotted}`.")
			lines.append(f"Classification: **{LABEL[classification(spec)]}**.")
			if spec.mutating:
				lines.append("Mutating - logged to the activity ledger.")
			lines.append("")
	text = _ascii_dashes("\n".join(lines).rstrip() + "\n")
	with open(OUT, "w", encoding="utf-8") as f:  # nosemgrep: frappe-security-file-traversal -- OUT is a fixed path in the docs folder; docs build script, not a request handler
		f.write(text)
	print(f"wrote {OUT} ({TOOL_COUNT} tools)")


if __name__ == "__main__":
	main()
