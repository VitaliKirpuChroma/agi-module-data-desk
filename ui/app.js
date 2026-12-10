// Data Desk's page: the tables on the left (drop files to load them), and for the chosen table a fast paged grid, a profile with mini histograms, and an SQL box whose result can be charted.
(function () {
  'use strict';
  const { h, api, toast, guard, num, badge } = window.kit;
  const app = document.getElementById('app');
  const state = { tables: [], current: null, tab: 'data', page: { offset: 0, limit: 100, sort: '', desc: false }, sql: '', result: null, chart: null, jobs: {}, restored: false };
  const NUMERIC = new Set(['integer', 'real']);

  const side = h('aside', { class: 'dd-side' });
  const main = h('section', { class: 'dd-main' });
  app.classList.add('dd-app');
  app.append(h('div', { class: 'dd' }, side, main));

  const drop = window.kit.dropZone(h('div', { class: 'dd-drop' },
    h('b', { text: 'Drop files here' }),
    h('span', { text: 'CSV, TSV, Excel, JSON, NDJSON or SQLite' }),
    h('button', { class: 'k-btn k-btn--ghost', 'data-pick': '1', text: 'or choose files…' })), upload);
  const jobsBox = h('div', { class: 'dd-jobs' });
  const list = h('ul', { class: 'dd-tables' });
  const count = h('span', { class: 'k-muted' });
  side.append(drop, jobsBox, h('div', { class: 'dd-side__head' }, h('h3', { text: 'Tables' }), count), list);

  window.kit.actions(
    h('button', { class: 'k-btn', text: 'Load from path…', onclick: loadPath }),
    h('button', { class: 'k-btn k-btn--ghost', text: 'Refresh', onclick: () => refresh() }));

  const showTab = window.kit.tabs([['data', 'Data'], ['profile', 'Profile'], ['sql', 'SQL']], (id) => { state.tab = id; render(); });

  async function refresh(select) {
    const got = await guard(() => api('api/tables'));
    if (!got) return;
    state.tables = got.tables;
    if (select) state.current = select;
    if (!state.tables.some((t) => t.name === state.current)) state.current = state.tables.length ? state.tables[0].name : null;
    drawList();
    render();
  }

  function drawList() {
    count.textContent = state.tables.length ? String(state.tables.length) : '';
    if (!state.tables.length) { list.replaceChildren(h('li', { class: 'dd-tables__none k-muted', text: 'No tables yet.' })); return; }
    list.replaceChildren(...state.tables.map((t) => h('li', {
      class: t.name === state.current ? 'is-on' : null,
      onclick: () => { state.current = t.name; state.page = { offset: 0, limit: 100, sort: '', desc: false }; state.result = null; drawList(); render(); },
    },
    h('div', { class: 'dd-tables__name' }, h('span', { text: t.name }),
      h('button', { class: 'dd-x', title: 'Forget this table', text: '×', onclick: (e) => { e.stopPropagation(); forget(t.name); } })),
    h('div', { class: 'dd-tables__meta', text: `${num(t.rows, 0)} rows · ${t.columns} cols` + (t.source ? ` · ${t.source}` : '') }))));
  }

  async function forget(name) {
    if (!(await window.kit.confirm(`Forget table ${name}? Only the workspace copy is deleted; the file it came from stays.`, 'Forget', 'danger'))) return;
    if (await guard(() => api('api/forget', { body: { table: name } }), `Forgot ${name}`)) refresh();
  }

  async function upload(files) {
    for (const f of files) {
      const got = await guard(() => api('api/upload', { body: f, query: { name: f.name } }));
      if (got) watch(got.job, f.name);
    }
  }

  async function loadPath() {
    const path = await window.kit.pickPath({ files: true, title: 'Load a file (or choose a folder to load all its files)' });
    if (!path) return;
    const got = await guard(() => api('api/load', { body: { path } }));
    if (got) watch(got.job, path.split(/[\\/]/).pop());
  }

  function watch(id, label) {
    const bar = window.kit.bar(0, 100);
    const msg = h('span', { class: 'k-muted k-small', text: 'starting…' });
    const row = h('div', { class: 'dd-job' }, h('div', { class: 'k-row' }, h('span', { class: 'k-spin' }), h('b', { class: 'k-grow', text: label }),
      h('button', { class: 'k-btn k-btn--ghost', text: 'Stop', onclick: () => api('api/_kit/jobs/' + id + '/cancel', { method: 'POST' }) })), bar, msg);
    jobsBox.append(row);
    window.kit.watchJob(id, (j) => {
      bar.firstChild.style.width = Math.min(100, j.total ? 100 * j.done / j.total : 5) + '%';
      msg.textContent = j.message || j.state;
    }).then((j) => {
      row.remove();
      if (j.state === 'done') {
        toast(`Loaded ${label}`, 'ok');
        const first = (j.text || '').split(':')[0];
        refresh(first);
      } else toast(j.text || `${label}: ${j.state}`, 'error', 9000);
    }).catch((e) => { row.remove(); toast(e.message, 'error'); });
  }

  function empty() {
    return h('div', { class: 'k-card dd-empty' },
      h('div', { class: 'dd-empty__art', text: '▦' }),
      h('h2', { text: 'Load a file to start' }),
      h('p', { class: 'k-muted', text: 'Drop a CSV, Excel, JSON or SQLite file on the left, or load one from a path. Data Desk works out the columns and their types, so every answer is exact.' }),
      h('div', { class: 'k-row', style: { justifyContent: 'center' } },
        h('button', { class: 'k-btn k-btn--primary', text: 'Load from path…', onclick: loadPath })));
  }

  function current() { return state.tables.find((t) => t.name === state.current); }

  function render() {
    if (!state.current) { main.replaceChildren(empty()); return; }
    if (state.tab === 'profile') return renderProfile();
    if (state.tab === 'sql') return renderSql();
    return renderData();
  }

  function cell(v, type) {
    if (v === null || v === undefined) return h('td', { class: 'dd-null', text: 'null' });
    const isNum = typeof v === 'number';
    const text = isNum && !Number.isInteger(v) ? String(+v.toPrecision(12)) : String(v);
    return h('td', { class: isNum ? 'num' : (NUMERIC.has(type) ? 'dd-odd' : null), title: text.length > 40 ? text : null, text: text.length > 120 ? text.slice(0, 119) + '…' : text });
  }

  function grid(columns, rows, opts = {}) {
    if (!rows.length) return window.kit.empty('No rows.');
    const head = h('tr', null, h('th', { class: 'dd-rownum', text: '#' }), columns.map((c) => {
      const on = opts.sort === c.name;
      return h('th', { class: (NUMERIC.has(c.type) ? 'num ' : '') + (opts.onSort ? 'is-sort' : ''), title: opts.onSort ? 'Sort by ' + c.name : null, onclick: opts.onSort ? () => opts.onSort(c.name) : null },
        h('span', { text: c.name + (on ? (opts.desc ? ' ↓' : ' ↑') : '') }), c.type ? h('small', { text: c.type }) : null);
    }));
    const start = opts.offset || 0;
    const body = rows.map((r, i) => h('tr', null, h('td', { class: 'dd-rownum', text: String(start + i + 1) }), r.map((v, k) => cell(v, columns[k] && columns[k].type))));
    return h('div', { class: 'k-table-wrap dd-grid' }, h('table', { class: 'k-table' }, h('thead', null, head), h('tbody', null, body)));
  }

  function pager(offset, limit, total, go) {
    const last = Math.max(0, Math.floor((total - 1) / limit) * limit);
    const to = Math.min(total, offset + limit);
    return h('div', { class: 'k-row dd-pager' },
      h('button', { class: 'k-btn k-btn--ghost', text: '«', disabled: offset === 0, onclick: () => go(0) }),
      h('button', { class: 'k-btn k-btn--ghost', text: '‹', disabled: offset === 0, onclick: () => go(Math.max(0, offset - limit)) }),
      h('span', { class: 'k-muted', text: total ? `${num(offset + 1, 0)}–${num(to, 0)} of ${num(total, 0)}` : '0 rows' }),
      h('button', { class: 'k-btn k-btn--ghost', text: '›', disabled: to >= total, onclick: () => go(offset + limit) }),
      h('button', { class: 'k-btn k-btn--ghost', text: '»', disabled: to >= total, onclick: () => go(last) }));
  }

  function header(t, extra) {
    return h('div', { class: 'dd-head' },
      h('div', { class: 'k-grow' }, h('h2', { text: t.name }),
        h('div', { class: 'k-muted k-small', text: `${num(t.rows, 0)} rows · ${t.columns} columns` + (t.source ? ` · from ${t.source}` : '') })),
      extra);
  }

  function exportButtons(body) {
    const go = async (format) => {
      const got = await guard(() => api('api/export', { body: { ...body, format } }));
      if (!got) return;
      toast('Exporting…');
      const j = await window.kit.watchJob(got.job);
      if (j.state === 'done') toast('Saved ' + j.text, 'ok', 9000); else toast(j.text || 'Export failed', 'error', 9000);
    };
    return h('div', { class: 'k-row' }, h('span', { class: 'k-muted k-small', text: 'Export' }),
      ['xlsx', 'csv', 'json'].map((f) => h('button', { class: 'k-btn', text: f.toUpperCase(), onclick: () => go(f) })));
  }

  async function renderData() {
    const t = current();
    const box = h('div', { class: 'dd-view' }, header(t, exportButtons({ table: t.name })), h('div', { class: 'dd-loading' }, h('span', { class: 'k-spin' })));
    main.replaceChildren(box);
    const p = state.page;
    const got = await guard(() => api('api/rows', { query: { table: t.name, offset: p.offset, limit: p.limit, sort: p.sort, desc: p.desc ? '1' : '' } }));
    if (!got || state.current !== t.name || state.tab !== 'data') return;
    const go = (offset) => { state.page.offset = offset; renderData(); };
    const sort = (name) => { if (p.sort === name) { if (p.desc) { p.sort = ''; p.desc = false; } else p.desc = true; } else { p.sort = name; p.desc = false; } p.offset = 0; renderData(); };
    box.replaceChildren(header(t, exportButtons({ table: t.name })), pager(got.offset, p.limit, got.total, go),
      grid(got.columns, got.rows, { sort: p.sort, desc: p.desc, onSort: sort, offset: got.offset }));
  }

  function spark(bins, labels, fmt) {
    const max = Math.max(1, ...bins);
    return h('div', { class: 'dd-spark' }, bins.map((n, i) => h('i', { style: { height: Math.max(n ? 3 : 0, 100 * n / max) + '%' }, title: (labels ? labels[i] : fmt(i)) + ': ' + num(n, 0) })));
  }

  function short(v) {
    if (v === null || v === undefined) return '–';
    if (typeof v === 'number') return Number.isInteger(v) ? num(v, 0) : num(v, 4);
    const s = String(v); return s.length > 22 ? s.slice(0, 21) + '…' : s;
  }

  async function renderProfile() {
    const t = current();
    const box = h('div', { class: 'dd-view' }, header(t), h('div', { class: 'dd-loading' }, h('span', { class: 'k-spin' }), ' Profiling…'));
    main.replaceChildren(box);
    const got = await guard(() => api('api/profile', { query: { table: t.name } }));
    if (!got || state.current !== t.name || state.tab !== 'profile') return;
    const flagged = got.columns.filter((c) => c.flags.length).length;
    const cards = got.columns.map((c) => {
      const pct = got.rows ? 100 * c.nulls / got.rows : 0;
      const stats = [['empty', `${num(c.nulls, 0)} (${pct.toFixed(pct && pct < 1 ? 1 : 0)}%)`], ['distinct', num(c.distinct, 0)], ['min', short(c.min)], ['max', short(c.max)]];
      if (c.mean !== undefined && c.mean !== null) stats.push(['mean', short(c.mean)], ['median', short(c.median)]);
      let chart = null;
      const hist = c.histogram;
      if (hist && hist.bins && hist.bins.length > 1) {
        chart = spark(hist.bins, hist.labels, (i) => short(hist.start + i * hist.width) + ' – ' + short(hist.start + (i + 1) * hist.width));
      } else if (c.top.length) {
        const max = c.top[0].count;
        chart = h('div', { class: 'dd-top' }, c.top.map((v) => h('div', { class: 'dd-top__row' },
          h('span', { class: 'dd-top__label', text: short(v.value), title: String(v.value) }),
          h('div', { class: 'dd-top__bar' }, h('i', { style: { width: (100 * v.count / max) + '%' } })),
          h('span', { class: 'k-muted', text: num(v.count, 0) }))));
      }
      return h('div', { class: 'k-card dd-prof' + (c.flags.length ? ' is-flagged' : '') },
        h('div', { class: 'dd-prof__head' }, h('b', { class: 'k-grow', text: c.name, title: c.name }), badge(c.type, NUMERIC.has(c.type) ? 'info' : (c.type === 'text' ? '' : 'ok'))),
        h('div', { class: 'dd-prof__bar', title: `${pct.toFixed(1)}% empty` }, h('i', { style: { width: (100 - pct) + '%' } })),
        chart,
        h('dl', { class: 'dd-stats' }, stats.map(([k, v]) => [h('dt', { text: k }), h('dd', { text: v })])),
        c.flags.length ? h('ul', { class: 'dd-flags' }, c.flags.map((f) => h('li', { text: f }))) : null);
    });
    box.replaceChildren(header(t, h('div', { class: 'k-row' }, badge(`${got.columns.length} columns`), flagged ? badge(`${flagged} worth a look`, 'warn') : badge('nothing suspicious', 'ok'))),
      h('div', { class: 'dd-profiles' }, cards));
  }

  async function restoreSql() {
    // Once per page load: the last query (and its chart) run from this page, kept by the module, so a reload shows them again.
    state.restored = true;
    const last = await api('api/last').catch(() => null);
    if (!last || !last.sql || !state.tables.some((t) => t.name === last.table)) return;
    state.current = last.table; state.sql = last.sql; state.sqlFor = last.table; state.result = null;
    state.chart = last.chart || null; state.rerun = true;
    drawList();
  }

  async function renderSql() {
    if (!state.restored) { await restoreSql(); if (state.tab !== 'sql') return; }
    const t = current();
    if (!state.sql || state.sqlFor !== t.name) { state.sql = `SELECT *\nFROM "${t.name}"\nLIMIT 100`; state.sqlFor = t.name; state.result = null; state.chart = null; }
    const area = h('textarea', { class: 'k-textarea dd-sql', spellcheck: 'false', rows: 6 });
    area.value = state.sql;
    area.addEventListener('input', () => { state.sql = area.value; });
    area.addEventListener('keydown', (e) => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); run(); } });
    const out = h('div', { class: 'dd-result' });
    const chartBox = h('div');
    const info = h('span', { class: 'k-muted k-small' });
    const runBtn = h('button', { class: 'k-btn k-btn--primary', text: 'Run  (Ctrl+Enter)', onclick: () => run() });
    const chartBtn = h('button', { class: 'k-btn', text: 'Chart this', disabled: !state.result, onclick: () => chartThis() });
    const schema = h('div', { class: 'dd-schema' }, t.schema.map((c) => h('button', {
      class: 'dd-chip', title: 'Insert ' + c.name, onclick: () => { insert(area, /^[a-z_][a-z0-9_]*$/i.test(c.name) ? c.name : `"${c.name}"`); },
    }, c.name, h('small', { text: c.type }))));
    main.replaceChildren(h('div', { class: 'dd-view' }, header(t), h('div', { class: 'k-card dd-sqlbox' }, schema, area,
      h('div', { class: 'k-row' }, runBtn, chartBtn, h('span', { class: 'k-grow' }), info,
        h('span', { class: 'k-muted k-small', text: 'Read-only · median, percentile, stdev, regexp, year/month… available' }))), out, chartBox));
    if (state.result) show(state.result);
    if (state.chart) drawChart(state.chart);
    if (state.rerun) { state.rerun = false; run(); }
    area.focus();

    async function run(offset = 0) {
      runBtn.disabled = true;
      out.replaceChildren(h('div', { class: 'dd-loading' }, h('span', { class: 'k-spin' }), ' Running…'));
      const got = await guard(() => api('api/query', { body: { sql: area.value, limit: 200, offset, table: t.name } }));
      runBtn.disabled = false;
      if (!got) { out.replaceChildren(); return; }
      got.sql = area.value;
      if (state.chart && state.chart.sql !== got.sql) { state.chart = null; chartBox.replaceChildren(); }
      state.result = got;
      show(got);
    }

    function show(got) {
      chartBtn.disabled = !got.rows.length;
      const shown = got.rows.length;
      info.textContent = got.total === null ? `showing ${num(got.offset + 1, 0)}–${num(got.offset + shown, 0)} of more · ${(got.seconds * 1000).toFixed(0)} ms`
        : `${num(got.total, 0)} rows` + (shown < got.total ? ` · showing ${num(got.offset + 1, 0)}–${num(got.offset + shown, 0)}` : '') + ` · ${(got.seconds * 1000).toFixed(0)} ms`;
      const cols = got.columns.map((name, i) => ({ name, type: got.rows.some((r) => typeof r[i] === 'number') ? 'real' : '' }));
      const more = got.total === null || got.offset + shown < got.total;
      out.replaceChildren(grid(cols, got.rows, { offset: got.offset }),
        (more || got.offset) ? h('div', { class: 'k-row', style: { marginTop: '8px' } },
          got.offset ? h('button', { class: 'k-btn', text: '‹ Previous 200', onclick: () => run(Math.max(0, got.offset - 200)) }) : null,
          more ? h('button', { class: 'k-btn', text: 'Next 200 ›', onclick: () => run(got.offset + shown) }) : null,
          h('span', { class: 'k-grow' }), exportButtons({ sql: got.sql })) : h('div', { class: 'k-row k-row--end', style: { marginTop: '8px' } }, exportButtons({ sql: got.sql })));
    }

    async function chartThis() {
      const got = state.result;
      if (!got) return;
      const numeric = got.columns.filter((_, i) => got.rows.some((r) => typeof r[i] === 'number'));
      const kind = h('select', { class: 'k-select' }, ['bar', 'line', 'scatter', 'pie', 'histogram'].map((k) => h('option', { value: k, text: k })));
      const x = h('select', { class: 'k-select' }, got.columns.map((c) => h('option', { value: c, text: c })));
      const y = h('select', { class: 'k-select' }, (numeric.length ? numeric : got.columns).map((c) => h('option', { value: c, text: c })));
      if (numeric.length && numeric[0] === got.columns[0] && numeric.length > 1) y.value = numeric[1];
      const title = h('input', { class: 'k-input', placeholder: 'Title (optional)' });
      const form = h('div', { class: 'dd-form' },
        h('label', { class: 'k-field' }, h('span', { text: 'Chart' }), kind),
        h('label', { class: 'k-field' }, h('span', { text: 'X (labels)' }), x),
        h('label', { class: 'k-field' }, h('span', { text: 'Y (numbers)' }), y),
        h('label', { class: 'k-field' }, h('span', { text: 'Title' }), title),
        h('p', { class: 'k-muted k-small', text: 'The chart uses every row of the query (up to 50,000), not just the rows shown.' }));
      const ok = await window.kit.sheet('Chart this result', form, [['Cancel', false], ['Draw chart', true, 'primary']]);
      if (!ok) return;
      chartBox.replaceChildren(h('div', { class: 'dd-loading' }, h('span', { class: 'k-spin' }), ' Drawing…'));
      const body = { kind: kind.value, sql: got.sql, x: x.value, y: [y.value], title: title.value };
      if (kind.value === 'histogram') { body.x = y.value; body.y = [y.value]; }
      const made = await guard(() => api('api/chart', { body }));
      if (!made) { chartBox.replaceChildren(); return; }
      state.chart = { ...made, sql: got.sql };
      drawChart(made);
      toast('Chart saved to ' + made.path, 'ok', 7000);
    }

    function drawChart(made) {
      chartBox.replaceChildren(h('div', { class: 'k-card dd-chart' },
        h('div', { class: 'k-row' }, h('b', { class: 'k-grow', text: made.title }), h('span', { class: 'k-muted k-small', text: made.name, title: made.path })),
        h('img', { src: window.kit.url('api/charts/' + encodeURIComponent(made.name)), alt: made.title })));
    }
  }

  function insert(area, text) {
    const s = area.selectionStart, e = area.selectionEnd;
    area.value = area.value.slice(0, s) + text + area.value.slice(e);
    area.selectionStart = area.selectionEnd = s + text.length;
    area.dispatchEvent(new Event('input'));
    area.focus();
  }

  refresh().then(() => { if (!state.tables.length) showTab('data'); });
  api('api/_kit/jobs').then((j) => { for (const job of j.jobs) if (!['done', 'failed', 'cancelled'].includes(job.state) && job.kind === 'load') watch(job.id, job.title.replace(/^Load /, '')); }).catch(() => {});
})();
