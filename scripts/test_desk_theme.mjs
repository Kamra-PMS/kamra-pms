/** Native ThemeSwitcher regression in an explicitly synthetic Desk shell.
 * Uses real deployed Desk CSS/ThemeSwitcher, pinned v16.25 ThemeSwitcher and
 * Dialog, and real jQuery/Bootstrap. Authentication, field rendering and the
 * per-user persistence endpoint are mocked; this is not authenticated live QA.
 * Initial HTML defaults execute the production Python context hook with DB stubs.
 * First run downloads immutable assets; FRAPPE_THEME_ASSET_DIR can supply them.
 */
import strictAssert from 'node:assert/strict';
let assertionCount = 0;
const assert = (...args) => { assertionCount++; return strictAssert(...args); };
for (const method of ['equal','deepEqual']) assert[method] = (...args) => { assertionCount++; return strictAssert[method](...args); };
import fs from 'node:fs/promises';
import path from 'node:path';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(path.join(root, 'frontend', 'package.json'));
const { chromium } = require('playwright');
const assetDir = process.env.FRAPPE_THEME_ASSET_DIR || path.join(root, 'artifacts/native-theme-fixtures');
const screenshotDir = process.env.THEME_SCREENSHOTS || path.join(root, 'artifacts/desk-theme');
const raw = 'https://raw.githubusercontent.com/frappe/frappe/v16.25.0/';
const deployed = 'https://travigo-pms-dev.travigo.tech/assets/frappe/dist/';
const assets = {
  'jquery.min.js': [raw + 'frappe/public/js/lib/jquery/jquery.min.js', '05b85d96f41fff14d8f608dad03ab71e2c1017c2da0914d7c59291bad7a54f8e'],
  'libs.bundle.js': [deployed + 'js/libs.bundle.2C7YIMWO.js', 'f5a2583c01ce749a3bddd05fd20475e0d2e5213584809954956db2fd6424ff03'],
  'desk.bundle.js': [deployed + 'js/desk.bundle.TF3RG3K6.js', 'abbdacf305dabee3872ad6f863dbd04bd8f08b43551596d6ac47cf68b632b6a3'],
  'desk.bundle.css': [deployed + 'css/desk.bundle.PBMFROLJ.css', 'a9204130ca953d15d9f285abf7f21c23b30fca60de253652348249a18e416621'],
  'theme_switcher.js': [raw + 'frappe/public/js/frappe/ui/theme_switcher.js', '9128a9c20d49196676d7e4ea2d37427857e03902b9c8407ad15a5dc9bf75c21b'],
  'theme_switcher.scss': [raw + 'frappe/public/scss/desk/theme_switcher.scss', 'b8260f77e089853b006da63d0e948116a99fbcedfcf74eba1bb8c76fb45c0f2a'],
  'dialog.js': [raw + 'frappe/public/js/frappe/ui/dialog.js', '00bc10fbce3c04241908905b1349a763ad1804b4d3db40a7fd8da1f0e6031c52'],
};
await fs.mkdir(assetDir, { recursive: true });
await fs.mkdir(screenshotDir, { recursive: true });
const files = {};
for (const [name, [url, hash]] of Object.entries(assets)) {
  let buffer;
  try { buffer = await fs.readFile(path.join(assetDir, name)); }
  catch {
    const response = await fetch(url, { signal: AbortSignal.timeout(30000) });
    assert.equal(response.ok, true, `download ${url}`);
    buffer = Buffer.from(await response.arrayBuffer());
    await fs.writeFile(path.join(assetDir, name), buffer);
  }
  assert.equal(createHash('sha256').update(buffer).digest('hex'), hash, `immutable fixture ${name}`);
  files[name] = buffer.toString('utf8');
}
const bundle = files['desk.bundle.js'];
const deployedStart = bundle.indexOf('frappe.ui.ThemeSwitcher=class');
const deployedEnd = bundle.indexOf('var Jr=new Map', deployedStart);
assert(deployedStart > 0 && deployedEnd > deployedStart, 'deployed switcher extraction boundaries');
files['deployed-switcher.js'] = bundle.slice(deployedStart, deployedEnd);
files['native-dialog.js'] = files['dialog.js'].replace(/^import .*;\n/gm, '');
// Native preview SCSS uses CSS-compatible nesting and one simple flex mixin.
files['legacy-preview.css'] = files['theme_switcher.scss'].replace(/^\s*\/\/.*$/gm,'').replace('@include flex(flex, center, center, null);','display:flex;align-items:center;justify-content:center;');
files['desk_theme.js'] = await fs.readFile(path.join(root, 'kamra/public/js/desk_theme.js'), 'utf8');
files['desk_theme.css'] = await fs.readFile(path.join(root, 'kamra/public/css/desk_theme.css'), 'utf8');
const preferences = new Map([['alice', 'Light'], ['bob', 'Dark']]);
const saves = [];
// Simulate only Frappe's native late Light fallback; Hybrid resolution belongs
// exclusively to the production hook imported below, never to fixture JS.
const contextAdapter = String.raw`
import importlib.util, json, sys, types
payload = json.load(sys.stdin)
raw = payload["raw"]
user = payload["actor"] + "@example.invalid"
reads, writes = [], []
def read(doctype, name, field):
    if (doctype, name, field) != ("User", user, "desk_theme"):
        raise AssertionError("Unexpected preference read")
    reads.append((doctype, name, field))
    return raw
def write(*args, **kwargs):
    writes.append((args, kwargs))
    raise AssertionError("Rendering must not rewrite a saved preference")
frappe = types.ModuleType("frappe")
frappe.session = types.SimpleNamespace(user=user)
frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
frappe.db = types.SimpleNamespace(get_value=read, set_value=write, sql=write)
frappe.get_cached_value = read
sys.modules["frappe"] = frappe
spec = importlib.util.spec_from_file_location("qa_production_desk_theme", payload["module_path"])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
# frappe.sessions.get() overwrites earlier boot defaults this way.
native = raw or "Light"
boot = {"desk_theme": native, "user": {"name": user}}
context = {"path": "desk", "template": "www/desk.html", "desk_theme": native, "boot": boot}
module.apply_default_theme(context)
print(json.dumps({"context": context, "original_boot": boot, "reads": reads, "writes": writes}))
`;
function productionContext(actor) {
  const processResult = spawnSync(process.env.THEME_PYTHON || (process.platform === 'win32' ? 'python' : 'python3'), ['-B', '-c', contextAdapter], {
    input: JSON.stringify({ actor, raw: preferences.has(actor) ? preferences.get(actor) : null, module_path: path.join(root, 'kamra/desk_theme.py') }),
    encoding: 'utf8',
  });
  if (processResult.status !== 0) throw new Error(`Production context adapter failed: ${processResult.stderr || processResult.error}`);
  return JSON.parse(processResult.stdout);
}
const script = (name) => `<script src="/fixture/${name}"></script>`;
function html(actor, version, control) {
  const rendered = productionContext(actor);
  let mode = rendered.context.desk_theme.toLowerCase();
  // Deliberately incomplete alternatives are negative controls only. A boot-only
  // or JS-only default can look fixed after load while the initial HTML is Light.
  if (control === 'boot-only' || control === 'js-only') {
    mode = (preferences.get(actor) || 'Light').toLowerCase();
    rendered.context.boot.desk_theme = control === 'boot-only' ? 'Hybrid' : 'Light';
  }
  return `<!doctype html><html data-theme-mode="${mode}" data-theme="${mode}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Hybrid theme · synthetic QA</title><link rel="stylesheet" href="/fixture/desk.bundle.css">${version === 'deployed' ? '' : '<link rel="stylesheet" href="/fixture/legacy-preview.css">'}<link rel="stylesheet" href="/fixture/desk_theme.css"><style>
  .qa-layout{display:flex;min-height:calc(100vh - 56px)} .qa-central{flex:1;min-width:0;padding:32px} .qa-central .frappe-card{padding:24px;background:var(--card-bg);color:var(--text-color);border:1px solid var(--border-color);border-radius:10px} .qa-central h1{font-size:24px} .qa-caption{font-size:12px;color:var(--text-muted)} .body-sidebar{min-height:calc(100vh - 56px)} .body-sidebar .sidebar-item-label{margin-left:6px} .qa-native-header .navbar{flex-wrap:nowrap;height:56px;padding:12px 24px;display:flex;gap:16px;justify-content:space-between} #drawer{display:none} .qa-native-header .search-bar{min-width:0;flex:1}.qa-native-header .btn{flex-shrink:0}.qa-mark{font-weight:600;color:var(--text-color)} @media(max-width:575px){#drawer{display:inline-flex} .qa-central{padding:20px} .qa-native-header .navbar{padding:10px 12px}.qa-brand,.qa-native-header .search-bar{display:none}.qa-layout{position:relative}.body-sidebar-container{z-index:1020}} </style></head><body>
  <svg style="display:none"><symbol id="qa-house" viewBox="0 0 24 24"><path d="M3 11L12 3L21 11V21H3Z" fill="none"/></symbol></svg>
  <div class="main-section"><header class="qa-native-header"><nav class="navbar"><span class="qa-mark qa-brand">TravigoPMS · Theme Test Hotel</span><button id="drawer" class="btn btn-default" aria-label="Open navigation">☰</button><div class="search-bar"><input class="form-control" aria-label="Search" placeholder="Search test records"></div><button class="btn btn-default" id="open-theme">Switch Theme</button></nav></header><div class="qa-layout"><div class="body-sidebar-container expanded"><div class="body-sidebar"><div class="body-sidebar-top"><strong class="qa-mark">Theme Test Hotel</strong><div class="sidebar-items"><div class="standard-sidebar-item active-sidebar"><a href="#property" class="item-anchor" aria-current="page"><svg class="icon"><use href="#qa-house"></use></svg><span class="sidebar-item-label">Property</span></a></div><div class="standard-sidebar-item" id="hover-item"><a href="#rooms" class="item-anchor"><svg class="icon"><use href="#qa-house"></use></svg><span class="sidebar-item-label">Rooms</span></a></div><div class="standard-sidebar-item"><a href="#settings" class="item-anchor"><span class="sidebar-item-label">Settings</span></a></div></div></div><div class="body-sidebar-bottom"><span class="qa-caption">Synthetic QA account</span></div></div></div><main class="qa-central"><h1>Property</h1><p class="qa-caption">Synthetic shell · real native theme picker and Desk CSS · no guest data</p><div class="frappe-card" id="central-card"><h2>Theme Test Hotel</h2><p>Test property for Hybrid theme verification.</p><label>Property name<input class="form-control" value="Theme Test Hotel" readonly></label><hr><p>Rooms: 12 · Currency: THB</p><button id="modern-drawer-open" class="btn btn-default">Open modern navigation</button></div></main></div></div>
  <div id="modern-drawer" class="desk-mobile-sheet" hidden style="position:fixed;inset:70px 16px 16px;z-index:1040;padding:20px;border-radius:12px"><button id="modern-drawer-close" class="btn btn-default">Close modern navigation</button><div class="desk-mobile-sheet-sidebar"></div></div><script>window.__=(s)=>s;window.toTitle=(s)=>s[0].toUpperCase()+s.slice(1);window.frappe={boot:${JSON.stringify(rendered.context.boot)},ui:{form:{},keys:{get_key:e=>({ArrowRight:'right',ArrowLeft:'left'}[e.key]||e.key)}},utils:{icon:()=>'<svg class="icon"><use href="#qa-house"></use></svg>'},provide:function(p){let o=window;for(const k of p.split('.'))o=o[k]||(o[k]={})},show_alert:()=>{},xcall:(method,args)=>fetch('/api/method/'+method+'?actor=${actor}',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json())};</script>
  ${script('libs.bundle.js')}
  <script>frappe.ui.FieldGroup=class {make(){}refresh_section_collapse(){}focus_on_first_input(){this.$wrapper.find('button:visible').first().trigger('focus')}};frappe.get_modal=(title,body)=>$(\`<div class="modal" role="dialog" aria-label="Switch Theme" tabindex="-1"><div class="modal-dialog"><div class="modal-content"><div class="modal-header"><div class="fill-width flex title-section"><h4 class="modal-title">\${title}</h4></div><button class="btn-modal-close btn btn-default" data-dismiss="modal" aria-label="Close">×</button></div><div class="modal-body">\${body}</div><div class="modal-footer hide"><div class="standard-actions"></div><div class="custom-actions"></div></div></div></div></div>\`);</script>
  ${script('native-dialog.js')}${script(version === 'deployed' ? 'deployed-switcher.js' : 'theme_switcher.js')}${script('desk_theme.js')}${script('desk_theme.js')}
  <script>${control === 'js-only' ? 'document.documentElement.setAttribute("data-theme-mode","hybrid");' : ''}new MutationObserver(()=>frappe.ui.set_theme()).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme-mode']});frappe.ui.add_system_theme_switch_listener();frappe.ui.set_theme();document.querySelector('#open-theme').onclick=()=>{frappe.theme_switcher=new frappe.ui.ThemeSwitcher();frappe.theme_switcher.dialog.animate=false;frappe.theme_switcher.show()};document.querySelector('#modern-drawer-open').onclick=()=>{let d=document.querySelector('#modern-drawer');d.querySelector('.desk-mobile-sheet-sidebar').innerHTML=document.querySelector('.sidebar-items').outerHTML;d.hidden=false};document.querySelector('#modern-drawer-close').onclick=()=>document.querySelector('#modern-drawer').hidden=true;document.querySelector('#drawer').onclick=()=>document.querySelector('.body-sidebar-container').classList.toggle('expanded');if(innerWidth<576)document.querySelector('.body-sidebar-container').classList.remove('expanded');</script></body></html>`;
}
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname.startsWith('/fixture/')) {
    const name = url.pathname.split('/').at(-1);
    if (!(name in files)) { res.writeHead(404).end(); return; }
    res.setHeader('Content-Type', name.endsWith('.css') ? 'text/css' : 'text/javascript');
    res.end(files[name]); return;
  }
  if (url.pathname === '/api/method/frappe.core.doctype.user.user.switch_theme') {
    let body = ''; for await (const part of req) body += part;
    const { theme } = JSON.parse(body); const actor = url.searchParams.get('actor');
    assert(['Light','Dark','Automatic','Hybrid'].includes(theme));
    preferences.set(actor, theme); saves.push({actor, theme});
    res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify({message:null})); return;
  }
  res.setHeader('Content-Type', 'text/html');
  res.end(html(url.searchParams.get('actor') || 'alice', url.searchParams.get('version') || 'deployed', url.searchParams.get('control')));
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const origin = `http://127.0.0.1:${server.address().port}`;
let browser;
const results = [];
const defaultResults = [];
async function paintedContrast(page, selectors) {
  return page.evaluate(selectors => {
    const rgb = s => (s.match(/[\d.]+/g)||[]).map(Number);
    const luminance = c => c.slice(0,3).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);
    return selectors.map(selector => {
      const el=document.querySelector(selector), style=getComputedStyle(el);
      let node=el, background=[255,255,255];
      while(node){const c=rgb(getComputedStyle(node).backgroundColor);if(c.length===3||c[3]===1){background=c;break;}node=node.parentElement;}
      const foreground=rgb(selector.includes('use') ? style.stroke : style.color);
      const ratio=(Math.max(luminance(foreground),luminance(background))+.05)/(Math.min(luminance(foreground),luminance(background))+.05);
      return {selector,foreground,background,ratio};
    });
  }, selectors);
}

