"""Defensive proof guard ordering tests with intercepted native side effects.

No Frappe site, filesystem effect, protected-byte movement or network is used.
Real production predicates/mixins run against current-read boundary doubles.
"""
from __future__ import annotations
import ast
import copy
from contextvars import ContextVar
import hashlib
import importlib.util
from pathlib import Path
import posixpath
import sys
import types
from urllib.parse import unquote, urlsplit
import unittest
from unittest.mock import patch

from kamra.manual_payout_file import ProtectedManualPayoutFile
ROOT = Path(__file__).resolve().parents[1]

class Refused(Exception): pass
class Busy(Exception): pass
class Retry(Exception): pass
class Row(dict):
	def __getattr__(self, key):
		if key.startswith("__"): raise AttributeError(key)
		return self.get(key)
	def __setattr__(self, key, value): self[key] = value

class NativeFile(Row):
	def is_new(self): return bool(self.get("_new"))
	def get_doc_before_save(self): return self.get("_old")
	def effect(self, method, *args, **kwargs):
		self.trace.append((method, args, kwargs))
		if self.get("sentinel"): raise AssertionError("Native byte-effect sentinel unexpectedly reached")
		return method + "-return"
	def before_insert(self):
		result = self.effect("before_insert")
		if self.get("resolved_url"): self.file_url = self.resolved_url
		return result
	def validate(self): return self.effect("validate")
	def on_trash(self): return self.effect("on_trash")
	def before_rename(self, *args, **kwargs): return self.effect("before_rename", *args, **kwargs)
	def save_file(self, *args, **kwargs):
		result = self.effect("save_file", *args, **kwargs)
		if self.get("resolved_url"):
			self.file_url = self.resolved_url
			return self.write_file()
		return result
	def write_file(self, *args, **kwargs): return self.effect("write_file", *args, **kwargs)

