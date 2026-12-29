"""Mask companion ID numbers and personal details already stored in the
change history. Safe to run again: a masked value is left alone."""

from kamra.version_privacy import scrub_all_versions


def execute():
	scrub_all_versions()
