#!/usr/bin/env node
/**
 * Computed-style snapshot regression harness for webui CSS (I4 CSS 归位前置门禁).
 *
 * Loads the static `webui/index.html` markup in headless Chrome with every
 * stylesheet linked in document order, samples `getComputedStyle` for every
 * body element across the main views / overlay states, and writes a compact
 * JSON snapshot (optionally gzipped).
 *
 * Usage:
 *   node scripts/css-style-snapshot.mjs --out snapshot.json
 *   node scripts/css-style-snapshot.mjs --baseline tests/fixtures/css_style_baseline.json.gz
 *   node scripts/css-style-snapshot.mjs --baseline <baseline> --update   # refresh baseline (explicit only)
 *
 * Requires Google Chrome / Chromium (CHROME_BIN can override the binary path).
 * Pure Node stdlib — no extra npm dependency.
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import zlib from 'node:zlib';

const ROOT = path.resolve(import.meta.dirname, '..');
const INDEX_HTML = path.join(ROOT, 'webui', 'index.html');

const CHROME_CANDIDATES = [
    process.env.CHROME_BIN,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
].filter(Boolean);

const SAMPLE_PROPS = [
    'display', 'position', 'top', 'right', 'bottom', 'left', 'z-index', 'float', 'clear',
    'box-sizing', 'width', 'height', 'min-width', 'min-height', 'max-width', 'max-height',
    'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
    'padding-top', 'padding-right', 'padding-bottom', 'padding-left',
    'border-top-width', 'border-top-style', 'border-top-color',
    'border-right-width', 'border-right-style', 'border-right-color',
    'border-bottom-width', 'border-bottom-style', 'border-bottom-color',
    'border-left-width', 'border-left-style', 'border-left-color',
    'border-radius',
    'background-color', 'background-image',
    'color', 'font-family', 'font-size', 'font-weight', 'font-style',
    'line-height', 'letter-spacing', 'text-align', 'text-transform', 'text-decoration-line',
    'white-space', 'overflow-x', 'overflow-y', 'text-overflow', 'word-break', 'overflow-wrap',
    'visibility', 'opacity', 'cursor', 'pointer-events',
    'flex-direction', 'flex-wrap', 'flex-grow', 'flex-shrink', 'flex-basis',
    'justify-content', 'align-items', 'align-self', 'align-content',
    'gap', 'row-gap', 'column-gap',
    'grid-template-columns', 'grid-template-rows', 'grid-column', 'grid-row',
    'order', 'box-shadow', 'outline-style', 'outline-width', 'outline-color',
    'vertical-align', 'list-style-type', 'transform',
];

function findChrome() {
    for (const candidate of CHROME_CANDIDATES) {
        if (candidate && fs.existsSync(candidate)) return candidate;
    }
    return null;
}

function extractStylesheetHrefs(html) {
    const hrefs = [];
    const re = /<link\b[^>]*rel=["']stylesheet["'][^>]*href=["']([^"']+)["'][^>]*>/gi;
    let m;
    while ((m = re.exec(html)) !== null) hrefs.push(m[1]);
    return hrefs;
}

function buildHarnessHtml(html) {
    const hrefs = extractStylesheetHrefs(html);
    const cssLinks = hrefs
        .map((href) => {
            const abs = path.resolve(path.join(ROOT, 'webui'), href);
            return `    <link rel="stylesheet" href="${pathToFileURL(abs).href}">`;
        })
        .join('\n');
    const bodyMatch = html.match(/<body[^>]*>([\s\S]*)<\/body>/i);
    if (!bodyMatch) throw new Error('webui/index.html: <body> not found');
    // Strip all scripts: the harness only needs static markup + loaded CSS.
    const body = bodyMatch[1].replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');
    const harnessScript = `
<script>
(function() {
    var PROPS = ${JSON.stringify(SAMPLE_PROPS)};
    var STABILIZE = '*{transition:none!important;animation:none!important;caret-color:transparent!important}';
    var style = document.createElement('style');
    style.id = 'css-snapshot-stabilize';
    style.textContent = STABILIZE;
    document.head.appendChild(style);

    function elKey(el, idx) {
        var id = el.id ? '#' + el.id : '';
        var cls = (typeof el.className === 'string' && el.className.trim())
            ? '.' + el.className.trim().split(/\\s+/).join('.')
            : '';
        return idx + '|' + el.tagName.toLowerCase() + id + cls;
    }

    function collect(el) {
        var cs = getComputedStyle(el);
        var out = {};
        for (var i = 0; i < PROPS.length; i++) {
            var p = PROPS[i];
            var v = cs.getPropertyValue(p);
            if (v && v !== 'none' && v !== 'normal' && v !== 'auto') out[p] = v;
        }
        var pseudos = {};
        ['::before', '::after'].forEach(function(pseudo) {
            var ps = getComputedStyle(el, pseudo);
            var content = ps.getPropertyValue('content');
            if (!content || content === 'none' || content === 'normal') return;
            var sub = {};
            for (var i = 0; i < PROPS.length; i++) {
                var p = PROPS[i];
                var v = ps.getPropertyValue(p);
                if (v && v !== 'none' && v !== 'normal' && v !== 'auto') sub[p] = v;
            }
            sub.content = content;
            pseudos[pseudo] = sub;
        });
        if (Object.keys(pseudos).length) out.__pseudo = pseudos;
        return out;
    }

    function capture(states) {
        var elements = Array.prototype.slice.call(document.querySelectorAll('body *')).filter(function(el) {
            return !el.closest('#css-snapshot-output') && !el.closest('#css-snapshot-fixtures');
        });
        var descriptors = elements.map(function(el, idx) { return elKey(el, idx); });
        var result = { elements: descriptors, states: {} };
        states.forEach(function(state) {
            state.apply();
            var snapshot = {};
            elements.forEach(function(el, idx) {
                snapshot[descriptors[idx]] = collect(el);
            });
            result.states[state.name] = snapshot;
        });
        return result;
    }

    function resetInline() {
        ['pending-view', 'graph-panel', 'books-panel', 'preview-panel', 'settings-panel'].forEach(function(id) {
            var el = document.getElementById(id);
            if (el) el.style.display = 'none';
        });
        document.querySelectorAll('#settings-panel.active').forEach(function(el) { el.classList.remove('active'); });
        document.querySelectorAll('#books-create-overlay, #books-review-overlay, #books-outline-overlay').forEach(function(el) {
            el.style.display = 'none';
        });
        document.querySelectorAll('.modal-overlay').forEach(function(el) {
            el.style.display = 'none';
            el.classList.remove('active');
        });
    }

    function showById(id, display) {
        var el = document.getElementById(id);
        if (el) el.style.display = display || '';
        return el;
    }

    var states = [
        { name: 'default', apply: function() {} },
        { name: 'views-open', apply: function() {
            showById('content-area', 'flex');
            showById('pending-view', '');
            showById('graph-panel', '');
            showById('books-panel', '');
            showById('preview-panel', 'flex');
        } },
        { name: 'settings-open', apply: function() {
            var panel = document.getElementById('settings-panel');
            if (panel) {
                panel.style.display = '';
                panel.classList.add('active');
            }
        } },
        { name: 'books-overlays-open', apply: function() {
            showById('books-panel', '');
            ['books-create-overlay', 'books-review-overlay', 'books-outline-overlay'].forEach(function(id) {
                showById(id, 'flex');
            });
        } },
        { name: 'modals-open', apply: function() {
            document.querySelectorAll('.modal-overlay').forEach(function(el) {
                el.style.display = 'flex';
                el.classList.add('active');
            });
        } },
        { name: 'semantic-panes-open', apply: function() {
            document.querySelectorAll('#semantic-list-pane, #semantic-workbench-detail').forEach(function(el) {
                el.removeAttribute('hidden');
            });
        } },
        { name: 'chat-page-open', apply: function() {
            document.body.classList.add('ai-panel-page-open');
            var ai = document.getElementById('ai-panel');
            if (ai) ai.classList.add('ai-panel-page');
            var right = document.getElementById('right-area');
            if (right) right.classList.add('ai-panel-page');
        } },
    ];

    var snapshot;
    try {
        resetInline();
        snapshot = capture(states);
    } catch (err) {
        var preErr = document.createElement('pre');
        preErr.id = 'css-snapshot-output';
        preErr.textContent = 'ERROR:' + (err && err.stack ? err.stack : String(err));
        document.body.appendChild(preErr);
        return;
    }
    var base64;
    try {
        base64 = btoa(unescape(encodeURIComponent(JSON.stringify(snapshot))));
    } catch (e) {
        base64 = '';
    }
    var pre = document.createElement('pre');
    pre.id = 'css-snapshot-output';
    pre.textContent = base64 || ('ERROR:' + String(e));
    document.body.appendChild(pre);
})();
</script>`;
    return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CSS Style Snapshot Harness</title>
${cssLinks}
</head>
<body>
${body}
${harnessScript}
</body>
</html>`;
}

function runChrome(html, width = 1440, height = 900) {
    const chrome = findChrome();
    if (!chrome) {
        throw new Error(
            'Chrome/Chromium not found. Install Google Chrome or set CHROME_BIN to its executable path.'
        );
    }
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'noteai-css-snapshot-'));
    const harnessPath = path.join(tmpDir, 'harness.html');
    fs.writeFileSync(harnessPath, html, 'utf8');
    const userDataDir = path.join(tmpDir, 'chrome-profile');
    const args = [
        '--headless=new',
        '--disable-gpu',
        '--no-sandbox',
        '--disable-dev-shm-usage',
        '--no-first-run',
        '--disable-extensions',
        '--hide-scrollbars',
        `--window-size=${width},${height}`,
        '--force-device-scale-factor=1',
        `--user-data-dir=${userDataDir}`,
        '--virtual-time-budget=5000',
        '--dump-dom',
        pathToFileURL(harnessPath).href,
    ];
    let proc;
    try {
        proc = spawnSync(chrome, args, { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, timeout: 120000 });
    } finally {
        // Cleanup best-effort; Chrome may still hold files briefly.
        try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch { /* ignore */ }
    }
    if (proc.error) throw proc.error;
    const stdout = proc.stdout || '';
    const m = stdout.match(/<pre id="css-snapshot-output">([\s\S]*?)<\/pre>/);
    if (!m) {
        throw new Error(
            `Chrome did not emit snapshot output (exit=${proc.status}).\nstderr:\n${(proc.stderr || '').slice(0, 2000)}`
        );
    }
    const raw = m[1].trim();
    if (raw.startsWith('ERROR:')) throw new Error(raw);
    const jsonText = Buffer.from(raw, 'base64').toString('utf8');
    return JSON.parse(jsonText);
}

