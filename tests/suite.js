// Name Old Photos browser tests. Starts the real app (app.py) with demo photos and a stand-in AI, then checks
// on 9 screen sizes that nothing scrolls, every button is big enough and nothing is covered, and walks every button.
//   npm test                 (or: node tests/suite.js [layout|flow])
const { chromium } = require('playwright');
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), path = require('path'), os = require('os');
const ROOT = path.resolve(__dirname, '..');
const PY = process.env.PYTHON || (fs.existsSync(path.join(ROOT, '.venv/bin/python')) ? path.join(ROOT, '.venv/bin/python') : 'python3');
const PORT = 8471, OPORT = 11971, BASE = 'http://127.0.0.1:' + PORT;
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), 'nop-test-'));
const DATA = path.join(WORK, 'data');
const SHOTS = process.env.SHOTS || '';
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const UA = 'Mozilla/5.0 (Linux; Android 14; SM-F946U) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36';
const VIEWS = [
  { n: 'Fold5 front screen', w: 344, h: 740, bar: 'direct' },
  { n: 'Galaxy S (360 wide)', w: 360, h: 700, bar: 'direct' },
  { n: 'Galaxy S tall', w: 384, h: 760, bar: 'direct' },
  { n: 'Galaxy Ultra', w: 412, h: 800, bar: 'direct' },
  { n: 'Fold5 opened', w: 673, h: 760, bar: 'direct' },
  { n: 'Phone on its side', w: 780, h: 330, bar: 'direct' },
  { n: 'PC', w: 1280, h: 800, bar: 'direct' },
  { n: 'Phone, inside a portal frame', w: 360, h: 700, bar: 97 },
  { n: 'Small older phone', w: 360, h: 620, bar: 'direct', soft: true },
];
let fails = 0, checks = 0;
const bad = (m) => { fails++; console.log('   FAIL ' + m) };
const ok = (c, m) => { checks++; if (!c) bad(m) };

// ---- layout rules, run inside the page ----
const RULES = () => {
  const out = [], W = innerWidth, H = innerHeight, se = document.scrollingElement;
  if (se.scrollHeight > H + 1 || se.scrollWidth > W + 1 || document.body.scrollHeight > H + 1) out.push(`page can scroll: content ${se.scrollWidth}x${se.scrollHeight}, screen ${W}x${H}`);
  if (scrollY || scrollX) out.push('page is scrolled');
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.closest('[hidden]') };
  const top = document.querySelector('#lb:not([hidden])') || document.querySelector('.sheet:not([hidden])');
  const toast = !document.getElementById('toast').hidden;
  const els = [...document.querySelectorAll('button,textarea,input')].filter(vis).filter(e => top ? top.contains(e) : true);
  const name = e => (e.id ? '#' + e.id : e.className.split(' ')[0] + ':' + e.textContent.trim().slice(0, 14));
  const rects = els.map(e => ({ e, r: e.getBoundingClientRect() }));
  for (const { e, r } of rects) {
    const btn = e.tagName === 'BUTTON';
    if (btn && r.height < 55.5) out.push(`${name(e)} is only ${r.height.toFixed(0)}px tall`);
    if (btn && r.width < 55.5) out.push(`${name(e)} is only ${r.width.toFixed(0)}px wide`);
    if (!btn && r.height < 51.5) out.push(`${name(e)} box is only ${r.height.toFixed(0)}px tall`);
    if (r.left < -0.5 || r.top < -0.5 || r.right > W + 0.5 || r.bottom > H + 0.5) out.push(`${name(e)} is partly off the screen`);
    for (const [x, y] of [[r.left + r.width / 2, r.top + r.height / 2], [r.left + 6, r.top + 6], [r.right - 6, r.bottom - 6]]) {
      const hit = document.elementFromPoint(x, y);
      if (hit && !(e === hit || e.contains(hit) || hit.contains(e) && hit.tagName !== 'BUTTON')) {
        if (toast && hit.closest('#toast,#heard')) continue;
        if (hit.closest('button') && e.contains(hit.closest('button'))) continue;
        out.push(`${name(e)} is covered by ${name(hit.closest('button,[id]') || hit)}`); break;
      }
    }
  }
  for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
    const a = rects[i], b = rects[j];
    if (a.e.contains(b.e) || b.e.contains(a.e)) continue;
    if (toast && (a.e.closest('#toast') || b.e.closest('#toast'))) continue;
    const dx = Math.max(0, Math.max(a.r.left, b.r.left) - Math.min(a.r.right, b.r.right));
    const dy = Math.max(0, Math.max(a.r.top, b.r.top) - Math.min(a.r.bottom, b.r.bottom));
    const d = Math.hypot(dx, dy);
    if (d < 11.5) out.push(`${name(a.e)} and ${name(b.e)} are ${d.toFixed(0)}px apart`);
  }
  if (top) { const box = top.querySelector('.box'); if (box && box.scrollHeight > box.clientHeight + 1) out.push(`the ${top.id} sheet has to scroll (${box.scrollHeight} in ${box.clientHeight})`) }
  const st = document.getElementById('stage'), pic = document.getElementById('pic');
  return { out, stage: st.hidden ? 0 : Math.round(st.getBoundingClientRect().height), pic: Math.round(pic.getBoundingClientRect().height), H, W };
};

