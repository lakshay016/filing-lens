'use strict';
// Alignment labelling page. Plain JavaScript, no framework, no network access except the
// local API. The only suggestions are the exact-hash matches the server pre-fills; the
// word highlighting below is a display aid and never proposes a link.

const $ = (id) => document.getElementById(id);
const SIDES = ['old', 'new'];
const IDLE_MS = 60000;
const DIFF_CELL_LIMIT = 4000000;

const st = {
  pairs: [],
  cur: null, // {old, new, item}
  paras: { old: [], new: [] },
  bySeq: { old: new Map(), new: new Map() },
  edges: [],
  nextId: 1,
  sel: { old: [], new: [] },
  selEdge: null,
  focus: 'old',
  cursor: { old: null, new: null },
  complete: false,
  blocked: false, // the saved file does not match the database: do not overwrite it
  seconds: 0,
  savedSeconds: 0,
  lastInput: 0,
  saveTimer: null,
  saving: false,
  again: false,
  query: { old: '', new: '' },
  hits: { old: [], new: [] },
  hitIdx: { old: -1, new: -1 },
  ignoreScroll: { old: 0, new: 0 },
  edgeOf: { old: new Map(), new: new Map() },
  diffCache: new Map(),
};

// ----------------------------------------------------------------------------- helpers

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function message(text, kind) {
  const node = $('message');
  node.textContent = text || '';
  node.className = kind || '';
}

function other(side) {
  return side === 'old' ? 'new' : 'old';
}

function fmtTime(total) {
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    data = null;
  }
  return { ok: res.ok, status: res.status, data };
}

// -------------------------------------------------------------------- edges and labels

function localLabel(edge) {
  const o = edge.old.map((s) => st.bySeq.old.get(s));
  const n = edge.new.map((s) => st.bySeq.new.get(s));
  if (o.length === 1 && n.length === 1) {
    if (edge.moved) return 'moved';
    if (o[0].exact_hash === n[0].exact_hash) return 'unchanged';
    if (o[0].masked_hash === n[0].masked_hash) return 'rollforward';
    return 'modified';
  }
  if (o.length === 1 && n.length === 2) return 'split';
  if (o.length === 2 && n.length === 1) return 'merged';
  if (o.length === 0 && n.length === 1) return 'added';
  if (o.length === 1 && n.length === 0) return 'deleted';
  return '?';
}

function reindex() {
  st.edges.sort((a, b) => {
    const ka = [a.old.length ? a.old[0] : 1e12, a.new.length ? a.new[0] : 1e12];
    const kb = [b.old.length ? b.old[0] : 1e12, b.new.length ? b.new[0] : 1e12];
    return ka[0] - kb[0] || ka[1] - kb[1];
  });
  st.edgeOf = { old: new Map(), new: new Map() };
  st.edges.forEach((e, i) => {
    e.no = i + 1;
    e.label = localLabel(e);
    for (const s of SIDES) for (const seq of e[s]) st.edgeOf[s].set(seq, e);
  });
}

function unlinked(side) {
  return st.paras[side].filter((p) => !st.edgeOf[side].has(p.seq));
}

function adjacent(seqs) {
  const s = seqs.slice().sort((a, b) => a - b);
  return s.length === 2 && s[1] - s[0] === 1;
}

function addEdge(oldSeqs, newSeqs, moved) {
  const edge = {
    id: st.nextId++,
    old: oldSeqs.slice().sort((a, b) => a - b),
    new: newSeqs.slice().sort((a, b) => a - b),
    moved: !!moved,
    prefilled: false,
    label: '',
    no: 0,
  };
  st.edges.push(edge);
  return edge;
}

function linkSelection() {
  const o = st.sel.old;
  const n = st.sel.new;
  const shape = `${o.length}+${n.length}`;
  if (!['1+1', '1+2', '2+1'].includes(shape)) {
    message('Select one old and one new paragraph (shift-click adds a second on one side).', 'bad');
    return;
  }
  if (o.length === 2 && !adjacent(o)) {
    message('A merge joins two adjacent old paragraphs.', 'bad');
    return;
  }
  if (n.length === 2 && !adjacent(n)) {
    message('A split produces two adjacent new paragraphs.', 'bad');
    return;
  }
  const edge = addEdge(o, n, false);
  st.sel = { old: [], new: [] };
  reindex();
  st.selEdge = edge;
  message('');
  changed();
}

