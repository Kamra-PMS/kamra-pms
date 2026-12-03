"""BIFF-level regression against the uploaded original's structural fingerprint."""

import hashlib
import json
import unittest
from pathlib import Path
from struct import unpack_from
from unittest.mock import patch

import xlrd

from kamra import tm30_template as template

FIXTURE = Path(__file__).with_name("fixtures") / "tm30-original-layout.json"
CELL_RECORDS = {0x208, 0xFD, 0x201, 0xBE, 0x20B, 0xD7, 0x200}


def digest(items):
	return hashlib.sha256(b"".join(template.record(k, d) for k, d in items)).hexdigest()


def profile(blob):
	globals_, sheets, _ = template.parts(blob)
	book = xlrd.open_workbook(file_contents=blob, formatting_info=True)
	# Exclude only string contents, relocated offsets and stripped author field.
	global_digest = digest((k, d) for k, d in globals_ if k not in (0xFC, 0x3C, 0xFF, 0x85, 0x5C))
	profiles = []
	for i, sheet in enumerate(sheets):
		canonical = []
		for kind, data in template.records(sheet):
			if kind == 0x20B:
				continue
			if i == 1 and kind == 0xFD:
				data = data[:6]  # sample values sanitized, coordinates/style preserved
			canonical.append((kind, data))
		s = book.sheet_by_index(i)
		entry = {"name": s.name, "record_digest": digest(canonical), "visibility": s.visibility}
		if i in (2, 3):
			entry["reference_values_digest"] = hashlib.sha256(
				json.dumps([s.row_values(r) for r in range(s.nrows)], ensure_ascii=False).encode()
			).hexdigest()
		profiles.append(entry)
	return {"global_digest": global_digest, "sheets": profiles}


