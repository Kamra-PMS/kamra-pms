"""Generate only the Apartment API reference and scoped Postman collection."""

from pathlib import Path
import tempfile
import ast
import copy

import gen_api


def collect_apartment():
	modules = []
	for module, folder, note in gen_api.MODULES:
		tree = ast.parse((Path(gen_api.APP) / f"{module}.py").read_text())
		constants = {}
		for node in tree.body:
			if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
				try:
					constants[node.targets[0].id] = ast.literal_eval(node.value)
				except (ValueError, TypeError):
					pass
		class ResolveConstants(ast.NodeTransformer):
			def visit_Name(self, node):
				value = constants.get(node.id)
				return ast.copy_location(ast.Constant(value=value), node) if isinstance(value, (str, int, bool)) else node
		endpoints = []
		for node in tree.body:
			if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
				continue
			resolved = copy.deepcopy(node)
			resolved.decorator_list = [ResolveConstants().visit(d) for d in resolved.decorator_list]
			whitelisted, guest, methods, roles = gen_api.decorators(resolved)
			if whitelisted:
				endpoints.append({"module": module, "name": node.name, "guest": guest,
					"method": "POST" if methods == ["POST"] else "GET/POST", "roles": roles,
					"doc": (ast.get_docstring(node) or "").strip(), "params": gen_api.params(node)})
		modules.append({"module": module, "folder": folder, "note": note, "endpoints": endpoints})
	return modules


def generate():
	here = Path(__file__).resolve().parent
	gen_api.MODULES = [row for row in gen_api.MODULES if row[0].startswith("apartment")]
	modules = collect_apartment()
	with tempfile.TemporaryDirectory(prefix="apartment-api-") as temporary:
		directory = Path(temporary)
		(directory / "public").mkdir()
		previous = gen_api.HERE
		try:
			gen_api.HERE = str(directory)
			count = gen_api.write_markdown(modules)
			gen_api.write_postman(modules)
		finally:
			gen_api.HERE = previous
		markdown = (directory / "api-reference.md").read_text()
		first_section = markdown.index("\n## " + modules[0]["folder"])
		header = (
			"---\noutline: 2\n---\n\n# Apartment API reference\n\n"
			f"{count} staff endpoints generated from the Apartment source. "
			"Explicit Property grants and endpoint-specific business permissions apply. "
			"No endpoint is available to Guest. Financial actions retain existing "
			"AR permissions; some actions additionally require human Finance or Hotel Admin.\n\n"
			"See [Apartment](./apartment) for lifecycle, posting and dependency limits. "
			"The [scoped Postman collection](/apartment.postman_collection.json) uses "
			"placeholder credentials. Do not run mutation examples against live data.\n"
		)
		(here / "apartment-api.md").write_text(header + markdown[first_section:])
		(here / "public/apartment.postman_collection.json").write_text(
			(directory / "public/kamra.postman_collection.json").read_text()
		)
	print(f"Generated {count} Apartment endpoints; shared API documents were not rewritten")


if __name__ == "__main__":
	generate()
