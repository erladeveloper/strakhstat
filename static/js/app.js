/* СтрахСтат РК — интерфейс (без сборки, Chart.js из CDN). */
'use strict';

// ------------------------------------------------------------------ константы
const PALETTE = ['#2AA65C', '#1565A0', '#D9A21B', '#7A4FB5', '#D9534F', '#14A3A3', '#B5651D', '#C2408C'];
const OTHER_COLOR = '#B8C0CC';
const TAB_ORDER = ['companies', 'premiums', 'payouts', 'market', 'prudential', 'sources'];
const ROW_TABS = new Set(['companies', 'premiums', 'payouts', 'prudential']);
const CUMULATIVE = new Set(['companies', 'premiums', 'payouts']);
const ADDITIVE = new Set(['companies', 'premiums', 'payouts']);
const SEG_SHORT = { 'Все СО': 'Все СО', 'Общее страхование': 'Общее', 'Страхование жизни': 'Жизнь' };
const UNITS = {
  th: { div: 1, label: 'тыс. ₸', d: 0 },
  mn: { div: 1e3, label: 'млн ₸', d: 1 },
  bn: { div: 1e6, label: 'млрд ₸', d: 1 },
};
const MAX_DYN_SERIES = 6;

// ------------------------------------------------------------------ состояние
const S = {
  meta: null,
  tab: 'companies',
  filters: {},
  opt: { l1: [], l2: [], indicators: [] },
  tableMode: 'pivot',
  detail: { page: 1, size: 50, sort: 'date', order: 'desc' },
  tableSort: { col: null, dir: -1 },
  ratingKey: 'assets',
  units: 'bn',
  charts: {},
  token: 0,
  colors: new Map(),
  poll: null,
};

const defaultFilters = () => ({
  segment: 'Все СО', date: '', from: '', to: '', companies: [], indicator: '', l1: '', l2: '', q: '', totals: false,
});
const F = () => (S.filters[S.tab] ||= defaultFilters());
const DS = () => S.meta.datasets[S.tab];