async function open(b, v, who, opts = {}) {
  const ctx = await b.newContext({ viewport: { width: v.w, height: v.h }, deviceScaleFactor: 2, hasTouch: true, userAgent: UA, colorScheme: opts.dark ? 'dark' : 'light' });
  if (PASS[who]) { const r = await ctx.request.post(BASE + '/api/signin', { data: { who, passcode: PASS[who] } }); if (!r.ok()) throw new Error('sign-in failed for ' + who) }
  if (opts.init) await ctx.addInitScript(opts.init);
  const p = await ctx.newPage();
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.route(BASE + '/__portal', r => r.fulfill({ contentType: 'text/html', body: FRAME(v.bar) }));
  await p.goto(v.bar === 'direct' ? BASE + '/' : BASE + '/__portal');
  const f = v.bar === 'direct' ? p.mainFrame() : (await (await p.waitForSelector('#app')).contentFrame());
  await f.waitForSelector('#opening', { state: 'hidden' });
  await f.waitForFunction(() => document.getElementById('stage').hidden || (document.getElementById('pic').complete && document.getElementById('pic').naturalWidth > 0));
  await p.waitForTimeout(250);
  return { ctx, p, f, errs };
}
async function rules(s, v, label) {
  await s.p.waitForTimeout(280);
  const r = await s.f.evaluate(RULES); checks++;
  const top = await s.p.evaluate(() => { const se = document.scrollingElement; return se.scrollHeight > innerHeight + 1 || se.scrollWidth > innerWidth + 1 });
  if (top) r.out.push('the outer portal page can scroll');
  if (r.out.length) { if (v.soft) console.log(`   note (${label}): ` + r.out.join('; ')); else r.out.forEach(m => bad(`${label}: ${m}`)) }
  if (SHOTS) await s.p.screenshot({ path: `${SHOTS}/${v.n.replace(/[^a-z0-9]+/gi, '-').toLowerCase()}--${label.replace(/[^a-z0-9]+/gi, '-').toLowerCase()}.png` });
  return r;
}
let app = null, fake = null;
const CONFIG = path.join(WORK, 'config.toml');
function writeConfig() {
  let c = fs.readFileSync(path.join(ROOT, 'config.example.toml'), 'utf8');
  c = c.replace('port = 8420', 'port = ' + PORT).replace('host = "0.0.0.0"', 'host = "127.0.0.1"')
       .replace('photos_dir = "photos"', 'photos_dir = "' + path.join(WORK, 'photos') + '"').replace('data_dir   = "data"', 'data_dir = "' + DATA + '"')
       .replace('url   = "http://127.0.0.1:11434"', 'url = "http://127.0.0.1:' + OPORT + '"');
  fs.writeFileSync(CONFIG, c);
}
async function up(url) { for (let i = 0; i < 100; i++) { try { const r = await fetch(url); if (r.status < 500) return } catch (e) { } await new Promise(r => setTimeout(r, 100)) } throw new Error('server did not start: ' + url) }
async function reset() {
  if (app) { const a = app; app = null; a.kill(); await new Promise(r => a.once('exit', r)); }
  for (const f of ['labels.json', 'turns.json']) fs.rmSync(path.join(DATA, f), { force: true });
  app = spawn(PY, [path.join(ROOT, 'app.py'), '--config', CONFIG], { stdio: ['ignore', 'ignore', 'inherit'] });
  await up(BASE + '/');
}
const labels = async () => { try { return JSON.parse(fs.readFileSync(path.join(DATA, 'labels.json'), 'utf8')) } catch (e) { return {} } };
const PASS = { ruth: '2468', sam: '1357' };
/* a pretend home-screen portal with its own top bar, to check the page also fits inside someone else's frame */
const FRAME = (bar) => `<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><style>html,body{height:100%;margin:0}body{display:flex;flex-direction:column;overflow:hidden}
 .bar{flex:none;height:${bar}px;background:#FDFAF5;box-shadow:0 1px 0 rgba(86,58,22,.1);font:700 18px system-ui;display:grid;place-items:center}iframe{flex:1;border:0;width:100%;min-height:0}</style>
 <div class=bar>Family portal</div><iframe id=app src="/" allow="microphone; fullscreen; autoplay"></iframe>`;

