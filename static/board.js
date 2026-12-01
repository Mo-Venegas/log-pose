// Front end: one file, no build step.
// Things may update, but nothing changes while you're using it. So nothing reloads or reflows by itself: new captures wait behind a pill, the feed only grows at the
// bottom when you scroll there, and a card you react to stays where it is (it just gets marked).
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const store = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
  const load = (k, d) => { try { return localStorage.getItem(k) || d; } catch (e) { return d; } };
  const post = (url, body) => fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})})
    .then(r => r.ok ? r.json() : r.text().then(t => { throw new Error(t); }));

  // ---------- toast (floats; never moves the page) ----------
  const toast = $('toast');
  let toastT = null;
  function say(html, ms) { toast.innerHTML = html; toast.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => { toast.hidden = true; }, ms || 1800); }

  // ---------- "N new · show" (library) ----------
  const pill = $('newpill');
  async function checkNew() {
    if (document.hidden || !['library', 'rejected'].includes(BOOT.view)) return;
    try {
      const r = await fetch('/api/new?since=' + BOOT.since + '&view=' + BOOT.view + '&src=' + encodeURIComponent(BOOT.src));
      const d = await r.json();
      if (d.n > 0) { pill.querySelector('b').textContent = d.n; pill.hidden = false; }
    } catch (e) {}
  }
  pill.onclick = () => { history.scrollRestoration = 'manual'; window.scrollTo(0, 0); location.replace(location.pathname + location.search); };
  setInterval(checkNew, 30000);
  document.addEventListener('visibilitychange', checkNew);

  // ---------- swatches on cards: they are the site's own colours; tap to copy ----------
  document.addEventListener('click', e => {
    const i = e.target.closest('.sw i');
    if (!i) return;
    const hex = i.dataset.hex, role = i.dataset.role;
    try { navigator.clipboard.writeText(hex); } catch (err) {}
    say(`<i style="background:${esc(hex)}"></i><span><b>${esc(hex)}</b> copied · the site's ${esc(role)} colour</span>`);
  });

  let site = null;   // the design open in the viewer (declared early: card handlers check it)
  document.addEventListener('click', e => {
    const c = e.target.closest('[data-copy]'); if (!c) return;
    try { navigator.clipboard.writeText(c.dataset.copy); } catch (err) {}
    say(`<span><b>Copied</b> ${esc(c.dataset.copy.length > 60 ? c.dataset.copy.slice(0, 60) + '…' : c.dataset.copy)}</span>`);
  });
  // ---------- reacting from a card ----------
  function cardOf(siteId) { return document.querySelector(`.frame[data-id="${siteId}"]`); }
  function markCard(siteId, verdict) {
    const f = cardOf(siteId); if (!f) return;
    f.classList.remove('r-like', 'r-dislike', 'r-skip', 'r-noted');
    if (verdict) f.classList.add('r-' + verdict);
    for (const b of f.querySelectorAll('.act button[data-v]')) b.classList.toggle('on', b.dataset.v === verdict);
    const sp = $('sessprog');
    if (sp) sp.textContent = document.querySelectorAll('.grid[data-session] .frame[class*="r-"]').length + ' of ' + sp.dataset.total + ' rated';
  }
  // rerate cards (an old like asked again) carry data-rerate="1" until answered once
  async function react(itemId, verdict, ucs, siteId) {
    const f = siteId ? cardOf(siteId) : document.querySelector(`.frame[data-item="${itemId}"]`);
    const rerate = !!(f && f.dataset.rerate === '1');
    const r = await post('/api/react', {item_id: itemId, verdict, use_cases: ucs || (BOOT.session_uc ? [BOOT.session_uc] : null),
      session_id: BOOT.session || null, rerate});
    if (f && rerate) f.dataset.rerate = '0';
    if (r.reveal && BOOT.session_kind !== 'slop-hunt') {
      say(`<span><b>That one was AI-made.</b> A ${esc(r.reveal)} from the slop set. Pins on it count as the tells you noticed.</span>`, 4200);
      const src = f && f.querySelector('.edge span:nth-child(2)'); if (src) { src.textContent = 'AI-MADE'; src.className = 'mk'; }
    }
    return r.reaction_id;
  }
  // tapping the verdict you already gave takes it back ("unlike"); every change offers Undo for a few seconds
  async function unreact(itemId) { return (await post('/api/unreact', {item_id: itemId})).verdict; }
  function currentVerdict(f) { const m = (f && f.className.match(/\br-(like|dislike|skip|noted)\b/)); return m ? m[1] : null; }
  const LABEL = {like: 'Liked', dislike: 'Disliked', skip: 'Skipped', noted: 'Noted'};
  async function toggleVerdict(itemId, siteId, verdict, ucs) {
    const f = cardOf(siteId), before = currentVerdict(f) || (site && site.id === siteId && site.reaction ? site.reaction.verdict : null);
    let now;
    if (before === verdict) { now = await unreact(itemId); }
    else { await react(itemId, verdict, ucs, siteId); now = verdict; }
    markCard(siteId, now);
    const undo = document.createElement('button'); undo.className = 'btn'; undo.textContent = 'Undo';
    say(`<span>${now ? LABEL[now] : 'Rating removed'}</span>`, 5000); toast.appendChild(undo);
    undo.onclick = async () => {
      toast.hidden = true;
      if (before && before !== 'noted') await react(itemId, before, ucs, siteId); else await unreact(itemId);
      markCard(siteId, before); if (site && site.id === siteId) open(siteId, null);
    };
    return now;
  }
  document.addEventListener('click', async e => {
    const b = e.target.closest('.act button[data-v]');
    if (!b) return;
    const f = b.closest('.frame');
    try { await toggleVerdict(+f.dataset.item, +f.dataset.id, b.dataset.v); }
    catch (err) { say('Could not save: ' + esc(err.message)); }
  });

  // ---------- sessions page, summary card ----------
  document.addEventListener('click', async e => {
    const st = e.target.closest('[data-start]');
    if (st) {
      try { const r = await post('/api/session/start', {theme: st.dataset.start, uc: window.SESS_UC || 1}); location.href = '/?view=session&id=' + r.id; }
      catch (err) { say(esc(err.message)); }
      return;
    }
    const rn = e.target.closest('[data-rename]');
    if (rn) {
      const name = prompt('New name for this use case', rn.dataset.name);
      if (name && name.trim()) { await post('/api/usecase/rename', {id: +rn.dataset.rename, name}); rn.dataset.name = name; rn.previousElementSibling.previousElementSibling.textContent = name; }
      return;
    }
    if (e.target.closest('[data-newuc]')) {
      const name = prompt('Name the use case (for example "Recipe apps")');
      if (name && name.trim()) { await post('/api/usecase', {name}); location.reload(); }
      return;
    }
    const rc = e.target.closest('[data-recapture]');
    if (rc) {
      rc.disabled = true;
      try { await post('/api/mine/recapture', {app_id: +rc.dataset.recapture}); rc.textContent = 'Queued: a few minutes'; }
      catch (err) { rc.disabled = false; say(esc(err.message)); }
      return;
    }
    const dec = e.target.closest('.rule.prop [data-dec]');
    if (dec) {
      const box = dec.closest('.rule');
      const st = dec.dataset.dec;
      await post('/api/taste/rule', {use_case: +box.dataset.uc, statement: box.dataset.stmt, kind: box.dataset.kind,
        status: st === 'rejected' ? 'rejected' : (st === 'only' ? 'only' : 'confirmed'), everywhere: st === 'confirmed',
        evidence: JSON.parse(box.dataset.ev), source: 'pattern'});
      box.querySelector('.row').outerHTML = `<p class="mono amber">${st === 'rejected' ? 'Dropped.' : (st === 'only' ? 'Saved for this use case.' : 'Saved as a rule everywhere.')} It moves on your next visit.</p>`;
      return;
    }
    const un = e.target.closest('[data-undo]');
    if (un) { await post('/api/taste/undo', {id: +un.dataset.undo}); un.closest('.rule').style.opacity = .4; un.replaceWith(Object.assign(document.createElement('span'), {className: 'mono dim', textContent: 'undone'})); return; }
    const ans = e.target.closest('#patq [data-ans]');
    if (ans) {
      const box = $('patq');
      await post('/api/rule', {use_case: +box.dataset.uc, statement: box.dataset.stmt, status: ans.dataset.ans,
        evidence: JSON.parse(box.dataset.ev), source: 'session:' + box.dataset.session});
      box.outerHTML = `<p class="dim">${ans.dataset.ans === 'confirmed' ? 'Saved as a rule. It shows on the Taste page later.' : 'Dropped.'}</p>`;
    }
  });

  const exf = $('exportform');
  if (exf) exf.addEventListener('submit', async e => {
    e.preventDefault();
    const fd = new FormData(exf), msg = $('exportmsg'), btn = exf.querySelector('button');
    btn.disabled = true; msg.textContent = 'building…';
    try {
      const r = await post('/api/export', {use_cases: fd.getAll('uc').map(Number), full: fd.get('mode') === 'full', mine: !!fd.get('mine')});
      msg.innerHTML = `ready: <a href="/exports/${esc(r.file)}">${esc(r.file)}</a> (${r.kb.toLocaleString()} KB)`;
    } catch (err) { msg.textContent = 'failed: ' + err.message; }
    btn.disabled = false;
  });
  // ---------- Projects page ----------
  const clean = m => esc(String(m).replace(/^bad request: /, ''));
  const addapp = $('addapp');
  if (addapp) addapp.addEventListener('submit', async e => {
    e.preventDefault();
    const fd = new FormData(addapp);
    try { await post('/api/projects/add', Object.fromEntries(fd.entries())); location.reload(); }
    catch (err) { say(clean(err.message)); }
  });
  const ownerf = $('ownerform');
  if (ownerf) ownerf.addEventListener('submit', async e => {
    e.preventDefault(); await post('/api/owner', {name: new FormData(ownerf).get('owner')}); say('<span>Saved. Exports use this name.</span>');
  });
  const impf = $('importform');
  if (impf) impf.addEventListener('submit', async e => {
    e.preventDefault();
    const fd = new FormData(impf), file = fd.get('file');
    let text = fd.get('json') || '';
    if (file && file.size) text = await file.text();
    let data; try { data = JSON.parse(text); } catch (err) { say('That isn’t valid JSON.'); return; }
    try { const r = await post('/api/projects/import', {data}); say(`<span>Imported: ${r.added} new, ${r.updated} updated. New ones are being captured.</span>`, 4000); setTimeout(() => location.reload(), 1500); }
    catch (err) { say(clean(err.message)); }
  });
  document.addEventListener('click', async e => {
    const ed = e.target.closest('[data-proj-edit]');
    if (ed) {
      const name = prompt('Project name', ed.dataset.name); if (name === null) return;
      const description = prompt('One sentence: what it is, who it’s for', ed.dataset.desc); if (description === null) return;
      const url = prompt('URL (a page that opens without logging in)', ed.dataset.url); if (url === null) return;
      try { await post('/api/projects/update', {id: +ed.dataset.projEdit, name, description, url}); location.reload(); } catch (err) { say(clean(err.message)); }
      return;
    }
    const pp = e.target.closest('[data-proj-profile]');
    if (pp) {
      const name = prompt('Name its taste profile', pp.dataset.name); if (!name || !name.trim()) return;
      await post('/api/projects/profile', {id: +pp.dataset.projProfile, name}); location.reload();
    }
  });

  // ---------- grid size (Savee-style), remembered per device ----------
  const gs = load('db.grid', 'm');
  document.body.dataset.grid = gs;
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-grid]'); if (!b) return;
    document.body.dataset.grid = b.dataset.grid; store('db.grid', b.dataset.grid);
    for (const x of document.querySelectorAll('[data-grid]')) x.classList.toggle('on', x === b);
  });
  for (const x of document.querySelectorAll('[data-grid]')) x.classList.toggle('on', x.dataset.grid === gs);

  // ---------- endless feed: grows at the bottom only ----------
  const grid = document.querySelector('.grid[data-feed]');
  let loading = false, feedDone = false;
  async function more() {
    if (!grid || loading || feedDone) return;
    loading = true;
    try {
      const shown = [...grid.querySelectorAll('.frame')].map(f => +f.dataset.item);
      const r = await post('/api/feed', {exclude: shown, theme: BOOT.theme || null, limit: 18});
      if (r.n) grid.insertAdjacentHTML('beforeend', r.html); else feedDone = true;
      const end = $('feedend'); if (end && feedDone) end.textContent = 'That’s everything captured so far. The worker adds more in the background.';
    } catch (e) {}
    loading = false;
  }
  if (grid && 'IntersectionObserver' in window && $('feedend')) {
    new IntersectionObserver(es => { if (es.some(x => x.isIntersecting)) more(); }, {rootMargin: '1200px'}).observe($('feedend'));
  }

  // ---------- viewer ----------
  const V = $('viewer');
  if (!V) return;
  const narrow = window.matchMedia('(max-width: 860px)').matches;
  let size = load('db.size', narrow ? 'phone' : 'desktop'), dark = false, scr = 0, back = load('db.back', 'dark');
  let mode = null;            // null | 'pin' | 'box'
  let wantInsp = false;       // next pin is the One Inspiration
  let sel = null;             // selected mark id
  let ucSel = [];             // use cases chosen for this site

  const order = () => [...document.querySelectorAll('.frame')].map(e => +e.dataset.id);
  function key() { const k = size + (dark ? '-dark' : ''); return site.views[k] ? k : (site.views[size] ? size : 'desktop'); }
  function viewNow() { return site.views[key()] || site.views.desktop; }
  function screens() { const v = viewNow(); return v ? v.screens : []; }

  async function open(id, how) {
    const r = await fetch('/api/site/' + id);
    if (!r.ok) return;
    site = await r.json(); scr = 0; dark = false; sel = null; wantInsp = false; setMode(null, true);
    if (!site.views[size]) size = site.views.desktop ? 'desktop' : 'phone';
    const fr = cardOf(id);
    if (fr && fr.dataset.rerate === '1') site.reaction = null;      // an old like, asked again: show it unanswered
    ucSel = site.reaction ? site.reaction.use_cases.slice() : (BOOT.session_uc ? [BOOT.session_uc] : (site.last_use_cases || [1]).slice());
    if (how === 'push') history.pushState({site: id}, '', '#site-' + id);
    else if (how === 'replace') history.replaceState({site: id}, '', '#site-' + id);
    V.hidden = false; document.body.classList.add('noscroll');
    facts(); panel(); draw();
  }
  function close() {
    V.hidden = true; document.body.classList.remove('noscroll'); site = null; setMode(null, true);
    if (location.hash.startsWith('#site-')) history.replaceState(null, '', location.pathname + location.search);
  }
  window.addEventListener('popstate', () => {
    const m = location.hash.match(/^#site-(\d+)/);
    if (m) open(+m[1], null); else if (!V.hidden) { V.hidden = true; document.body.classList.remove('noscroll'); site = null; }
  });

  // fit the picture into the stage at its true ratio (so marks can sit exactly on it)
  function fit() {
    const img = $('vimg'), pic = $('vpic'), stage = $('vstage');
    if (!img.naturalWidth) return;
    const ratio = img.naturalWidth / img.naturalHeight;
    const cs = getComputedStyle(stage);
    let W = stage.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    let H = narrow ? window.innerHeight * 0.74 : stage.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    let w = W, h = W / ratio;
    if (h > H) { h = H; w = H * ratio; }
    pic.style.width = Math.floor(w) + 'px'; pic.style.height = Math.floor(h) + 'px';
  }
  window.addEventListener('resize', () => { if (site) fit(); });

  function draw() {
    const list = screens();
    scr = Math.max(0, Math.min(scr, list.length - 1));
    $('vstage').className = 'stage b-' + back + (size === 'phone' ? ' phone' : '');
    const img = $('vimg');
    const src = list[scr] ? list[scr].src : '';
    if (img.getAttribute('src') !== src) { img.onload = () => { fit(); overlay(); }; img.src = src; } else { fit(); }
    img.alt = site.host + ' ' + size + ' screen ' + (scr + 1);
    const full = $('vfull'); if (full) full.href = src;
    $('vup').disabled = scr === 0; $('vdown').disabled = scr >= list.length - 1;
    for (const b of $('vsize').children) { b.classList.toggle('on', b.dataset.v === size); b.disabled = !site.views[b.dataset.v]; }
    for (const b of $('vback').children) b.classList.toggle('on', b.dataset.b === back);
    const hasDark = !!site.views[size + '-dark'];
    $('vdark').disabled = !hasDark; $('vdark').classList.toggle('on', dark && hasDark);
    $('vdark').title = hasDark ? "The site's own dark mode (N)" : 'This site has no dark mode';
    const o = order(), i = o.indexOf(site.id);
    $('vprev').disabled = i <= 0; $('vnext').disabled = i < 0 || i >= o.length - 1;
    const vcap = viewNow() ? viewNow().capture_id : null;
    $('vstrip').innerHTML = list.map((s, k) => {
      const has = site.marks.some(m => m.capture_id === vcap && m.screen === k);
      return `<button class="${k === scr ? 'on' : ''}" data-k="${k}" title="Screen ${k + 1}"><img src="${esc(s.src)}" alt="" loading="lazy"><span>${k + 1}${has ? '<i class="ondot"></i>' : ''}</span></button>`;
    }).join('');
    const on = $('vstrip').querySelector('.on');
    if (on) { const s = $('vstrip'); if (on.offsetLeft < s.scrollLeft || on.offsetLeft + on.offsetWidth > s.scrollLeft + s.clientWidth) s.scrollLeft = on.offsetLeft - 16; }
    for (const s of list.slice(scr + 1, scr + 3)) { const p = new Image(); p.src = s.src; }
    overlay();
  }

  // ----- marks on the picture -----
  function num(m) { return site.marks.indexOf(m) + 1; }
  function overlay() {
    const ov = $('vov'); if (!site) return;
    const v = viewNow(); const cap = v ? v.capture_id : null;
    ov.innerHTML = site.marks.filter(m => m.capture_id === cap && m.screen === scr).map(m => {
      const cls = (m.polarity === 'dislike' ? ' dis' : '') + (m.id === sel ? ' on' : '') + (m.inspiration ? ' insp' : '');
      if (m.type === 'box') return `<div class="mbox${cls}" data-m="${m.id}" style="left:${m.x * 100}%;top:${m.y * 100}%;width:${m.w * 100}%;height:${m.h * 100}%"><span>${num(m)}</span></div>`;
      return `<div class="pin${cls}" data-m="${m.id}" style="left:${m.x * 100}%;top:${m.y * 100}%">${num(m)}</div>`;
    }).join('');
  }
  function setMode(m, quiet) {
    mode = m;
    V.classList.toggle('mode-pin', m === 'pin'); V.classList.toggle('mode-box', m === 'box');
    if (!quiet && site) panel();
  }
  function frac(e) {
    const r = $('vpic').getBoundingClientRect();
    return {x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))};
  }
  // a reaction exists as soon as you write, chips or marks anything ("noted" until you like or dislike)
  async function ensureReaction() {
    if (site.reaction) return site.reaction.id;
    const r = await post('/api/ensure', {item_id: site.item_id});
    site.reaction = {id: r.reaction_id, verdict: 'noted', use_cases: ucSel.slice(), just_vibe: false, note: '', chips: []};
    markCard(site.id, 'noted');
    return r.reaction_id;
  }
  async function addMark(m) {
    const v = viewNow();
    await ensureReaction();
    const auto = site.reaction.verdict === 'like' && !site.marks.some(x => x.inspiration);
    const body = Object.assign({reaction_id: site.reaction.id, capture_id: v.capture_id, screen: scr,
      polarity: site.reaction.verdict === 'dislike' ? 'dislike' : 'like', chips: [], note: '', scope: 'this', inspiration: null}, m);
    const r = await post('/api/mark', body);
    const mk = Object.assign(body, {id: r.id, inspiration: auto ? 1 : 0});
    site.marks.push(mk);
    sel = mk.id; setMode(null, true);
    panel(); draw();
    const ta = document.querySelector('#vreact .editor textarea'); if (ta && !narrow) ta.focus();
    if (narrow) { const ed = document.querySelector('#vpanel .editor'); if (ed) ed.scrollIntoView({block: 'nearest'}); }
  }
  let drag = null;
  $('vov').addEventListener('pointerdown', e => {
    const hit = e.target.closest('[data-m]');
    if (hit && !mode) { sel = +hit.dataset.m; panel(); overlay(); return; }
    if (!mode || BOOT.readonly) return;
    e.preventDefault();
    if (mode === 'pin') { addMark(Object.assign({type: 'pin'}, frac(e))); return; }
    const p = frac(e);
    drag = {x0: p.x, y0: p.y, el: document.createElement('div')};
    drag.el.className = 'mbox draft'; $('vov').appendChild(drag.el);
    $('vov').setPointerCapture(e.pointerId);
  });
  $('vov').addEventListener('pointermove', e => {
    if (!drag) return;
    const p = frac(e);
    const x = Math.min(p.x, drag.x0), y = Math.min(p.y, drag.y0), w = Math.abs(p.x - drag.x0), h = Math.abs(p.y - drag.y0);
    Object.assign(drag.el.style, {left: x * 100 + '%', top: y * 100 + '%', width: w * 100 + '%', height: h * 100 + '%'});
    drag.box = {x, y, w, h};
  });
  $('vov').addEventListener('pointerup', () => {
    if (!drag) return;
    const b = drag.box; drag.el.remove(); drag = null;
    if (b && b.w > 0.02 && b.h > 0.015) addMark(Object.assign({type: 'box'}, b));
  });

  // ----- the side panel, notes first (writing is the main act; pointing at things is optional) -----
  function panel() {
    const R = site.reaction, v = R ? R.verdict : null;
    const m = site.marks.find(x => x.id === sel);
    const general = site.use_cases.filter(u => !u.project_id), proj = site.use_cases.filter(u => u.project_id);
    const ucb = u => `<button data-uc="${u.id}" class="${ucSel.includes(u.id) ? 'on' : ''}">${esc(u.name)}</button>`;
    const dchips = R ? (R.chips || []) : [];
    $('vreact').innerHTML = `
      <div class="verdicts">
        <button data-v="like" class="${v === 'like' ? 'on' : ''}" title="${v === 'like' ? 'Tap again to take the like back' : 'Like (L)'}">${v === 'like' ? 'Liked' : 'Like'}<kbd>L</kbd></button>
        <button data-v="dislike" class="${v === 'dislike' ? 'on' : ''}" title="${v === 'dislike' ? 'Tap again to take it back' : 'Dislike (D)'}">${v === 'dislike' ? 'Disliked' : 'Dislike'}<kbd>D</kbd></button>
        <button data-v="skip" class="${v === 'skip' ? 'on' : ''}" title="Skip to the next design (S)">Skip<kbd>S</kbd></button>
      </div>
      <h3>Your Notes <span class="dim">· on the whole design</span></h3>
      <textarea class="dnote" placeholder="What works, what doesn't, what you'd take from it…">${esc(R ? R.note || '' : '')}</textarea>
      <div class="chipset dchips" title="What your note is about">${site.chips.map(c => `<button data-dchip="${c}" class="${dchips.includes(c) ? 'on' : ''}">${c}</button>`).join('')}</div>
      <h3>Point at It <span class="dim">· optional, each with its own note</span></h3>
      <div class="tools">
        <button data-mode="pin" class="${mode === 'pin' ? 'on' : ''}" title="Tap the picture to drop a numbered pin (P)">Pin<kbd>P</kbd></button>
        <button data-mode="box" class="${mode === 'box' ? 'on' : ''}" title="Drag on the picture to mark an area (B)">Box<kbd>B</kbd></button>
        ${mode ? `<span class="dim mhint">${mode === 'pin' ? 'Tap the picture' : 'Drag on the picture'} · Esc to stop</span>` : ''}
      </div>
      ${site.marks.length ? `<div class="mlist">${site.marks.map(x => `
        <button data-sel="${x.id}" class="${x.id === sel ? 'on' : ''}"><span class="n${x.polarity === 'dislike' ? ' dis' : ''}${x.type === 'box' ? ' box' : ''}">${num(x)}</span>
        <span>${x.inspiration ? '★ ' : ''}${esc(x.note || (x.chips.length ? x.chips.join(' · ') : (x.type === 'box' ? 'Box' : 'Pin') + ', no note yet'))}
        <br><small>${x.type} · screen ${x.screen + 1}${x.scope === 'rule' ? ' · rule' : ''}</small></span></button>`).join('')}</div>` : ''}
      ${m ? editor(m) : ''}
      <h3>Save To</h3>
      <div class="ucs">${general.map(ucb).join('')}<button data-act="newuc" title="Add a taste profile">+ New</button></div>
      ${proj.length ? `<div class="ucs ucproj"><span class="dim mono">Projects</span>${proj.map(ucb).join('')}</div>` : ''}
      <button class="btn nextbtn" data-act="next">Next Design ›</button>`;
    $('vhint').hidden = true;
    quick();
  }
  function quick() {
    const R = site.reaction, v = R ? R.verdict : null;
    $('vquick').innerHTML = `<button data-v="like" class="${v === 'like' ? 'on' : ''}">${v === 'like' ? 'Liked' : 'Like'}</button>
      <button data-v="dislike" class="${v === 'dislike' ? 'on' : ''}">Dislike</button>
      <button data-v="skip" class="${v === 'skip' ? 'on' : ''}">Skip</button>
      <button class="tool ${mode === 'pin' ? 'on' : ''}" data-mode="pin">Pin</button>
      <button class="tool ${mode === 'box' ? 'on' : ''}" data-mode="box">Box</button>`;
  }
  $('vquick').addEventListener('click', e => {
    const t = e.target.closest('button'); if (!t || !site || t.disabled) return;
    if (t.dataset.v) setVerdict(t.dataset.v);
    else if (t.dataset.mode) setMode(mode === t.dataset.mode ? null : t.dataset.mode);
  });
  function editor(m) {
    return `<div class="editor" data-m="${m.id}">
      <div class="hd">${m.type === 'box' ? 'Box' : 'Pin'} ${num(m)}<span class="grow"></span>
        <button class="linkbtn star${m.inspiration ? ' on' : ''}" data-insp="1" title="The one thing you'd take from this design">${m.inspiration ? '★ One Inspiration' : '☆ make it the One Inspiration'}</button></div>
      <textarea placeholder="What about this spot?">${esc(m.note || '')}</textarea>
      <div class="seg"><button data-pol="like" class="${m.polarity !== 'dislike' ? 'on' : ''}">Like This</button><button data-pol="dislike" class="${m.polarity === 'dislike' ? 'on' : ''}">Not This</button></div>
      <div class="chipset">${site.chips.map(c => `<button data-chip="${c}" class="${m.chips.includes(c) ? 'on' : ''}">${c}</button>`).join('')}</div>
      <div class="seg"><button data-scope="this" class="${m.scope !== 'rule' ? 'on' : ''}">This One Only</button><button data-scope="rule" class="${m.scope === 'rule' ? 'on' : ''}">Make It a Rule</button></div>
      <div class="row"><button class="btn danger" data-act="delmark">Delete</button><button class="btn primary" data-act="done">Done</button></div>
    </div>`;
  }
  async function saveMark(m, patch) {
    Object.assign(m, patch);
    try { await post('/api/mark/update', Object.assign({id: m.id}, patch)); } catch (e) { say('Could not save the mark'); }
  }

  async function setVerdict(verdict) {
    try {
      const before = site.reaction ? site.reaction.verdict : null;
      const now = await toggleVerdict(site.item_id, site.id, verdict, ucSel);
      if (site.kind === 'slop' && now && now !== 'noted' && BOOT.session_kind !== 'slop-hunt') { site.revealed = 'AI-made'; site.source = 'slop set'; facts(); }
      if (!now) site.reaction = null;
      else {
        const cur = await (await fetch('/api/site/' + site.id)).json();     // fresh ids and note after the change
        site.reaction = cur.reaction;
      }
      if (now === 'skip' && before !== 'skip') { nextSite(1); return; }
      sel = null; setMode(null, true);
      panel(); overlay();
    } catch (e) { say('Could not save: ' + esc(e.message)); }
  }

  $('vreact').addEventListener('click', async e => {
    const t = e.target.closest('button'); if (!t || !site) return;
    if (t.dataset.v) return setVerdict(t.dataset.v);
    if (t.dataset.mode) { setMode(mode === t.dataset.mode ? null : t.dataset.mode); return; }
    if (t.dataset.dchip) {
      await ensureReaction();
      const c = t.dataset.dchip, cur = site.reaction.chips || [];
      site.reaction.chips = cur.includes(c) ? cur.filter(x => x !== c) : cur.concat(c);
      post('/api/note', {item_id: site.item_id, chips: site.reaction.chips}); t.classList.toggle('on'); return;
    }
    if (t.dataset.uc) {
      const id = +t.dataset.uc;
      ucSel = ucSel.includes(id) ? ucSel.filter(x => x !== id) : ucSel.concat(id);
      if (!ucSel.length) ucSel = [id];          // at least one
      if (site.reaction) post('/api/usecases', {reaction_id: site.reaction.id, ids: ucSel});
      panel(); return;
    }
    if (t.dataset.sel) { sel = sel === +t.dataset.sel ? null : +t.dataset.sel; const m = site.marks.find(x => x.id === sel);
      if (m) { const ks = Object.keys(site.views).find(k => site.views[k].capture_id === m.capture_id); if (ks) { size = ks.split('-')[0]; dark = ks.endsWith('-dark'); } scr = m.screen; }
      panel(); draw(); return; }
    const act = t.dataset.act;
    const m = site.marks.find(x => x.id === sel);
    if (act === 'newuc') {
      const name = prompt('Name the taste profile (for example "Recipe apps")');
      if (name && name.trim()) { const r = await post('/api/usecase', {name}); site.use_cases.push({id: r.id, name: r.name}); ucSel.push(r.id);
        if (site.reaction) post('/api/usecases', {reaction_id: site.reaction.id, ids: ucSel}); panel(); }
    }
    else if (act === 'next') nextSite(1);
    else if (act === 'done') { if (m) await saveMark(m, {note: document.querySelector('#vreact .editor textarea').value}); sel = null; panel(); overlay(); }
    else if (act === 'delmark' && m) { await post('/api/mark/delete', {id: m.id}); site.marks = site.marks.filter(x => x !== m); sel = null; panel(); draw(); }
    else if (m && t.dataset.insp) { const on = !m.inspiration; site.marks.forEach(x => { x.inspiration = 0; }); await saveMark(m, {inspiration: on}); m.inspiration = on ? 1 : 0; panel(); overlay(); }
    else if (m && t.dataset.pol) { await saveMark(m, {polarity: t.dataset.pol}); panel(); overlay(); }
    else if (m && t.dataset.chip) { const c = t.dataset.chip; await saveMark(m, {chips: m.chips.includes(c) ? m.chips.filter(x => x !== c) : m.chips.concat(c)}); panel(); }
    else if (m && t.dataset.scope) { await saveMark(m, {scope: t.dataset.scope}); panel(); }
  });
  // notes save as you type (debounced), so nothing is lost if you just move on
  let noteT = null, dnoteT = null;
  $('vreact').addEventListener('input', e => {
    if (e.target.classList.contains('dnote')) {
      const txt = e.target.value; clearTimeout(dnoteT);
      dnoteT = setTimeout(async () => {
        const r = await post('/api/note', {item_id: site.item_id, note: txt});
        if (!site.reaction) { site.reaction = {id: r.reaction_id, verdict: 'noted', use_cases: ucSel.slice(), note: txt, chips: []}; markCard(site.id, 'noted'); }
        else site.reaction.note = txt;
      }, 600);
      return;
    }
    if (e.target.tagName !== 'TEXTAREA') return;
    const m = site.marks.find(x => x.id === sel); if (!m) return;
    m.note = e.target.value; clearTimeout(noteT); noteT = setTimeout(() => saveMark(m, {note: m.note}), 600);
  });

  function facts() {
    $('vno').textContent = String(site.id).padStart(4, '0');
    $('vhost').textContent = site.host; if (site.url) $('vhost').href = site.url; else $('vhost').removeAttribute('href');
    $('vsrc').innerHTML = (site.revealed ? `<span class="mk">${esc(site.revealed)}</span> · ` : '') + esc(site.source + (site.category ? ' · ' + site.category : ''));
    const f = site.facts || {}, fo = f.fonts || {}, pal = f.palette || {}, ty = f.type || {}, ra = f.radius || {}, de = f.density || {};
    const kv = (k, v) => v === undefined || v === null || v === '' ? '' : `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`;
    const faces = (fo.faces || []).slice(0, 4).map(x => `${esc(x.rendered || x.stack.split(',')[0])} <span class="dim">${Math.round(x.share * 100)}%${x.webfont ? '' : ' · system'}</span>`).join('<br>');
    const sw = (arr, role) => (arr || []).map(c => `<button data-hex="${esc(c.hex)}" data-role="${role}" title="Copy ${esc(c.hex)}"><i style="background:${esc(c.hex)}"></i>${esc(c.hex)}<br><span class="dim">${role}</span></button>`).join('');
    const rad = r => !r ? null : (r.pill_share > .5 || r.median >= 100 ? 'pill' : (r.pill_share > 0 ? `${r.median}px, some pills` : r.median + 'px'));
    const tags = [...((site.themes || {}).feel || []), ...((site.themes || {}).parts || [])];
    $('vfacts').innerHTML = `
      <h3>Type</h3>
      ${kv('Headings', (fo.heading ? `<button class="linkbtn copyv" data-copy="${esc(fo.heading)}" title="Copy the font name">${esc(fo.heading)}</button>` : '?') + (fo.heading_class ? ` <span class="dim">${esc(fo.heading_class)}</span>` : ''))}
      ${kv('Body', (fo.body ? `<button class="linkbtn copyv" data-copy="${esc(fo.body)}" title="Copy the font name">${esc(fo.body)}</button>` : '?') + (fo.body_class ? ` <span class="dim">${esc(fo.body_class)}</span>` : ''))}
      ${kv('Faces', faces)}
      ${kv('Sizes', ty.body ? `${ty.body}px body · ${ty.max}px largest <span class="dim">×${ty.ratio}</span>` : null)}
      <h3>The Site’s Colours <span class="dim">· tap to copy</span></h3>
      <div class="pal">${sw((pal.background_first_screen || []).slice(0, 3), 'background')}${sw((pal.text || []).slice(0, 2), 'text')}${sw((pal.accent || []).slice(0, 3), 'accent')}</div>
      <h3>Shape and Density</h3>
      ${kv('Buttons', rad(ra.controls))}${kv('Cards', rad(ra.cards))}
      ${kv('Density', de.bucket ? `${esc(de.bucket)} <span class="dim">${de.first_screen_chars} chars, first screen</span>` : null)}
      ${kv('Scheme', esc(pal.scheme || ''))}
      <h3>Guessed Tags</h3><div class="vtags">${tags.map(t => `<span class="tag">${esc(t)}</span>`).join('') || '<span class="dim">none</span>'}</div>
      <h3>Where From</h3>
      ${kv('Source', esc(site.source))}${kv('Listed on', site.ref && site.ref.startsWith('http') ? `<a href="${esc(site.ref)}" target="_blank" rel="noreferrer">page ↗</a>` : esc(site.ref || ''))}
      <div class="links">${site.url ? `<a class="live" href="${esc(site.url)}" target="_blank" rel="noreferrer">Open the live site ↗</a>` : ''}
        <a class="live" id="vfull" target="_blank" rel="noreferrer">This screen, full size ↗</a></div>
      ${site.kind === 'web' || site.revealed ? '<h3>More Like This <span class="dim">· closest in measured style</span></h3><div class="simgrid" id="vsim"><span class="dim">looking…</span></div>' : ''}`;
    const sim = $('vsim');
    if (sim) fetch('/api/similar/' + site.id).then(r => r.json()).then(list => {
      sim.innerHTML = list.length ? list.map(x => `<button data-sim="${x.id}" title="${esc(x.host)}"><img src="${esc(x.img)}" alt="" loading="lazy"><span>${esc(x.host)}</span></button>`).join('') : '<span class="dim">nothing close yet</span>';
    }).catch(() => { sim.innerHTML = ''; });
  }
  $('vfacts').addEventListener('click', e => {
    const s = e.target.closest('[data-sim]'); if (s) open(+s.dataset.sim, 'replace');
  });
  $('vfacts').onclick = e => {
    const b = e.target.closest('button[data-hex]'); if (!b) return;
    try { navigator.clipboard.writeText(b.dataset.hex); } catch (err) {}
    say(`<i style="background:${esc(b.dataset.hex)}"></i><span><b>${esc(b.dataset.hex)}</b> copied · the site's ${esc(b.dataset.role)} colour</span>`);
  };

  function step(d) { const n = screens().length; const k = scr + d; if (k >= 0 && k < n) { scr = k; sel = null; draw(); } }
  async function nextSite(d) {
    let o = order(), i = o.indexOf(site.id) + d;
    if (i >= o.length && d > 0) { await more(); o = order(); }
    if (i >= 0 && i < o.length) open(o[i], 'replace');
    else if (d > 0) say('No more designs loaded here yet.');
  }

  document.addEventListener('click', e => {
    const a = e.target.closest('a.shot, a.openv');
    if (a && V.hidden) { e.preventDefault(); open(+a.dataset.id, 'push'); }
  });
  $('vclose').onclick = () => { if (history.state && history.state.site) history.back(); else close(); };
  $('vprev').onclick = () => nextSite(-1); $('vnext').onclick = () => nextSite(1);
  $('vup').onclick = () => step(-1); $('vdown').onclick = () => step(1);
  $('vsize').onclick = e => { const b = e.target.closest('button'); if (b && !b.disabled) { size = b.dataset.v; store('db.size', size); scr = 0; draw(); } };
  $('vdark').onclick = () => { if (!$('vdark').disabled) { dark = !dark; scr = 0; draw(); } };
  $('vback').onclick = e => { const b = e.target.closest('button'); if (b) { back = b.dataset.b; store('db.back', back); draw(); } };
  $('vstrip').onclick = e => { const b = e.target.closest('button'); if (b) { scr = +b.dataset.k; sel = null; draw(); } };
  // scroll over the picture = page through the screens, like scrolling the real site
  let wheelAt = 0;
  $('vstage').addEventListener('wheel', e => {
    e.preventDefault();
    const now = Date.now(); if (now - wheelAt < 320 || Math.abs(e.deltaY) < 8) return;
    wheelAt = now; step(e.deltaY > 0 ? 1 : -1);
  }, {passive: false});
  let t0 = null;
  $('vstage').addEventListener('touchstart', e => { t0 = mode ? null : e.touches[0]; }, {passive: true});
  $('vstage').addEventListener('touchend', e => {
    if (!t0) return; const t = e.changedTouches[0], dx = t.clientX - t0.clientX, dy = t.clientY - t0.clientY; t0 = null;
    if (Math.abs(dy) > 40 && Math.abs(dy) > Math.abs(dx)) step(dy < 0 ? 1 : -1);
    else if (Math.abs(dx) > 60) nextSite(dx < 0 ? 1 : -1);
  }, {passive: true});
  document.addEventListener('keydown', e => {
    if (V.hidden || e.metaKey || e.ctrlKey || e.altKey) return;
    if (/^(TEXTAREA|INPUT)$/.test(document.activeElement.tagName)) { if (e.key === 'Escape') document.activeElement.blur(); return; }
    const k = e.key.toLowerCase();
    if (e.key === 'Escape' && $('vkeys') && !$('vkeys').hidden) { toggleKeys(); return; }
    if (e.key === 'Escape') { if (mode) { wantInsp = false; setMode(null); } else if (sel) { sel = null; panel(); overlay(); } else $('vclose').click(); }
    else if (e.key === 'ArrowDown' || e.key === 'PageDown' || e.key === ' ' || k === 'j') { e.preventDefault(); step(1); }
    else if (e.key === 'ArrowUp' || e.key === 'PageUp' || k === 'k') { e.preventDefault(); step(-1); }
    else if (e.key === 'ArrowRight') nextSite(1);
    else if (e.key === 'ArrowLeft') nextSite(-1);
    else if (k === 'l') setVerdict('like');
    else if (k === 'd') setVerdict('dislike');
    else if (k === 's') setVerdict('skip');
    else if (k === 'p' || k === 'b') { const t = document.querySelector(`#vreact [data-mode="${k === 'p' ? 'pin' : 'box'}"]`); if (t && !t.disabled) t.click(); }
    else if (k === 'v') { const other = size === 'phone' ? 'desktop' : 'phone'; if (site.views[other]) { size = other; store('db.size', size); scr = 0; draw(); } }
    else if (k === 'n') $('vdark').click();
    else if (k === 'e') { e.preventDefault(); const t = document.querySelector('#vreact .dnote'); if (t) t.focus(); }
    else if (e.key === '?') toggleKeys();
    else if (k === 'g') { back = {dark: 'grey', grey: 'light', light: 'dark'}[back]; store('db.back', back); draw(); }
  });
  function toggleKeys() {
    let k = $('vkeys');
    if (!k) {
      k = document.createElement('div'); k.id = 'vkeys'; k.className = 'vkeys'; k.hidden = true;
      k.innerHTML = `<h3>Keys</h3><dl>${[['L / D / S', 'like · dislike · skip (again = take it back)'], ['E', 'write a note'], ['P / B', 'pin · box'],
        ['↑ ↓ or scroll', 'screens'], ['← →', 'designs'], ['V', 'laptop / phone'], ['N', "the site's dark mode"], ['G', 'backdrop'], ['Esc', 'stop marking · close'], ['?', 'this list']]
        .map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join('')}</dl>`;
      k.onclick = () => toggleKeys(); V.appendChild(k);
    }
    k.hidden = !k.hidden;
  }
  const kb = $('vkeysbtn'); if (kb) kb.onclick = toggleKeys;
  const m = location.hash.match(/^#site-(\d+)/);
  if (m) open(+m[1], null);
})();

// Light or dark. Dark is the default and the one designed first; light is for people who prefer it.
// The choice is kept per browser (the <head> applies it before the page paints, so nothing flashes).
(() => {
  const btn = document.getElementById('themebtn');
  if (!btn) return;
  const root = document.documentElement;
  const sync = () => btn.setAttribute('aria-pressed', root.dataset.theme === 'light' ? 'true' : 'false');
  const flip = () => {
    const light = root.dataset.theme !== 'light';
    if (light) root.dataset.theme = 'light'; else delete root.dataset.theme;
    try { localStorage.setItem('lps-theme', light ? 'light' : 'dark'); } catch (e) {}
    sync();
  };
  btn.addEventListener('click', flip);
  document.addEventListener('keydown', e => {
    const v = document.getElementById('viewer');
    if (e.key.toLowerCase() !== 't' || e.metaKey || e.ctrlKey || e.altKey) return;
    if (/^(TEXTAREA|INPUT|SELECT)$/.test(document.activeElement.tagName)) return;
    if (v && !v.hidden) return;
    flip();
  });
  sync();
})();