class ManualPayoutFileTests(unittest.TestCase):
	def setUp(self):
		self.files, self.reads = {}, []
		self.bills = {"PAYOUT-A": 1, "SUPPLIER-A": 0}
		self.busy = False
		def throw(message, error=Refused): raise error(message)
		def get_value(doctype, filters, fields="name", **kwargs):
			self.assertTrue(kwargs.get("for_update")); self.assertFalse(kwargs.get("wait", True))
			self.reads.append(("value", doctype, filters))
			if self.busy: raise Busy("synthetic mutex busy")
			if doctype == "Vendor Bill": return self.bills.get(filters)
			self.assertEqual(doctype, "File")
			row = self.files.get(filters)
			if not row: return None
			return copy.deepcopy(row) if isinstance(fields, (list, tuple)) else row.get(fields)
		def get_values(doctype, filters, fields, **kwargs):
			self.assertEqual(doctype, "File"); self.assertTrue(kwargs.get("as_dict"))
			self.assertTrue(kwargs.get("for_update")); self.assertFalse(kwargs.get("wait", True))
			self.reads.append(("matches", dict(filters)))
			if self.busy: raise Busy("synthetic mutex busy")
			return [copy.deepcopy(r) for r in self.files.values() if all(r.get(k)==v for k,v in filters.items())]
		frappe = types.SimpleNamespace(db=types.SimpleNamespace(get_value=get_value, get_values=get_values),
			throw=throw, PermissionError=Refused, ValidationError=Retry, QueryTimeoutError=Busy, QueryDeadlockError=Busy)
		self.api = types.ModuleType("kamra.manual_payout")
		self.api.__dict__.update(frappe=frappe, _=lambda s:s, cint=lambda v:int(v or 0),
			get_url=lambda:"https://synthetic.invalid", posixpath=posixpath, unquote=unquote, urlsplit=urlsplit,
			hashlib=hashlib, BILL="Vendor Bill", _FILE_WRITE=ContextVar("proof_test_writer", default=False))
		tree=ast.parse((ROOT/"manual_payout.py").read_text())
		nodes=[]
		for n in tree.body:
			if isinstance(n, ast.FunctionDef) and (n.name.startswith("_proof_") or n.name in
			 {"_deny", "_get", "_new_proof_allowed", "_assert_new_proof_bytes", "_private_share_target", "protect_share", "protect_evidence", "protect_delete", "protect_rename"}): nodes.append(n)
			elif isinstance(n, ast.Assign) and any(isinstance(t,ast.Name) and t.id=="_PROOF_FILE_FIELDS" for t in n.targets): nodes.append(n)
		exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),str(ROOT/"manual_payout.py"),"exec"),self.api.__dict__)
		partner=types.ModuleType("kamra.ota_finance_reconciliation")
		def statement_guard(doc, method, *args, **kwargs):
			if doc.get("statement_protected"): raise Refused("statement boundary")
		partner.protect_statement_file=statement_guard
		self.patcher=patch.dict(sys.modules,{"kamra.manual_payout":self.api,"kamra.ota_finance_reconciliation":partner})
		self.patcher.start(); self.addCleanup(self.patcher.stop)
		self.proof = Row(name="PROOF-A",file_name="payout-fixture.jpg",file_url="/private/files/payout-fixture.jpg",
			thumbnail_url=None,content_hash="proof-hash",attached_to_doctype="Vendor Bill",attached_to_name="PAYOUT-A",
			attached_to_field="payments",is_private=1,owner="Administrator")
		self.files[self.proof.name]=copy.deepcopy(self.proof)

	def file(self, *, protected=True, new=False, cls=None, **values):
		cls=cls or type("GuardedPayoutFile",(ProtectedManualPayoutFile,NativeFile),{})
		if protected: data=dict(self.proof)
		else: data=dict(name="ORDINARY-A",file_name="ordinary.jpg",file_url="/private/files/ordinary.jpg",
			thumbnail_url=None,content_hash="ordinary-hash",attached_to_doctype="Property",attached_to_name="HOTEL",
			attached_to_field=None,is_private=1,owner="Administrator")
		data.update(doctype="File",trace=[],_new=new,sentinel=True);data.update(values)
		return cls(data)

	def denied(self, doc, method, *args, **kwargs):
		with self.assertRaises(Refused): getattr(doc,method)(*args,**kwargs)
		self.assertEqual(doc.trace,[],"native effect must be intercepted before callback")

	def partner_mixin(self):
		path=ROOT/"ota_finance_file.py"
		if not path.exists(): path=ROOT.parents[1]/"integration-reference/ota_finance_file.py"
		spec=importlib.util.spec_from_file_location("statement_mixin_fixture",path)
		module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
		return module.ProtectedStatementFile

	def test_existing_proof_denies_every_controller_effect_before_sentinel(self):
		for method in ("before_insert","before_validate","validate","on_trash","before_rename","save_file","write_file"):
			with self.subTest(method=method): self.denied(self.file(),method)

	def test_existing_proof_stays_immutable_inside_service_context(self):
		token=self.api._FILE_WRITE.set(True)
		try:
			for method in ("before_insert","before_validate","validate","on_trash","before_rename","save_file","write_file"):
				with self.subTest(method=method): self.denied(self.file(),method)
		finally: self.api._FILE_WRITE.reset(token)

	def test_only_new_unique_private_service_proof_creation_reaches_native(self):
		doc=self.file(new=True,name="NEW",file_name="payout-new.jpg",file_url="/private/files/payout-new.jpg",content_hash="new-hash",sentinel=False)
		token=self.api._FILE_WRITE.set(True)
		try:
			self.assertEqual(doc.before_insert(),"before_insert-return")
			self.assertEqual(doc.validate(),"validate-return")
			self.assertEqual(doc.save_file(b"synthetic",overwrite=True),"save_file-return")
			self.assertEqual(doc.write_file("arg",mode="fixture"),"write_file-return")
			self.assertEqual((doc.is_private,doc.owner),(1,"Administrator"))
			self.assertEqual(doc.trace[-2:],[('save_file',(b'synthetic',),{'overwrite':True}),('write_file',('arg',),{'mode':'fixture'})])
		finally: self.api._FILE_WRITE.reset(token)

	def test_new_proof_outside_service_context_is_denied(self):
		doc=self.file(new=True,name="NEW",file_url="/private/files/payout-new.jpg",content_hash="new-hash")
		self.denied(doc,"save_file")

	def test_service_context_cannot_create_alias_to_established_proof(self):
		doc=self.file(new=True,name="NEW",content_hash="different")
		token=self.api._FILE_WRITE.set(True)
		try: self.denied(doc,"before_insert")
		finally: self.api._FILE_WRITE.reset(token)

	def test_new_proof_rejects_unbound_established_matching_bytes(self):
		self.files['UNBOUND']=Row(name='UNBOUND',file_url='/private/files/unbound.jpg',content_hash='new-hash',attached_to_doctype=None,attached_to_name=None)
		doc=self.file(new=True,name='NEW',file_url='/private/files/payout-new.jpg',content_hash='new-hash')
		token=self.api._FILE_WRITE.set(True)
		try: self.denied(doc,'write_file')
		finally: self.api._FILE_WRITE.reset(token)

	def test_prebinding_hash_mutex_rejects_existing_unbound_bytes(self):
		content=b'opaque synthetic fixture'
		self.files['UNBOUND']=Row(name='UNBOUND',content_hash=hashlib.md5(content,usedforsecurity=False).hexdigest())
		with self.assertRaises(Refused): self.api._assert_new_proof_bytes(content)
		self.assertEqual(self.reads[0][0],'matches')

	def test_prebinding_hash_mutex_allows_unique_bytes(self):
		self.assertIsNone(self.api._assert_new_proof_bytes(b'unique fixture'))

	def test_current_old_thumbnail_hash_and_canonical_aliases_are_protected(self):
		cases=(
			{'file_url':self.proof.file_url},
			{'file_url':'https://synthetic.invalid'+self.proof.file_url},
			{'file_url':'/files/../../private/files/payout-fixture.jpg'},
			{'file_url':'/%70rivate/files/payout-fixture.jpg'},
			{'thumbnail_url':self.proof.file_url},
			{'content_hash':self.proof.content_hash},
			{'_old':Row(file_url=self.proof.file_url,is_private=1)},
			{'_old':Row(thumbnail_url=self.proof.file_url,is_private=1)},
			{'_old':Row(content_hash=self.proof.content_hash,is_private=1)},
		)
		for values in cases:
			with self.subTest(values=values): self.denied(self.file(protected=False,**values),'validate')

	def test_native_delete_basename_and_thumbnail_targets_are_protected(self):
		for field in ('file_url','thumbnail_url'):
			with self.subTest(field=field):
				doc=self.file(protected=False,**{field:'/unrelated/payout-fixture.jpg'})
				self.denied(doc,'on_trash')

	def test_native_privacy_move_derived_basename_is_protected(self):
		doc=self.file(protected=False,is_private=0,file_url='/unrelated/payout-fixture.jpg',_old=Row(is_private=1,file_url='/private/files/ordinary.jpg'))
		self.denied(doc,'validate')

	def test_stored_protected_identity_cannot_be_hidden_by_new_flag_or_metadata(self):
		doc=self.file(protected=False,name='PROOF-A',new=True,file_url=None,content_hash=None)
		token=self.api._FILE_WRITE.set(True)
		try:self.denied(doc,'save_file')
		finally:self.api._FILE_WRITE.reset(token)

	def test_ordinary_file_methods_forward_once_without_guard_side_effects(self):
		doc=self.file(protected=False,sentinel=False)
		for method in ('before_insert','before_validate','validate','on_trash','before_rename','save_file','write_file'):
			result=getattr(doc,method)()
			self.assertEqual(result,None if method=='before_validate' else method+'-return')
		self.assertEqual([t[0] for t in doc.trace],['before_insert','validate','on_trash','before_rename','save_file','write_file'])

	def test_final_resolved_target_is_rechecked_before_native_write(self):
		doc=self.file(protected=False,new=True,sentinel=False,resolved_url=self.proof.file_url)
		with self.assertRaises(Refused):doc.save_file(b'opaque',overwrite=True)
		self.assertEqual([t[0] for t in doc.trace],['save_file'])

	def test_all_matching_file_mutexes_precede_attachment_inspection(self):
		self.files['UNBOUND']=Row(name='UNBOUND',file_url=self.proof.file_url,content_hash='alias',attached_to_doctype=None)
		self.denied(self.file(protected=False,file_url=self.proof.file_url),'validate')
		last_match=max(i for i,r in enumerate(self.reads) if r[0]=='matches')
		first_bill=min(i for i,r in enumerate(self.reads) if r[:2]==('value','Vendor Bill'))
		self.assertGreater(first_bill,last_match)

	def test_busy_mutex_fails_closed_before_sentinel(self):
		self.busy=True;doc=self.file()
		with self.assertRaises(Retry):doc.write_file()
		self.assertEqual(doc.trace,[])

	def test_unrelated_database_error_is_not_hidden_as_retry(self):
		doc=self.file(protected=False)
		with patch.object(self.api.frappe.db,'get_values',side_effect=RuntimeError('unexpected database error')):
			with self.assertRaisesRegex(RuntimeError,'unexpected database error'):doc.write_file()
		self.assertEqual(doc.trace,[])

	def test_both_actual_file_mixins_preserve_sentinel_order_and_arguments(self):
		other=self.partner_mixin()
		for order in ((ProtectedManualPayoutFile,other),(other,ProtectedManualPayoutFile)):
			cls=type('ComposedProofFile',(*order,NativeFile),{})
			for source in ('payout','statement'):
				for method in ('validate','on_trash','before_rename','save_file','write_file'):
					with self.subTest(order=order,source=source,method=method):
						doc=self.file(cls=cls,protected=source=='payout',statement_protected=source=='statement')
						self.denied(doc,method)
			ordinary=self.file(cls=cls,protected=False,sentinel=False)
			self.assertEqual(ordinary.save_file(b'x',overwrite=True),'save_file-return')
			self.assertEqual(ordinary.write_file('y',flag=1),'write_file-return')
			self.assertEqual(ordinary.trace,[('save_file',(b'x',),{'overwrite':True}),('write_file',('y',),{'flag':1})])

	def test_hook_registration_keeps_other_file_mixins(self):
		source=(ROOT/'hooks.py').read_text();marker='extend_doctype_class = globals().get("extend_doctype_class", {})';end='del _payout_file_mixin, _file_mixins'
		# Finance and payout both register cooperative File mixins. Select only
		# this payout block so the fixture is independent of source block order.
		start=source.rfind(marker,0,source.index('_payout_file_mixin ='))
		self.assertNotEqual(start,-1)
		code=compile(source[start:source.index(end,start)+len(end)],str(ROOT/'hooks.py'),'exec')
		for existing in ('other.File',['other.File'],['statement.File','other.File']):
			env={'extend_doctype_class':{'File':existing,'Other':['untouched']}}
			exec(code,env);exec(code,env)
			self.assertEqual(env['extend_doctype_class']['File'].count('kamra.manual_payout_file.ProtectedManualPayoutFile'),1)
			self.assertEqual(env['extend_doctype_class']['Other'],['untouched'])

if __name__=='__main__':unittest.main()