function stripPseudo(style) {
    const out = {};
    for (const [k, v] of Object.entries(style || {})) {
        if (k !== '__pseudo') out[k] = v;
    }
    return out;
}

function compactSnapshot(snapshot, viewport = '1440x900') {
    // Store full styles for `default`; other states store only overrides vs default.
    const states = snapshot.states || {};
    const defaultState = states.default || {};
    const compactStates = { default: {} };
    for (const [key, style] of Object.entries(defaultState)) {
        compactStates.default[key] = style;
    }
    for (const [name, state] of Object.entries(states)) {
        if (name === 'default') continue;
        const overrides = {};
        for (const [key, style] of Object.entries(state)) {
            const base = defaultState[key] || {};
            const diff = {};
            const a = JSON.stringify(style);
            const b = JSON.stringify(base);
            if (a === b) continue;
            for (const [prop, val] of Object.entries(style)) {
                if (JSON.stringify(base[prop]) !== JSON.stringify(val)) diff[prop] = val;
            }
            for (const prop of Object.keys(base)) {
                if (!(prop in style)) diff[prop] = null;
            }
            if (Object.keys(diff).length) overrides[key] = diff;
        }
        compactStates[name] = overrides;
    }
    return { version: 1, viewport, elements: snapshot.elements, states: compactStates };
}

