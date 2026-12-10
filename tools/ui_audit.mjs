// CDP-driven UI audit for the 3D scaner replay console.
//
//   node tools/ui_audit.mjs [baseUrl] [outDir]
//
// Launches headless Chrome with a DevTools endpoint, drives the page the way a
// user would (tab buttons, keyboard, deep links, export buttons) and reports
// DOM geometry instead of relying on eyeballing screenshots:
//   * panel / plot rectangles, zero-size plots, missing plot SVGs
//   * text clipped by overflow, unreadable font sizes, off-screen elements
//   * horizontal page overflow, overlapping panels inside one grid
//   * console errors, uncaught exceptions, failed network requests
//   * state probes (active tab, time label, GT button, cloud mode, help overlay)
//   * downloads captured as real files in <outDir>/downloads (download
//     behaviour is allowed and pointed there), plus the anchor/Blob hook as a
//     secondary signal
//
// Screenshots are written for humans; the JSON/TXT report is what the agent
// reads.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync, readdirSync, statSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const BASE = process.argv[2] || 'http://127.0.0.1:8050/';
const OUTDIR = resolve(process.argv[3] || '_shots');
const DLDIR = join(OUTDIR, 'downloads');
const CHROME = process.env.CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const PORT = Number(process.env.CDP_PORT || 9333);
const VW = Number(process.env.VW || 1680);
const VH = Number(process.env.VH || 1050);
const ONLY = (process.env.ONLY || '').split(',').map(s => s.trim()).filter(Boolean);
const sleep = ms => new Promise(r => setTimeout(r, ms));

mkdirSync(OUTDIR, { recursive: true });
mkdirSync(join(OUTDIR, 'downloads'), { recursive: true });
const profile = join(tmpdir(), 'scaner-audit-' + Date.now());

const chrome = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  `--window-size=${VW},${VH}`, '--disable-gpu', '--hide-scrollbars', '--no-first-run',
  '--no-default-browser-check', '--force-device-scale-factor=1',
  '--remote-allow-origins=*', 'about:blank',
], { stdio: 'ignore' });

