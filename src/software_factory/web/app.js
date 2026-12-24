import { productViews } from './products.js';
import { bot, icon } from './art.js';
import { connectGraph, gateNames, graph, switchView } from './graph.js';

const $ = (selector) => document.querySelector(selector);
const esc = (value) =>
  String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
const token = $('meta[name=factory-token]').content;
const modal = $('#dialog');
const roles = [
  'researcher',
  'story-writer',
  'project-manager',
  'backend',
  'frontend',
  'test-verifier',
  'validator',
  'database',
];
const names = [
  'Researcher',
  'Story writer',
  'Project manager',
  'Backend engineer',
  'Frontend engineer',
  'Test verifier',
  'Validator',
  'Database engineer',
];
const roleName = (role) => names[roles.indexOf(role)] || 'Coordinator';
const modes = {
  'product-plan': 'Product plan',
  'product-build': 'Product patches',
  demo: 'Offline demo',
  plan: 'Codex plan',
  build: 'Codex build',
};
const gates = {
  question: 'Export scope',
  story: 'User story',
  brief: 'Technical brief',
  review: 'Final review',
  budget: 'Attempt budget',
  blocked: 'Worker error',
};
const tabs = { overview: 'Overview', changes: 'Changes', checks: 'Checks', history: 'Decisions' };
const sections = {
  runs: 'Runs',
  products: 'Products',
  agents: 'Agents',
  approvals: 'Approvals',
  changes: 'Changes',
};
const formatTime = (value) =>
  value ? new Date(value).toLocaleTimeString('en-GB', { hour12: false }) : '—';
const formatDate = (value) =>
  value
    ? new Date(value).toLocaleString('en-US', {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      })
    : '—';
const short = (id) => esc(id?.slice(0, 8));
const badge = (color, text) => `<span class="pill ${color}"><i></i>${esc(text)}</span>`;
const button = (action, label, symbol = '', kind = '') =>
  `<button class="btn ${kind}" data-action="${action}">${symbol ? icon(symbol, 16) : ''}${esc(label)}</button>`;
const tool = (action, label, symbol) =>
  `<button class="tool" data-action="${action}" title="${label}" aria-label="${label}">${icon(symbol)}</button>`;
const link = (r, tab = 'overview') => `#run/${r.id}/${tab}`;
const empty = (image, title, sub) =>
  `<div class="empty">${icon(image, 28)}<h3>${title}</h3><p>${sub}</p></div>`;
let data,
  run,
  page,
  tab,
  selected,
  serial = 0,
  lastRender = '',
  timer,
  locked = false,
  modalTarget;
let dismissed = null;
let compact = localStorage.getItem('factory-view') === 'compact';
let nextRefresh,
  pending,
  goToTask = false;