function unlinkEdge(edge) {
  st.edges = st.edges.filter((e) => e !== edge);
  if (st.selEdge === edge) st.selEdge = null;
  reindex();
  changed();
}

function markRest(side) {
  const rest = unlinked(side);
  if (!rest.length) {
    message(`No unlinked ${side} paragraphs.`);
    return;
  }
  const word = side === 'new' ? 'added' : 'deleted';
  if (!window.confirm(`Mark ${rest.length} unlinked ${side} paragraph(s) as ${word}?`)) return;
  for (const p of rest) addEdge(side === 'old' ? [p.seq] : [], side === 'new' ? [p.seq] : [], false);
  reindex();
  changed();
}

function toggleMoved() {
  const e = st.selEdge;
  if (!e || e.old.length !== 1 || e.new.length !== 1) return;
  e.moved = !e.moved;
  reindex();
  changed();
}

function clickCard(side, seq, shift) {
  st.focus = side;
  st.cursor[side] = seq;
  const edge = st.edgeOf[side].get(seq);
  if (edge) {
    st.sel = { old: [], new: [] };
    st.selEdge = edge;
    render();
    return;
  }
  st.selEdge = null;
  const sel = st.sel[side];
  if (shift) {
    const i = sel.indexOf(seq);
    if (i >= 0) sel.splice(i, 1);
    else if (sel.length >= 2) message('At most two paragraphs on one side.', 'bad');
    else sel.push(seq);
    render();
    return;
  }
  if (sel.length === 1 && sel[0] === seq) {
    st.sel[side] = [];
    render();
    return;
  }
  st.sel[side] = [seq];
  if (st.sel[other(side)].length >= 1) {
    linkSelection();
    return;
  }
  render();
}

// ------------------------------------------------------------------------- word diff

function tokens(text) {
  return text.split(/(\s+)/);
}

function diffFlags(a, b) {
  // Longest common subsequence over word tokens: display aid only.
  const wa = [];
  const wb = [];
  a.forEach((t, i) => { if (t.trim()) wa.push(i); });
  b.forEach((t, i) => { if (t.trim()) wb.push(i); });
  const n = wa.length;
  const m = wb.length;
  if ((n + 1) * (m + 1) > DIFF_CELL_LIMIT) return null;
  const w = m + 1;
  const dp = new Uint16Array((n + 1) * w);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i * w + j] = a[wa[i]] === b[wb[j]]
        ? dp[(i + 1) * w + j + 1] + 1
        : Math.max(dp[(i + 1) * w + j], dp[i * w + j + 1]);
    }
  }
  const ca = new Array(a.length).fill(false);
  const cb = new Array(b.length).fill(false);
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[wa[i]] === b[wb[j]]) { i++; j++; }
    else if (dp[(i + 1) * w + j] >= dp[i * w + j + 1]) { ca[wa[i]] = true; i++; }
    else { cb[wb[j]] = true; j++; }
  }
  for (; i < n; i++) ca[wa[i]] = true;
  for (; j < m; j++) cb[wb[j]] = true;
  return [ca, cb];
}

function segments(toks, flags) {
  // Whitespace takes the flag of its neighbours so highlighted runs read as one piece.
  const out = [];
  toks.forEach((t, i) => {
    let flag = flags[i];
    if (!t.trim()) {
      flag = Boolean(flags[i - 1]) && Boolean(flags[i + 1]);
    }
    const last = out[out.length - 1];
    if (last && last.flag === flag) last.text += t;
    else out.push({ text: t, flag });
  });
  return out;
}