// ------------------------------------------------------------------ утилиты
const $ = (s, root = document) => root.querySelector(s);
function h(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k === 'html') e.innerHTML = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v);
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) e.append(c.nodeType ? c : String(c));
  return e;
}
const nfCache = {};
const nf = (d) => (nfCache[d] ||= new Intl.NumberFormat('ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d }));
const minus = (s) => s.replace(/^-/, '−');
const fmtDate = (iso) => (iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}` : '—');
const fmtDateTime = (iso) => (iso ? `${fmtDate(iso.slice(0, 10))} ${iso.slice(11, 16)}` : '—');
const pct = (v, d = 1) => (v == null || !isFinite(v) ? '—' : minus(nf(d).format(v * 100)) + '%');

function isMoney(ind, ds = S.tab) {
  if (ADDITIVE.has(ds)) return true;
  const s = (ind || '').toLowerCase();
  if (/%|коэф|норматив|колич|числ|доля|отношени|уровень|выполн|^н[дм]|ндва/.test(s)) return false;
  if (ds === 'market') return true; // обзор рынка — суммы в тыс. ₸, кроме явных коэффициентов и количеств
  return /актив|капитал|резерв|прем|выплат|прибыл|доход|расход|обязательств|сумм|убыт|инвест/.test(s);
}
function fmtVal(v, ind, ds = S.tab, unit = false) {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  if (isMoney(ind, ds)) {
    const u = UNITS[S.units];
    const s = minus(nf(u.d).format(v / u.div));
    return unit ? `${s} ${u.label}` : s;
  }
  const d = Number.isInteger(v) ? 0 : Math.abs(v) < 10 ? 3 : 2;
  return minus(nf(d).format(v));
}
function periodLabel(iso, ds = S.tab) {
  if (!iso) return '';
  if (!CUMULATIVE.has(ds)) return fmtDate(iso);
  const y = +iso.slice(0, 4), m = +iso.slice(5, 7);
  if (m === 1) return `${y - 1} год`;
  const n = m - 1;
  const lbl = { 3: 'I кв.', 6: 'I пол.', 9: '9 мес.' }[n] || `${n} мес.`;
  return `${lbl} ${y}`;
}
function colorFor(company) {
  if (!S.colors.has(company)) {
    const i = S.meta ? S.meta.all_companies.indexOf(company) : -1;
    S.colors.set(company, PALETTE[(i >= 0 ? i : S.colors.size) % PALETTE.length]);
  }
  return S.colors.get(company);
}
function toast(msg, ms = 3500) {
  const t = $('#toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), ms);
}
function qs(o) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o)) {
    if (v === undefined || v === null || v === '' || v === false) continue;
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x));
    else p.set(k, v === true ? '1' : v);
  }
  return p;
}
async function api(path, params, init) {
  const url = params ? `${path}?${qs(params)}` : path;
  const r = await fetch(url, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).error || msg; } catch (e) { /* не JSON */ }
    throw new Error(msg);
  }
  return r.json();
}
/** Общие параметры фильтров для запросов к API. */
function P({ date = true, range = false, companies = true, levels = true, indicator = true, q = true, segment = true, dataset = S.tab, totals = false } = {}) {
  const f = F();
  const o = { dataset };
  if (segment && f.segment) o.segment = f.segment;
  if (date && f.date) o.date = f.date;
  if (range) { o.date_from = f.from; o.date_to = f.to; }
  if (companies && f.companies.length) o.company = f.companies;
  if (levels) { o.l1 = f.l1; o.l2 = f.l2; }
  if (indicator && f.indicator) o.indicator = f.indicator;
  if (q) o.q = f.q;
  if (totals) o.totals = '1';
  return o;
}

// ------------------------------------------------------------------ Chart.js
const valueLabels = {
  id: 'valueLabels',
  afterDatasetsDraw(chart, _args, opts) {
    if (!opts || !opts.formatter) return;
    const { ctx } = chart;
    ctx.save();
    ctx.font = '500 11px "Noto Sans", sans-serif';
    ctx.fillStyle = '#071222';
    ctx.textBaseline = 'middle';
    const meta = chart.getDatasetMeta(0);
    const horizontal = chart.options.indexAxis === 'y';
    meta.data.forEach((bar, i) => {
      const v = chart.data.datasets[0].data[i];
      if (v == null) return;
      const text = opts.formatter(v, i);
      if (horizontal) {
        ctx.textAlign = v < 0 ? 'right' : 'left';
        ctx.fillText(text, bar.x + (v < 0 ? -6 : 6), bar.y);
      } else {
        ctx.textAlign = 'center';
        ctx.fillText(text, bar.x, bar.y - 9);
      }
    });
    ctx.restore();
  },
};
function setupChartDefaults() {
  if (!window.Chart) return;
  Chart.register(valueLabels);
  Chart.defaults.font.family = '"Noto Sans", system-ui, sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = '#566681';
  Chart.defaults.borderColor = '#E5E7EB';
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
  Chart.defaults.plugins.legend.labels.boxWidth = 8;
  Chart.defaults.plugins.tooltip.backgroundColor = '#071222';
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.cornerRadius = 10;
  Chart.defaults.maintainAspectRatio = false;
}
function drawChart(name, canvasId, config, emptyMsg) {
  const canvas = document.getElementById(canvasId);
  const card = canvas.closest('.chart-card');
  const empty = card.querySelector('.chart-empty');
  if (S.charts[name]) { S.charts[name].destroy(); delete S.charts[name]; }
  if (emptyMsg) {
    empty.textContent = emptyMsg;
    empty.hidden = false;
    return;
  }
  empty.hidden = true;
  if (!window.Chart) {
    empty.textContent = 'Библиотека графиков не загрузилась (нет доступа к cdnjs.cloudflare.com). Данные доступны в таблице ниже.';
    empty.hidden = false;
    return;
  }
  S.charts[name] = new Chart(canvas, config);
}
const moneyAxis = (ind) => ({ ticks: { callback: (v) => fmtVal(v, ind) } });

// ------------------------------------------------------------------ шапка, вкладки
function renderHeader() {
  const m = S.meta;
  $('#mUpdated').textContent = m.last_update ? fmtDateTime(m.last_update) : 'нет данных';
  $('#mLastDate').textContent = fmtDate(m.last_date);
  $('#mNextPub').textContent = m.next_pub || '—';
  $('#srcLink').href = m.source_page;
  const banner = $('#banner');
  if (m.demo) {
    banner.className = 'banner';
    banner.innerHTML = '<b>Демо-режим.</b> Показаны сгенерированные данные по вымышленным компаниям — для знакомства с интерфейсом. Нажмите «Обновить данные», чтобы загрузить официальную статистику НБРК.';
    banner.hidden = false;
  } else if (!banner.dataset.sticky) {
    banner.hidden = true;
  }
}
function renderTabs() {
  const nav = $('#tabs');
  nav.innerHTML = '';
  for (const key of TAB_ORDER) {
    const label = key === 'sources' ? 'Источники' : S.meta.datasets[key].short;
    nav.append(h('button', {
      class: 'tab', role: 'tab', 'aria-selected': String(S.tab === key), type: 'button',
      onclick: () => { if (S.tab !== key) { S.tab = key; S.tableSort = { col: null, dir: -1 }; S.detail.page = 1; renderAll(); } },
    }, label));
  }
  const active = nav.querySelector('[aria-selected="true"]');
  if (active) nav.scrollLeft = Math.max(0, active.offsetLeft - 16);
}

// ------------------------------------------------------------------ фильтры
async function loadOptions() {
  const f = F();
  S.opt = await api('/api/options', { dataset: S.tab, segment: f.segment, l1: f.l1, l2: f.l2 });
}
function ensureDefaults() {
  const f = F();
  const ds = DS();
  if (!ds.segments.includes(f.segment)) f.segment = ds.segments[0] || 'Все СО';
  const dates = ds.dates;
  if (!dates.length) return;
  if (!dates.includes(f.date)) f.date = dates[dates.length - 1];
  if (!f.to || !dates.includes(f.to)) f.to = dates[dates.length - 1];
  if (!f.from || !dates.includes(f.from) || f.from > f.to) {
    const d = new Date(f.to);
    d.setFullYear(d.getFullYear() - 3);
    const lim = d.toISOString().slice(0, 10);
    f.from = dates.find((x) => x > lim) || dates[0];
  }
  f.companies = f.companies.filter((c) => ds.companies.includes(c));
}
function defaultIndicator() {
  const inds = S.opt.indicators;
  const num = inds.filter((i) => i.numeric);
  const find = (re) => num.find((i) => re.test(i.name));
  let pick;
  if (S.tab === 'companies') pick = find(/^активы/i);
  else if (S.tab === 'premiums' || S.tab === 'payouts') pick = num.find((i) => i.is_aux && /^всего/i.test(i.name)) || find(/всего|итого/i);
  else if (S.tab === 'market') pick = find(/^активы/i);
  else if (S.tab === 'prudential') pick = find(/нмп|маржа/i);
  return (pick || num[0] || inds[0] || {}).name || '';
}
function fgroup(label, control, cls = '') {
  const id = control.id || (control.id = 'f_' + Math.random().toString(36).slice(2, 8));
  return h('div', { class: 'fgroup ' + cls }, h('label', { for: id }, label), control);
}
function selectEl(values, current, onchange, { all = null, labels = null } = {}) {
  const s = h('select', { class: 'field', onchange: (e) => onchange(e.target.value) });
  if (all !== null) s.append(h('option', { value: '' }, all));
  values.forEach((v, i) => s.append(h('option', { value: v, selected: v === current }, labels ? labels[i] : v)));
  if (!values.includes(current) && all === null && values.length) s.value = values[0];
  return s;
}
function segControl(values, current, onchange, labels) {
  const g = h('div', { class: 'seg', role: 'group' });
  values.forEach((v, i) => g.append(h('button', {
    type: 'button', 'aria-pressed': String(v === current), onclick: () => onchange(v),
  }, labels ? labels[i] : v)));
  return g;
}
function companyPicker() {
  const f = F();
  const all = DS().companies;
  const wrap = h('div', { class: 'ms' });
  const btn = h('button', { type: 'button', class: 'field ms-btn', 'aria-haspopup': 'listbox', 'aria-expanded': 'false', id: 'fCompanies' },
    f.companies.length === 0 ? 'Все компании' : f.companies.length === 1 ? f.companies[0] : `Выбрано: ${f.companies.length}`);
  const panel = h('div', { class: 'ms-panel', hidden: true });
  const search = h('input', { class: 'field', type: 'search', placeholder: 'Поиск компании…', 'aria-label': 'Поиск компании' });
  const list = h('div', { class: 'ms-list', role: 'listbox', 'aria-multiselectable': 'true' });
  const sel = new Set(f.companies);
  const drawList = () => {
    list.innerHTML = '';
    const q = search.value.trim().toLowerCase();
    all.filter((c) => !q || c.toLowerCase().includes(q)).forEach((c) => {
      const cb = h('input', { type: 'checkbox', checked: sel.has(c), onchange: (e) => { e.target.checked ? sel.add(c) : sel.delete(c); } });
      list.append(h('label', { class: 'ms-item' }, cb, h('span', { class: 'ms-dot', style: { background: colorFor(c) } }), c));
    });
  };
  const apply = () => { f.companies = all.filter((c) => sel.has(c)); close(); onFilterChange(); };
  const foot = h('div', { class: 'ms-foot' },
    h('button', { type: 'button', class: 'btn-link', onclick: () => { sel.clear(); drawList(); } }, 'Очистить'),
    h('button', { type: 'button', class: 'btn btn-primary', style: { minHeight: '38px' }, onclick: apply }, 'Применить'));
  search.addEventListener('input', drawList);
  panel.append(search, list, foot);
  const close = () => { panel.hidden = true; btn.setAttribute('aria-expanded', 'false'); document.removeEventListener('mousedown', outside); };
  const outside = (e) => { if (!wrap.contains(e.target)) close(); };
  btn.addEventListener('click', () => {
    if (!panel.hidden) return close();
    sel.clear(); F().companies.forEach((c) => sel.add(c));
    drawList(); panel.hidden = false; btn.setAttribute('aria-expanded', 'true'); search.focus();
    document.addEventListener('mousedown', outside);
  });
  panel.addEventListener('keydown', (e) => { if (e.key === 'Escape') { close(); btn.focus(); } });
  wrap.append(btn, panel);
  return wrap;
}
function renderFilters() {
  const f = F();
  const ds = DS();
  const grid = $('#filtersGrid');
  grid.innerHTML = '';
  const segs = S.meta.segments.filter((s) => ds.segments.includes(s));
  if (segs.length > 1 || S.tab !== 'market') {
    grid.append(h('div', { class: 'fgroup wide' }, h('span', { class: 'flabel' }, 'Сегмент'),
      segControl(segs, f.segment, (v) => { f.segment = v; f.l1 = f.l2 = ''; f.indicator = ''; onFilterChange(true); }, segs.map((s) => SEG_SHORT[s] || s))));
  }
  const dates = [...ds.dates].reverse();
  grid.append(fgroup('Отчётная дата (срез)', selectEl(dates, f.date, (v) => { f.date = v; onFilterChange(); },
    { labels: dates.map((d) => `${fmtDate(d)}${CUMULATIVE.has(S.tab) ? ' · ' + periodLabel(d) : ''}`) })));
  const asc = ds.dates;
  const from = selectEl(asc, f.from, (v) => { f.from = v; onFilterChange(); }, { labels: asc.map(fmtDate) });
  const to = selectEl(asc, f.to, (v) => { f.to = v; onFilterChange(); }, { labels: asc.map(fmtDate) });
  from.setAttribute('aria-label', 'Период с');
  to.setAttribute('aria-label', 'Период по');
  grid.append(h('div', { class: 'fgroup wide' }, h('span', { class: 'flabel' }, 'Период динамики: с — по'), h('div', { class: 'period' }, from, to)));
  if (S.tab !== 'market') grid.append(h('div', { class: 'fgroup' }, h('label', { for: 'fCompanies' }, 'Страховые компании'), companyPicker()));

  if (S.tab === 'premiums' || S.tab === 'payouts') {
    grid.append(fgroup('Отрасль', selectEl(S.opt.l1, f.l1, (v) => { f.l1 = v; f.l2 = ''; f.indicator = ''; onFilterChange(true); }, { all: 'Все отрасли' })));
    grid.append(fgroup('Вид страхования', selectEl(S.opt.l2, f.l2, (v) => { f.l2 = v; f.indicator = ''; onFilterChange(true); }, { all: 'Все виды' })));
  } else if (S.tab === 'market') {
    grid.append(fgroup('Раздел', selectEl(S.opt.l1, f.l1, (v) => { f.l1 = v; f.l2 = ''; f.indicator = ''; onFilterChange(true); }, { all: 'Все разделы' })));
    if (S.opt.l2.length) grid.append(fgroup('Подраздел', selectEl(S.opt.l2, f.l2, (v) => { f.l2 = v; f.indicator = ''; onFilterChange(true); }, { all: 'Все подразделы' })));
  } else if (S.tab === 'prudential' && S.opt.l1.length) {
    grid.append(fgroup('Группа нормативов', selectEl(S.opt.l1, f.l1, (v) => { f.l1 = v; f.indicator = ''; onFilterChange(true); }, { all: 'Все группы' })));
  }
  const inds = S.opt.indicators.filter((i) => i.numeric);
  const indLabel = S.tab === 'premiums' || S.tab === 'payouts' ? 'Класс страхования / показатель' : 'Показатель';
  grid.append(fgroup(indLabel, selectEl(inds.map((i) => i.name), f.indicator, (v) => { f.indicator = v; onFilterChange(); },
    { labels: inds.map((i) => (S.tab === 'market' && i.code ? `${i.code}. ` : '') + i.name) }), 'wide'));
  const q = h('input', { class: 'field', type: 'search', value: f.q, placeholder: 'Компания, класс, показатель…' });
  let t;
  q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => { f.q = q.value.trim(); onFilterChange(); }, 400); });
  grid.append(fgroup('Поиск по тексту', q));
  if (S.tab !== 'market') {
    grid.append(h('div', { class: 'fgroup' }, h('span', { class: 'flabel' }, 'Итоговые строки'),
      h('label', { class: 'toggle' }, h('input', { type: 'checkbox', checked: f.totals, onchange: (e) => { f.totals = e.target.checked; onFilterChange(); } }),
        'показывать «Итого по СО» в таблице')));
  }
}
function renderChips() {
  const f = F();
  const box = $('#chips');
  box.innerHTML = '';
  const chip = (label, onRemove) => box.append(h('span', { class: 'chip' }, label,
    h('button', { type: 'button', 'aria-label': `Убрать фильтр: ${label}`, onclick: onRemove }, '×')));
  if (f.segment && f.segment !== 'Все СО') chip(`Сегмент: ${SEG_SHORT[f.segment]}`, () => { f.segment = 'Все СО'; f.l1 = f.l2 = f.indicator = ''; onFilterChange(true); });
  chip(`Дата: ${fmtDate(f.date)}`, () => { f.date = ''; onFilterChange(); });
  f.companies.forEach((c) => chip(c, () => { f.companies = f.companies.filter((x) => x !== c); onFilterChange(); }));
  if (f.l1) chip(f.l1, () => { f.l1 = f.l2 = ''; f.indicator = ''; onFilterChange(true); });
  if (f.l2) chip(f.l2, () => { f.l2 = ''; f.indicator = ''; onFilterChange(true); });
  if (f.indicator) chip(`Показатель: ${f.indicator}`, () => { f.indicator = ''; onFilterChange(); });
  if (f.q) chip(`Поиск: «${f.q}»`, () => { f.q = ''; onFilterChange(); });
  if (f.totals) chip('С итоговыми строками', () => { f.totals = false; onFilterChange(); });
  box.append(h('button', { type: 'button', class: 'btn-link', onclick: () => { S.filters[S.tab] = defaultFilters(); onFilterChange(true); } }, 'Сбросить'));
}
async function onFilterChange(reloadOptions = false) {
  S.detail.page = 1;
  if (reloadOptions) await loadOptions();
  const f = F();
  if (!f.indicator || !S.opt.indicators.some((i) => i.name === f.indicator)) f.indicator = defaultIndicator();
  ensureDefaults();
  renderFilters();
  renderChips();
  writeHash();
  refreshData();
}

// ------------------------------------------------------------------ данные и дашборды
function refreshData() {
  const token = ++S.token;
  loadDashboard(token).catch((e) => { console.error(e); toast('Ошибка загрузки графиков: ' + e.message); });
  loadTable(token).catch((e) => { console.error(e); $('#tableWrap').innerHTML = ''; $('#tableWrap').append(h('p', { class: 'muted', style: { padding: '16px' } }, 'Ошибка: ' + e.message)); });
}
const stale = (token) => token !== S.token;

function kpi(label, value, sub, extra) {
  return h('div', { class: 'kpi' }, h('div', { class: 'k-label' }, label), h('div', { class: 'k-value', html: value }), sub ? h('div', { class: 'k-sub', html: sub }) : null, extra || null);
}
function unitSmall(ind) { return isMoney(ind) ? ` <small>${UNITS[S.units].label}</small>` : ''; }
function esc(s) { return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

/** Имя столбца «Всего» для раздела премий/выплат. */
async function totalIndicator(dataset, segment, date) {
  const r = await api('/api/aggregate', { dataset, segment, date, by: 'indicator', limit: 500 });
  const row = r.rows.find((x) => /^всего/i.test(x.key)) || r.rows.find((x) => /итого/i.test(x.key));
  return row ? row.key : null;
}
async function lossByCompany(segment, date) {
  // уровень выплат = выплаты / премии (FR-10, FR-14)
  let premRows, payRows;
  if (S.tab === 'companies') {
    const inds = S.opt.indicators.map((i) => i.name);
    const pi = inds.find((n) => /^страховые премии$/i.test(n)) || inds.find((n) => /премии/i.test(n) && !/чист|принят/i.test(n));
    const yi = inds.find((n) => /^страховые выплаты$/i.test(n)) || inds.find((n) => /выплат/i.test(n) && !/чист/i.test(n));
    if (!pi || !yi) return null;
    [premRows, payRows] = await Promise.all([
      api('/api/aggregate', { dataset: 'companies', segment, date, by: 'company', indicator: pi, order: 'value', limit: 200 }),
      api('/api/aggregate', { dataset: 'companies', segment, date, by: 'company', indicator: yi, limit: 200 }),
    ]);
  } else {
    const [pi, yi] = await Promise.all([totalIndicator('premiums', segment, date), totalIndicator('payouts', segment, date)]);
    if (!pi || !yi) return null;
    [premRows, payRows] = await Promise.all([
      api('/api/aggregate', { dataset: 'premiums', segment, date, by: 'company', indicator: pi, order: 'value', limit: 200 }),
      api('/api/aggregate', { dataset: 'payouts', segment, date, by: 'company', indicator: yi, limit: 200 }),
    ]);
  }
  const pay = new Map(payRows.rows.map((r) => [r.key, r.value || 0]));
  const prem = premRows.rows.filter((r) => r.value > 0);
  const totP = prem.reduce((a, r) => a + r.value, 0);
  const totY = prem.reduce((a, r) => a + (pay.get(r.key) || 0), 0);
  return { rows: prem.map((r) => ({ company: r.key, prem: r.value, pay: pay.get(r.key) || 0, ratio: (pay.get(r.key) || 0) / r.value })), avg: totP ? totY / totP : null };
}

async function loadDashboard(token) {
  const f = F();
  const ind = f.indicator;
  $('#cardMatrix').hidden = S.tab !== 'prudential';
  $('#cardLoss').hidden = !['companies', 'premiums', 'payouts'].includes(S.tab);
  $('#cardStruct').hidden = S.tab === 'prudential';
  $('#cardStruct').classList.remove('wide');
  $('#ratingSwitch').innerHTML = '';
  if (S.tab === 'market') return loadMarketDashboard(token);

  // --- рейтинг и KPI по выбранному показателю на дату (без фильтра компаний — для долей рынка)
  let ratingInd = ind;
  if (S.tab === 'companies') {
    const names = S.opt.indicators.map((i) => i.name);
    const map = {
      assets: names.find((n) => /^активы/i.test(n)),
      prem: names.find((n) => /^страховые премии$/i.test(n)) || names.find((n) => /премии/i.test(n)),
      pay: names.find((n) => /^страховые выплаты$/i.test(n)) || names.find((n) => /выплат/i.test(n)),
    };
    const keys = Object.keys(map).filter((k) => map[k]);
    if (keys.length) {
      if (!map[S.ratingKey]) S.ratingKey = keys[0];
      ratingInd = map[S.ratingKey];
      const sw = $('#ratingSwitch');
      sw.className = 'seg seg-sm';
      sw.replaceWith(Object.assign(segControl(keys, S.ratingKey, (k) => { S.ratingKey = k; refreshData(); }, keys.map((k) => ({ assets: 'Активы', prem: 'Премии', pay: 'Выплаты' }[k]))), { id: 'ratingSwitch', className: 'seg seg-sm' }));
    }
  }
  const base = P({ companies: false, indicator: false });
  const [agg, ratingAgg, dyn, struct, loss, prevAgg] = await Promise.all([
    api('/api/aggregate', { ...base, indicator: ind, by: 'company', order: 'value', limit: 500 }),
    ratingInd !== ind ? api('/api/aggregate', { ...base, indicator: ratingInd, by: 'company', order: 'value', limit: 500 }) : null,
    loadDynamics(ind),
    S.tab === 'prudential' ? null : loadStructure(ind),
    ['companies', 'premiums', 'payouts'].includes(S.tab) ? lossByCompany(f.segment, f.date) : null,
    sameDatePrevYear() ? api('/api/aggregate', { ...base, date: sameDatePrevYear(), indicator: ind, by: 'segment' }) : null,
  ]);
  if (stale(token)) return;

  const rows = agg.rows.filter((r) => r.value !== null);
  const total = rows.reduce((a, r) => a + r.value, 0);
  const leader = rows[0];
  const additive = ADDITIVE.has(S.tab) || isMoney(ind);
  const kpis = $('#kpis');
  kpis.innerHTML = '';
  const dateSub = `${esc(ind)} · ${CUMULATIVE.has(S.tab) ? periodLabel(f.date) : 'на ' + fmtDate(f.date)}`;
  if (additive) {
    kpis.append(kpi('Итого по рынку', fmtVal(total, ind) + unitSmall(ind), dateSub));
    kpis.append(kpi('Лидер рынка', leader ? pct(leader.value / total) : '—', leader ? esc(leader.key) : 'нет данных'));
  } else {
    const vals = rows.map((r) => r.value).sort((a, b) => a - b);
    const med = vals.length ? vals[Math.floor(vals.length / 2)] : null;
    kpis.append(kpi('Медиана по рынку', fmtVal(med, ind), dateSub));
    kpis.append(kpi('Максимум', leader ? fmtVal(leader.value, ind) : '—', leader ? esc(leader.key) : ''));
  }
  kpis.append(kpi('Число компаний', String(rows.filter((r) => r.value).length), `с ненулевым значением на ${fmtDate(f.date)}`));
  if (S.tab === 'premiums' || S.tab === 'payouts') {
    kpis.append(kpi('Уровень выплат', loss && loss.avg != null ? pct(loss.avg) : '—', 'выплаты / премии, по рынку'));
  } else if (S.tab === 'prudential') {
    kpis.append(h('div', { class: 'kpi', id: 'kpiCompliance' }, h('div', { class: 'k-label' }, 'Выполняют все нормативы'), h('div', { class: 'k-value' }, '…')));
  } else {
    const prev = prevAgg && prevAgg.rows[0] ? prevAgg.rows[0].value : null;
    const g = prev ? total / prev - 1 : null;
    kpis.append(kpi('Изменение за год', g == null ? '—' : `<span class="${g >= 0 ? 'up' : 'down'}">${g >= 0 ? '▲ +' : '▼ '}${pct(g).replace('−', '−')}</span>`,
      prev ? `к ${fmtDate(sameDatePrevYear())}: ${fmtVal(prev, ind, S.tab, true)}` : 'нет данных за прошлый год'));
  }

  // --- рейтинг
  const rr = (ratingAgg || agg).rows.filter((r) => r.value !== null);
  const rTotal = rr.reduce((a, r) => a + r.value, 0);
  const shown = (f.companies.length ? rr.filter((r) => f.companies.includes(r.key)) : rr).slice(0, 15);
  $('#tRating').textContent = `Рейтинг компаний: ${ratingInd}`;
  drawChart('rating', 'chRating', {
    type: 'bar',
    data: { labels: shown.map((r) => r.key), datasets: [{ data: shown.map((r) => r.value), backgroundColor: shown.map((r) => colorFor(r.key)), borderRadius: 6, maxBarThickness: 22 }] },
    options: {
      indexAxis: 'y',
      layout: { padding: { right: 80 } },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => `${fmtVal(c.raw, ratingInd, S.tab, true)}${additive ? ' · доля ' + pct(c.raw / rTotal) : ''}` } },
        valueLabels: { formatter: (v) => (additive && rTotal ? pct(v / rTotal) : fmtVal(v, ratingInd)) },
      },
      scales: { x: { ...moneyAxis(ratingInd), grid: { color: '#F1F2F6' } }, y: { grid: { display: false }, ticks: { callback(v) { const s = this.getLabelForValue(v); return s.length > 28 ? s.slice(0, 27) + '…' : s; } } } },
      onClick: (_e, els) => { if (els.length) toggleCompany(shown[els[0].index].key); },
      onHover: (e, els) => { e.native.target.style.cursor = els.length ? 'pointer' : 'default'; },
    },
  }, shown.length ? null : 'Нет данных по выбранному срезу. Попробуйте другую дату, сегмент или показатель.');

  renderDynamics(dyn, ind);
  if (struct) renderStructure(struct, ind);
  if (loss !== null || $('#cardLoss').hidden === false) renderLoss(loss);
  if (S.tab === 'prudential') await renderMatrix(token);
}
function sameDatePrevYear() {
  const d = F().date;
  if (!d) return null;
  const p = `${+d.slice(0, 4) - 1}${d.slice(4)}`;
  return DS().dates.includes(p) ? p : null;
}
function toggleCompany(c) {
  const f = F();
  f.companies = f.companies.includes(c) ? f.companies.filter((x) => x !== c) : [...f.companies, c];
  onFilterChange();
}

async function loadDynamics(ind) {
  const f = F();
  const sel = f.companies.slice(0, MAX_DYN_SERIES);
  const p = { ...P({ date: false, range: true, companies: false, indicator: false }), indicator: ind };
  if (sel.length) return { mode: 'companies', sel, data: await api('/api/aggregate', { ...p, company: sel, by: 'date', series: 'company', limit: 5000 }) };
  return { mode: 'market', data: await api('/api/aggregate', { ...p, by: 'date', limit: 5000 }) };
}
function renderDynamics(dyn, ind) {
  const f = F();
  const dates = [...new Set(dyn.data.rows.map((r) => r.key))].sort();
  const labels = dates.map((d) => (CUMULATIVE.has(S.tab) ? periodLabel(d) : fmtDate(d)));
  let datasets;
  if (dyn.mode === 'companies') {
    datasets = dyn.sel.map((c) => {
      const m = new Map(dyn.data.rows.filter((r) => r.series === c).map((r) => [r.key, r.value]));
      return { label: c, data: dates.map((d) => m.get(d) ?? null), borderColor: colorFor(c), backgroundColor: colorFor(c), tension: 0.25, pointRadius: 2.5, spanGaps: true };
    });
  } else {
    const additive = isMoney(ind);
    // для коэффициентов (нормативы) сумма бессмысленна — берём среднее по компаниям
    const m = new Map(dyn.data.rows.map((r) => [r.key, additive || !r.n ? r.value : r.value / r.n]));
    const label = additive ? 'Рынок в целом' : 'Среднее по компаниям';
    datasets = [{ label, data: dates.map((d) => m.get(d) ?? null), borderColor: PALETTE[0], backgroundColor: 'rgba(42,166,92,.12)', fill: true, tension: 0.25, pointRadius: 2.5 }];
  }
  const extra = f.companies.length > MAX_DYN_SERIES ? ` (первые ${MAX_DYN_SERIES} из ${f.companies.length})` : '';
  $('#tDyn').textContent = `Динамика: ${ind}${dyn.mode === 'market' ? (isMoney(ind) ? ' — рынок' : ' — среднее по рынку') : extra}`;
  drawChart('dyn', 'chDyn', {
    type: 'line',
    data: { labels, datasets },
    options: {
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: datasets.length >= 2, position: 'bottom' },
        tooltip: { callbacks: { title: (items) => `${labels[items[0].dataIndex]} (на ${fmtDate(dates[items[0].dataIndex])})`, label: (c) => `${c.dataset.label}: ${fmtVal(c.raw, ind, S.tab, true)}` } },
      },
      scales: { y: moneyAxis(ind), x: { grid: { display: false }, ticks: { maxRotation: 50, autoSkip: true } } },
    },
  }, dates.length ? null : 'Нет данных за выбранный период.');
}

async function loadStructure(ind) {
  const f = F();
  if (S.tab === 'premiums' || S.tab === 'payouts') {
    const p = P({ indicator: false });
    if (f.l2) return { by: 'indicator', title: `Структура: классы — ${f.l2}`, data: await api('/api/aggregate', { ...p, by: 'indicator', aux: '0', limit: 500 }) };
    const r = await api('/api/aggregate', { ...p, by: 'l2', aux: '0', limit: 500 });
    if (r.rows.length) return { by: 'l2', title: f.l1 ? `Структура: виды — ${f.l1}` : 'Структура по видам страхования', data: r };
    return { by: 'indicator', title: 'Структура по классам', data: await api('/api/aggregate', { ...p, by: 'indicator', aux: '0', limit: 500 }) };
  }
  return { by: 'company', title: `Доли компаний: ${ind}`, data: await api('/api/aggregate', { ...P({ companies: false, indicator: false }), indicator: ind, by: 'company', order: 'value', limit: 500 }) };
}
function renderStructure(st, ind) {
  const rows = st.data.rows.filter((r) => r.value > 0).sort((a, b) => b.value - a.value);
  const total = rows.reduce((a, r) => a + r.value, 0);
  let top = rows.slice(0, 7);
  const rest = rows.slice(7).reduce((a, r) => a + r.value, 0);
  if (rows.length === 8) top = rows;
  else if (rest > 0) top = [...top, { key: 'Прочие', value: rest }];
  const colors = top.map((r, i) => (r.key === 'Прочие' ? OTHER_COLOR : st.by === 'company' ? colorFor(r.key) : PALETTE[i % PALETTE.length]));
  $('#tStruct').textContent = st.title;
  drawChart('struct', 'chStruct', {
    type: 'doughnut',
    data: { labels: top.map((r) => r.key), datasets: [{ data: top.map((r) => r.value), backgroundColor: colors, borderColor: '#fff', borderWidth: 2 }] },
    options: {
      cutout: '58%',
      plugins: {
        legend: { position: window.innerWidth < 600 ? 'bottom' : 'right', labels: { generateLabels: (chart) => chart.data.labels.map((l, i) => ({ text: `${l.length > 34 ? l.slice(0, 33) + '…' : l} — ${pct(top[i].value / total)}`, fillStyle: colors[i], strokeStyle: colors[i], pointStyle: 'circle', index: i })) } },
        tooltip: { callbacks: { label: (c) => `${c.label}: ${fmtVal(c.raw, ind, S.tab, true)} (${pct(c.raw / total)})` } },
      },
      onClick: (_e, els) => { if (els.length && st.by === 'company' && top[els[0].index].key !== 'Прочие') toggleCompany(top[els[0].index].key); },
    },
  }, top.length ? null : 'Нет данных для структуры по выбранному срезу.');
}
function renderLoss(loss) {
  if (!loss || !loss.rows.length) return drawChart('loss', 'chLoss', null, 'Нет данных о премиях и выплатах на выбранную дату.');
  const f = F();
  let rows = loss.rows.sort((a, b) => b.prem - a.prem);
  if (f.companies.length) rows = rows.filter((r) => f.companies.includes(r.company));
  rows = rows.slice(0, 15);
  $('#tLoss').textContent = `Уровень выплат по компаниям (среднее по рынку ${pct(loss.avg)})`;
  drawChart('loss', 'chLoss', {
    data: {
      labels: rows.map((r) => r.company),
      datasets: [
        { type: 'bar', label: 'Уровень выплат', data: rows.map((r) => r.ratio * 100), backgroundColor: rows.map((r) => colorFor(r.company)), borderRadius: 6, maxBarThickness: 28, order: 2 },
        { type: 'line', label: 'Среднее по рынку', data: rows.map(() => loss.avg * 100), borderColor: '#071222', borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, order: 1 },
      ],
    },
    options: {
      plugins: {
        legend: { display: true, position: 'bottom' },
        tooltip: { callbacks: { label: (c) => (c.datasetIndex === 0 ? `${pct(c.raw / 100)} (выплаты ${fmtVal(rows[c.dataIndex].pay, 'выплаты', 'premiums', true)} / премии ${fmtVal(rows[c.dataIndex].prem, 'премии', 'premiums', true)})` : `Среднее: ${pct(c.raw / 100)}`) } },
      },
      scales: { y: { ticks: { callback: (v) => v + '%' }, beginAtZero: true }, x: { grid: { display: false }, ticks: { callback(v) { const s = this.getLabelForValue(v); return s.length > 14 ? s.slice(0, 13) + '…' : s; }, maxRotation: 60 } } },
      onClick: (_e, els) => { if (els.length) toggleCompany(rows[els[0].index].company); },
    },
  });
}

// --- пруденциальные нормативы: матрица «компания × норматив» (FR-15)
function compliance(t) {
  if (!t) return null;
  const s = String(t).toLowerCase();
  if (/не\s*выпол|нет|наруш|не\s*соблюд/.test(s)) return false;
  if (/выпол|да|соблюд/.test(s)) return true;
  return null;
}
async function renderMatrix(token) {
  const f = F();
  const data = await api('/api/pivot', { ...P({ indicator: false }), rows: 'company', cols: 'indicator' });
  if (stale(token)) return;
  const box = $('#matrix');
  box.innerHTML = '';
  const cell = new Map(data.cells.map(([r, c, v, t]) => [`${r}|${c}`, { v, t }]));
  const textCols = new Set(data.cols.map((_, ci) => ci).filter((ci) => data.rows.some((_, ri) => { const x = cell.get(`${ri}|${ci}`); return x && x.t && x.v == null; })));
  const numCols = data.cols.map((_, ci) => ci).filter((ci) => !textCols.has(ci) && !/^активы/i.test(data.cols[ci].k));
  const pair = new Map();
  for (const ci of numCols) {
    const name = data.cols[ci].k.toLowerCase();
    const tci = [...textCols].find((t) => data.cols[t].k.toLowerCase().startsWith(name));
    if (tci !== undefined) pair.set(ci, tci);
  }
  const paired = new Set(pair.values());
  const display = [...numCols.map((ci) => ({ ci, tci: pair.get(ci) })), ...[...textCols].filter((t) => !paired.has(t)).map((t) => ({ tci: t }))];
  let okAll = 0, viol = 0;
  const table = h('table', { class: 'data matrix' });
  table.append(h('thead', {}, h('tr', {}, h('th', {}, 'Компания'), display.map((d) => h('th', {}, data.cols[d.ci ?? d.tci].k)))));
  const tb = h('tbody');
  data.rows.forEach((r, ri) => {
    let bad = 0, known = 0;
    const tr = h('tr', {}, h('td', {}, h('span', { class: 'dot', style: { background: colorFor(r.k) } }), r.k));
    for (const d of display) {
      const num = d.ci !== undefined ? cell.get(`${ri}|${d.ci}`) : null;
      const txt = d.tci !== undefined ? cell.get(`${ri}|${d.tci}`) : null;
      const ok = txt ? compliance(txt.t) : null;
      if (ok !== null) { known++; if (!ok) bad++; }
      const mark = ok === true ? '✓ выполнен' : ok === false ? '✗ не выполнен' : (txt && txt.t) || '';
      const val = num && num.v != null ? fmtVal(num.v, data.cols[d.ci].k, 'prudential') : '';
      tr.append(h('td', { class: 'num ' + (ok === true ? 'ok' : ok === false ? 'fail' : '') }, [val, mark].filter(Boolean).join(' · ') || '—'));
    }
    if (known && !bad) okAll++;
    viol += bad;
    tb.append(tr);
  });
  table.append(tb);
  box.append(data.rows.length ? table : h('p', { class: 'muted' }, 'Нет данных по нормативам на выбранную дату.'));
  const k = $('#kpiCompliance');
  if (k) {
    k.innerHTML = '';
    k.append(h('div', { class: 'k-label' }, 'Выполняют все нормативы'), h('div', { class: 'k-value', html: `${okAll} <small>из ${data.rows.length}</small>` }),
      h('div', { class: 'k-sub' }, viol ? `нарушений: ${viol}` : 'нарушений нет'));
  }
}

// --- обзор рынка
async function loadMarketDashboard(token) {
  const f = F();
  const ind = f.indicator;
  const indObj = S.opt.indicators.find((i) => i.name === ind) || {};
  const group = f.l1 || indObj.l1 || null;
  const base = { dataset: 'market', q: f.q };
  const [bySeg, children, dyn, prevSeg] = await Promise.all([
    api('/api/aggregate', { ...base, date: f.date, indicator: ind, by: 'segment' }),
    api('/api/aggregate', { ...base, date: f.date, segment: f.segment, l1: group, l2: f.l2, by: 'indicator', limit: 200 }),
    api('/api/aggregate', { ...base, date_from: f.from, date_to: f.to, indicator: ind, by: 'date', series: 'segment', limit: 5000 }),
    sameDatePrevYear() ? api('/api/aggregate', { ...base, date: sameDatePrevYear(), indicator: ind, by: 'segment' }) : null,
  ]);
  if (stale(token)) return;
  const seg = Object.fromEntries(bySeg.rows.map((r) => [r.key, r.value]));
  const kpis = $('#kpis');
  kpis.innerHTML = '';
  const cur = seg[f.segment] ?? seg['Все СО'];
  const prev = prevSeg ? Object.fromEntries(prevSeg.rows.map((r) => [r.key, r.value]))[f.segment] : null;
  kpis.append(kpi(`${ind}`, fmtVal(cur, ind, 'market') + unitSmall(ind), `${SEG_SHORT[f.segment] || f.segment} · на ${fmtDate(f.date)}`));
  kpis.append(kpi('Страхование жизни', fmtVal(seg['Страхование жизни'], ind, 'market') + unitSmall(ind), seg['Все СО'] && seg['Страхование жизни'] != null && isMoney(ind, 'market') ? `доля ${pct(seg['Страхование жизни'] / seg['Все СО'])}` : ''));
  kpis.append(kpi('Общее страхование', fmtVal(seg['Общее страхование'], ind, 'market') + unitSmall(ind), seg['Все СО'] && seg['Общее страхование'] != null && isMoney(ind, 'market') ? `доля ${pct(seg['Общее страхование'] / seg['Все СО'])}` : ''));
  const g = prev ? cur / prev - 1 : null;
  kpis.append(kpi('Изменение за год', g == null ? '—' : `<span class="${g >= 0 ? 'up' : 'down'}">${g >= 0 ? '▲ +' : '▼ '}${pct(g)}</span>`, prev != null ? `к ${fmtDate(sameDatePrevYear())}` : 'нет данных за прошлый год'));

  let ch = children.rows.filter((r) => r.value !== null && isMoney(r.key, 'market') === isMoney(ind, 'market'));
  let inGroup = !!group;
  if (ch.length <= 1 && !f.l1) {
    // у показателя нет подпунктов — показываем основные показатели рынка
    const all = await api('/api/aggregate', { ...base, date: f.date, segment: f.segment, by: 'indicator', limit: 200 });
    if (stale(token)) return;
    const top = new Set(S.opt.indicators.filter((i) => !String(i.code || '').includes('.')).map((i) => i.name));
    ch = all.rows.filter((r) => r.value !== null && top.has(r.key) && isMoney(r.key, 'market') === isMoney(ind, 'market'));
    inGroup = false;
  }
  $('#cardStruct').classList.add('wide');
  $('#tRating').textContent = inGroup ? `Показатели раздела «${group}»` : 'Основные показатели рынка';
  drawChart('rating', 'chRating', {
    type: 'bar',
    data: { labels: ch.map((r) => r.key), datasets: [{ data: ch.map((r) => r.value), backgroundColor: ch.map((r) => (r.key === ind ? PALETTE[0] : PALETTE[1])), borderRadius: 6, maxBarThickness: 22 }] },
    options: {
      indexAxis: 'y', layout: { padding: { right: 70 } },
      plugins: { legend: { display: false }, valueLabels: { formatter: (v, i) => fmtVal(v, ch[i].key, 'market') }, tooltip: { callbacks: { label: (c) => fmtVal(c.raw, ch[c.dataIndex].key, 'market', true) } } },
      scales: { x: moneyAxis(ind), y: { grid: { display: false }, ticks: { callback(v) { const s = this.getLabelForValue(v); return s.length > 30 ? s.slice(0, 29) + '…' : s; } } } },
      onClick: (_e, els) => { if (els.length) { f.indicator = ch[els[0].index].key; onFilterChange(); } },
    },
  }, ch.length ? null : 'Нет показателей для выбранного раздела.');

  const dates = [...new Set(dyn.rows.map((r) => r.key))].sort();
  const segs = S.meta.segments.filter((s) => dyn.rows.some((r) => r.series === s));
  $('#tDyn').textContent = `Динамика: ${ind}`;
  drawChart('dyn', 'chDyn', {
    type: 'line',
    data: {
      labels: dates.map(fmtDate),
      datasets: segs.map((s, i) => {
        const m = new Map(dyn.rows.filter((r) => r.series === s).map((r) => [r.key, r.value]));
        return { label: SEG_SHORT[s] || s, data: dates.map((d) => m.get(d) ?? null), borderColor: PALETTE[i], backgroundColor: PALETTE[i], tension: 0.25, pointRadius: 2.5, spanGaps: true };
      }),
    },
    options: {
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { display: segs.length >= 2, position: 'bottom' }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmtVal(c.raw, ind, 'market', true)}` } } },
      scales: { y: moneyAxis(ind), x: { grid: { display: false } } },
    },
  }, dates.length ? null : 'Нет данных за выбранный период.');

  const parts = ['Страхование жизни', 'Общее страхование'].filter((s) => seg[s] > 0);
  const total = parts.reduce((a, s) => a + seg[s], 0);
  $('#tStruct').textContent = `Жизнь и общее страхование: ${ind}`;
  drawChart('struct', 'chStruct', {
    type: 'doughnut',
    data: { labels: parts.map((s) => SEG_SHORT[s]), datasets: [{ data: parts.map((s) => seg[s]), backgroundColor: [PALETTE[0], PALETTE[1]], borderColor: '#fff', borderWidth: 2 }] },
    options: { cutout: '58%', plugins: { legend: { position: 'right', labels: { generateLabels: (c) => c.data.labels.map((l, i) => ({ text: `${l} — ${pct(seg[parts[i]] / total)}`, fillStyle: PALETTE[i], strokeStyle: PALETTE[i], pointStyle: 'circle', index: i })) } }, tooltip: { callbacks: { label: (c) => `${c.label}: ${fmtVal(c.raw, ind, 'market', true)} (${pct(c.raw / total)})` } } } },
  }, parts.length && isMoney(ind, 'market') ? null : 'Структура по сегментам доступна для денежных показателей.');
}