async function cdpJSON(path) {
  for (let i = 0; i < 80; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}${path}`);
      if (r.ok) return await r.json();
    } catch (e) { /* not up yet */ }
    await sleep(250);
  }
  throw new Error('CDP endpoint not reachable: ' + path);
}

// ---------------------------------------------------------------- page side
function pageAudit() {
  const vw = window.innerWidth, vh = window.innerHeight;
  const issues = [];
  const txt = el => (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 60);
  const rect = el => {
    const r = el.getBoundingClientRect();
    return { x: +r.x.toFixed(1), y: +r.y.toFixed(1), w: +r.width.toFixed(1), h: +r.height.toFixed(1) };
  };
  const visible = el => {
    let p = el;
    while (p && p.nodeType === 1) {
      const s = getComputedStyle(p);
      if (s.display === 'none' || s.visibility === 'hidden') return false;
      p = p.parentElement;
    }
    return true;
  };
  const out = {
    viewport: {
      w: vw, h: vh,
      docW: document.documentElement.scrollWidth,
      docH: document.documentElement.scrollHeight,
    },
    panels: [], plots: [], kpis: [], issues, state: {},
  };
  if (out.viewport.docW > vw + 1) {
    issues.push({ kind: 'page-overflow-x', sel: 'documentElement', text: '',
                  extra: { docW: out.viewport.docW, vw } });
  }

  document.querySelectorAll('.panel').forEach(el => {
    if (!visible(el)) return;
    const r = rect(el);
    const title = txt(el.querySelector('.panel-title') || el);
    out.panels.push(Object.assign({ title }, r));
    if (r.w < 40 || r.h < 40) issues.push({ kind: 'panel-tiny', sel: '.panel', text: title, extra: r });
    if (r.x + r.w > vw + 1.5) issues.push({ kind: 'panel-offscreen-right', sel: '.panel', text: title, extra: r });
  });

  document.querySelectorAll('.js-plotly-plot').forEach(gd => {
    if (!visible(gd)) return;
    const r = rect(gd);
    const svg = gd.querySelector('svg.main-svg');
    const title = txt((gd.closest('.panel') || gd).querySelector('.panel-title') || gd);
    const full = gd._fullData || gd.data || [];
    const traces = full.length;
    const heat = full.filter(t => t && (t.type === 'heatmap' || t.type === 'contour')).length;
    out.plots.push({ title, w: r.w, h: r.h, svg: !!svg, traces, heat });
    if (!svg) issues.push({ kind: 'plot-no-svg', sel: '.js-plotly-plot', text: title, extra: r });
    if (r.w < 60 || r.h < 60) issues.push({ kind: 'plot-tiny', sel: '.js-plotly-plot', text: title, extra: r });
    if (traces === 0) {
      issues.push({ kind: 'plot-empty', sel: '.js-plotly-plot', text: title, extra: r });
    }
  });

  document.querySelectorAll('.kpi').forEach(el => {
    if (!visible(el)) return;
    out.kpis.push({
      label: txt(el.querySelector('.kpi-label') || el),
      value: txt(el.querySelector('.kpi-value') || el),
      note: txt(el.querySelector('.kpi-note') || el),
      rect: rect(el),
    });
  });

  const textSel = [
    '.panel-title', '.panel-sub', '.kpi-label', '.kpi-value', '.kpi-note', '.mini-btn',
    '.tab-btn', '.sensor-row span', '.defect-row span', '.time-label', '.keys',
    '.brand-title', '.brand-sub', '.live', '.status', '.badge', '.sev', '.thumb-cap',
    '.step-title', '.step-body', '.limit', '.spec-k', '.spec-v', 'table.grid th',
    'table.grid td', '.empty', '.legend-row span', '.header-meta span', '.tab-key',
    '.help-title', '.help-row',
  ].join(',');
  document.querySelectorAll(textSel).forEach(el => {
    if (!visible(el)) return;
    const r = rect(el);
    if (r.w === 0 && r.h === 0) return;
    const cs = getComputedStyle(el);
    const fs = parseFloat(cs.fontSize);
    const t = txt(el);
    if (r.x < -1 || r.x + r.w > vw + 1.5) {
      issues.push({ kind: 'text-offscreen', sel: textSel, text: t, extra: r });
    }
    if (el.scrollWidth > el.clientWidth + 1 && cs.overflow !== 'visible') {
      issues.push({
        kind: cs.textOverflow === 'ellipsis' ? 'text-ellipsis' : 'text-clipped',
        sel: textSel, text: t, extra: { sw: el.scrollWidth, cw: el.clientWidth, fs },
      });
    }
    if (fs < 7) issues.push({ kind: 'font-too-small', sel: textSel, text: t, extra: { fs } });
  });

  ['.main-grid', '.profile-top', '.bench-row', '.algo-grid', '.profile-grid', '.trend-grid'].forEach(g => {
    document.querySelectorAll(g).forEach(container => {
      const kids = [...container.children].filter(visible).map(el => ({ t: txt(el).slice(0, 30), r: rect(el) }));
      for (let i = 0; i < kids.length; i++) {
        for (let j = i + 1; j < kids.length; j++) {
          const a = kids[i].r, b = kids[j].r;
          const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
          const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
          if (ox > 2 && oy > 2) {
            issues.push({ kind: 'panel-overlap', sel: g, text: kids[i].t + ' | ' + kids[j].t,
                          extra: { ox: +ox.toFixed(1), oy: +oy.toFixed(1) } });
          }
        }
      }
    });
  });

  const byId = id => document.getElementById(id);
  out.state = {
    url: location.href,
    activeTab: txt(document.querySelector('.tab-btn.active') || { textContent: '' }) || null,
    timeLabel: byId('time-label') ? txt(byId('time-label')) : null,
    gtBtn: byId('gt-btn') ? txt(byId('gt-btn')) : null,
    copyLink: byId('copy-link') ? txt(byId('copy-link')) : null,
    play: byId('play') ? txt(byId('play')) : null,
    reportBtn: byId('export-report') ? txt(byId('export-report')) : null,
    cloudActive: ['cm-cum', 'cm-win', 'cm-cur']
      .filter(id => byId(id) && byId(id).classList.contains('active')),
    help: byId('help-overlay') ? getComputedStyle(byId('help-overlay')).display : null,
    visiblePanes: ['replay', 'profile', 'ledger', 'bench', 'algo']
      .filter(k => byId('tab-' + k) && getComputedStyle(byId('tab-' + k)).display !== 'none'),
    downloads: (window.__downloads || []).length,
  };
  return JSON.stringify(out);
}

function pageReady() {
  const root = document.getElementById('app-root');
  const plots = document.querySelectorAll('.js-plotly-plot svg.main-svg');
  const loading = document.querySelectorAll('[data-dash-is-loading="true"]');
  return JSON.stringify({
    root: !!root, plots: plots.length, loading: loading.length,
    panes: document.querySelectorAll('.tabpane').length,
  });
}

function pagePatchDownloads() {
  window.__downloads = [];
  window.__blobs = [];
  if (!window.__dlPatched) {
    window.__dlPatched = true;
    const create = URL.createObjectURL.bind(URL);
    URL.createObjectURL = function (blob) {
      const url = create(blob);
      window.__blobs.push({ url, blob });
      return url;
    };
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      window.__downloads.push({ download: this.download || '', href: (this.href || '').slice(0, 120) });
      return click.apply(this, arguments);
    };
  }
  return 'patched';
}

function pageDownloads() {
  const out = [];
  (window.__downloads || []).forEach((d, i) => {
    const b = (window.__blobs || [])[i];
    out.push({ download: d.download, href: d.href, size: b ? b.blob.size : null, type: b ? b.blob.type : null });
  });
  return JSON.stringify(out);
}

function pageDlState() {
  const el = document.getElementById('dl');
  if (!el || el.data == null) return 'dl-data: none';
  const d = el.data;
  return 'dl-data: ' + Object.keys(d).join(',') + ' content=' + String(d.content || '').length +
         ' file=' + (d.filename || '?') + ' b64=' + String(!!d.base64);
}

// ------------------------------------------------------------- node side
const report = { base: BASE, viewport: { w: VW, h: VH }, steps: [], console: [], net: [] };
let ws, seq = 0;
const pending = new Map();
const events = [];
const reqUrl = new Map();

function send(method, params = {}) {
  return new Promise((res, rej) => {
    const id = ++seq;
    pending.set(id, { res, rej });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evalJS(expr) {
  const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) {
    throw new Error('eval failed: ' + JSON.stringify(r.exceptionDetails.exception || r.exceptionDetails));
  }
  return r.result.value;
}

const audit = async () => JSON.parse(await evalJS(`(${pageAudit.toString()})()`));

async function waitReady(timeout = 30000) {
  const t0 = Date.now();
  let last = null;
  while (Date.now() - t0 < timeout) {
    try {
      last = JSON.parse(await evalJS(`(${pageReady.toString()})()`));
      if (last.root && last.plots >= 3 && last.loading === 0) return last;
    } catch (e) { /* page mid-navigation */ }
    await sleep(300);
  }
  return last;
}

async function goto(url) {
  await send('Page.navigate', { url });
  await sleep(500);
  const ready = await waitReady();
  await sleep(1200);
  return ready;
}

async function shot(name) {
  try {
    const r = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    writeFileSync(join(OUTDIR, name + '.png'), Buffer.from(r.data, 'base64'));
  } catch (e) { report.console.push({ type: 'screenshot', text: String(e) }); }
}

async function click(sel, wait = 1000) {
  const res = await evalJS(`(() => {
    const el = document.querySelector(${JSON.stringify(sel)});
    if (!el) { return 'MISSING'; }
    el.click();
    return 'ok';
  })()`);
  await sleep(wait);
  return res;
}

const KEYS = {
  ' ': { key: ' ', code: 'Space', vk: 32 },
  ArrowRight: { key: 'ArrowRight', code: 'ArrowRight', vk: 39 },
  ArrowLeft: { key: 'ArrowLeft', code: 'ArrowLeft', vk: 37 },
  Home: { key: 'Home', code: 'Home', vk: 36 },
  End: { key: 'End', code: 'End', vk: 35 },
  g: { key: 'g', code: 'KeyG', vk: 71 },
  c: { key: 'c', code: 'KeyC', vk: 67 },
  l: { key: 'l', code: 'KeyL', vk: 76 },
  h: { key: 'h', code: 'KeyH', vk: 72 },
  '1': { key: '1', code: 'Digit1', vk: 49 },
  '2': { key: '2', code: 'Digit2', vk: 50 },
  '3': { key: '3', code: 'Digit3', vk: 51 },
  '4': { key: '4', code: 'Digit4', vk: 52 },
  '5': { key: '5', code: 'Digit5', vk: 53 },
};

async function press(name, wait = 1000) {
  const k = KEYS[name];
  if (!k) throw new Error('unknown key ' + name);
  const base = { key: k.key, code: k.code, windowsVirtualKeyCode: k.vk, nativeVirtualKeyCode: k.vk };
  await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyDown', text: k.key.length === 1 ? k.key : undefined }, base));
  await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyUp' }, base));
  await sleep(wait);
}

function downloadFiles() {
  try {
    return readdirSync(DLDIR)
      .filter(f => !f.endsWith('.crdownload'))
      .map(f => {
        const st = statSync(join(DLDIR, f));
        return { download: f, size: st.size, mtime: st.mtimeMs };
      });
  } catch { return []; }
}

async function collectDownloads(beforeNames) {
  const list = [];
  for (let i = 0; i < 24; i++) {
    const now = downloadFiles().filter(d => !beforeNames.has(d.download));
    if (now.length) { list.push(...now); break; }
    await sleep(150);
  }
  for (const d of list) {
    try {
      const p = join(DLDIR, d.download);
      const text = readFileSync(p, 'utf8');
      d.textLen = text.length;
      d.head = text.slice(0, 120).replace(/\s+/g, ' ');
      d.ext = (d.download.split('.').pop() || '').toLowerCase();
    } catch (e) { d.error = String(e).slice(0, 120); }
  }
  return list;
}

async function step(name, fn) {
  if (ONLY.length && !ONLY.includes(name)) return;
  const beforeNames = new Set(downloadFiles().map(d => d.download));
  const t0 = Date.now();
  let note = null;
  try { note = await fn(); } catch (e) { note = 'ERROR ' + String(e); }
  const a = await audit();
  const dls = await collectDownloads(beforeNames);
  a.step = name;
  a.note = note;
  a.ms = Date.now() - t0;
  a.downloads = dls;
  report.steps.push(a);
  await shot(name);
  const bad = a.issues.filter(i => i.kind !== 'text-ellipsis');
  console.log(`[${name}] tab=${a.state.activeTab} panes=${a.state.visiblePanes.join('/')} ` +
              `plots=${a.plots.length} panels=${a.panels.length} issues=${a.issues.length} ` +
              `bad=${bad.length} dl=${dls.length} ${note || ''}`);
}

function summarise() {
  const lines = [];
  lines.push(`base ${report.base}  viewport ${VW}x${VH}`);
  for (const s of report.steps) {
    lines.push('');
    lines.push(`== ${s.step}  (${s.ms} ms)${s.note ? '  note: ' + s.note : ''}`);
    lines.push(`   state ${JSON.stringify(s.state)}`);
    lines.push(`   viewport ${JSON.stringify(s.viewport)}`);
    if (s.downloads.length) lines.push(`   downloads ${JSON.stringify(s.downloads)}`);
    const kinds = {};
    s.issues.forEach(i => { kinds[i.kind] = (kinds[i.kind] || 0) + 1; });
    lines.push(`   issue kinds ${JSON.stringify(kinds)}`);
    s.issues.filter(i => i.kind !== 'text-ellipsis').slice(0, 40).forEach(i => {
      lines.push(`     - ${i.kind} ${i.sel} "${i.text}" ${JSON.stringify(i.extra || {})}`);
    });
    s.panels.forEach(p => lines.push(`     panel ${p.title.padEnd(34)} x=${p.x} y=${p.y} w=${p.w} h=${p.h}`));
    s.plots.forEach(p => lines.push(`     plot  ${p.title.padEnd(34)} w=${p.w} h=${p.h} svg=${p.svg} traces=${p.traces} heat=${p.heat}`));
  }
  if (report.console.length) {
    lines.push('');
    lines.push('== console / exceptions');
    report.console.slice(0, 40).forEach(c => lines.push(`   ${c.type}: ${c.text}`));
  }
  if (report.net.length) {
    lines.push('');
    lines.push('== failed requests');
    report.net.slice(0, 40).forEach(n => lines.push(`   ${n.url} ${n.error}`));
  }
  return lines.join('\n');
}

async function main() {
  const version = await cdpJSON('/json/version');
  const targets = await cdpJSON('/json/list');
  const page = targets.find(t => t.type === 'page');
  if (!page) throw new Error('no page target');
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res, { once: true });
    ws.addEventListener('error', rej, { once: true });
  });
  ws.addEventListener('message', ev => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) rej(new Error(JSON.stringify(m.error))); else res(m.result);
      return;
    }
    if (!m.method) return;
    if (m.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(m.params.type)) {
      report.console.push({ type: m.params.type, text: m.params.args.map(a => a.value || a.description || '').join(' ') });
    } else if (m.method === 'Runtime.exceptionThrown') {
      const d = m.params.exceptionDetails;
      report.console.push({ type: 'exception', text: (d.exception && d.exception.description) || d.text });
    } else if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error') {
      report.console.push({ type: 'log', text: m.params.entry.text + ' ' + (m.params.entry.url || '') });
    } else if (m.method === 'Network.requestWillBeSent') {
      reqUrl.set(m.params.requestId, m.params.request.url);
    } else if (m.method === 'Network.responseReceived') {
      const r = m.params.response;
      if (r.url.includes('_dash-update-component') && r.status >= 400) {
        report.console.push({ type: 'callback-http', text: `${r.status} ${r.url}` });
      }
    } else if (m.method === 'Network.loadingFailed') {
      report.net.push({ url: reqUrl.get(m.params.requestId) || m.params.requestId, error: m.params.errorText });
    }
    events.push(m.method);
  });
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');
  await send('Network.enable');
  await send('Page.bringToFront');
  rmSync(DLDIR, { recursive: true, force: true });
  mkdirSync(DLDIR, { recursive: true });
  try {
    await send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: DLDIR });
  } catch (e) {
    report.console.push({ type: 'download-behavior', text: String(e).slice(0, 160) });
  }

  const ready = await goto(BASE);
  report.ready = ready;
  await evalJS(`(${pagePatchDownloads.toString()})()`);

  await step('01-boot', async () => 'fresh load');

  const tabs = ['replay', 'profile', 'ledger', 'bench', 'algo'];
  for (let i = 0; i < tabs.length; i++) {
    await step(`02-tab-${tabs[i]}`, async () => click(`.tab-btn:nth-of-type(${i + 1})`, 1400));
  }

  await step('03-keys-tabs', async () => {
    const seen = [];
    for (const k of ['1', '2', '3', '4', '5']) {
      await press(k, 900);
      seen.push(JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.activeTab);
    }
    return 'keys 1-5 -> ' + seen.join(' | ');
  });

  await step('04-keys-playback', async () => {
    const before = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.timeLabel;
    await press('1', 800);
    await press('ArrowRight', 900);
    const mid = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.timeLabel;
    await press('End', 900);
    const end = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.timeLabel;
    await press('Home', 900);
    const home = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.timeLabel;
    return `time ${before} -> ${mid} -> ${end} -> ${home}`;
  });

  await step('05-keys-toggles', async () => {
    await press('g', 1200);
    const gt1 = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.gtBtn;
    await press('g', 1200);
    const gt2 = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.gtBtn;
    await press('c', 1200);
    const c1 = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.cloudActive;
    await press('c', 1200);
    const c2 = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.cloudActive;
    await press('l', 900);
    const link = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.copyLink;
    return `gt ${gt1} / ${gt2} · cloud ${c1} -> ${c2} · copy ${link}`;
  });

  await step('06-help', async () => {
    await press('h', 900);
    const open = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.help;
    return 'help display ' + open;
  });
  await step('07-help-closed', async () => {
    await press('h', 900);
    const closed = JSON.parse(await evalJS(`(${pageAudit.toString()})()`)).state.help;
    return 'help display ' + closed;
  });

  await step('08-export-profile', async () => {
    await press('2', 900);
    const res = await click('#export-profile', 1500);
    return res + ' ' + await evalJS(`(${pageDlState.toString()})()`);
  });
  await step('09-export-report', async () => {
    const res = await click('#export-report', 2500);
    return res + ' ' + await evalJS(`(${pageDlState.toString()})()`);
  });

  await step('10-ledger-view', async () => {
    await press('3', 1000);
    const res = await click('table.grid tbody tr:nth-child(1) .mini-btn', 1600);
    const a = JSON.parse(await evalJS(`(${pageAudit.toString()})()`));
    return `${res} -> tab ${a.state.activeTab} time ${a.state.timeLabel}`;
  });

  await step('11-deeplink', async () => {
    const r = await goto(BASE + '?tab=bench&frame=100&gt=0&cloud=window');
    const a = JSON.parse(await evalJS(`(${pageAudit.toString()})()`));
    return `ready ${JSON.stringify(r)} tab ${a.state.activeTab} time ${a.state.timeLabel} gt ${a.state.gtBtn} cloud ${a.state.cloudActive}`;
  });

  await step('12-deeplink-bad', async () => {
    const r = await goto(BASE + '?tab=nope&frame=99999&gt=1');
    const a = JSON.parse(await evalJS(`(${pageAudit.toString()})()`));
    return `ready ${JSON.stringify(r)} tab ${a.state.activeTab} time ${a.state.timeLabel} gt ${a.state.gtBtn}`;
  });

  await step('13-narrow', async () => {
    await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
    await goto(BASE);
    return 'viewport 1280x900';
  });
  await step('14-narrow-tabs', async () => {
    await click('.tab-btn:nth-of-type(2)', 1300);
    await click('.tab-btn:nth-of-type(4)', 1500);
    return 'profile + bench at 1280';
  });

  writeFileSync(join(OUTDIR, 'audit.json'), JSON.stringify(report, null, 1));
  writeFileSync(join(OUTDIR, 'audit.txt'), summarise());
  console.log('report: ' + join(OUTDIR, 'audit.txt'));
  console.log('console errors: ' + report.console.length + '  failed requests: ' + report.net.length);
}

main().then(async () => {
  try { ws && ws.close(); } catch (e) { /* ignore */ }
  chrome.kill();
  await sleep(400);
  try { rmSync(profile, { recursive: true, force: true }); } catch (e) { /* ignore */ }
  process.exit(0);
}).catch(async err => {
  console.error('AUDIT FAILED: ' + (err && err.stack || err));
  try { writeFileSync(join(OUTDIR, 'audit.json'), JSON.stringify(report, null, 1)); } catch (e) { /* ignore */ }
  try { chrome.kill(); } catch (e) { /* ignore */ }
  process.exit(1);
});