function diffFor(edge) {
  if (edge.old.length !== 1 || edge.new.length !== 1) return null;
  if (edge.label === 'unchanged') return null;
  const key = `${edge.old[0]}-${edge.new[0]}`;
  if (st.diffCache.has(key)) return st.diffCache.get(key);
  const a = tokens(st.bySeq.old.get(edge.old[0]).text);
  const b = tokens(st.bySeq.new.get(edge.new[0]).text);
  const flags = diffFlags(a, b);
  const result = flags ? { old: segments(a, flags[0]), new: segments(b, flags[1]) } : null;
  st.diffCache.set(key, result);
  return result;
}

// -------------------------------------------------------------------------- rendering

function appendText(parent, text, query, cls) {
  const q = query.toLowerCase();
  const span = cls ? el('span', cls) : parent;
  if (!q) {
    span.appendChild(document.createTextNode(text));
  } else {
    const low = text.toLowerCase();
    let pos = 0;
    for (;;) {
      const at = low.indexOf(q, pos);
      if (at < 0) break;
      span.appendChild(document.createTextNode(text.slice(pos, at)));
      span.appendChild(el('mark', 'hit', text.slice(at, at + q.length)));
      pos = at + q.length;
    }
    span.appendChild(document.createTextNode(text.slice(pos)));
  }
  if (cls) parent.appendChild(span);
}

function renderCard(side, p) {
  const edge = st.edgeOf[side].get(p.seq);
  const card = el('div', 'card');
  card.dataset.seq = String(p.seq);
  card.dataset.side = side;
  const isSel = st.sel[side].includes(p.seq) || (edge && edge === st.selEdge);
  const showAll = $('show-unchanged').checked;
  const collapsed = edge && edge.label === 'unchanged' && !showAll && edge !== st.selEdge;
  if (edge) card.classList.add('band-' + ((edge.no - 1) % 8));
  else card.classList.add('unlinked');
  if (isSel) card.classList.add('selected');
  if (collapsed) card.classList.add('collapsed');
  if (st.cursor[side] === p.seq) card.classList.add('cursor');

  const meta = el('div', 'meta');
  meta.appendChild(el('span', 'seq', '#' + p.seq));
  if (edge) {
    const badge = el('span', 'edgeno', 'edge ' + edge.no);
    badge.title = 'Select this edge';
    badge.addEventListener('click', (ev) => {
      ev.stopPropagation();
      st.focus = side;
      st.selEdge = edge;
      st.sel = { old: [], new: [] };
      render();
      const otherSeq = (side === 'old' ? edge.new : edge.old)[0];
      if (otherSeq !== undefined) jumpTo(side === 'old' ? 'new' : 'old', otherSeq);
    });
    meta.appendChild(badge);
    meta.appendChild(el('span', 'tag', edge.label + (edge.prefilled ? ' (pre-filled)' : '')));
  }
  if (p.is_table) meta.appendChild(el('span', 'table-mark', 'table'));
  if (p.heading_path.length) meta.appendChild(el('span', 'path', p.heading_path.join(' > ')));
  if (edge) {
    const x = el('button', 'unlink', '\u00d7');
    x.title = 'Unlink this edge';
    x.addEventListener('click', (ev) => {
      ev.stopPropagation();
      unlinkEdge(edge);
    });
    meta.appendChild(x);
  }
  card.appendChild(meta);

  const body = el('div', 'text');
  const diff = edge && !collapsed ? diffFor(edge) : null;
  if (diff) {
    for (const seg of diff[side]) appendText(body, seg.text, st.query[side], seg.flag ? 'chg' : '');
  } else {
    appendText(body, p.text, st.query[side], '');
  }
  card.appendChild(body);
  card.addEventListener('mousedown', (ev) => {
    if (ev.shiftKey) ev.preventDefault(); // shift-click adds a card; it must not select text
  });
  card.addEventListener('click', (ev) => clickCard(side, p.seq, ev.shiftKey));
  return card;
}

function renderColumn(side) {
  const box = $('scroll-' + side);
  const top = box.scrollTop;
  const frag = document.createDocumentFragment();
  for (const p of st.paras[side]) frag.appendChild(renderCard(side, p));
  box.replaceChildren(frag);
  st.ignoreScroll[side] = performance.now() + 100;
  box.scrollTop = top;
}