// ------------------------------------------------------------------ таблица
function setTableMode(mode) {
  S.tableMode = mode;
  S.tableSort = { col: null, dir: -1 };
  S.detail.page = 1;
  document.querySelectorAll('#tableMode button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === mode)));
  writeHash();
  loadTable(S.token);
}
function tableParams() {
  const f = F();
  const market = S.tab === 'market';
  if (S.tableMode === 'pivot') {
    return market
      ? { ...P({ segment: false, indicator: false, companies: false }), rows: 'indicator', cols: 'segment' }
      : { ...P({ indicator: false, totals: f.totals }), rows: 'company', cols: 'indicator' };
  }
  if (S.tableMode === 'dynamics') {
    return market
      ? { ...P({ date: false, range: true, indicator: false, companies: false }), rows: 'indicator', cols: 'date' }
      : { ...P({ date: false, range: true, totals: f.totals }), rows: 'company', cols: 'date' };
  }
  return { ...P({ totals: f.totals }), sort: S.detail.sort, order: S.detail.order, page: S.detail.page, page_size: S.detail.size };
}
async function loadTable(token) {
  const wrap = $('#tableWrap');
  const f = F();
  const params = tableParams();
  $('#pager').hidden = S.tableMode !== 'detail';
  const notes = {
    pivot: S.tab === 'market' ? `Показатели × сегменты на ${fmtDate(f.date)}` : `Компании × показатели на ${fmtDate(f.date)}${CUMULATIVE.has(S.tab) ? ' (' + periodLabel(f.date) + ', нарастающим итогом)' : ''}`,
    dynamics: S.tab === 'market' ? `Показатели × даты, сегмент: ${SEG_SHORT[f.segment] || f.segment}` : `Компании × даты по показателю «${f.indicator}»`,
    detail: 'Плоский список записей. Значения — в тыс. ₸ (как в источнике), если не указано иное.',
  };
  $('#tableNote').textContent = notes[S.tableMode] + (S.tableMode !== 'detail' ? ` · единицы: ${UNITS[S.units].label} для денежных показателей` : '');
  $('#tTable').textContent = { pivot: 'Сводная таблица', dynamics: 'Динамика', detail: 'Детальные записи' }[S.tableMode];
  if (S.tableMode === 'detail') {
    const data = await api('/api/records', params);
    if (stale(token)) return;
    return renderDetail(data);
  }
  const data = await api('/api/pivot', params);
  if (stale(token)) return;
  renderPivot(data);
}
function renderPivot(data) {
  const wrap = $('#tableWrap');
  wrap.innerHTML = '';
  if (!data.rows.length) {
    wrap.append(h('p', { class: 'muted', style: { padding: '24px', textAlign: 'center' } }, 'Нет данных по выбранному срезу. Измените фильтры.'));
    return;
  }
  const rowsAreInd = data.row_field === 'indicator';
  const colsAreInd = data.col_field === 'indicator';
  const cells = new Map(data.cells.map(([r, c, v, t]) => [`${r}|${c}`, v != null ? v : t]));
  const indOf = (ri, ci) => (rowsAreInd ? data.rows[ri].k : colsAreInd ? data.cols[ci].k : F().indicator);
  const colLabel = (c) => (data.col_field === 'date' ? (CUMULATIVE.has(S.tab) ? `${fmtDate(c.k)} · ${periodLabel(c.k)}` : fmtDate(c.k)) : data.col_field === 'segment' ? SEG_SHORT[c.k] || c.k : c.k);
  const rowLabel = (r) => (rowsAreInd ? `${r.code ? r.code + '. ' : ''}${r.k}` : r.k);

  let order = data.rows.map((_, i) => i);
  const { col, dir } = S.tableSort;
  if (col !== null) {
    order.sort((a, b) => {
      if (col === -1) return dir * String(data.rows[a].k).localeCompare(data.rows[b].k, 'ru');
      const va = cells.get(`${a}|${col}`), vb = cells.get(`${b}|${col}`);
      const na = typeof va === 'number' ? va : -Infinity, nb = typeof vb === 'number' ? vb : -Infinity;
      return dir * (na - nb);
    });
  }
  // итоговые строки источника — внизу
  order = [...order.filter((i) => !data.rows[i].total), ...order.filter((i) => data.rows[i].total)];

  const table = h('table', { class: 'data' });
  const thead = h('thead');
  if (colsAreInd) {
    const groups = data.cols.map((c) => [c.l1, c.l2].filter(Boolean).join(' › '));
    if (groups.some(Boolean)) {
      const tr = h('tr', { class: 'group' }, h('th', {}, ''));
      for (let i = 0; i < groups.length;) {
        let j = i;
        while (j + 1 < groups.length && groups[j + 1] === groups[i]) j++;
        tr.append(h('th', { colspan: j - i + 1 }, groups[i] || ''));
        i = j + 1;
      }
      thead.append(tr);
    }
  }
  const sortTh = (label, idx, cls = '') => h('th', {
    class: `sortable ${cls} ${col === idx ? 'sorted' + (dir > 0 ? ' asc' : '') : ''}`, scope: 'col', tabindex: 0, title: 'Сортировать',
    onclick: () => { S.tableSort = { col: idx, dir: col === idx ? -dir : idx === -1 ? 1 : -1 }; renderPivot(data); },
    onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click(); } },
  }, label);
  thead.append(h('tr', {}, sortTh(rowsAreInd ? 'Показатель' : 'Компания', -1), data.cols.map((c, ci) => sortTh(colLabel(c), ci, c.aux ? 'aux' : ''))));
  table.append(thead);

  const tbody = h('tbody');
  for (const ri of order) {
    const r = data.rows[ri];
    const tr = h('tr', { class: r.total ? 'total-row' : '' });
    const first = h('td', { style: rowsAreInd && r.aux ? { fontWeight: 600 } : null });
    if (!rowsAreInd && !r.total) first.append(h('span', { class: 'dot', style: { background: colorFor(r.k) } }));
    first.append(rowLabel(r));
    tr.append(first);
    data.cols.forEach((c, ci) => {
      const v = cells.get(`${ri}|${ci}`);
      const num = typeof v === 'number';
      tr.append(h('td', { class: `${num ? 'num' : 'txt'} ${num && v < 0 ? 'neg' : ''} ${c.aux ? 'aux' : ''}` }, v == null ? '' : num ? fmtVal(v, indOf(ri, ci)) : String(v)));
    });
    tbody.append(tr);
  }
  table.append(tbody);

  // строка «Итого по рынку» (FR-20) — только для аддитивных разделов
  if (!rowsAreInd && ADDITIVE.has(S.tab) && !data.rows.some((r) => r.total)) {
    const tr = h('tr', {}, h('td', {}, 'Итого по рынку'));
    data.cols.forEach((c, ci) => {
      let s = 0, n = 0;
      data.rows.forEach((r, ri) => { const v = cells.get(`${ri}|${ci}`); if (typeof v === 'number') { s += v; n++; } });
      tr.append(h('td', { class: `num ${s < 0 ? 'neg' : ''} ${c.aux ? 'aux' : ''}` }, n ? fmtVal(s, indOf(0, ci)) : ''));
    });
    table.append(h('tfoot', {}, tr));
  }
  wrap.append(table);
  const g = thead.querySelector('tr.group');
  if (g) table.style.setProperty('--group-h', g.getBoundingClientRect().height + 'px');
}
function renderDetail(data) {
  const wrap = $('#tableWrap');
  wrap.innerHTML = '';
  const cols = [
    ['date', 'Дата', (r) => fmtDate(r.date)], ['company', 'Компания', (r) => r.company], ['segment', 'Сегмент', (r) => SEG_SHORT[r.segment] || r.segment],
    ['l1', 'Уровень 1', (r) => r.l1 || ''], ['l2', 'Уровень 2', (r) => r.l2 || ''], ['indicator', 'Показатель', (r) => r.indicator],
    ['code', 'Код', (r) => r.code || ''], ['value', 'Значение, тыс. ₸', null], ['source', 'Источник (файл НБРК)', (r) => r.source || ''],
    ['company_raw', 'Название в файле', (r) => (r.company_raw && r.company_raw !== r.company ? r.company_raw : '')],
  ];
  if (!data.rows.length) {
    wrap.append(h('p', { class: 'muted', style: { padding: '24px', textAlign: 'center' } }, 'Нет записей по выбранным фильтрам.'));
  } else {
    const table = h('table', { class: 'data' });
    table.append(h('thead', {}, h('tr', {}, cols.map(([key, label]) => h('th', {
      class: `sortable ${S.detail.sort === key ? 'sorted' + (S.detail.order === 'asc' ? ' asc' : '') : ''}`, tabindex: 0, scope: 'col',
      style: { textAlign: key === 'value' ? 'right' : 'left' },
      onclick: () => { S.detail.order = S.detail.sort === key && S.detail.order === 'desc' ? 'asc' : 'desc'; S.detail.sort = key; S.detail.page = 1; loadTable(S.token); },
      onkeydown: (e) => { if (e.key === 'Enter') e.currentTarget.click(); },
    }, label)))));
    const tb = h('tbody');
    for (const r of data.rows) {
      tb.append(h('tr', { class: r.is_total_row ? 'total-row' : '' }, cols.map(([key, , fn]) => {
        if (key === 'value') {
          if (r.value == null) return h('td', { class: 'txt' }, r.value_text || '');
          return h('td', { class: `num ${r.value < 0 ? 'neg' : ''}` }, minus(nf(Number.isInteger(r.value) ? 0 : 2).format(r.value)));
        }
        return h('td', { class: r.is_aux && key === 'indicator' ? 'aux' : '' }, fn(r));
      })));
    }
    table.append(tb);
    wrap.append(table);
  }
  const pager = $('#pager');
  pager.innerHTML = '';
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const size = selectEl(['50', '100', '500'], String(S.detail.size), (v) => { S.detail.size = +v; S.detail.page = 1; loadTable(S.token); });
  size.classList.add('field-sm');
  size.setAttribute('aria-label', 'Записей на странице');
  pager.append(
    h('span', { class: 'muted' }, `Записей: ${nf(0).format(data.total)}`), size,
    h('button', { class: 'btn btn-ghost', disabled: data.page <= 1, onclick: () => { S.detail.page--; loadTable(S.token); } }, '← Назад'),
    h('span', {}, `${data.page} / ${pages}`),
    h('button', { class: 'btn btn-ghost', disabled: data.page >= pages, onclick: () => { S.detail.page++; loadTable(S.token); } }, 'Вперёд →'),
  );
}
function exportCsv() {
  const p = tableParams();
  delete p.rows; delete p.cols; delete p.sort; delete p.order; delete p.page; delete p.page_size;
  window.location.href = `/api/export.csv?${qs(p)}`;
}