async function api(path, body, signal) {
  const response = await fetch('/api/' + path, {
    signal,
    method: body ? 'POST' : 'GET',
    headers: { 'X-Factory-Token': token, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Request failed');
  return result;
}
function notify(text) {
  $('#toast').textContent = text;
  clearTimeout(timer);
  timer = setTimeout(() => {
    $('#toast').textContent = '';
  }, 3400);
}
function navigate() {
  const [section, id, view] = location.hash.slice(1).split('/');
  page = Object.hasOwn(sections, section) ? section : 'run';
  selected = /^[a-f0-9]{32}$/.test(id) ? id : '';
  tab = Object.hasOwn(tabs, view) ? view : 'overview';
  modal.close();
  document.body.classList.remove('nav-open');
  window.scrollTo(0, 0);
  refresh(true);
}
async function refresh(force = false) {
  clearTimeout(nextRefresh);
  pending?.abort();
  pending = new AbortController();
  const call = ++serial;
  let delay = 20;
  try {
    const after = !force && lastRender && data?.cursor ? '&after=' + data.cursor : '';
    const state = await api('state?run=' + selected + after, null, pending.signal);
    if (call !== serial || !state) return;
    if (!selected && state.current) {
      selected = state.current.id;
      if (page === 'run') history.replaceState(null, '', link(state.current, tab));
    }
    const digest = JSON.stringify(state, (key, value) => (key === 'cursor' ? undefined : value));
    $('#notice').textContent = '';
    if (!force && digest === lastRender) {
      // Writes can advance the SQLite cursor without changing the displayed run.
      data.cursor = state.cursor;
      return;
    }
    lastRender = digest;
    data = state;
    run = data.current;
    render();
  } catch (err) {
    if (call === serial && !pending.signal.aborted) {
      delay = 2000;
      $('#notice').textContent = 'Updates paused. ' + err.message;
      lastRender = '';
      const live = $('#live');
      if (live) live.textContent = 'Disconnected';
    }
  } finally {
    if (call === serial && !document.hidden) nextRefresh = setTimeout(() => refresh(), delay);
  }
}
function status(r) {
  if (r.active) return ['blue', 'Running'];
  if (r.interrupted) return ['amber', 'Interrupted'];
  if (r.gate)
    return [
      'amber',
      { blocked: 'Needs attention', budget: 'Budget reached', question: 'Needs input' }[r.gate] ||
        (r.gate === 'review' && r.ready === false ? 'Review blocked' : 'Awaiting approval'),
    ];
  if (r.stage === 'cancelled') return ['grey', 'Cancelled'];
  if (r.stage === 'built') return ['blue', 'Ready to verify'];
  return ['green', r.stage === 'planned' ? 'Planned' : 'Completed'];
}
function currentHandoffs() {
  // Revisions retire the prior implementation while preserving all handoffs for inspection.
  const lastWriter = run.history.findLastIndex((h) => h.document.role === 'story-writer');
  const writing = run.stage === 'story-writer';
  return run.history.filter(
    (h, i) => h.document.role === 'researcher' || (!writing && i >= lastWriter),
  );
}
const doc = (role) => currentHandoffs().findLast((h) => h.document.role === role)?.document;
function agentStatus(role) {
  if (!run) return ['grey', 'Idle'];
  if (run.kind === 'product') {
    if (
      run.active &&
      (run.stage === role ||
        run.brief?.tasks.some((t) => t.owner === role && run.running.includes(t.id)))
    )
      return ['blue', 'Running'];
    if (run.gate === 'blocked' && run.stage === role) return ['red', 'Blocked'];
    const tasks = run.brief?.tasks.filter((t) => t.owner === role) || [];
    if (tasks.length) {
      const n = tasks.filter((t) => run.completed.includes(t.id)).length;
      return [n === tasks.length ? 'green' : 'grey', n + ' of ' + tasks.length + ' checked'];
    }
    if (run.attempts.some((a) => a.role === role && !a.problem)) return ['green', 'Completed'];
    return ['grey', 'Idle'];
  }
  if (run.mode === 'plan' && roles.indexOf(role) > 2) return ['grey', 'Excluded'];
  if (role === 'database' && !run.flow.path.includes(role)) return ['grey', 'Excluded'];
  if (run.active && (run.parallel || []).includes(role))
    return ['blue', role === 'database' && !run.optimization ? 'Optimizing' : 'Running'];
  if (run.stage === role) {
    if (run.active) return ['blue', 'Running'];
    if (run.gate === 'blocked') return ['red', 'Failed'];
    return ['amber', 'Paused'];
  }
  const handoffs = currentHandoffs();
  const index = handoffs.findLastIndex((h) => h.document.role === role);
  if (index >= 0) {
    if (
      ['test-verifier', 'validator'].includes(role) &&
      handoffs
        .slice(index + 1)
        .some((h) => ['database', 'backend', 'frontend', 'test-verifier'].includes(h.document.role))
    )
      return ['grey', 'Outdated'];
    return ['green', 'Completed'];
  }
  return ['grey', run.stage === 'cancelled' ? 'Cancelled' : 'Queued'];
}
function sidebar() {
  const count = data.runs.filter((r) => r.gate).length;
  return `<a class="brand" href="#runs"><img src="/mark.svg" alt="">Software Factory</a>
    <nav aria-label="Main"><div class="eyebrow">Workspace</div>
    ${Object.entries(sections)
      .map(
        ([key, title]) => `<a href="#${key}${key === 'agents' && run ? '/' + run.id : ''}"
      ${(page === 'run' ? 'runs' : page) === key ? 'aria-current="page"' : ''}>${icon(key, 19)}${title}
      ${key === 'approvals' && count ? `<b class="count">${count}</b>` : ''}</a>`,
      )
      .join('')}</nav>
    <div class="recents"><div class="eyebrow">Recent runs</div>
    ${data.runs
      .slice(0, 6)
      .map(
        (
          r,
        ) => `<a href="${link(r)}" title="${esc(r.label)}" class="recent ${r.id === run?.id && page === 'run' ? 'selected' : ''}">
      <i class="dot ${status(r)[0]}"></i><span>${esc(r.label)}<small>#${short(r.id)}</small></span></a>`,
      )
      .join('')}</div>
    <div class="foot"><button class="guide" data-action="guide">${icon('book')} Operator guide</button>
    <div class="profile"><b>${esc(data.user.slice(0, 2).toUpperCase())}</b><div>${esc(data.user)}<small>Local operator</small></div></div></div>`;
}
function render() {
  const failure = data.failure;
  const focused = document.activeElement;
  const focusKey = focused?.dataset?.action;
  const search = $('#filter')?.value;
  const offset = $('.canvas-frame')?.scrollTop ?? 0;
  const previous = $('.step[aria-current]')?.dataset.step;
  $('#sidebar').innerHTML = sidebar();
  const crumbs =
    page === 'run'
      ? `<a href="#runs">Runs</a>${icon('right', 14)}<strong>#${short(selected)}</strong>${tool('copy', 'Copy run ID', 'copy')}`
      : `<strong>${sections[page]}</strong>`;
  $('#top').innerHTML =
    `${tool('nav', 'Toggle navigation', 'panel')}<span class="sep"></span>${crumbs}
    <span class="fill"></span><span id="live"><i></i>Local server</span>${button('new', 'New run', 'plus', 'primary')}`;
  const alert =
    failure && failure.id !== dismissed
      ? `<div class="warning">${icon('warn')}<span>${esc(failure.message)}</span>${tool('dismiss', 'Dismiss', 'close')}</div>`
      : '';
  let html;
  if (page === 'products') html = products.list(data.products);
  else if (page === 'agents') html = agentPage();
  else if (page !== 'run') html = listPage();
  else if (run) html = run.kind === 'product' ? products.detail(run) : detail();
  else if (data.job?.id === selected)
    html = empty(
      'activity',
      'Starting run',
      data.job.mode === 'demo'
        ? 'Loading the sample…'
        : data.job.mode.startsWith('product-')
          ? 'Reading the listed files from local Git commits…'
          : 'Checking the Docker baseline and Codex installation…',
    );
  else html = empty('folder', 'Run unavailable', '<a href="#runs">Return to all runs</a>');
  $('#content').innerHTML = alert + html;
  connectGraph(run);
  const frame = $('.canvas-frame');
  if (frame) {
    const current = frame.querySelector('[aria-current]');
    frame.scrollTop =
      current && previous !== current.dataset.step
        ? current.getBoundingClientRect().top -
          frame.getBoundingClientRect().top -
          frame.clientHeight / 2 +
          32
        : offset;
  }
  if (goToTask) focusTask();
  if (modal.open && modal.dataset.live && run?.id === modalTarget?.id) {
    const body = modal.querySelector('.dialog-body');
    const expanded = [...body.querySelectorAll('details')].map((d) => d.open);
    body.innerHTML = inspector(modal.dataset.live);
    body.querySelectorAll('details').forEach((d, i) => {
      d.open = !!expanded[i];
    });
  }
  if (search && $('#filter')) {
    $('#filter').value = search;
    filterList(search);
  }
  if (focused?.id === 'filter') $('#filter')?.focus();
  if (focusKey && !modal.open)
    document
      .querySelector(`[data-action="${CSS.escape(focusKey)}"]`)
      ?.focus({ preventScroll: true });
  document.title = (page === 'run' ? run?.label || 'Run' : sections[page]) + ' · Software Factory';
}
function listPage() {
  const rows = data.runs.filter((r) =>
    page === 'approvals' ? r.gate : page === 'changes' ? r.changed : true,
  );
  const intro = {
    runs: 'All local Codex and offline runs.',
    approvals: 'Decisions waiting for your input.',
    changes: 'Runs with implementation changes.',
  };
  return `<section class="heading"><h1>${sections[page]}</h1><p>${intro[page]}</p></section>
    <section class="card list"><div class="list-tools"><label class="search">${icon('search')}
    <input type="search" id="filter" placeholder="Search by name or ID" aria-label="Search runs"></label>
    <span class="muted" id="total">${rows.length} runs</span></div>
    ${rows
      .map(
        (r) => `<a class="list-row" href="${link(r, page === 'changes' ? 'changes' : 'overview')}">
    <div><h3>${esc(r.label)}</h3><small>#${short(r.id)} · ${modes[r.mode]}</small></div>
    <span>${page === 'approvals' ? gates[r.gate] : formatDate(r.updated)}</span>
    ${badge(...status(r))}${icon('right', 16)}</a>`,
      )
      .join('')}
    <div id="no-results" ${rows.length ? 'hidden' : ''}>${empty(page, 'Nothing to show', rows.length ? 'Try another search.' : page === 'approvals' ? 'No decisions are waiting.' : 'Changes appear when the engineers finish their work.')}</div></section>`;
}
function filterList(value) {
  let found = 0;
  document.querySelectorAll('.list-row').forEach((row) => {
    row.hidden =
      !row.textContent.toLowerCase().includes(value.toLowerCase()) &&
      !row.hash.includes(value.toLowerCase());
    if (!row.hidden) found++;
  });
  $('#no-results').hidden = !!found;
  $('#total').textContent = found + ' run' + (found === 1 ? '' : 's');
}
function agentPage() {
  return `<section class="heading"><h1>Agents</h1><p>Eight project personas orchestrated by Codex.</p></section>
    <label class="run-select">Run <select id="agent-run">${data.runs.map((r) => `<option value="${r.id}" ${r.id === run?.id ? 'selected' : ''}>${esc(r.label)} · #${short(r.id)}</option>`).join('')}</select></label>
    <section class="agents-grid">${data.agents
      .map(
        (a, i) => `<button class="card" data-action="agent-${i}">
    <div class="row">${bot(i)}${badge(...agentStatus(a.role))}</div>
    <h2>${names[i]}</h2><p>${esc(a.problem || a.description)}</p><small>${esc(a.name)}.toml ${icon('right', 14)}</small></button>`,
      )
      .join('')}</section>`;
}
function pipeline() {
  const n = roles.filter((r) => agentStatus(r)[0] === 'green').length;
  const total = run.flow.path.filter((r) => roles.includes(r)).length;
  return `<section class="card pipeline"><div class="row"><h2>Agent pipeline</h2>
    <span class="progress">${n} of ${total} completed <progress max="${total}" value="${n}"></progress></span>${switchView(true)}</div>
    <div class="track">${run.flow.path
      .filter((r) => roles.includes(r))
      .map((role) => {
        const i = roles.indexOf(role);
        const [color, text] = agentStatus(role);
        return `<button data-action="agent-${i}" class="agent ${color}" aria-label="${names[i]}, ${text}">
        <span class="avatar">${bot(i)}<span class="signal">${icon({ green: 'check', red: 'close', amber: 'pause', blue: 'activity' }[color] || 'clock', 13)}</span></span>
        <strong>${names[i]}</strong><small>${text}</small></button>`;
      })
      .join('')}</div></section>`;
}
function detail() {
  const meta = [
    ['folder', run.repository.split('/').at(-1)],
    ['cpu', modes[run.mode]],
    ['clock', formatDate(run.started)],
    ['layers', `${run.used} / ${run.budget} attempts`],
  ];
  return `<section class="heading"><div class="row"><div class="title"><h1>${esc(run.label)}</h1>
    ${badge(...status(run))}</div>${tool('more', 'Run options', 'more')}</div>
    <div class="meta">${meta.map(([symbol, text]) => `<span>${icon(symbol, 16)}${esc(text)}</span>`).join('')}</div></section>
    ${compact ? pipeline() : graph(run, roles, names, agentStatus, currentHandoffs())}
    <div class="columns"><section class="card review">
    <nav class="tabs" aria-label="Run details">${Object.entries(tabs)
      .map(([key, text]) => {
        const count =
          key === 'changes'
            ? files().length
            : key === 'checks'
              ? doc('test-verifier')?.results.length
              : 0;
        return `<a href="${link(run, key)}" ${tab === key ? 'aria-current="page"' : ''}>${text}${count ? `<b>${count}</b>` : ''}</a>`;
      })
      .join(
        '',
      )}</nav><div class="pane">${{ overview, changes, checks, history: decisions }[tab]()}</div>
    </section><section class="card activity"><div class="row"><h2>Activity</h2>${button('events', 'View all', 'arrow', 'text')}</div>
      ${events(5)}</section></div>`;
}
function events(limit) {
  const sequence = [
    { title: 'Run started', sub: modes[run.mode], time: run.started, type: 'play', color: 'blue' },
  ];
  let d = 0;
  for (let i = 0; i <= run.history.length; i++) {
    if (i) {
      const h = run.history[i - 1];
      sequence.push({
        title: roleName(h.document.role) + ' completed',
        time: run.times[i],
        color: 'green',
        type: 'check',
        role: h.document.role,
      });
    }
    while (run.decisions[d]?.revision === i) {
      const decision = run.decisions[d++];
      const verb = {
        approve: 'approved',
        answer: 'selected',
        cancel: 'cancelled',
        extend: 'extended',
        revise: 'revised',
        retry: 'retried',
      }[decision.action];
      sequence.push({
        title: gates[decision.gate] + ' ' + verb,
        sub: decision.actor,
        time: decision.at,
        type: 'approvals',
        color: 'purple',
      });
    }
  }
  if (run.gate)
    sequence.push({
      title: status(run)[1],
      sub: gates[run.gate],
      time: run.updated,
      type: 'clock',
      color: 'amber',
    });
  else if (run.active)
    sequence.push({
      title: ((run.parallel || []).map(roleName).join(' + ') || roleName(run.stage)) + ' running',
      time: run.updated,
      type: 'activity',
      color: 'blue',
    });
  else
    sequence.push({
      title: status(run)[1],
      time: run.updated,
      type: 'circle',
      color: status(run)[0],
    });
  return `<ol class="timeline">${sequence
    .reverse()
    .slice(0, limit)
    .map(
      (e) => `<li>
    <span class="event ${e.color}">${icon(e.type, 15)}</span>
    <div>${e.role ? `<button data-action="agent-${roles.indexOf(e.role)}">${esc(e.title)}</button>` : esc(e.title)}
    ${e.sub ? `<small>${esc(e.sub)}</small>` : ''}</div><time>${formatTime(e.time)}</time></li>`,
    )
    .join('')}</ol>`;
}

const blocks = (items) => items.map((x) => `<p>${esc(x)}</p>`).join('');
const fields = (pairs) =>
  `<dl>${pairs
    .filter(([, v]) => v !== null && v !== undefined && v !== '')
    .map(([key, v]) => `<dt>${esc(key)}</dt><dd>${esc(v)}</dd>`)
    .join('')}</dl>`;
const tasks = (brief) =>
  brief.tasks
    .map(
      (t) => `<article><h4>${roleName(t.owner)}</h4>
    <code>${esc(t.paths.join(', '))}</code><p>${esc(t.instructions)}</p><small>${esc(t.criteria.join(' · '))} · ${esc(t.check)} · After ${(t.depends_on || []).map(roleName).join(', ') || 'brief approval'}</small></article>`,
    )
    .join('');
function storyCard(story) {
  return `<p class="lead">${esc(story.outcome)}</p><h4>Acceptance criteria</h4>
    <ul class="criteria">${story.criteria.map((c) => `<li><code>${esc(c.id)}</code><span>${esc(c.expected)}</span></li>`).join('')}</ul>
    ${story.exclusions.length ? `<p class="excluded">Out of scope <span>${esc(story.exclusions.join(', '))}</span></p>` : ''}`;
}
function handoff(d) {
  switch (d.role) {
    case 'researcher':
      return blocks([...d.observations, ...d.questions]);
    case 'story-writer':
      return storyCard(d);
    case 'project-manager':
      return `<p>${esc(d.interface)}</p>${tasks(d)}${fields([
        ['Risk', d.risk],
        ['Rollback', d.rollback],
      ])}`;
    case 'test-verifier':
      return checkList(d);
    case 'validator':
      return findings(d);
    default:
      return `<h4>${esc(d.paths.join(', '))}</h4><p>${esc(d.summary)}</p>${fields([
        ['Interface', d.interface],
        ['Checks', d.checks.join(', ')],
        ['Snapshot', d.candidate],
      ])}`;
  }
}
function overview() {
  const gate = run.gate;
  const story = doc('story-writer');
  const primary = (action, label, sign = 'check') => button(action, label, sign, 'primary');
  const revision = `<span class="rev">Revision ${run.history?.length ?? run.used}</span>`;
  let title = '',
    body = '',
    actions = '';
  if (run.active) {
    title =
      'Running ' +
      ((run.parallel || []).map(roleName).join(' and ') || roleName(run.stage)).toLowerCase();
    body = `<p>The coordinator will pause at the next decision. You can inspect agents while it runs.</p>`;
  } else if (run.interrupted) {
    title = 'Run interrupted';
    body = '<p>Continue from the latest checkpoint. This may repeat an unfinished assignment.</p>';
    actions = primary('resume', 'Resume run', 'play');
  } else if (gate === 'story') {
    title = 'Review user story';
    body = storyCard(story);
  } else if (gate === 'brief') {
    title = 'Review technical brief';
    body = handoff(doc('project-manager'));
  } else if (gate === 'question') {
    title = 'Choose export scope';
    body = handoff(doc('researcher'));
    actions = primary('answer', 'Choose scope', 'arrow');
  } else if (gate === 'budget') {
    title = 'Attempt budget reached';
    body = `<p>All ${run.budget} attempts have been used. Extend the limit to continue with ${roleName(run.stage)}.</p>`;
    actions = primary('extend', 'Extend budget', 'plus');
  } else if (gate === 'blocked') {
    title = roleName(run.stage) + ' paused';
    body = blocks([
      run.attempts.findLast((a) => a.role === run.stage && a.problem)?.problem ||
        'Check the last assignment.',
    ]);
    actions = primary('retry', 'Retry assignment', 'retry');
  } else if (run.stage === 'built') {
    title = 'Build ready';
    body =
      '<p>The engineers finished their changes. Inspect the diff before running the test verifier and validator.</p>';
    actions = primary('verify', 'Start verification', 'play');
  } else if (gate === 'review' || run.stage === 'complete') {
    title = gate ? 'Review candidate' : 'Run completed';
    body = `<p>${esc(story.outcome)}</p>${findings(doc('validator'))}
      ${run.mode === 'demo' ? '<p>Simulated changes and results. No files were written.</p>' : ''}
      ${gate && !run.ready ? '<div class="warning">Approval blocked. Review the evidence and unresolved findings.</div>' : ''}
      ${checkList(doc('test-verifier'))}`;
    if (!gate && run.patch) actions = primary('download', 'Download patch', 'download');
  } else if (run.stage === 'planned') {
    title = 'Planning complete';
    body = handoff(doc('project-manager'));
  } else {
    title = 'Run cancelled';
    body = '<p>The saved agent outputs and decisions are still available.</p>';
  }
  if (['story', 'brief', 'review'].includes(gate)) {
    if (gate !== 'review' || run.ready)
      actions = primary('approve', gate === 'review' ? 'Approve changes' : 'Approve ' + gate);
    actions += button('revise', 'Request changes', 'edit');
  }
  if (gate) actions += button('cancel', 'Cancel run', '', 'text danger');
  const info = run.problem ? `<div class="warning">${esc(run.problem)}</div>` : '';
  const changeLink = run.changed
    ? `<a class="inline" href="${link(run, 'changes')}">${icon('changes', 16)} Review changes ${icon('arrow', 14)}</a>`
    : '';
  return `<div class="row"><h2>${esc(title)}</h2>${revision}</div>${info}${body}${changeLink}
     ${actions ? `<div class="actions">${actions}</div>` : ''}`;
}
function files() {
  if (run.patch) return [...run.patch.matchAll(/^\+\+\+ b\/(.+)$/gm)].map((m) => m[1]);
  return [...new Set(currentHandoffs().flatMap((h) => h.document.paths || []))];
}
function changes() {
  if (!run.changed)
    return empty(
      'changes',
      'No changes yet',
      'File changes appear after the technical brief is approved and the engineers finish their assignments.',
    );
  if (!run.patch) {
    if (run.mode !== 'demo') return blocks([run.problem || 'No current diff available.']);
    return (
      '<h2>Simulated changes</h2><p>The offline demo records summaries only.</p>' +
      currentHandoffs()
        .filter((h) => h.document.paths)
        .map((h) => `<article>${handoff(h.document)}</article>`)
        .join('')
    );
  }
  const parts = run.patch.trimEnd().split(/(?=^--- (?:a\/|\/dev\/null))/gm);
  return `<div class="row"><h2>File changes</h2>${run.stage === 'complete' ? button('download', 'Download patch', 'download') : ''}</div>
    ${parts
      .map((diff) => {
        const lines = diff.split('\n');
        const adds = lines.slice(2).filter((l) => l.startsWith('+')).length;
        const subs = lines.slice(2).filter((l) => l.startsWith('-')).length;
        return `<details open class="diff"><summary><code>${esc(lines[1]?.slice(6))}</code>
      <b class="green">+${adds}</b> <b class="red">−${subs}</b></summary>
      <pre>${lines
        .slice(2)
        .map(
          (l) =>
            `<span class="${l[0] === '+' ? 'add' : l[0] === '-' ? 'del' : l.startsWith('@@') ? 'hunk' : ''}">${esc(l)}\n</span>`,
        )
        .join('')}</pre></details>`;
      })
      .join('')}`;
}
function findings(d) {
  if (!d) return '';
  return d.findings.length
    ? d.findings
        .map(
          (f) => `<article>${badge(f.severity === 'blocking' ? 'red' : 'amber', f.severity)}
    <h4>${esc(f.criterion)} · ${roleName(f.owner)}</h4><p>${esc(f.evidence)}</p><p>${esc(f.correction)}</p></article>`,
        )
        .join('')
    : `<p class="success">${icon('circle')} Validator found no issues.</p>`;
}
function checkList(report) {
  const revision = run.history.find((h) => h.document === report)?.revision;
  const story = run.history.findLast(
    (h) => h.revision < revision && h.document.role === 'story-writer',
  )?.document;
  return (
    report.results
      .map(
        (r) => `<article><div class="row"><strong>${esc(r.criterion)}</strong>
    ${badge(r.result === 'pass' ? 'green' : 'red', r.result)}</div>
    <p>${esc(story?.criteria.find((c) => c.id === r.criterion)?.expected)}</p>
    <p>${esc(r.observed)}</p><code>${esc(r.test)}</code></article>`,
      )
      .join('') +
    report.checks
      .map(
        (c) =>
          `<article><div class="row"><strong>${esc(c.name)}</strong>${badge(c.exit_code === 0 ? 'green' : 'red', 'exit ' + c.exit_code)}</div><p>${esc(c.observation)}</p></article>`,
      )
      .join('') +
    fields([['Candidate', report.candidate]])
  );
}
function checks() {
  const report = doc('test-verifier');
  if (report && agentStatus('test-verifier')[0] === 'green') {
    const validator = agentStatus('validator')[0] === 'green' ? doc('validator') : null;
    return `<h2>Verification evidence</h2>${findings(validator)}${checkList(report)}`;
  }
  const passed = currentHandoffs().filter((h) => h.document.checks?.length);
  return passed.length
    ? `<h2>Engineering checks</h2>${passed.map((h) => `<article><strong>${roleName(h.document.role)}</strong><p>${esc(h.document.checks.join(', '))} passed</p></article>`).join('')}`
    : empty(
        'circle',
        'No verification results yet',
        'Checks appear as each implementation is tested.',
      );
}
function decisions() {
  if (!run.decisions.length)
    return empty(
      'approvals',
      'No decisions yet',
      'Your approvals, revisions and comments will appear here.',
    );
  return (
    '<h2>Decision history</h2>' +
    [...run.decisions]
      .reverse()
      .map(
        (d) => `<article><div class="row">
    <h4>${gates[d.gate]} · ${esc(d.action)}</h4><small>Revision ${d.revision}</small></div>
    ${fields([
      ['Operator', d.actor],
      ['Recorded', formatDate(d.at)],
      ['Comment', d.comment],
      ['Scope', d.scope],
      ['Budget', d.budget],
      ['Candidate', d.candidate],
    ])}</article>`,
      )
      .join('')
  );
}
function agentDetail(i) {
  const a = data.agents[i];
  const attempts = run?.attempts.filter((t) => t.role === a.role) || [];
  const records = run?.history?.filter((h) => h.document.role === a.role) || [];
  return `<div class="row">${bot(i)}${badge(...agentStatus(a.role))}</div>
    <p>${esc(a.description || a.problem)}</p>
    ${fields([
      ['Persona', '.codex/agents/' + a.name + '.toml'],
      ['Model', a.model],
      ['Effort', a.effort],
      ['Revision', a.revision?.slice(0, 12)],
      ['Run', run ? modes[run.mode] : null],
    ])}
    ${products.agentScope(run, a.role, data.products)}
    ${a.role === 'database' && run?.optimization ? '<h4>Query optimization</h4>' + fields(Object.entries(run.optimization)) : ''}
    ${attempts
      .map(
        (
          t,
          n,
        ) => `<details><summary>Attempt ${n + 1} · ${t.problem ? 'Failed' : 'Completed'}</summary>
    ${fields([
      ['Repository', t.repository],
      ['Assignment', t.task],
      ['Problem', t.problem],
      ['Subagent', t.subagent_id],
      ['Model', t.reported_model || t.model],
      ['Persona', t.persona_revision?.slice(0, 12)],
      ...Object.entries(t.usage || {}).map(([k, v]) => [k.replaceAll('_', ' '), v]),
    ])}</details>`,
      )
      .join('')}
    ${records
      .slice()
      .reverse()
      .map(
        (h) => `<article><h3>Handoff #${h.revision}</h3>
      <small>${formatDate(run.times[h.revision])}${h.inputs.length ? ' · Inputs ' + h.inputs.join(', ') : ''}</small>${handoff(h.document)}</article>`,
      )
      .join('')}
    ${!records.length && run?.kind !== 'product' ? '<p>No handoff recorded yet.</p>' : ''}`;
}

function openDialog(title, html, action = null, submit = 'Confirm', live = '') {
  modal.dataset.live = live;
  modalTarget = run ? { id: run.id, version: run.version, ticket: run.ticket } : null;
  modal.innerHTML = `<div class="dialog-head row"><h2>${esc(title)}</h2>${tool('close', 'Close dialog', 'close')}</div>
    <form data-task="${action || ''}"><div class="dialog-body">${html}<p id="form-error" role="alert"></p></div>
    ${action ? `<div class="dialog-actions">${button('close', 'Back')}<button type="submit" class="btn ${action === 'cancel' ? 'destructive' : 'primary'}">${esc(submit)}</button></div>` : ''}</form>`;
  modal.querySelectorAll('button[data-action]').forEach((b) => (b.type = 'button'));
  modal.showModal();
  modal.scrollTop = 0;
}
const products = productViews({
  esc,
  badge,
  button,
  fields,
  roleName,
  storyCard,
  decisions,
  status,
  openDialog,
});
function chooseProduct() {
  const p = data.products.find((p) => p.name === $('#product-choice').value);
  $('#repo-selection').innerHTML = p
    ? products.selection(p)
    : '<p>Save a product in Products first.</p>';
}
function newRun(productName) {
  openDialog(
    'New run',
    `<label>Run name<input name="label" maxlength="80" placeholder="Export filtered results as CSV"></label>
    <label>Workflow<select name="mode" id="mode"><option value="demo">Offline demo</option>
    <option value="build">Codex build</option><option value="plan">Codex plan · Planning only</option>
    <option value="product-plan">Product plan</option><option value="product-build">Product patches</option></select></label>
    ${products.options(data.products)}
    <div class="sample"><div id="fixed-request"><h4>Fixed request · filtered-results</h4>
    <p>Let users export filtered results as CSV.</p></div><small id="mode-note"></small></div>
    <div class="pair"><label>Attempt budget<input type="number" name="budget" min="1" max="1000" value="7" required></label>
    <label id="timeout">Timeout (seconds)<input name="timeout" type="number" min="1" max="3600" value="240" required></label></div>
    <label class="checkbox" id="db-option"><input type="checkbox" id="sqlite" name="sqlite"> Add indexed SQLite storage and query optimization</label>
    <label class="checkbox" id="defect"><input type="checkbox" name="short"> Simulate a truncated export</label>`,
    'new',
    'Start run',
  );
  if (productName) {
    $('#mode').value = 'product-plan';
    $('#product-choice').value = productName;
  }
  chooseProduct();
  configureMode();
}
function configureMode() {
  const mode = $('#mode').value;
  const product = mode.startsWith('product-');
  $('#product-fields').hidden = !product;
  $('#fixed-request').hidden = product;
  $('[name=request]').required = product;
  $('[name=label]').placeholder = product ? 'Optional run name' : 'Export filtered results as CSV';
  $('#mode-note').textContent = product
    ? 'Shares selected metadata and listed committed files with hosted Codex and saves them locally. Links alone support planning. Existing patch targets require local Git roots. Project tests will not run.'
    : mode === 'demo'
      ? 'Uses scripted handoffs. No model calls or file changes.'
      : 'Uses Docker and your signed-in Codex CLI. GPT-6.3 Astra receives the bundled sample and handoffs for hosted inference. This uses your account quota.';
  $('#timeout').hidden = mode === 'demo';
  $('#defect').hidden = mode !== 'demo';
  $('#db-option').hidden = mode !== 'build';
  $('[name=budget]').value =
    mode === 'product-build'
      ? 12
      : mode.endsWith('plan')
        ? 3
        : mode === 'build' && $('#sqlite').checked
          ? 9
          : 7;
}
function decision(action) {
  if (run.kind === 'product' && ['approve', 'revise'].includes(action))
    return products.decide(run, action);
  const other = run.scope === 'all' ? 'page' : 'all';
  const scopeName = other === 'page' ? 'the 20 visible rows' : 'all 300 matching rows';
  const approval = {
    story: 'Approval sends this story to the project manager for a technical brief.',
    brief:
      run.mode === 'plan'
        ? 'This finishes the planning run.'
        : run.mode === 'demo'
          ? 'This runs the simulated engineers, verifier and validator.'
          : 'This authorizes the assigned engineers to propose changes to the bundled sample.',
    review:
      run.mode === 'demo'
        ? 'This completes the offline demo.'
        : 'This approves the exact candidate for local export. GitHub publication requires separate authorization in the CLI.',
  }[run.gate];
  const [title, copy, options, confirm] = {
    approve: [
      'Approve ' + { story: 'story', brief: 'brief', review: 'changes' }[run.gate],
      approval,
      run.gate === 'review' ? fields([['Candidate', doc('test-verifier')?.candidate]]) : '',
      'Confirm approval',
    ],
    revise: [
      'Request changes',
      `Change export scope to ${scopeName}. The story will be rewritten and require fresh approval. Only scope changes are supported in this pilot.`,
      `<input type="hidden" name="scope" value="${other}">`,
      'Revise story',
    ],
    answer: [
      'Choose export scope',
      'Which matching records should be exported?',
      '<label>Scope<select name="scope"><option value="all">All 300 matching rows</option><option value="page">The 20 visible rows</option></select></label>',
      'Submit answer',
    ],
    extend: [
      'Extend budget',
      'Increase the total attempt limit and resume the next assignment.',
      `<label>New total<input type="number" name="budget" min="${run.budget + 1}" max="1000" value="${Math.max(7, run.budget + 1)}" required></label>`,
      'Extend and resume',
    ],
    cancel: [
      'Cancel run',
      'This ends the run and keeps its history. This decision cannot be undone.',
      '',
      'Cancel run',
    ],
    retry: [
      'Retry assignment',
      'Resume ready work with Codex. Each attempt counts toward the budget.',
      '',
      'Retry',
    ],
    resume: [
      'Resume run',
      'Continue the saved run. An interrupted assignment may need to run again.',
      '',
      'Resume',
    ],
    verify: [
      'Start verification',
      'The test verifier and validator will review the candidate. Blocking findings can trigger up to two repair rounds within the attempt budget.',
      '',
      'Start verification',
    ],
  }[action];
  openDialog(
    title,
    `<small>#${short(run.id)} · Revision ${run.history?.length ?? run.used}</small><p>${esc(copy)}</p>${options}
    ${['verify', 'resume'].includes(action) ? '' : '<label>Decision note (optional)<textarea name="comment" placeholder="Add context to the decision history" rows="3" maxlength="2000"></textarea></label>'}`,
    action,
    confirm,
  );
}
function focusTask() {
  goToTask = false;
  const target = $('.review');
  if (!target) return;
  target.tabIndex = -1;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: 'start' });
}

function inspector(key) {
  if (key === 'events') return events();
  if (key === 'repairs') {
    const { repairs, limit, stopped } = run.flow;
    let result = `<p>The validator routes the first blocking finding to its owner. Engineering fixes go straight to the test verifier. The validator then reviews the new evidence. A repeated finding or ${limit} repair rounds ends automatic repairs.</p>`;
    if (stopped) result += `<p class="warning">${esc(stopped)}. Approval is blocked.</p>`;
    if (!repairs.length) return result + '<p>No repairs for the current brief.</p>';
    return (
      result +
      repairs
        .map((r, i) => {
          const item = run.history.find((h) => h.revision === r.revision)?.document;
          const finding = item?.findings.find((f) => f.severity === 'blocking');
          const recheck = run.history.find((h) => h.revision === r.rechecked)?.document;
          const failed = recheck?.findings.some((f) => f.severity === 'blocking');
          const state = recheck
            ? failed
              ? badge('red', 'Still blocked')
              : badge('green', 'Passed recheck')
            : run.stage === 'cancelled'
              ? badge('grey', 'Cancelled')
              : run.active
                ? badge('blue', 'In progress')
                : badge('amber', 'Paused');
          return `<article><div class="trace-title"><h3>Repair ${i + 1} · ${esc(r.criterion)}</h3>${state}</div>
        <p>Validator → ${roleName(r.owner)}${r.owner === 'test-verifier' ? '' : ' → Test verifier'} → Validator</p>
        ${fields([
          ['Finding', finding?.evidence],
          ['Correction', finding?.correction],
          ['Routed', `#${r.revision} · ${formatTime(run.times[r.revision])}`],
          [
            'Rechecked',
            r.rechecked ? `#${r.rechecked} · ${formatTime(run.times[r.rechecked])}` : null,
          ],
        ])}
        ${button('agent-' + roles.indexOf(r.owner), 'Inspect ' + roleName(r.owner), 'arrow', 'text')}</article>`;
        })
        .join('')
    );
  }
  if (key === 'revisions' || key.startsWith('gate-')) {
    const gate = key.slice(5);
    const description = {
      question: 'Select the rows the CSV should contain before the story writer starts.',
      story: 'The approved story goes to the project manager for a technical brief.',
      brief:
        run.mode === 'plan'
          ? 'Approving the brief completes the plan.'
          : 'Approval authorizes the engineering assignments.',
      built:
        'After all assigned engineers finish, inspect the diff and start verification from Overview.',
      review: 'Final approval requires passing checks and no blocking findings.',
    };
    if (gate === 'built') {
      const first = currentHandoffs().find((h) => h.document.role === 'test-verifier');
      return (
        blocks([description.built]) +
        (first
          ? fields([
              ['First report', `#${first.revision} · ${formatTime(run.times[first.revision])}`],
            ])
          : '') +
        (run.stage === 'built' && !run.active
          ? button('goto-task', 'Review build', 'arrow', 'primary')
          : '')
      );
    }
    const revisions = key === 'revisions';
    const history = run.decisions.filter((d) =>
      revisions ? d.action === 'revise' : d.gate === gate,
    );
    const intro = revisions
      ? 'A scope change returns the run to the story writer. The new story and brief need fresh approvals.'
      : description[gate];
    return (
      blocks([intro]) +
      (run.gate === gate ? button('goto-task', 'Review decision', 'arrow', 'primary') : '') +
      (history.length
        ? history
            .slice()
            .reverse()
            .map(
              (d) => `<article><h3>${gates[d.gate]} · ${esc(d.action)}</h3>
       ${fields([
         ['Revision', d.revision],
         ['Operator', d.actor],
         ['Recorded', formatDate(d.at)],
         ['Scope', d.scope],
         ['Note', d.comment],
       ])}</article>`,
            )
            .join('')
        : '<p>No decisions recorded yet.</p>')
    );
  }
  return agentDetail(Number(key));
}