function renderProgress() {
  const counts = {};
  for (const e of st.edges) counts[e.label] = (counts[e.label] || 0) + 1;
  const parts = Object.keys(counts).sort().map((k) => `${k} ${counts[k]}`);
  const box = $('progress');
  box.replaceChildren();
  box.appendChild(el('span', '', `unlinked old: ${unlinked('old').length}`));
  box.appendChild(el('span', '', `unlinked new: ${unlinked('new').length}`));
  box.appendChild(el('span', '', `edges: ${st.edges.length}${parts.length ? ' (' + parts.join(', ') + ')' : ''}`));
  if (st.complete) box.appendChild(el('span', '', 'Item finished'));
}

function render() {
  if (!st.cur) return;
  renderColumn('old');
  renderColumn('new');
  renderProgress();
  const e = st.selEdge;
  const oneToOne = !!e && e.old.length === 1 && e.new.length === 1;
  $('moved-box').disabled = !oneToOne;
  $('moved-box').checked = oneToOne && e.moved;
  $('unlink-btn').disabled = !e;
  $('link-btn').disabled = st.sel.old.length === 0 || st.sel.new.length === 0;
}

function jumpTo(side, seq) {
  const box = $('scroll-' + side);
  const card = box.querySelector(`.card[data-seq="${seq}"]`);
  if (!card) return;
  st.ignoreScroll.old = st.ignoreScroll.new = performance.now() + 250;
  box.scrollTop = card.offsetTop - box.clientHeight / 3;
}

// ----------------------------------------------------------------------------- saving

function changed() {
  st.complete = false;
  st.diffCache.clear();
  render();
  scheduleSave();
}

function scheduleSave() {
  if (st.blocked) {
    message('Saving is off: the saved file does not match the database.', 'bad');
    return;
  }
  $('save-state').textContent = 'unsaved...';
  clearTimeout(st.saveTimer);
  st.saveTimer = setTimeout(() => save(false), 800);
}

function payload(complete) {
  return {
    edges: st.edges.map((e) => ({ old: e.old, new: e.new, moved: e.moved })),
    complete,
    seconds_spent: st.seconds,
  };
}

async function save(complete) {
  if (!st.cur || st.blocked) return false;
  if (st.saving) {
    st.again = true;
    return false;
  }
  clearTimeout(st.saveTimer);
  st.saving = true;
  $('save-state').textContent = 'saving...';
  const { old, new: neu, item } = st.cur;
  const res = await api('PUT', `/api/pair/${old}/${neu}/${item}`, payload(complete));
  st.saving = false;
  if (!res.ok) {
    const problems = res.data && res.data.problems ? res.data.problems : [`HTTP ${res.status}`];
    $('save-state').textContent = complete ? 'not finished' : 'NOT saved';
    message((complete ? 'Cannot finish this Item:\n' : 'Save failed:\n') + problems.join('\n'), 'bad');
    return false;
  }
  st.savedSeconds = st.seconds;
  const labels = new Map(res.data.edges.map((e) => [e.old.join(',') + '|' + e.new.join(','), e]));
  for (const e of st.edges) {
    const saved = labels.get(e.old.join(',') + '|' + e.new.join(','));
    if (saved) {
      e.label = saved.label;
      e.prefilled = saved.prefilled;
    }
  }
  st.complete = res.data.complete;
  $('save-state').textContent = 'saved ' + res.data.labelled_at.slice(11, 19) + (st.complete ? ' (finished)' : '');
  renderProgress();
  if (complete) message('Item finished and saved.', 'good');
  if (st.again) {
    st.again = false;
    scheduleSave();
  }
  return true;
}

async function flush() {
  if (st.saveTimer) {
    clearTimeout(st.saveTimer);
    st.saveTimer = null;
    if (!st.blocked) await save(false);
  }
}

// ------------------------------------------------------------------------- loading

function pairValue(pair, item) {
  return `${pair.old_accession}|${pair.new_accession}|${item}`;
}