function effectiveState(snapshot, stateName, key) {
    const base = snapshot.states.default?.[key] || {};
    if (stateName === 'default') return base;
    const diff = snapshot.states[stateName]?.[key] || {};
    const merged = JSON.parse(JSON.stringify(base));
    for (const [prop, val] of Object.entries(diff)) {
        if (prop === '__pseudo' && val && typeof val === 'object') {
            merged.__pseudo = merged.__pseudo || {};
            for (const [pseudo, pstyle] of Object.entries(val)) {
                if (pstyle === null) delete merged.__pseudo[pseudo];
                else {
                    merged.__pseudo[pseudo] = merged.__pseudo[pseudo] || {};
                    for (const [p, v] of Object.entries(pstyle)) {
                        if (p === null || v === null) delete merged.__pseudo[pseudo][p];
                        else merged.__pseudo[pseudo][p] = v;
                    }
                }
            }
        } else if (val === null) {
            delete merged[prop];
        } else {
            merged[prop] = val;
        }
    }
    return merged;
}

function diffSnapshots(before, after) {
    const diffs = [];
    const states = new Set([...Object.keys(before.states || {}), ...Object.keys(after.states || {})]);
    const keys = new Set([...(before.elements || []), ...(after.elements || [])]);
    for (const state of states) {
        for (const key of keys) {
            const a = effectiveState(before, state, key);
            const b = effectiveState(after, state, key);
            const props = new Set([...Object.keys(a), ...Object.keys(b)]);
            for (const prop of props) {
                if (prop === '__pseudo') {
                    const pa = a.__pseudo || {};
                    const pb = b.__pseudo || {};
                    for (const pseudo of new Set([...Object.keys(pa), ...Object.keys(pb)])) {
                        const sa = pa[pseudo] || {};
                        const sb = pb[pseudo] || {};
                        for (const p of new Set([...Object.keys(sa), ...Object.keys(sb)])) {
                            if (JSON.stringify(sa[p]) !== JSON.stringify(sb[p])) {
                                diffs.push({ state, key, prop: pseudo + ' ' + p, before: sa[p], after: sb[p] });
                            }
                        }
                    }
                } else if (JSON.stringify(a[prop]) !== JSON.stringify(b[prop])) {
                    diffs.push({ state, key, prop, before: a[prop], after: b[prop] });
                }
            }
        }
    }
    return diffs;
}