function handle(action) {
  if (action === 'compact' || action === 'graph') {
    compact = action === 'compact';
    localStorage.setItem('factory-view', action);
    render();
    return;
  }
  if (action === 'goto-task') {
    modal.close();
    if (tab === 'overview') focusTask();
    else {
      goToTask = true;
      location.hash = link(run);
    }
    return;
  }
  if (action === 'repairs' || action === 'revisions' || action.startsWith('gate-')) {
    const title =
      action === 'repairs'
        ? 'Repair loops'
        : action === 'revisions'
          ? 'Scope revisions'
          : gateNames[action.slice(5)];
    return openDialog(title, inspector(action), null, '', action);
  }
  if (action === 'nav') {
    document.body.classList.toggle('nav-open');
    return;
  }
  if (action === 'close') return modal.close();
  if (action === 'new') return newRun();
  if (action === 'add-product') return products.edit();
  if (action.startsWith('edit-product-'))
    return products.edit(data.products.find((p) => 'edit-product-' + p.name === action));
  if (action.startsWith('start-product-')) return newRun(action.slice('start-product-'.length));
  if (action === 'add-repo') {
    $('#repo-list').insertAdjacentHTML('beforeend', products.repoFields());
    return $('#repo-list .repo-fields:last-child input').focus();
  }
  if (action === 'dismiss') {
    dismissed = data.failure?.id;
    render();
    return;
  }
  if (action === 'copy') {
    navigator.clipboard.writeText(selected).then(
      () => notify('Run ID copied'),
      () => notify(selected),
    );
    return;
  }
  if (action === 'more') {
    openDialog(
      'Run options',
      `<p>${esc(run.request)}</p>
      ${fields([
        ['Run ID', run.id],
        ['Workflow', modes[run.mode]],
        ['Repository', run.repository],
        ['Started', formatDate(run.started)],
        ['Budget', run.used + ' of ' + run.budget],
      ])}
      <div class="actions">${button('copy', 'Copy run ID', 'copy')}${run.gate ? button('cancel', 'Cancel run', 'stop', 'danger') : ''}</div>`,
    );
    return;
  }
  if ((action === 'download' || action.startsWith('patch-')) && run.stage === 'complete') {
    const id = action.startsWith('patch-') ? action.slice(6) : '';
    const patch = id ? run.patches[id] : run.patch;
    const url = URL.createObjectURL(new Blob([patch], { type: 'text/plain' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = id ? id + '.patch' : 'candidate-' + run.id.slice(0, 8) + '.patch';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return;
  }
  if (action === 'guide')
    return openDialog(
      'Operator guide',
      `<h3>Start a run</h3>
    <p>Choose Offline demo for scripted decisions, Codex plan for a technical brief, or Codex build for implementation and verification. All three use the filtered-results CSV pilot.</p>
    <h3>Read the graph</h3><p>Arrows follow the run from left to right, then back across the second row. Select a robot for handoffs or a diamond for a decision. Purple dashed paths show possible returns. Solid purple marks a route the run took. The graph updates when LangGraph saves a checkpoint.</p>
    <h3>Work across repositories</h3><p>Use Products to register clients, services and libraries. Choose Product plan for architecture decisions or Product patches to generate changes against the listed Git files. Review new repository proposals before approving the brief.</p>
    <h3>Review decisions</h3><p>Choose a scope, then approve or revise the story and technical brief. Run verification on a finished build. Inspect Changes and Checks before final approval.</p>
    <h3>Local workspace</h3><p>The CLI and browser share a SQLite database. Use one operator at a time. Product revision requests are shared with Codex. Other notes stay local.</p>
    <code>uv run --locked factory ui</code>`,
    );
  if (action === 'events') return openDialog('Run activity', events(), null, '', 'events');
  if (action.startsWith('agent-')) {
    const i = Number(action.slice(6));
    return openDialog(names[i], agentDetail(i), null, '', String(i));
  }
  decision(action);
}
modal.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (locked) return;
  const fields = new FormData(e.target);
  const action = e.target.dataset.task;
  if (!action) return;
  if (action === 'save-product') {
    locked = true;
    try {
      await api('products', products.editorPayload(e.target));
      modal.close();
      await refresh(true);
      notify('Product saved');
    } catch (err) {
      $('#form-error').textContent = err.message;
      $('#form-error').scrollIntoView();
    } finally {
      locked = false;
    }
    return;
  }
  const starting = action === 'new';
  const body = starting
    ? {
        label: fields.get('label'),
        mode: fields.get('mode'),
        ...(fields.get('mode').startsWith('product-')
          ? {
              product_name: fields.get('product'),
              catalog_version: fields.get('version'),
              request: fields.get('request'),
              repositories: fields.getAll('repos'),
            }
          : {}),
        budget: Number(fields.get('budget')),
        timeout: Number(fields.get('timeout')),
        with_database: fields.get('mode') === 'build' && fields.has('sqlite'),
        short_export: fields.get('mode') === 'demo' && fields.has('short'),
      }
    : {
        ...modalTarget,
        action,
        scope: fields.get('scope'),
        comment: fields.get('comment') || '',
        budget: fields.has('budget') ? Number(fields.get('budget')) : null,
      };
  locked = true;
  const submit = e.target.querySelector('[type=submit]');
  submit.disabled = true;
  try {
    const result = await api(starting ? 'runs' : 'actions', body);
    modal.close();
    dismissed = null;
    if (location.hash !== link(result)) location.hash = link(result);
    else await refresh(true);
    notify(starting ? 'Run submitted' : 'Action submitted');
  } catch (err) {
    $('#form-error').textContent = err.message;
    await refresh(true);
  } finally {
    locked = false;
    submit.disabled = false;
  }
});
document.addEventListener('click', (e) => {
  const button = e.target.closest('[data-action]');
  if (button?.dataset.action === 'remove-repo') {
    if ($('#repo-list').children.length > 1) button.closest('fieldset').remove();
    else notify('A product needs at least one repository.');
    return;
  }
  if (button) handle(button.dataset.action);
  if (e.target.closest('#sidebar a')) document.body.classList.remove('nav-open');
});
document.addEventListener('change', (e) => {
  if (['mode', 'sqlite'].includes(e.target.id)) configureMode();
  if (e.target.id === 'product-choice') chooseProduct();
  if (e.target.id === 'agent-run') location.hash = '#agents/' + e.target.value;
});
document.addEventListener('input', (e) => {
  if (e.target.id === 'filter') filterList(e.target.value);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') document.body.classList.remove('nav-open');
});
window.addEventListener('hashchange', navigate);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refresh(true);
  else {
    clearTimeout(nextRefresh);
    pending?.abort();
  }
});
navigate();