async function layout(b) {
  console.log('\n== Layout: no scrolling, 56px buttons, 12px apart, nothing covered ==');
  for (const v of VIEWS) for (const who of ['ruth', 'sam']) {
    await reset();
    const s = await open(b, v, who, { dark: who === 'sam' });
    const f = s.f, tap = sel => f.click(sel), L = (x) => `${who} ${x}`;
    const r0 = await rules(s, v, L('1 first photo'));
    if (who === 'ruth') console.log(` ${v.n} (${v.w}x${v.h}${v.bar === 'direct' ? '' : ', bar ' + v.bar}): photo area ${r0.stage}px of ${r0.H}px (${Math.round(100 * r0.stage / r0.H)}%)`);
    ok(r0.stage >= (v.h < 400 ? 150 : 180) || v.soft, `${v.n}: the photo area is only ${r0.stage}px`);
    await tap('#chipsA .chip >> nth=0'); await tap('#chipsA .chip >> nth=1'); if (await f.isVisible('#chipsB')) await tap('#chipsB .chip >> nth=1');
    await rules(s, v, L('2 chips tapped'));
    await tap('#chipsA .more'); await rules(s, v, L('3 more people'));
    await tap('[data-tab=when]'); await rules(s, v, L('3b more when')); await tap('[data-tab=what]'); await rules(s, v, L('3c more what'));
    await tap('#sMore [data-close]');
    await tap('#menu'); await rules(s, v, L('4 menu')); await tap('#sMenu [data-close]');
    await tap('#aside'); await rules(s, v, L('5 set aside question')); await tap('#sAside .plain');
    await f.fill('#t', "me, my husband Joe, my daughter Ann, 1975, at the lake cabin, Christmas"); await tap('#go');
    await f.waitForSelector('#card:not([hidden])'); await f.waitForFunction(() => !document.getElementById('go').disabled);
    await rules(s, v, L('6 answer card'));
    await tap('#fix'); await rules(s, v, L('7 fix by typing')); await tap('#sFix .plain');
    await tap('#stage', { position: { x: 30, y: await f.evaluate(() => document.getElementById('stage').clientHeight - 60) } }); await f.waitForSelector('#lb:not([hidden])'); await rules(s, v, L('8 zoom'));
    await tap('#lbx'); await f.waitForSelector('#lb', { state: 'hidden' });
    await tap('#go'); await f.waitForSelector('#toast:not([hidden])'); await f.waitForFunction(() => !document.getElementById('go').disabled);
    await rules(s, v, L('9 saved, next photo'));
    await f.evaluate(() => { document.getElementById('toast').hidden = true });
    await rules(s, v, L('10 second photo with back button'));
    // the keyboard: pretend the visible screen got 300px shorter
    if (v.h >= 600) {
      await s.p.evaluate(() => { const real = window.visualViewport; Object.defineProperty(window, 'visualViewport', { configurable: true, value: { get height() { return real.height - 300 }, offsetTop: 0, addEventListener() { } } }) });
      await f.evaluate(() => { document.getElementById('t').focus(); window.dispatchEvent(new Event('resize')) }); await s.p.waitForTimeout(200);
      const k = await f.evaluate(() => { const a = document.getElementById('acts').getBoundingClientRect(), t = document.getElementById('t').getBoundingClientRect(); return { kb: document.documentElement.classList.contains('kb'), bottom: a.bottom, tb: t.bottom, fh: window.frameElement ? window.frameElement.getBoundingClientRect().top : 0, vis: (window.frameElement ? top : window).visualViewport.height } });
      ok(k.kb, `${v.n}: keyboard mode did not switch on`);
      ok(v.soft || k.bottom + k.fh <= k.vis + 1, `${v.n}: with the keyboard open the bottom row is hidden behind it (${Math.round(k.bottom + k.fh)} > ${k.vis})`);
      if (SHOTS) await s.p.screenshot({ path: `${SHOTS}/${v.n.replace(/[^a-z0-9]+/gi, '-').toLowerCase()}--${who}-11-keyboard.png`, clip: { x: 0, y: 0, width: v.w, height: v.h - 300 } });
    }
    ok(!s.errs.length, `${v.n}: script errors: ${s.errs.join(' | ')}`);
    await s.ctx.close();
  }
}