class TemplateTests(unittest.TestCase):
	def setUp(self):
		self.blob = template.TEMPLATE.read_bytes()
		self.original = json.loads(FIXTURE.read_text(encoding="utf8"))

	def test_original_source_layout_and_four_literal_tabs(self):
		self.assertEqual(hashlib.sha256(self.blob).hexdigest(), template.TEMPLATE_SHA256)
		self.assertEqual(profile(self.blob), self.original["profile"])
		self.assertEqual([x["name"] for x in self.original["profile"]["sheets"]], template.SHEETS)

	def test_all_reference_records_untouched_and_text_guest_rows(self):
		rows = [
			["=SYNTHETIC", "", "QA", "F", "00001234", "FRA", "01/02/2000", "", ""],
			["SYNTHETIC", "", "OTHER", "M", "00000009", "USA", "", "03/12/2026", ""],
		]
		blob = template.fill(rows)
		original = xlrd.open_workbook(file_contents=self.blob, formatting_info=True)
		result = xlrd.open_workbook(file_contents=blob, formatting_info=True)
		self.assertEqual(result.sheet_names(), template.SHEETS)
		a, b = template.parts(self.blob)[1], template.parts(blob)[1]
		for index in range(1, 4):
			# INDEX absolute offsets necessarily move; every other support-sheet
			# record (including its cell values/styles/print data) is identical.
			def normalize(stream):
				return [(k, d) for k, d in template.records(stream) if k != 0x20B]

			self.assertEqual(normalize(a[index]), normalize(b[index]))
			x, y = original.sheet_by_index(index), result.sheet_by_index(index)
			self.assertEqual(
				[x.row_values(r) for r in range(x.nrows)], [y.row_values(r) for r in range(y.nrows)]
			)

		def visuals(stream):
			return [(k, d) for k, d in template.records(stream) if k not in CELL_RECORDS]

		self.assertEqual(visuals(a[0]), visuals(b[0]))
		self.assertEqual(profile(blob)["global_digest"], self.original["profile"]["global_digest"])
		sheet = result.sheet_by_index(0)
		self.assertEqual(sheet.nrows, 5)
		self.assertEqual(sheet.cell_xf_index(4, 7), original.sheet_by_index(0).cell_xf_index(4, 7))
		self.assertEqual(sheet.rowinfo_map[4].__dict__, original.sheet_by_index(0).rowinfo_map[4].__dict__)
		self.assertEqual(sheet.row_values(0), original.sheet_by_index(0).row_values(0))
		for r, values in enumerate(rows, 1):
			self.assertEqual(sheet.row_values(r), values)
			for c in range(9):
				cell = sheet.cell(r, c)
				self.assertEqual(cell.ctype, xlrd.XL_CELL_TEXT)
				self.assertEqual(cell.xf_index, original.sheet_by_index(0).colinfo_map[c].xf_index)
				self.assertEqual(result.format_map[result.xf_list[cell.xf_index].format_key].format_str, "@")
		self.assertEqual(sheet.rowinfo_map[0].__dict__, original.sheet_by_index(0).rowinfo_map[0].__dict__)
		# No formula, macro, external link, or original metadata streams.
		streams = xlrd.compdoc.CompDoc(blob).dirlist
		self.assertEqual({x.name for x in streams if x.tot_size}, {"Workbook"})
		for stream in template.parts(blob)[1]:
			self.assertFalse({0x6, 0x1B8, 0x1AE, 0x17}.intersection(k for k, _ in template.records(stream)))

	def test_thousand_rows_continuation_unicode_and_offsets(self):
		rows = [
			["SYNTHETIC " + str(i) + " ทดสอบ", "", "QA", "F", f"{i:09d}", "FRA", "01/01/2000", "", ""]
			for i in range(1000)
		]
		blob = template.fill(rows)
		book = xlrd.open_workbook(file_contents=blob, formatting_info=True)
		self.assertEqual(book.sheet_by_index(0).nrows, 1001)
		for i, row in enumerate(rows, 1):
			self.assertEqual(book.sheet_by_index(0).row_values(i), row)
		self.assertEqual(book.sheet_names(), template.SHEETS)
		globals_, sheets, _offsets = template.parts(blob)
		self.assertGreater(sum(k == 0x3C for k, _ in globals_), 2)
		# Each INDEX bucket still points to the relocated DBCELL record.
		stream = xlrd.compdoc.CompDoc(blob).get_named_stream("Workbook")
		for sheet in sheets:
			for k, d in template.records(sheet):
				if k == 0x20B:
					self.assertEqual(unpack_from("<H", stream, unpack_from("<I", d, 12)[0])[0], 0x55)
					for p in range(16, len(d), 4):
						self.assertEqual(unpack_from("<H", stream, unpack_from("<I", d, p)[0])[0], 0xD7)

	def test_row_blocks_and_dbcell_relative_offsets(self):
		rows = [["SYNTHETIC", "", "QA", "F", f"{i:09d}", "FRA", "", "", ""] for i in range(1000)]
		first = template.parts(template.fill(rows))[1][0]
		position, starts, cell_starts, blocks = 0, [], [], 0
		for k, d in template.records(first):
			if k == 0x208:
				self.assertEqual(cell_starts, [])
				starts.append(position)
			elif k == 0xFD and unpack_from("<H", d, 2)[0] == 0:
				cell_starts.append(position)
			elif k == 0xD7:
				self.assertTrue(1 <= len(starts) <= 32)
				self.assertEqual(len(starts), len(cell_starts))
				self.assertEqual(position - unpack_from("<I", d)[0], starts[0])
				previous = starts[0] + 20
				for i, expected in enumerate(cell_starts):
					previous += unpack_from("<H", d, 4 + 2 * i)[0]
					self.assertEqual(previous, expected)
				starts, cell_starts = [], []
				blocks += 1
			position += len(d) + 4
		self.assertEqual(blocks, 32)

	def test_before_after_preserves_guest_values_adds_original_presentation(self):
		old = xlrd.open_workbook(str(Path(__file__).with_name("fixtures") / "tm30-before-layout.xls"))
		new = xlrd.open_workbook(
			str(Path(__file__).parents[2] / "frontend/scripts/fixtures/tm30-synthetic-upload.xls")
		)
		self.assertEqual(old.nsheets, 1)
		self.assertEqual(new.nsheets, 4)
		for r in range(old.sheet_by_index(0).nrows):
			self.assertEqual(old.sheet_by_index(0).row_values(r), new.sheet_by_index(0).row_values(r))

	def test_template_tamper_fails_closed(self):
		with (
			patch.object(template, "TEMPLATE_SHA256", "0" * 64),
			self.assertRaisesRegex(ValueError, "template_integrity_failed"),
		):
			template.fill([["synthetic"] * 9])

	def test_sample_identities_are_explicitly_synthetic(self):
		book = xlrd.open_workbook(file_contents=self.blob)
		sample = book.sheet_by_index(1)
		for r in range(1, 6):
			self.assertEqual(sample.cell_value(r, 0), "SYNTHETIC")
			self.assertTrue(sample.cell_value(r, 2).startswith("EXAMPLE "))
			self.assertTrue(sample.cell_value(r, 4).startswith("QA"))
			for c in (6, 7):
				self.assertTrue(sample.cell_value(r, c).endswith("/2000"))


if __name__ == "__main__":
	unittest.main()