async function loadPairs(keep) {
  const res = await api('GET', '/api/pairs');
  if (!res.ok) {
    message((res.data && res.data.detail) || 'Could not load the pair list.', 'bad');
    return;
  }
  st.pairs = res.data.pairs;
  const select = $('pair-select');
  select.replaceChildren();
  for (const pair of st.pairs) {
    if (pair.closed) continue;
    for (const item of res.data.items) {
      const info = pair.items.find((i) => i.item === item) || { status: 'none' };
      const split = pair.split ? ` [${pair.split}]` : '';
      const mark = { none: '', in_progress: ' ...', complete: ' (done)', invalid: ' (!)' }[info.status];
      const opt = el('option', '', `${pair.ticker || pair.cik} FY${pair.fiscal_year} Item ${item}${split}${mark}`);
      opt.value = pairValue(pair, item);
      select.appendChild(opt);
    }
  }
  if (keep) select.value = keep;
}

async function loadItem(value) {
  const [old, neu, item] = value.split('|');
  const res = await api('GET', `/api/pair/${old}/${neu}/${item}`);
  if (!res.ok) {
    message((res.data && res.data.detail) || `Could not load (HTTP ${res.status}).`, 'bad');
    return;
  }
  const d = res.data;
  st.cur = { old, new: neu, item };
  st.paras = { old: d.old, new: d.new };
  st.bySeq = { old: new Map(d.old.map((p) => [p.seq, p])), new: new Map(d.new.map((p) => [p.seq, p])) };
  st.edges = [];
  st.nextId = 1;
  for (const e of d.edges) {
    if (e.old.every((s) => st.bySeq.old.has(s)) && e.new.every((s) => st.bySeq.new.has(s))) {
      const edge = addEdge(e.old, e.new, e.moved);
      edge.prefilled = e.prefilled;
    }
  }
  st.sel = { old: [], new: [] };
  st.selEdge = null;
  st.cursor = { old: null, new: null };
  st.complete = d.complete;
  st.seconds = d.seconds_spent;
  st.savedSeconds = d.seconds_spent;
  st.diffCache.clear();
  st.blocked = d.problems.length > 0;
  reindex();
  $('title').textContent = `${d.ticker || ''} FY${d.fiscal_year} - Item ${d.item}`;
  $('old-name').textContent = old;
  $('new-name').textContent = neu;
  $('save-state').textContent = d.source === 'gold' ? 'loaded saved file' : 'pre-filled (nothing saved yet)';
  if (st.blocked) {
    message('This file does not match the database; saving is off.\n' + d.problems.slice(0, 8).join('\n'), 'bad');
  } else {
    message('');
  }
  render();
  location.hash = value;
}

// ------------------------------------------------------------------ search and scroll

function updateSearch(side) {
  const q = $('search-' + side).value.trim().toLowerCase();
  st.query[side] = q;
  st.hits[side] = q ? st.paras[side].filter((p) => p.text.toLowerCase().includes(q)).map((p) => p.seq) : [];
  st.hitIdx[side] = -1;
  render();
}

function nextHit(side) {
  const hits = st.hits[side];
  if (!hits.length) {
    message(st.query[side] ? 'No match.' : '');
    return;
  }
  st.hitIdx[side] = (st.hitIdx[side] + 1) % hits.length;
  message(`${side}: match ${st.hitIdx[side] + 1} of ${hits.length}`);
  jumpTo(side, hits[st.hitIdx[side]]);
}

function syncScroll(from) {
  if (!$('sync-scroll').checked) return;
  if (performance.now() < st.ignoreScroll[from]) return;
  const a = $('scroll-' + from);
  const b = $('scroll-' + other(from));
  const range = a.scrollHeight - a.clientHeight;
  const ratio = range > 0 ? a.scrollTop / range : 0;
  st.ignoreScroll[other(from)] = performance.now() + 100;
  b.scrollTop = ratio * (b.scrollHeight - b.clientHeight);
}