// ------------------------------------------------------------------ источники
async function renderSources() {
  const [files, aliases, ...checks] = await Promise.all([
    api('/api/files'),
    api('/api/companies'),
    ...['companies', 'premiums', 'payouts'].map((d) => api('/api/check', { dataset: d }).catch(() => null)),
  ]);
  const wrap = $('#filesWrap');
  wrap.innerHTML = '';
  const ok = files.files.filter((f) => f.status === 'ok').length;
  $('#filesSummary').textContent = `файлов: ${files.files.length}, успешно: ${ok}, с ошибками: ${files.files.length - ok}`;
  if (!files.files.length) {
    wrap.append(h('p', { class: 'muted', style: { padding: '16px' } }, 'Файлы ещё не загружались. Нажмите «Обновить данные».'));
  } else {
    const t = h('table', { class: 'data' });
    t.append(h('thead', {}, h('tr', {}, ['Раздел', 'Год', 'Файл', 'Сегмент', 'Статус', 'Листов', 'Записей', 'Загружен', 'Замечания'].map((x, i) => h('th', { style: { textAlign: i === 5 || i === 6 ? 'right' : 'left' } }, x)))));
    const tb = h('tbody');
    for (const f of files.files) {
      const ds = S.meta.datasets[f.dataset];
      const isLink = /^https?:/.test(f.url);
      tb.append(h('tr', {},
        h('td', {}, ds ? ds.short : f.dataset), h('td', {}, f.year || ''),
        h('td', { class: 'txt', style: { whiteSpace: 'normal', minWidth: '260px' } }, isLink ? h('a', { href: f.url, target: '_blank', rel: 'noopener' }, f.title || f.url) : f.title || f.url),
        h('td', {}, SEG_SHORT[f.segment] || f.segment || ''),
        h('td', {}, h('span', { class: `status ${f.status === 'ok' ? 'ok' : f.status === 'error' ? 'error' : 'pending'}` }, { ok: 'загружен', error: 'ошибка', pending: 'в очереди' }[f.status] || f.status)),
        h('td', { class: 'num' }, f.sheets || 0), h('td', { class: 'num' }, nf(0).format(f.records || 0)),
        h('td', {}, fmtDateTime(f.loaded_at)),
        h('td', { class: 'txt', style: { whiteSpace: 'normal', minWidth: '240px', color: '#566681' } }, f.error || '')));
    }
    t.append(tb);
    wrap.append(t);
  }
  const aw = $('#aliasesWrap');
  aw.innerHTML = '';
  $('#aliasesSummary').textContent = `склеено компаний: ${aliases.groups.length}, написаний: ${aliases.groups.reduce((a, g) => a + g.variants.length, 0)}`;
  if (!aliases.groups.length) {
    aw.append(h('p', { class: 'muted', style: { padding: '16px' } }, 'Все компании записаны единообразно — склеивать нечего.'));
  } else {
    const t = h('table', { class: 'data' });
    t.append(h('thead', {}, h('tr', {}, ['Компания (как показывается)', 'Написание в файлах НБРК', 'Период', 'Записей'].map((x, i) => h('th', { style: { textAlign: i === 3 ? 'right' : 'left' } }, x)))));
    const tb = h('tbody');
    for (const g of aliases.groups) {
      g.variants.forEach((v, i) => {
        const tr = h('tr', {});
        if (i === 0) {
          tr.append(h('td', { rowspan: g.variants.length, style: { verticalAlign: 'top', minWidth: '240px' } },
            h('div', { style: { fontWeight: 600 } }, h('span', { class: 'dot', style: { background: colorFor(g.company) } }), g.company),
            h('div', { class: 'muted', style: { fontSize: '12px', marginTop: '4px' } }, g.note || 'разное написание одной компании')));
        }
        tr.append(h('td', { class: 'txt', style: { position: 'static' } }, v.raw),
          h('td', {}, `${fmtDate(v.from)} — ${fmtDate(v.to)}`),
          h('td', { class: 'num' }, nf(0).format(v.records)));
        tb.append(tr);
      });
    }
    t.append(tb);
    aw.append(t);
  }
  const box = $('#checks');
  box.innerHTML = '';
  ['companies', 'premiums', 'payouts'].forEach((d, i) => {
    const c = checks[i];
    const name = S.meta.datasets[d].short;
    const line = (label, r, emptyText) => {
      if (!r || !r.checked) { box.append(h('p', {}, h('b', {}, `${name}, ${label}: `), emptyText)); return; }
      box.append(h('p', {}, h('b', {}, `${name}, ${label}: `), `проверено ${nf(0).format(r.checked)} сумм, расхождений — `,
        h('span', { class: `status ${r.mismatches ? 'error' : 'ok'}` }, String(r.mismatches))));
      if (r.mismatches) {
        const ul = h('ul', { class: 'muted' });
        r.examples.slice(0, 5).forEach((e) => ul.append(h('li', {}, `${fmtDate(e.date)}, ${SEG_SHORT[e.segment] || e.segment}, ${e.indicator}: итого ${nf(0).format(e.total)}, сумма ${nf(0).format(e.summed)}`)));
        box.append(ul);
      }
    };
    line('компании = «Итого по СО»', c, 'в файлах нет строки «Итого по СО»');
    if (c && c.classes) line('классы = «Всего»', c.classes, 'нет столбца «Всего»');
  });
}

