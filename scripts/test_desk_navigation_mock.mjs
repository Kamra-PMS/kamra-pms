// Dependency-free DOM behavior contracts. Browser layout is covered separately.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const source = readFileSync(new URL("../kamra/public/js/desk_navigation.js", import.meta.url), "utf8");
let checks = 0;
class Element {
  constructor(tag, selectors = {}) { this.tag = tag; this.selectors = selectors; this.attrs = {}; this.children = []; this.textContent = ""; }
  setAttribute(k, v) { this.attrs[k] = v; }
  removeAttribute(k) { delete this.attrs[k]; }
  querySelector(s) { return this.selectors[s] || null; }
  append(child) { child.parent = this; this.children.push(child); }
  prepend(child) { child.parent = this; this.children.unshift(child); }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); }
}
function fixture(policy, known = true) {
  const main = new Element("main");
  const sidebar = new Element("aside", known ? { ".body-sidebar-top .sidebar-items": {} } : {});
  const dock = new Element("aside", known ? { ".dock-items": {}, ".dock-user": {} } : {});
  const desktop = new Element("section", known ? { ".desktop-container .icons-container": {} } : {});
  const elements = [sidebar, dock, desktop];
  const doc = {
    body: new Element("body"), readyState: "complete",
    getElementById: id => main.children.find(e => e.id === id) || null,
    createElement: tag => new Element(tag),
    querySelector: s => s === ".main-section" ? main : null,
    querySelectorAll: s => s === ".body-sidebar-container" ? [sidebar] : s === "#desk-dock" ? [dock] :
      s === ".desktop-wrapper" ? [desktop] : s === "[data-kamra-desk-compact]" ? elements.filter(e => e.attrs["data-kamra-desk-compact"]) : [],
  };
  const boot = { user: { roles: ["System Manager"], can_read: ["Property", "DocType"] },
    workspaces: { pages: [{ name: "Build" }] }, page_info: { "customize-form": {} },
    workspace_sidebar_item: { build: { items: [{ link_to: "DocType" }] } },
    module_sidebars: { Core: {} }, desktop_icons: [{ label: "Build" }], dock: { frappe: [] },
    kamra_desk_navigation: policy };
  const original = JSON.stringify(boot);
  const callbacks = [], scheduled = [];
  const win = { document: doc, route: ["desktop"], calls: 0,
    MutationObserver: class { observe() {} }, requestAnimationFrame: f => scheduled.push(f),
    frappe: { boot, router: { on: (_event, fn) => callbacks.push(fn) },
      get_route: () => win.route, set_route: () => win.calls++ } };
  vm.runInNewContext(source, { window: win });
  const change = route => { win.route = route; callbacks.forEach(fn => fn()); while (scheduled.length) scheduled.shift()(); };
  return { main, sidebar, dock, desktop, boot, original, win, change, doc };
}
const links = [{ label: "TravigoPMS", url: "/" }, { label: "Property", url: "/desk/kamra/property" }];
for (const mode of ["product", "setup"]) {
  const f = fixture({ mode, links });
  assert.equal(f.main.children.length, 1); checks++;
  assert.deepEqual(f.main.children[0].children.slice(1).map(a => [a.textContent, a.attrs.href]), links.map(l => [l.label, l.url])); checks++;
  assert.equal(f.sidebar.attrs["data-kamra-desk-compact"], "sidebar"); checks++;
  assert.equal(f.dock.attrs["data-kamra-desk-compact"], "dock"); checks++;
  assert.equal(f.desktop.attrs["data-kamra-desk-compact"], "desktop"); checks++;
  for (const route of [["build"], ["List", "DocType"], ["customize-form"], ["List", "Client Script"], ["List", "Server Script"], ["List", "User Permission"], ["permission-manager"], ["Form", "Property", "Synthetic hotel"]]) {
    f.change(route);
    assert.equal(f.desktop.attrs["data-kamra-desk-compact"], undefined); checks++;
    assert.equal(f.main.children.length, 1); checks++;
    assert.equal(f.win.calls, 0); checks++;
    assert.equal(JSON.stringify(f.boot), f.original); checks++;
    assert.deepEqual(f.win.route, route); checks++;
  }
  // A known container can be reused by a theme with an unknown structure.
  // Its old marker must not keep the new native menu hidden.
  f.sidebar.selectors = {};
  f.dock.selectors = { ".dock-items": {} };
  f.change(["List", "Property"]);
  assert.equal(f.sidebar.attrs["data-kamra-desk-compact"], undefined); checks++;
  assert.equal(f.dock.attrs["data-kamra-desk-compact"], undefined); checks++;
  assert.equal(JSON.stringify(f.boot), f.original); checks++;
  assert.equal(f.main.children.length, 1); checks++;
  // Recognized markup returning should reapply compact presentation.
  f.sidebar.selectors = { ".body-sidebar-top .sidebar-items": {} };
  f.dock.selectors = { ".dock-items": {}, ".dock-user": {} };
  f.change(["List", "Property"]);
  assert.equal(f.sidebar.attrs["data-kamra-desk-compact"], "sidebar"); checks++;
  assert.equal(f.dock.attrs["data-kamra-desk-compact"], "dock"); checks++;
  delete f.boot.kamra_desk_navigation;
  f.change(["desktop"]);
  assert.equal(f.main.children.length, 0); checks++;
  assert.equal(f.doc.querySelectorAll("[data-kamra-desk-compact]").length, 0); checks++;
}
for (const policy of [null, {}, { mode: "technical", links }, { mode: "product", links: [] },
  { mode: "product", links: [{ label: "Unsafe", url: "//external.test" }] }]) {
  const f = fixture(policy);
  assert.equal(f.main.children.length, 0); checks++;
  assert.equal(f.doc.querySelectorAll("[data-kamra-desk-compact]").length, 0); checks++;
}
const unknown = fixture({ mode: "setup", links }, false);
assert.equal(unknown.doc.querySelectorAll("[data-kamra-desk-compact]").length, 0); checks++;
const hostile = fixture({ mode: "product", links: [
  { label: '<img src=x onerror="alert(1)">', url: "/" },
  { label: "External", url: "https://external.test" },
  { label: "Tab", url: "/\t/external.test" },
  { label: "Backslash", url: "/\\external.test" },
] });
assert.equal(hostile.main.children[0].children.length, 2); checks++;
assert.equal(hostile.main.children[0].children[1].textContent, '<img src=x onerror="alert(1)">'); checks++;
assert.equal(hostile.main.children[0].children[1].children.length, 0); checks++;
console.log(`Desk navigation: ${checks} dependency-free DOM assertions passed (no browser/layout claim).`);