try {
  browser = await chromium.launch({ ...(process.env.THEME_BROWSER_PATH ? { executablePath: process.env.THEME_BROWSER_PATH } : {}), headless: true, args: ['--no-sandbox'] });
  for (const version of ['deployed', 'v16.25.0']) {
    const assertionStart = assertionCount;
    preferences.set('alice','Light'); preferences.set('bob','Dark');
    const context = await browser.newContext({ viewport:{width:1280,height:900}, colorScheme:'light' });
    await context.route('**/*',route=>new URL(route.request().url()).origin===origin ? route.continue() : route.abort());
    const page = await context.newPage(); const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(`${origin}/desk/kamra/property?actor=alice&version=${version}`);
    await page.waitForFunction(()=>!!window.frappe?.ui?.ThemeSwitcher);
    const mode = async expected => {
      await page.waitForFunction(v=>document.documentElement.dataset.themeMode===v, expected);
      await page.waitForFunction(()=>document.documentElement.dataset.theme===document.documentElement.dataset.themeMode||document.documentElement.dataset.themeMode==='automatic');
    };
    const open = async () => {
      await page.getByRole('button',{name:'Switch Theme',exact:true}).click();
      await page.locator('.kamra-theme-grid [data-kamra-theme]').nth(3).waitFor();
      assert.equal(await page.locator('.kamra-theme-grid:visible [data-kamra-theme]').count(),4);
    };
    const card = name => page.locator(`.kamra-theme-grid:visible [data-kamra-theme="${name}"]`).getByRole('button').or(page.locator(`.kamra-theme-grid:visible [data-kamra-theme="${name}"][role="button"]`)).first();
    const choose = async name => {
      const response = page.waitForResponse(r=>r.url().includes('/api/method/') && r.request().method()==='POST');
      await card(name).click(); await response; await mode(name);
    };
    await open();
    assert.equal(await page.locator('.kamra-theme-grid:visible').evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length),4);
    await choose('hybrid');
    assert.equal(await card('hybrid').getAttribute('aria-pressed'),'true');
    assert.deepEqual(await page.locator('.kamra-theme-grid:visible [data-kamra-theme].selected').evaluateAll(es=>es.map(e=>e.dataset.kamraTheme)),['hybrid']);
    await page.screenshot({path:path.join(screenshotDir,`${version}-picker.png`),fullPage:true});
    await page.getByRole('button',{name:'Close',exact:true}).click();
    await page.waitForFunction(()=>getComputedStyle(document.querySelector('.body-sidebar')).backgroundColor==='rgb(15, 15, 15)');
    const colors = await page.evaluate(()=>Object.fromEntries(['.body-sidebar','.qa-native-header .navbar','#central-card'].map(s=>{let c=getComputedStyle(document.querySelector(s));return[s,{bg:c.backgroundColor,fg:c.color}]})));
    assert.equal(colors['.body-sidebar'].bg,'rgb(15, 15, 15)');
    assert.equal(colors['.qa-native-header .navbar'].bg,'rgb(15, 15, 15)');
    assert.equal(colors['#central-card'].bg,'rgb(255, 255, 255)');
    await page.screenshot({path:path.join(screenshotDir,`${version}-desktop.png`),fullPage:true});
    await page.reload(); await mode('hybrid');
    await page.emulateMedia({colorScheme:'dark'}); await mode('hybrid');
    assert.equal(await page.locator('#central-card').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(255, 255, 255)');
    const activeContrast = await paintedContrast(page,['.active-sidebar .item-anchor','.active-sidebar .icon use']);
    for(const check of activeContrast) assert(check.ratio>=4.5,`active ${check.selector} contrast ${check.ratio}`);
    await page.locator('#hover-item').hover();
    await page.waitForFunction(()=>getComputedStyle(document.querySelector('#hover-item')).backgroundColor==='rgb(43, 43, 43)');
    assert.equal(await page.locator('#hover-item').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(43, 43, 43)');
    const hoverContrast = await paintedContrast(page,['#hover-item .item-anchor','#hover-item .icon use']);
    for(const check of hoverContrast) assert(check.ratio>=4.5,`hover ${check.selector} contrast ${check.ratio}`);
    const link=page.locator('#hover-item a'); await link.focus(); await page.keyboard.press('Tab'); await page.keyboard.press('Shift+Tab');
    const focused=await link.evaluate(e=>({outline:getComputedStyle(e).outlineColor,width:getComputedStyle(e).outlineWidth}));
    assert.equal(focused.outline,'rgb(112, 182, 240)'); assert.equal(focused.width,'2px');
    const focusContrast = await paintedContrast(page,['#hover-item .item-anchor','#hover-item .icon use']);
    for(const check of focusContrast) assert(check.ratio>=4.5,`focus ${check.selector} contrast ${check.ratio}`);
    const contrast = await page.evaluate(()=>{
      const rgb=s=>(s.match(/[\d.]+/g)||[]).slice(0,3).map(Number);
      const luminance=c=>c.map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);
      const ratio=(a,b)=>(Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
      const checks=[];
      for(const s of ['.body-sidebar .item-anchor','.body-sidebar .qa-caption','.qa-native-header input']){const e=document.querySelector(s),c=getComputedStyle(e);checks.push([s,ratio(rgb(c.color),[15,15,15])]);}
      const icon=getComputedStyle(document.querySelector('.body-sidebar .icon use')).stroke;
      checks.push(['sidebar icon',ratio(rgb(icon),[15,15,15])]);return checks;
    });
    for(const [target,ratio] of contrast) assert(ratio>=4.5,`${target} contrast ${ratio}`);
    const bob=await context.newPage(); await bob.goto(`${origin}/desk/kamra/property?actor=bob&version=${version}`);
    await bob.waitForFunction(()=>document.documentElement.dataset.themeMode==='dark');
    assert.equal(preferences.get('bob'),'Dark'); await bob.close();
    for(const existing of ['light','dark','automatic']) {
      await open(); await choose(existing);
      await page.getByRole('button',{name:'Close',exact:true}).click();
      await page.reload(); await mode(existing);
      if(existing==='automatic') {
        for(const os of ['light','dark']){await page.emulateMedia({colorScheme:os});await page.waitForFunction(v=>document.documentElement.dataset.theme===v,os);}
      }
    }
    await open();
    const hybrid=card('hybrid'); await hybrid.focus();
    const response=page.waitForResponse(r=>r.url().includes('/api/method/'));
    await page.keyboard.press('Space');await response;await mode('hybrid');
    assert.equal(await hybrid.getAttribute('aria-pressed'),'true');
    const leftResponse = page.waitForResponse(r=>r.url().includes('/api/method/'));
    await page.keyboard.press('ArrowLeft'); await leftResponse;
    await mode(version === 'deployed' ? 'dark' : 'automatic');
    const rightResponse = page.waitForResponse(r=>r.url().includes('/api/method/'));
    await page.keyboard.press('ArrowRight'); await rightResponse; await mode('hybrid');
    assert.equal(await hybrid.getAttribute('aria-pressed'),'true');
    await page.getByRole('button',{name:'Close',exact:true}).click();
    await page.setViewportSize({width:390,height:844});await page.reload();await mode('hybrid');
    assert.equal(await page.locator('.body-sidebar-container').evaluate(e=>e.classList.contains('expanded')),false);
    await page.getByRole('button',{name:'Open navigation'}).click();
    await page.waitForFunction(()=>getComputedStyle(document.querySelector('.body-sidebar')).backgroundColor==='rgb(15, 15, 15)');
    assert.equal(await page.locator('.body-sidebar').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(15, 15, 15)');
    assert.equal(await page.locator('#central-card').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(255, 255, 255)');
    await page.screenshot({path:path.join(screenshotDir,`${version}-mobile.png`),fullPage:true});
    await page.getByRole('button',{name:'Open navigation'}).click();
    await page.getByRole('button',{name:'Open modern navigation',exact:true}).click();
    assert.equal(await page.locator('#modern-drawer').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(15, 15, 15)');
    const sheetContrast=await paintedContrast(page,['#modern-drawer .active-sidebar .item-anchor','#modern-drawer .active-sidebar .icon use']);
    for(const check of sheetContrast) assert(check.ratio>=4.5,`mobile sheet ${check.selector} contrast ${check.ratio}`);
    await page.screenshot({path:path.join(screenshotDir,`${version}-mobile-sheet.png`),fullPage:true});
    await page.getByRole('button',{name:'Close modern navigation',exact:true}).click();
    for (const name of ['light','dark','automatic','hybrid']) {
      await open(); await choose(name);
      if(name==='hybrid') {
        assert.equal(await page.locator('.kamra-theme-grid:visible').evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length),2);
        assert(await card(name).evaluate(e=>e.getBoundingClientRect().right<=innerWidth));
        await page.screenshot({path:path.join(screenshotDir,`${version}-mobile-picker.png`),fullPage:true});
      }
      await page.getByRole('button',{name:'Close',exact:true}).click();
      await page.reload(); await mode(name);
      assert.equal(preferences.get('alice'), name[0].toUpperCase()+name.slice(1));
    }
    assert.equal(await page.locator('#central-card').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(255, 255, 255)');
    assert.deepEqual(errors,[]);results.push({version,assertions:assertionCount-assertionStart,colors,contrast,activeContrast,hoverContrast,focusContrast,keyboard:true,reload:true,perUserIsolation:true,mobile:true});
    await context.close();
  }
  // First-paint and preservation matrix. Browser response HTML runs the actual
  // production Python context hook; only the database and native boot are stubs.
  const savedCases = [
    { label: 'missing', absent: true, expected: 'hybrid' },
    { label: 'null', raw: null, expected: 'hybrid' },
    { label: 'empty', raw: '', expected: 'hybrid' },
    ...['Light', 'Dark', 'Automatic', 'Hybrid'].map(raw => ({ label: raw.toLowerCase(), raw, expected: raw.toLowerCase() })),
  ];
  const snapshot = page => page.evaluate(() => ({
    mode: document.documentElement.dataset.themeMode,
    resolved: document.documentElement.dataset.theme,
    boot: window.frappe?.boot?.desk_theme,
    sidebar: getComputedStyle(document.querySelector('.body-sidebar')).backgroundColor,
    header: getComputedStyle(document.querySelector('.qa-native-header .navbar')).backgroundColor,
    central: getComputedStyle(document.querySelector('#central-card')).backgroundColor,
  }));
  for (const version of ['deployed', 'v16.25.0']) {
    const assertionStart = assertionCount;
    const cases = [];
    for (const width of [1280, 390]) {
      const viewport = { width, height: width === 390 ? 844 : 900 };
      const noJS = await browser.newContext({ viewport, javaScriptEnabled: false, colorScheme: 'dark' });
      const scripted = await browser.newContext({ viewport, colorScheme: 'light' });
      for (const context of [noJS, scripted]) {
        await context.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
      }
      for (const testCase of savedCases) {
        const actor = `default-${version}-${width}-${testCase.label}`;
        if (testCase.absent) preferences.delete(actor); else preferences.set(actor, testCase.raw);
        const before = { has: preferences.has(actor), value: preferences.get(actor), saves: saves.length };
        const url = `${origin}/desk/kamra/property?actor=${actor}&version=${version}`;
        const firstPaint = await noJS.newPage();
        await firstPaint.goto(url);
        const initial = await snapshot(firstPaint);
        assert.equal(initial.mode, testCase.expected, `${actor}: first-paint mode`);
        assert.equal(initial.resolved, testCase.expected, `${actor}: server-resolved attribute`);
        if (testCase.expected === 'hybrid') {
          assert.equal(initial.sidebar, 'rgb(15, 15, 15)', `${actor}: first-paint sidebar`);
          assert.equal(initial.header, 'rgb(15, 15, 15)', `${actor}: first-paint header`);
          assert.equal(initial.central, 'rgb(255, 255, 255)', `${actor}: first-paint center`);
          if (testCase.label === 'missing') await firstPaint.screenshot({ path: path.join(screenshotDir, `${version}-default-first-paint-${width}.png`), fullPage: true });
        }
        await firstPaint.reload();
        assert.equal((await snapshot(firstPaint)).mode, testCase.expected, `${actor}: JS-disabled reload`);
        await firstPaint.close();
        const page = await scripted.newPage();
        const pageErrors = []; page.on('pageerror', error => pageErrors.push(error.message));
        await page.goto(url);
        await page.waitForFunction(() => !!window.frappe?.ui?.ThemeSwitcher);
        for (const os of ['light', 'dark']) {
          await page.emulateMedia({ colorScheme: os });
          await page.reload();
          const resolved = testCase.expected === 'automatic' ? os : testCase.expected;
          await page.waitForFunction(expected => document.documentElement.dataset.theme === expected, resolved);
          const actual = await snapshot(page);
          assert.equal(actual.mode, testCase.expected, `${actor}: mode with ${os} OS`);
          assert.equal(actual.boot, testCase.expected[0].toUpperCase() + testCase.expected.slice(1), `${actor}: native boot preference`);
          if (testCase.expected === 'hybrid') {
            assert.equal(actual.central, 'rgb(255, 255, 255)', `${actor}: center with ${os} OS`);
          }
        }
        assert.equal(saves.length, before.saves, `${actor}: startup/reload sends no save`);
        assert.deepEqual({ has: preferences.has(actor), value: preferences.get(actor) }, { has: before.has, value: before.value }, `${actor}: raw preference unchanged`);
        assert.deepEqual(pageErrors, [], `${actor}: no startup errors`);
        await page.getByRole('button', { name: 'Switch Theme', exact: true }).click();
        await page.locator('.kamra-theme-grid:visible [data-kamra-theme]').nth(3).waitFor();
        assert.deepEqual(await page.locator('.kamra-theme-grid:visible [data-kamra-theme].selected').evaluateAll(elements => elements.map(element => element.dataset.kamraTheme)), [testCase.expected], `${actor}: picker selected value`);
        await page.close();
        cases.push({ width, preference: testCase.label, expected: testCase.expected, firstPaint: true, reload: true, noWrites: true });
      }
      // An explicit native picker choice overrides the unset default exactly once.
      for (const choice of ['light', 'dark', 'automatic', 'hybrid']) {
        const actor = `explicit-${version}-${width}-${choice}`;
        preferences.delete(actor);
        const page = await scripted.newPage();
        await page.goto(`${origin}/desk/kamra/property?actor=${actor}&version=${version}`);
        await page.waitForFunction(() => !!window.frappe?.ui?.ThemeSwitcher);
        assert.equal((await snapshot(page)).mode, 'hybrid');
        assert.equal(preferences.has(actor), false);
        await page.getByRole('button', { name: 'Switch Theme', exact: true }).click();
        await page.locator('.kamra-theme-grid:visible [data-kamra-theme]').nth(3).waitFor();
        const pick = name => page.locator(`.kamra-theme-grid:visible [data-kamra-theme="${name}"]`).getByRole('button').or(page.locator(`.kamra-theme-grid:visible [data-kamra-theme="${name}"][role="button"]`)).first();
        const initialSaves = saves.length;
        // A default-selected Hybrid follows native no-op behavior until changed.
        if (choice === 'hybrid') {
          await pick('hybrid').click();
          assert.equal(preferences.has(actor), false);
          assert.equal(saves.length, initialSaves);
          const saveLight = page.waitForResponse(response => response.url().includes('/api/method/'));
          await pick('light').click(); await saveLight;
        }
        const response = page.waitForResponse(response => response.url().includes('/api/method/'));
        await pick(choice).click(); await response;
        assert.equal(preferences.get(actor), choice[0].toUpperCase() + choice.slice(1));
        assert.equal(saves.length - initialSaves, choice === 'hybrid' ? 2 : 1);
        await page.reload();
        await page.waitForFunction(mode => document.documentElement.dataset.themeMode === mode, choice);
        assert.equal(preferences.get(actor), choice[0].toUpperCase() + choice.slice(1));
        assert.equal(saves.length - initialSaves, choice === 'hybrid' ? 2 : 1);
        await page.close();
      }
      // Deliberately incomplete boot-only/JS-only fixes fail first-paint checks.
      for (const control of ['boot-only', 'js-only']) {
        const actor = `negative-${version}-${width}-${control}`;
        preferences.delete(actor);
        const page = await noJS.newPage();
        await page.goto(`${origin}/desk/kamra/property?actor=${actor}&version=${version}&control=${control}`);
        const actual = await snapshot(page);
        assert.equal(actual.mode, 'light', `${control}: incomplete fixture still paints Light`);
        assert(actual.sidebar !== 'rgb(15, 15, 15)', `${control}: negative control must not pass dark-chrome first paint`);
        assert.equal(preferences.has(actor), false);
        await page.close();
      }
      // Light in rendered HTML is ambiguous: it may be a real saved choice.
      // This deliberate JS-only mutant proves why replacing all Light is unsafe.
      const savedLightActor = `negative-saved-light-${version}-${width}`;
      preferences.set(savedLightActor, 'Light');
      const savedLightSaves = saves.length;
      const brokenDefault = await scripted.newPage();
      await brokenDefault.goto(`${origin}/desk/kamra/property?actor=${savedLightActor}&version=${version}&control=js-only`);
      await brokenDefault.waitForFunction(() => !!window.frappe?.ui?.ThemeSwitcher);
      assert.equal((await snapshot(brokenDefault)).mode, 'hybrid', 'negative control must expose the overwritten saved Light');
      assert.equal(preferences.get(savedLightActor), 'Light', 'stored Light remains the authoritative saved choice');
      assert.equal(saves.length, savedLightSaves, 'negative control does not write live preferences');
      await brokenDefault.close();
      await noJS.close(); await scripted.close();
    }
    defaultResults.push({ version, assertions: assertionCount - assertionStart, cases, negativeControls: ['boot-only', 'js-only', 'js-only-overrides-saved-light'] });
  }
  await fs.writeFile(path.join(screenshotDir,'results.json'),JSON.stringify({scope:'Synthetic Desk shell; real deployed and pinned native switchers, real native Dialog and Desk CSS; mocked per-user endpoint',assets,saves,results,defaultResults},null,2));
  console.log(JSON.stringify({passed:true,scope:'synthetic-shell-real-native-switcher',versions:results.map(r=>({version:r.version,assertions:r.assertions})),defaultVersions:defaultResults.map(r=>({version:r.version,assertions:r.assertions})),screenshots:screenshotDir},null,2));
} finally { await browser?.close(); await new Promise(resolve=>server.close(resolve)); }