// ------------------------------------------------------------------ обновление данных
async function startRefresh() {
  const years = $('#depth').value;
  try {
    await api('/api/refresh', null, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ years }) });
  } catch (e) {
    toast(e.message);
  }
  startPolling();
}
function startPolling() {
  if (S.poll) return;
  $('#btnRefresh').disabled = true;
  $('#progress').hidden = false;
  const tick = async () => {
    let st;
    try { st = await api('/api/status'); } catch (e) { return; }
    const bar = $('#progressBar');
    $('#progressText').textContent = st.current || 'Подготовка…';
    if (st.total) {
      const p = Math.round((st.done / st.total) * 100);
      bar.classList.remove('indeterminate');
      $('#progressFill').style.width = p + '%';
      bar.setAttribute('aria-valuenow', p);
      $('#progressCount').textContent = `${st.done} из ${st.total} · записей: ${nf(0).format(st.records)} · ошибок: ${st.files_err}`;
    } else {
      bar.classList.add('indeterminate');
      $('#progressCount').textContent = '';
    }
    if (!st.running) {
      clearInterval(S.poll);
      S.poll = null;
      $('#progress').hidden = true;
      $('#btnRefresh').disabled = false;
      showRefreshResult(st);
      await reloadMeta();
    }
  };
  S.poll = setInterval(tick, 1000);
  tick();
}
function showRefreshResult(st) {
  if (!st.started_at) return;
  const b = $('#banner');
  b.className = 'banner ' + (st.files_ok && !st.errors.length ? 'ok' : st.files_ok ? '' : 'error');
  b.innerHTML = '';
  b.append(h('b', {}, st.files_ok ? 'Обновление завершено. ' : 'Обновление не удалось. '), st.message || '');
  if (st.errors.length) {
    const ul = h('ul');
    st.errors.slice(0, 10).forEach((e) => ul.append(h('li', {}, `${e.file}: ${e.error}`)));
    if (st.errors.length > 10) ul.append(h('li', {}, `… и ещё ${st.errors.length - 10} (см. вкладку «Источники»)`));
    b.append(ul);
  }
  b.append(' ', h('button', { class: 'btn-link', onclick: () => { b.hidden = true; delete b.dataset.sticky; } }, 'Скрыть'));
  b.dataset.sticky = '1';
  b.hidden = false;
}
async function reloadMeta() {
  S.meta = await api('/api/meta');
  S.colors.clear();
  renderHeader();
  renderAll();
}
async function loadDemo() {
  try {
    toast('Генерирую демо-данные…');
    await api('/api/demo', null, { method: 'POST' });
    await reloadMeta();
    toast('Демо-данные загружены');
  } catch (e) { toast('Ошибка: ' + e.message); }
}

