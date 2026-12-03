"""Fill the vetted BIFF8 template without re-rendering its styles or support sheets.

Only cell-table / shared-string records and dependent offsets change. Do not use
this writer with an arbitrary workbook: the bundled template is hash pinned.
"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from struct import pack, unpack_from

from xlrd import open_workbook
from xlrd.compdoc import CompDoc
from xlwt.CompoundDoc import XlsDoc

TEMPLATE = Path(__file__).with_name("data") / "tm30-upload-template.xls"
TEMPLATE_SHA256 = "e86098e66d2476e1e168774d3c25e0c0433cc177ea4c9e675027addc97b344bb"
SHEETS = ["แบบแจ้งที่พัก Inform Accom", "ตัวอย่างข้อมูล Ex", "สัญชาติ Nationality", "เพศ Gender "]


def records(stream):
	pos = 0
	while pos + 4 <= len(stream):
		kind, size = unpack_from("<HH", stream, pos)
		if kind == size == 0:
			break  # OLE stream padding
		end = pos + 4 + size
		if end > len(stream):
			raise ValueError("template_record_truncated")
		yield kind, stream[pos + 4 : end]
		pos = end


def record(kind, data):
	return pack("<HH", kind, len(data)) + data


def container(stream):
	target = BytesIO()
	XlsDoc().save(target, stream)
	return target.getvalue()


def append_strings(globals_, values, references=None):
	"""Append whole BIFF8 strings at continuation boundaries (no split text).

	Existing SST bytes, including rich text runs, remain unchanged. ExtSST is an
	optional acceleration index, omitted because strings have been appended.
	"""
	output = []
	pending = []
	for value in values:
		raw = value.encode("utf-16le")
		if len(raw) > 8000:
			raise ValueError("template_cell_too_long")
		pending.append(pack("<HB", len(raw) // 2, 1) + raw)
	chunks, chunk = [], b""
	for encoded in pending:
		if len(chunk) + len(encoded) > 8224:
			chunks.append(record(0x3C, chunk))
			chunk = b""
		chunk += encoded
	if chunk:
		chunks.append(record(0x3C, chunk))
	inside = False
	count = None
	for kind, data in globals_:
		if inside and kind != 0x3C:
			output.extend(chunks)
			inside = False
		if kind == 0xFC:
			total, count = unpack_from("<II", data)
			data = (
				pack("<II", total + (len(values) if references is None else references), count + len(values))
				+ data[8:]
			)
			inside = True
		if kind != 0xFF:
			output.append(record(kind, data))
	if count is None:
		raise ValueError("template_sst_missing")
	return b"".join(output), count


def assemble(globals_, sheets):
	"""Recalculate BoundSheet and INDEX pointers after any cell-table insertion."""
	offsets, cursor = [], len(globals_)
	for sheet in sheets:
		offsets.append(cursor)
		cursor += len(sheet)
	index = 0
	fixed = []
	for kind, data in records(globals_):
		if kind == 0x85:
			data = pack("<I", offsets[index]) + data[4:]
			index += 1
		fixed.append(record(kind, data))
	if index != 4:
		raise ValueError("template_sheets_invalid")
	for i, sheet in enumerate(sheets):
		cursor = offsets[i]
		buckets, column_width = [], None
		for kind, data in records(sheet):
			if kind == 0x55:
				column_width = cursor
			if kind == 0xD7:
				buckets.append(cursor)
			cursor += 4 + len(data)
		if column_width is None:
			raise ValueError("template_column_width_missing")
		for kind, data in records(sheet):
			if kind == 0x20B:
				relocated = data[:12] + pack("<I", column_width) + b"".join(pack("<I", v) for v in buckets)
				if len(relocated) != len(data):
					raise ValueError("template_index_size_invalid")
				data = relocated
			fixed.append(record(kind, data))
	return b"".join(fixed)


def parts(blob):
	stream = CompDoc(blob).get_named_stream("Workbook")
	globals_ = []
	for item in records(stream):
		globals_.append(item)
		if item[0] == 0x0A:
			break
	offsets = [unpack_from("<I", d)[0] for k, d in globals_ if k == 0x85]
	sheets = []
	for offset in offsets:
		sheet = []
		for kind, data in records(stream[offset:]):
			sheet.append(record(kind, data))
			if kind == 0x0A:
				break
		sheets.append(b"".join(sheet))
	return globals_, sheets, offsets


def fill(rows):
	blob = TEMPLATE.read_bytes()
	if sha256(blob).hexdigest() != TEMPLATE_SHA256:
		raise ValueError("template_integrity_failed")
	globals_, sheets, _offsets = parts(blob)
	original = open_workbook(file_contents=blob, on_demand=True)
	lookup = {value: i for i, value in enumerate(original._sharedstrings)}
	values, indices = [], []
	for row in rows:
		for value in row:
			value = str(value)
			if value not in lookup:
				lookup[value] = len(original._sharedstrings) + len(values)
				values.append(value)
			indices.append(lookup[value])
	original.release_resources()
	globals_, _ = append_strings(globals_, values, references=len(indices))
	source = list(records(sheets[0]))
	header_rows = [record(k, d) for k, d in source if k == 0x208 and unpack_from("<H", d)[0] == 0]
	header_cells = [record(k, d) for k, d in source if k == 0xFD and unpack_from("<H", d)[0] == 0]
	if len(header_rows) != 1 or len(header_cells) != 9:
		raise ValueError("template_header_invalid")
	# The template's first-sheet column defaults use text XF 71. Preserve its
	# font, alignment, borders and @ format for every inserted cell.
	height = next(unpack_from("<H", d, 2)[0] for k, d in source if k == 0x225)
	original_rows = {unpack_from("<H", d)[0]: d for k, d in source if k == 0x208}
	original_styles = {
		(unpack_from("<H", d)[0], unpack_from("<H", d, 2)[0]): unpack_from("<H", d, 4)[0]
		for k, d in source
		if k in (0xFD, 0x201)
	}
	remaining_blanks = {}
	for k, d in source:
		if k == 0x201 and unpack_from("<H", d)[0] > len(rows):
			remaining_blanks.setdefault(unpack_from("<H", d)[0], []).append(record(k, d))
	last_row = max(len(rows), *original_rows)
	cell_table = []
	# MS-XLS 2.2.1: at most 32 ROW records, then their cells, then DBCell.
	# Keep the original formatted H5 blank and custom row height when not filled.
	for start in range(0, last_row + 1, 32):
		row_records, cells = [], []
		for r in range(start, min(start + 32, last_row + 1)):
			if r == 0:
				row_records.append(header_rows[0])
				cells.append(b"".join(header_cells))
			elif r <= len(rows):
				row_data = original_rows.get(r, pack("<HHHHHHI", r, 0, 9, height, 0, 0, 0x100))
				row_records.append(record(0x208, row_data[:2] + pack("<HH", 0, 9) + row_data[6:]))
				cells.append(
					b"".join(
						record(
							0xFD,
							pack("<HHHI", r, c, original_styles.get((r, c), 71), indices[(r - 1) * 9 + c]),
						)
						for c in range(9)
					)
				)
			elif r in remaining_blanks:
				row_records.append(record(0x208, original_rows[r]))
				cells.append(b"".join(remaining_blanks[r]))
		row_bytes = b"".join(row_records)
		block = row_bytes + b"".join(cells)
		cell_offsets = [len(row_bytes) - len(row_records[0]), *[len(v) for v in cells[:-1]]]
		cell_table.append(
			block + record(0xD7, pack("<I", len(block)) + b"".join(pack("<H", v) for v in cell_offsets))
		)
	output, inserted = [], False
	for kind, data in source:
		if kind == 0x20B:
			data = pack("<IIII", 0, 0, last_row + 1, 0) + b"\x00" * (4 * len(cell_table))
		if kind == 0x200:
			data = pack("<IIHHH", 0, last_row + 1, 0, 9, 0)
		if kind == 0x208 and not inserted:
			output.extend(cell_table)
			inserted = True
		# Only the replaced cell table is removed; INDEX was resized above and
		# its absolute pointers are calculated once all sheet positions are known.
		if kind in (0x208, 0xFD, 0x201, 0xBE, 0xD7):
			continue
		output.append(record(kind, data))
	if not inserted:
		raise ValueError("template_rows_missing")
	sheets[0] = b"".join(output)
	return container(assemble(globals_, sheets))