async function flow(b) {
  console.log('\n== Flow: every button does its job through the real routes ==');
  await reset();
  const v = { n: 'flow', w: 360, h: 700, bar: 97 };
  const SR = () => { // a stand-in for the phone's speech recognition
    window.__say = ''; window.SpeechRecognition = class { start() { setTimeout(() => { this.onresult && this.onresult({ results: [[{ transcript: window.__say }]] }) }, 80) } stop() { } abort() { } };
  };
  const s = await open(b, v, 'ruth', { init: SR });
  const { p, f } = s, tap = sel => f.click(sel), txt = sel => f.textContent(sel), val = () => f.inputValue('#t');
  const calls = []; p.on('request', r => { if (r.url().includes('/api/photos/') && r.method() === 'POST') calls.push(r.url().split('/api/photos/')[1]) });
  const idle = () => f.waitForFunction(() => !document.getElementById('go').disabled);
  const curId = () => f.evaluate(() => document.getElementById('pic').src.split('/img/')[1].split('?')[0]);

  // chips
  await tap('#chipsA .chip >> nth=1'); ok((await val()) === 'my husband Joe', 'chip did not add its words: ' + await val());
  await tap('#chipsB .chip >> nth=1'); ok((await val()) === 'my husband Joe, 1970s', 'second chip: ' + await val());
  await tap('#chipsA .chip >> nth=1'); ok((await val()) === '1970s', 'tapping a chip again should take it out: ' + await val());
  ok(await f.getAttribute('#chipsB .chip >> nth=1', 'aria-pressed') === 'true', 'chip not shown as picked');
  await tap('#chipsA .more'); await tap('[data-tab=what]'); await tap('#moreGrid .chip >> text=Christmas'); await tap('#sMore [data-close]');
  ok((await val()) === '1970s, Christmas', 'chip from the More sheet: ' + await val());
  // year guess row: first photo has 1975 -> 1960s 1970s 1980s
  ok((await f.locator('#chipsB .chip').allTextContents()).slice(0, 3).join() === '1960s,1970s,1980s', 'era row should follow the year guess');
  // nothing lost on reload
  await f.fill('#t', '1970s, Christmas, me and Joe at the lake cabin');
  const id1 = await curId();
  await p.reload(); const f2 = await (await p.waitForSelector('#app')).contentFrame(); await f2.waitForSelector('#opening', { state: 'hidden' });
  ok((await f2.inputValue('#t')).includes("lake cabin"), 'typed words were lost on reload');
  s.f = f2; const g = f2, T = sel => g.click(sel), idle2 = () => g.waitForFunction(() => !document.getElementById('go').disabled);
  const cur2 = () => g.evaluate(() => document.getElementById('pic').src.split('/img/')[1].split('?')[0]);
  // tell -> card
  await T('#go'); await g.waitForSelector('#card:not([hidden])'); await idle2();
  ok((await g.textContent('#cardB')).includes('Ruth Hale') && (await g.textContent('#cardB')).includes('1970s'), 'card: ' + await g.textContent('#cardB'));
  ok((await g.textContent('#go')).includes('Save & Next'), 'main button should say Save & Next');
  // fix by typing
  await T('#fix'); await g.fill('#cy', '1976'); await T('#fixOk'); ok((await g.textContent('#cardB')).includes('1976'), 'Fix did not change the card');
  // double tap on Save = one save
  calls.length = 0; await g.evaluate(() => { const b = document.getElementById('go'); b.click(); b.click(); b.click() });
  await g.waitForSelector('#toast:not([hidden])'); await idle2();
  ok(calls.filter(c => c === 'save').length === 1, 'a triple tap saved ' + calls.filter(c => c === 'save').length + ' times');
  let lab = await labels(); ok(lab['scan-001.jpg'] && lab['scan-001.jpg'].year === '1976' && lab['scan-001.jpg'].by === 'Ruth', 'label not saved right: ' + JSON.stringify(lab['scan-001.jpg']));
  ok((await g.textContent('#prog')).includes('1 named today'), 'progress: ' + await g.textContent('#prog'));
  ok((await cur2()) !== id1, 'did not move to the next photo');
  // undo -> back on photo 1 with its card
  await T('#undo'); await idle2(); ok((await cur2()) === id1 && (await g.textContent('#cardB')).includes('1976'), 'Undo did not come back to the saved photo');
  await T('#go'); await g.waitForSelector('#toast:not([hidden])'); await idle2();
  ok((await g.textContent('#prog')).includes('1 named today'), 'saving the same photo again must not count twice: ' + await g.textContent('#prog'));
  // back button on the photo corner
  ok(await g.isVisible('#back'), 'back button missing'); await g.evaluate(() => { document.getElementById('toast').hidden = true });
  await T('#back'); await idle2(); ok((await cur2()) === id1, 'Back did not go to the last photo');
  // "Skip" on an already-named photo must not wipe its names
  calls.length = 0; ok((await g.textContent('#skip')).trim() === 'Next', 'on a named photo the button should say Next'); await T('#skip'); await idle2();
  lab = await labels(); ok(!calls.includes('skip') && lab['scan-001.jpg'].year === '1976', 'Skip overwrote a named photo');
  // skip (photo 2) + undo
  const id2 = await cur2(); await T('#skip'); await g.waitForSelector('#toast:not([hidden])'); await idle2();
  lab = await labels(); ok(lab['scan-002.jpg'] && lab['scan-002.jpg'].skipped, 'skip not saved'); ok((await g.textContent('#toastT')).includes('Skipped'), 'no Skipped message');
  await T('#undo'); await idle2(); ok((await cur2()) === id2, 'Undo after Skip');
  // set aside: asks first; No keeps it
  calls.length = 0; await T('#aside'); await T('#sAside .plain'); ok(!calls.includes('reject'), 'No, keep it still set it aside');
  await T('#aside'); await T('#asideYes'); await g.waitForSelector('#toast:not([hidden])'); await idle2();
  lab = await labels(); ok(lab['scan-002.jpg'].rejected, 'set aside not saved');
  await T('#undo'); await idle2(); lab = await labels(); ok(!lab['scan-002.jpg'] && (await cur2()) === id2, 'Undo after Set aside should bring the photo back');
  // talk: "me and cassie christmas 1988" -> card; then "yes" saves
  await g.evaluate(() => { window.__say = 'that is me and Ann at Christmas 1988' }); await T('#talk');
  ok((await g.textContent('#talk')).includes('Listening'), 'mic button should show Listening');
  await g.waitForSelector('#card:not([hidden])', { timeout: 8000 }); await idle2();
  ok((await g.textContent('#cardB')).includes('Ann Hale'), 'talking did not fill the card');
  await g.evaluate(() => { window.__say = 'yes' }); calls.length = 0; await T('#talk2');
  await g.waitForFunction(() => document.getElementById('prog').textContent.includes('2 named today'), null, { timeout: 8000 });
  ok(calls.includes('save'), 'saying yes did not save');
  // zoom + turn
  const before = await g.getAttribute('#pic', 'src');
  await T('#stage', { position: { x: 20, y: 120 } }); await g.waitForSelector('#lb:not([hidden])');
  await T('#lbplus'); ok((await g.evaluate(() => document.getElementById('lbi').style.transform)).includes('scale(1.6)'), 'plus button did not zoom');
  await g.dispatchEvent('#lbv', 'wheel', { deltaY: -100, clientX: 100, clientY: 200 });
  await T('#lbminus'); await T('#lbminus');
  const box = await g.locator('#lbv').boundingBox(); const fr = await p.locator('#app').boundingBox();
  await p.mouse.dblclick(box.x + 100, box.y + 200); // double tap
  ok((await g.evaluate(() => document.getElementById('lbi').style.transform)).includes('scale(2.5)'), 'double tap did not zoom: ' + await g.evaluate(() => document.getElementById('lbi').style.transform));
  // two-finger pinch
  const cdp = await s.ctx.newCDPSession(p);
  const tp = (pts) => pts.map((q, i) => ({ x: q[0], y: q[1], id: i }));
  await p.mouse.dblclick(box.x + 100, box.y + 200); // back to 1x
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: tp([[box.x + 150, box.y + 250], [box.x + 210, box.y + 250]]) });
  for (let k = 1; k <= 6; k++) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: tp([[box.x + 150 - 12 * k, box.y + 250], [box.x + 210 + 12 * k, box.y + 250]]) });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  const sc = await g.evaluate(() => +/scale\(([\d.]+)\)/.exec(document.getElementById('lbi').style.transform)[1]);
  ok(sc > 2.5 && sc < 4.5, 'pinch should zoom about 3.4x, got ' + sc);
  calls.length = 0; await T('#lbturn'); await g.waitForFunction((b) => document.getElementById('pic').getAttribute('src') !== b, before);
  ok(calls.includes('turn'), 'Turn did not call the turn route');
  // phone Back button closes the zoom view, not the page
  const fsOn = await g.evaluate(() => !!document.fullscreenElement);
  if (fsOn) await g.evaluate(() => document.exitFullscreen()); else await p.evaluate(() => history.back());
  await g.waitForSelector('#lb', { state: 'hidden' }); ok(p.url().includes('/__portal'), 'Back left the page');
  // Back closes a sheet too
  await T('#menu'); await g.waitForSelector('#sMenu:not([hidden])'); await p.evaluate(() => history.back()); await g.waitForSelector('#sMenu', { state: 'hidden' });
  ok(p.url().includes('/__portal') && await g.isVisible('#go'), 'Back with the menu open left the page');
  // voice switch lives in the menu and is remembered
  await T('#menu'); await g.click('#menuList >> text=Rosie talks out loud: On');
  ok(await g.evaluate(() => localStorage.getItem('nop-voice')) === 'off', 'voice switch not remembered');
  await T('#menu'); ok(await g.isVisible('#menuList >> text=Rosie talks out loud: Off'), 'menu should show Off'); await g.click('#menuList >> text=Rosie talks out loud: Off');
  // Read to me hook
  ok((await g.evaluate(() => window.hhReadText())).length > 10, 'hhReadText is empty');
  // "already named" walk: This one is fine / Earlier / fix by talking -> Save & Next with checked
  await T('#menu'); await g.click('#menuList >> text=/Look at the \\d+ we already named/'); await idle2();
  ok((await g.textContent('#prog')).includes('Already named: 1 of 2'), 'walk progress: ' + await g.textContent('#prog'));
  ok((await g.textContent('#go')).includes('This one is fine') && await g.isVisible('#earlier') && !(await g.isVisible('#skip')), 'walk mode buttons wrong');
  calls.length = 0; await T('#go'); await idle2(); ok(calls.includes('fine'), 'This one is fine did not call fine');
  await T('#earlier'); await idle2(); ok((await g.textContent('#prog')).includes('1 of 2'), 'Earlier did not go back');
  await T('#fix'); await g.fill('#cw', 'Lakeside'); await T('#fixOk'); ok((await g.textContent('#go')).includes('Save & Next'), 'after a fix the button should be Save & Next');
  await T('#go'); await idle2(); lab = await labels(); ok(Object.values(lab).some(l => l.place === 'Lakeside' && l.checked), 'walk-mode save should mark it checked');
  await T('#go'); await idle2(); // last one fine -> back to new photos
  ok((await g.textContent('#sayT')).includes('Back to the new photos'), 'after the last one the helper should say so: ' + await g.textContent('#sayT'));
  // the helper's question about an earlier photo (Sam in 1975, born 1992)
  await g.fill('#t', 'my grandson Sam 1975'); await T('#go'); await g.waitForSelector('#card:not([hidden])'); await idle2(); await T('#go'); await idle2();
  await g.waitForFunction(() => !document.getElementById('badge').hidden); ok((await g.textContent('#badge')) === '1', 'question badge on Menu');
  await T('#menu'); await g.click('#menuList >> text=/Rosie has 1 question/'); await idle2();
  ok((await g.textContent('#sayT')).includes('born in 1992'), 'the helper should ask its question: ' + await g.textContent('#sayT'));
  const rr = await g.evaluate(() => { const e = document.getElementById('sayT'); return e.scrollHeight <= e.clientHeight + 1 }); ok(rr, 'a long question from the helper is cut off');
  await T('#menu'); await g.click('#menuList >> text=Back to the new photos'); await idle2();
  // model down -> card opens empty so they can type
  await g.fill('#t', 'FAIL'); await T('#go'); await g.waitForSelector('#card:not([hidden])'); await idle2();
  ok((await g.textContent('#sayT')).includes("couldn't work that out"), 'model-down message'); ok((await g.textContent('#cardB')).includes('Nothing written down yet'), 'empty card text');
  await T('#go'); await g.waitForSelector('#toast.err:not([hidden])'); ok((await g.textContent('#toastT')).includes('nothing to save'), 'empty save message: ' + await g.textContent('#toastT'));
  // finish everything -> done screen
  for (let k = 0; k < 12 && !(await g.isVisible('#panel')); k++) { await g.evaluate(() => { document.getElementById('toast').hidden = true }); if (await g.isVisible('#fix')) { await T('#fix'); await g.fill('#cn', 'Family photo.'); await T('#fixOk'); await T('#go') } else { await g.fill('#t', 'my son Mike'); await T('#go'); await g.waitForSelector('#card:not([hidden])'); await idle2(); await T('#go') } await idle2(); await p.waitForTimeout(150) }
  ok(await g.isVisible('#panel') && (await g.textContent('#panelT')).includes('every photo for now'), 'done screen missing');
  const dr = await g.evaluate(RULES); ok(!dr.out.length, 'done screen: ' + dr.out.join('; '));
  ok(await g.isVisible('#panelB >> text=/we already named/'), 'done screen should offer the already-named photos');
  ok(!s.errs.length, 'script errors: ' + s.errs.join(' | '));
  if (SHOTS) await p.screenshot({ path: `${SHOTS}/flow-done.png` });
  await s.ctx.close();

  // other sign-ins
  await reset();
  let o = await open(b, v, 'sam'); ok(await o.f.isVisible('#go') && (await o.f.locator('#chipsA .chip').allTextContents())[1] === 'Mom', 'Sam should get his own chips'); await o.ctx.close();
  fs.writeFileSync(path.join(DATA, 'face-hints.json'), JSON.stringify({ 'Grandma album 3/page-05.jpg': { names: ['Ann Hale', 'Mike Hale'] } }));
  await reset(); o = await open(b, { ...v, bar: 'direct' }, 'ruth'); ok((await o.f.locator('#chipsA .chip').allTextContents())[1] === 'Joe', 'Ruth chips');
  for (let k = 0; k < 6 && !(await o.f.textContent('#sayT')).includes('I think I see'); k++) { await o.f.click('#skip'); await o.f.waitForFunction(() => !document.getElementById('go').disabled); await o.p.waitForTimeout(150) }
  ok((await o.f.locator('#chipsA .chip.hit').allTextContents()).join() === 'Ann,Mike', 'face-guess chips should come first: ' + (await o.f.locator('#chipsA .chip.hit').allTextContents()).join());
  ok((await o.f.textContent('#sayT')).includes('I think I see Ann and Mike'), 'face line: ' + await o.f.textContent('#sayT')); await o.ctx.close();
  fs.rmSync(path.join(DATA, 'face-hints.json'));
  // signed out -> sign-in page; wrong passcode -> message; right one -> photos; Sign out from Menu
  const c2 = await b.newContext({ viewport: { width: 360, height: 700 }, hasTouch: true }); const p2 = await c2.newPage(); await p2.goto(BASE + '/');
  ok(await p2.isVisible('#names') && (await p2.locator('.who').allTextContents()).join() === 'Ruth,Sam', 'sign-in page should list Ruth and Sam');
  await p2.click('.who >> text=Ruth'); await p2.fill('#code', '0000'); await p2.click('#f .main'); await p2.waitForSelector('#err:not([hidden])');
  ok((await p2.textContent('#err')).includes("isn't right"), 'wrong passcode message');
  await p2.fill('#code', '2468'); await p2.click('#f .main'); await p2.waitForSelector('#go'); ok(await p2.isVisible('#own'), 'own header on a page that is not in a frame');
  await p2.waitForSelector('#opening', { state: 'hidden' });
  await p2.click('#out'); await p2.waitForSelector('#names'); await c2.close();
  // admin export
  const c4 = await b.newContext(); await c4.request.post(BASE + '/api/signin', { data: { who: 'ruth', passcode: '2468' } });
  ok((await c4.request.get(BASE + '/api/export.csv')).status() === 403, 'only admins may export');
  await c4.clearCookies(); await c4.request.post(BASE + '/api/signin', { data: { who: 'sam', passcode: '1357' } });
  const csv = await (await c4.request.get(BASE + '/api/export.csv')).text(); ok(csv.startsWith('file,people,year') && csv.includes('scan-001.jpg'), 'export csv'); await c4.close();
  // biggest letters + dark screen chosen in Menu: still one screen, nothing covered
  const c3 = await b.newContext({ viewport: { width: 360, height: 700 }, userAgent: UA, hasTouch: true });
  await c3.request.post(BASE + '/api/signin', { data: { who: 'ruth', passcode: '2468' } });
  await c3.addInitScript(() => { try { localStorage.setItem('nop-look', JSON.stringify({ size: 5, theme: 'dark' })) } catch (e) { } });
  const p3 = await c3.newPage(); await p3.goto(BASE + '/'); await p3.waitForSelector('#opening', { state: 'hidden' }); await p3.waitForTimeout(400);
  ok(await p3.evaluate(() => document.documentElement.getAttribute('data-theme')) === 'dark', 'dark screen setting');
  const r3 = await p3.evaluate(RULES); ok(!r3.out.length, 'biggest letters, dark: ' + r3.out.join('; '));
  if (SHOTS) await p3.screenshot({ path: `${SHOTS}/flow-biggest-letters-dark.png` });
  await c3.close();
}

(async () => {
  execFileSync(PY, [path.join(ROOT, 'tests/make_demo_photos.py'), path.join(WORK, 'photos')]);
  writeConfig();
  fake = spawn(PY, [path.join(ROOT, 'tests/fake_ollama.py'), String(OPORT)], { stdio: 'ignore' });
  await up('http://127.0.0.1:' + OPORT + '/api/tags');
  const b = await chromium.launch();
  const only = process.argv[2];
  if (!only || only === 'layout') await layout(b);
  if (!only || only === 'flow') await flow(b);
  await b.close();
  console.log(`\n${checks} checks, ${fails} failed`);
  if (app) app.kill(); if (fake) fake.kill(); fs.rmSync(WORK, { recursive: true, force: true });
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('SUITE CRASHED', e); if (app) app.kill(); if (fake) fake.kill(); process.exit(2) });