// ------------------------------------------------------------------ URL (FR-9)
function writeHash() {
  if (S.tab === 'sources') { history.replaceState(null, '', '#tab=sources'); S.lastHash = location.hash; return; }
  const f = F();
  const p = qs({ tab: S.tab, seg: f.segment !== 'Все СО' ? f.segment : '', date: f.date, from: f.from, to: f.to, c: f.companies.join('|'),
    ind: f.indicator, l1: f.l1, l2: f.l2, q: f.q, tot: f.totals ? '1' : '', u: S.units !== 'bn' ? S.units : '', mode: S.tableMode !== 'pivot' ? S.tableMode : '' });
  history.replaceState(null, '', '#' + p.toString());
  S.lastHash = location.hash;
}
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  const tab = p.get('tab');
  if (!TAB_ORDER.includes(tab)) return;
  S.tab = tab;
  if (tab === 'sources') return;
  const f = (S.filters[tab] = defaultFilters());
  f.segment = p.get('seg') || 'Все СО';
  f.date = p.get('date') || '';
  f.from = p.get('from') || '';
  f.to = p.get('to') || '';
  f.companies = (p.get('c') || '').split('|').filter(Boolean);
  f.indicator = p.get('ind') || '';
  f.l1 = p.get('l1') || '';
  f.l2 = p.get('l2') || '';
  f.q = p.get('q') || '';
  f.totals = p.get('tot') === '1';
  if (UNITS[p.get('u')]) S.units = p.get('u');
  if (['pivot', 'dynamics', 'detail'].includes(p.get('mode'))) S.tableMode = p.get('mode');
}