function moveCursor(step) {
  const side = st.focus;
  const list = st.paras[side];
  const free = list.filter((p) => !st.edgeOf[side].has(p.seq));
  if (!free.length) {
    message(`No unlinked ${side} paragraphs.`);
    return;
  }
  const from = st.cursor[side] === null ? (step > 0 ? -1 : Infinity) : st.cursor[side];
  let pick = null;
  if (step > 0) pick = free.find((p) => p.seq > from) || null;
  else pick = free.slice().reverse().find((p) => p.seq < from) || null;
  if (!pick) {
    message(`No more unlinked ${side} paragraphs in that direction.`);
    return;
  }
  st.cursor[side] = pick.seq;
  st.selEdge = null;
  st.sel[side] = [pick.seq];
  render();
  jumpTo(side, pick.seq);
}

// ------------------------------------------------------------------------------ events

function touch() {
  st.lastInput = performance.now();
}

function setup() {
  for (const ev of ['keydown', 'mousedown', 'wheel', 'input']) document.addEventListener(ev, touch, true);
  for (const side of SIDES) {
    $('scroll-' + side).addEventListener('scroll', () => { touch(); syncScroll(side); });
    $('scroll-' + side).addEventListener('focus', () => { st.focus = side; });
    const box = $('search-' + side);
    let timer = null;
    box.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => updateSearch(side), 150);
    });
    box.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        if (st.query[side] !== box.value.trim().toLowerCase()) updateSearch(side);
        nextHit(side);
      }
    });
  }
  $('pair-select').addEventListener('change', async (ev) => {
    await flush();
    loadItem(ev.target.value);
  });
  $('show-unchanged').addEventListener('change', render);
  $('link-btn').addEventListener('click', linkSelection);
  $('unlink-btn').addEventListener('click', () => { if (st.selEdge) unlinkEdge(st.selEdge); });
  $('moved-box').addEventListener('change', toggleMoved);
  $('rest-added-btn').addEventListener('click', () => markRest('new'));
  $('rest-deleted-btn').addEventListener('click', () => markRest('old'));
  $('finish-btn').addEventListener('click', async () => {
    await flush(); // a pending autosave goes first, so a refused finish loses no edit
    if (st.saving) return;
    const ok = await save(true);
    if (ok) await loadPairs($('pair-select').value);
  });

  document.addEventListener('keydown', (ev) => {
    const tag = (ev.target.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || ev.metaKey || ev.ctrlKey) return;
    if (ev.key === 'j') moveCursor(1);
    else if (ev.key === 'k') moveCursor(-1);
    else if (ev.key === 'u') { $('show-unchanged').checked = !$('show-unchanged').checked; render(); }
    else if (ev.key === 'm') toggleMoved();
    else if (ev.key === 'Enter') linkSelection();
    else if (ev.key === 'Escape') { st.sel = { old: [], new: [] }; st.selEdge = null; render(); }
    else if ((ev.key === 'Delete' || ev.key === 'Backspace') && st.selEdge) {
      ev.preventDefault();
      unlinkEdge(st.selEdge);
    } else return;
  });

  setInterval(() => {
    if (!st.cur || document.visibilityState !== 'visible') return;
    if (performance.now() - st.lastInput < IDLE_MS) st.seconds += 1;
    $('timer').textContent = fmtTime(st.seconds);
  }, 1000);
  // Time spent is saved at least every 30 s while the author is active.
  setInterval(() => {
    if (st.cur && !st.blocked && st.seconds !== st.savedSeconds && !st.saving && !st.saveTimer) {
      save(st.complete);
    }
  }, 30000);
  window.addEventListener('beforeunload', (ev) => {
    if (st.saveTimer || st.saving) {
      ev.preventDefault();
      ev.returnValue = '';
    }
  });
}

async function main() {
  setup();
  await loadPairs(location.hash ? decodeURIComponent(location.hash.slice(1)) : null);
  const select = $('pair-select');
  if (select.value) await loadItem(select.value);
  else message('No pairs to label. Create eval/alignment/sample.toml and assign the split first.');
}

main();