function readSnapshot(file) {
    const buf = fs.readFileSync(file);
    const text = file.endsWith('.gz') ? zlib.gunzipSync(buf).toString('utf8') : buf.toString('utf8');
    return JSON.parse(text);
}

function writeSnapshot(file, snapshot) {
    fs.mkdirSync(path.dirname(path.resolve(file)), { recursive: true });
    const text = JSON.stringify(snapshot);
    if (file.endsWith('.gz')) fs.writeFileSync(file, zlib.gzipSync(Buffer.from(text, 'utf8'), { level: 9 }));
    else fs.writeFileSync(file, text, 'utf8');
}

function main() {
    const args = process.argv.slice(2);
    const getArg = (name) => {
        const i = args.indexOf(name);
        return i >= 0 ? args[i + 1] : null;
    };
    const outFile = getArg('--out');
    const baselineFile = getArg('--baseline');
    const update = args.includes('--update');
    const width = parseInt(getArg('--width') || '1440', 10);
    const height = parseInt(getArg('--height') || '900', 10);

    const html = fs.readFileSync(INDEX_HTML, 'utf8');
    const harness = buildHarnessHtml(html);
    const snapshot = compactSnapshot(runChrome(harness, width, height), `${width}x${height}`);

    const totalEls = (snapshot.elements || []).length;
    const stateCount = Object.keys(snapshot.states || {}).length;
    console.log(
        `[css-snapshot] captured ${totalEls} elements across ${stateCount} states ` +
        `(${Object.keys(snapshot.states).join(', ')})`
    );

    if (outFile) {
        writeSnapshot(outFile, snapshot);
        console.log(`[css-snapshot] wrote ${outFile}`);
    }

    if (baselineFile) {
        if (update) {
            writeSnapshot(baselineFile, snapshot);
            console.log(`[css-snapshot] updated baseline ${baselineFile}`);
            return 0;
        }
        if (!fs.existsSync(baselineFile)) {
            console.error(`[css-snapshot] baseline not found: ${baselineFile}`);
            return 2;
        }
        const before = readSnapshot(baselineFile);
        const diffs = diffSnapshots(before, snapshot);
        if (!diffs.length) {
            console.log(`[css-snapshot] OK: computed styles match baseline (${baselineFile})`);
            return 0;
        }
        console.error(`[css-snapshot] FAIL: ${diffs.length} computed-style difference(s) vs baseline`);
        for (const d of diffs.slice(0, 80)) {
            console.error(
                `  [${d.state}] ${d.key} { ${d.prop}: ${JSON.stringify(d.before)} -> ${JSON.stringify(d.after)} }`
            );
        }
        if (diffs.length > 80) console.error(`  ... and ${diffs.length - 80} more`);
        return 1;
    }
    return 0;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
    try {
        process.exitCode = main();
    } catch (err) {
        console.error('[css-snapshot] ERROR:', err && err.stack ? err.stack : err);
        process.exitCode = 2;
    }
}