// ------------------------------------------------------------------ сборка страницы
function showEmpty(show) {
  const box = $('#emptyState');
  $('#content').hidden = show;
  $('#filters').hidden = show;
  document.querySelector('.chips-row').hidden = show;
  box.hidden = !show;
  if (!show) return;
  box.innerHTML = '';
  const anyData = Object.values(S.meta.datasets).some((d) => d.records);
  box.append(
    h('h2', {}, anyData ? `Нет данных в разделе «${DS().short}»` : 'Данных пока нет'),
    h('p', {}, anyData
      ? 'Этот раздел ещё не загружен или при разборе его файлов были ошибки — подробности на вкладке «Источники».'
      : 'Нажмите «Обновить данные», чтобы скачать статистику страхового сектора с сайта Национального Банка РК (около 5 минут за 3 года). Или загрузите демо-данные, чтобы посмотреть интерфейс.'),
    h('div', { class: 'actions' },
      h('button', { class: 'btn btn-primary', onclick: startRefresh }, 'Обновить данные'),
      anyData ? h('button', { class: 'btn btn-ghost', onclick: () => { S.tab = 'sources'; renderAll(); } }, 'Открыть «Источники»')
        : h('button', { class: 'btn btn-ghost', onclick: loadDemo }, 'Загрузить демо-данные')),
  );
}
async function renderAll() {
  renderTabs();
  const isSources = S.tab === 'sources';
  $('#dashboard').hidden = isSources;
  $('#sources').hidden = !isSources;
  if (isSources) {
    writeHash();
    return renderSources().catch((e) => toast('Ошибка: ' + e.message));
  }
  if (!DS().records) { showEmpty(true); writeHash(); return; }
  showEmpty(false);
  $('#units').value = S.units;
  document.querySelectorAll('#tableMode button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === S.tableMode)));
  ensureDefaults();
  try {
    await loadOptions();
  } catch (e) { toast('Ошибка: ' + e.message); return; }
  await onFilterChange(false);
}
function bindStatic() {
  $('#btnRefresh').addEventListener('click', startRefresh);
  $('#units').addEventListener('change', (e) => { S.units = e.target.value; writeHash(); refreshData(); });
  document.querySelectorAll('#tableMode button').forEach((b) => b.addEventListener('click', () => setTableMode(b.dataset.mode)));
  $('#btnCsv').addEventListener('click', exportCsv);
  document.querySelectorAll('.btn-png').forEach((b) => b.addEventListener('click', () => {
    const c = S.charts[b.dataset.chart];
    if (!c) return toast('График пуст');
    const a = h('a', { href: c.toBase64Image('image/png', 1), download: `strakhstat_${S.tab}_${b.dataset.chart}.png` });
    document.body.append(a); a.click(); a.remove();
  }));
  const drawer = $('#filters'), backdrop = $('#drawerBackdrop'), fbtn = $('#btnFilters');
  const setDrawer = (open) => { drawer.classList.toggle('open', open); backdrop.hidden = !open; fbtn.setAttribute('aria-expanded', String(open)); };
  fbtn.addEventListener('click', () => setDrawer(true));
  $('#btnCloseFilters').addEventListener('click', () => setDrawer(false));
  backdrop.addEventListener('click', () => setDrawer(false));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && drawer.classList.contains('open')) setDrawer(false); });

  const up = $('#upDataset');
  Object.entries(S.meta.datasets).forEach(([k, d]) => up.append(h('option', { value: k }, d.title)));
  $('#uploadForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const res = $('#uploadResult');
    res.textContent = 'Загрузка и разбор…';
    try {
      const r = await fetch('/api/upload', { method: 'POST', body: new FormData(e.target) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.statusText);
      res.textContent = `Готово: листов ${j.sheets}, записей ${j.records}${j.warnings.length ? '. Замечания: ' + j.warnings.slice(0, 3).join('; ') : ''}`;
      S.meta = await api('/api/meta');
      renderHeader();
      renderSources();
    } catch (err) { res.textContent = 'Ошибка: ' + err.message; }
  });
  window.addEventListener('hashchange', () => {
    // ссылка на выборку вставлена вручную — применяем её
    if (location.hash === S.lastHash) return;
    readHash();
    renderAll();
  });
}

async function init() {
  setupChartDefaults();
  readHash();
  try {
    S.meta = await api('/api/meta');
  } catch (e) {
    document.querySelector('main').prepend(h('div', { class: 'banner error' }, 'Сервер недоступен: ' + e.message + '. Запустите «python app.py».'));
    return;
  }
  $('#depth').value = String(S.meta.default_years);
  bindStatic();
  renderHeader();
  await renderAll();
  try {
    const st = await api('/api/status');
    if (st.running) startPolling();
  } catch (e) { /* ignore */ }
}
document.addEventListener('DOMContentLoaded', init);
