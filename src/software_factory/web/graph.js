import { bot, icon } from './art.js';

export const gateNames = {
  question: 'Export scope',
  story: 'Story approval',
  brief: 'Brief approval',
  built: 'Start verification',
  review: 'Final approval',
};
const symbols = {
  question: 'message',
  story: 'approvals',
  brief: 'approvals',
  built: 'play',
  review: 'approvals',
};
const approvalRole = {
  question: 'researcher',
  story: 'story-writer',
  brief: 'project-manager',
  review: 'validator',
};

function gateState(run, key, current) {
  if (key === run.stage) {
    if (run.active) return ['blue', 'Updating'];
    if (key === 'review' && !run.ready) return ['red', 'Blocked'];
    return ['amber', key === 'built' ? 'Ready' : 'Waiting'];
  }
  if (
    key === 'built' &&
    (current.some((h) => h.document.role === 'test-verifier') ||
      ['test-verifier', 'validator'].includes(run.stage))
  )
    return ['green', 'Started'];
  const handoff = current.findLast((h) => h.document.role === approvalRole[key]);
  const choice = handoff && run.decisions.find((d) => d.gate === key && d.revision === handoff.revision);
  if (choice?.action === 'approve') return ['green', 'Approved'];
  if (choice?.action === 'answer') return ['green', 'Answered'];
  return ['grey', run.stage === 'cancelled' ? 'Cancelled' : 'Pending'];
}

export function switchView(compact) {
  return `<div class="view-select" role="group" aria-label="Workflow view">
    <button aria-pressed="${!compact}" data-action="graph">${icon('flow', 15)}Graph</button>
    <button aria-pressed="${compact}" data-action="compact">${icon('layers', 15)}Compact</button></div>`;
}

export function graph(run, roles, names, agentStatus, current) {
  const { path, repairs, limit, stopped } = run.flow;
  const steps = path.slice(0, -1);
  const turn = steps.indexOf('brief') + 1;
  const last = repairs.at(-1);
  const inRepair = last && !last.rechecked && run.stage !== 'cancelled';
  const target = run.gate || run.stage;
  const revisions = run.decisions.filter((d) => d.action === 'revise');
  function node(key) {
    const i = roles.indexOf(key);
    const agent = i !== -1;
    const label = agent ? names[i] : gateNames[key];
    const [color, state] = agent ? agentStatus(key) : gateState(run, key, current);
    const selected = run.stage === key;
    const glyph = agent ? bot(i) : `<span class="diamond">${icon(symbols[key], 19)}</span>`;
    return `<button class="step ${color} ${agent ? 'worker' : 'gate'}" data-step="${key}"
      data-action="${agent ? 'agent-' + i : 'gate-' + key}" aria-label="${label}, ${state}"
      ${selected ? 'aria-current="step"' : ''}>
      ${glyph}<strong>${label}</strong>
      <small>${color === 'green' ? icon('check', 13) : '<i></i>'}${state}</small>
    </button>`;
  }
  const focus =
    {
      budget: 'Budget reached',
      blocked: 'Assignment failed',
      cancelled: 'Run cancelled',
      complete: 'Run completed',
      planned: 'Planning complete',
    }[target] ||
    gateNames[target] ||
    names[roles.indexOf(target)];
  const action = run.gate || run.stage === 'built' || run.interrupted;
  const secondary = run.interrupted
    ? 'Interrupted'
    : inRepair
      ? 'Repair ' + repairs.length
      : run.active
        ? 'In progress'
        : stopped;
  const repairText =
    stopped ||
    (inRepair
      ? `Repair ${repairs.length} · ${names[roles.indexOf(last.owner)]}`
      : `Repair loops · ${repairs.length}/${limit}`);
  return `<section class="card workflow" aria-label="LangGraph workflow">
    <div class="row workflow-head"><h2>LangGraph workflow</h2>${switchView(false)}</div>
    <div class="canvas-frame">
    <div class="canvas ${run.mode}">
      <svg class="routes" aria-hidden="true"></svg>
      <div class="lane">${steps.slice(0, turn).map(node).join('')}</div>
      <button class="route-label" data-action="${last && last.owner !== 'test-verifier' ? 'repairs' : 'revisions'}">${last && last.owner !== 'test-verifier' ? 'Recheck' : 'Revise scope'}</button>
      ${run.mode === 'build' ? '<button class="route-label return" data-action="repairs">Repair loop</button>' : ''}
      ${turn < steps.length ? `<div class="lane reverse">${steps.slice(turn).map(node).join('')}</div>` : ''}
    </div></div>
    <div class="graph-bar">
      <div class="where" role="status">${icon(action ? 'clock' : 'activity', 16)}
      ${action ? `<button data-action="goto-task" aria-label="Go to ${focus}">${focus}${icon('arrow', 15)}</button>` : focus}
      ${secondary ? `<span>${secondary}</span>` : ''}</div>
      <div class="loop-links">
        <button data-action="revisions">${icon('edit', 14)} Scope revisions · ${revisions.length}</button>
        ${run.mode === 'build' ? `<button data-action="repairs" class="${inRepair ? 'repairing' : ''}">${icon('retry', 15)}${repairText}</button>` : ''}
      </div>
    </div>
  </section>`;
}

// Route the arrows from the actual node rectangles so text scaling, sidebar
// changes and the narrow, single-column layout all use the same graph.
let observer;
export function connectGraph(run) {
  observer?.disconnect();
  const canvas = document.querySelector('.canvas');
  if (!canvas) return;
  const draw = () => drawRoutes(canvas, run);
  observer = new ResizeObserver(draw);
  observer.observe(canvas);
  draw();
}

function drawRoutes(canvas, run) {
  const bounds = canvas.getBoundingClientRect();
  const nodes = {};
  for (const el of canvas.querySelectorAll('[data-step]')) {
    const rect = el.getBoundingClientRect();
    const left = rect.left - bounds.left,
      top = rect.top - bounds.top;
    nodes[el.dataset.step] = {
      left,
      top,
      right: left + rect.width,
      bottom: top + rect.height,
      x: left + rect.width / 2,
      y: top + rect.height / 2,
      done: el.classList.contains('green'),
    };
  }
  const svg = canvas.querySelector('.routes');
  const narrow = nodes.researcher.y !== nodes['story-writer'].y;
  const colors = {
    next: '#abb9d2',
    done: '#20af87',
    active: '#5965f3',
    revise: '#9b91cc',
    repair: '#7752d5',
  };
  let html = `<defs>${Object.entries(colors)
    .map(
      ([kind, c]) =>
        `<marker id="tip-${kind}" orient="auto" markerWidth="7" markerHeight="8" refX="6" refY="4" markerUnits="userSpaceOnUse"><path d="M0 0L7 4L0 8Z" fill="${c}"/></marker>`,
    )
    .join('')}</defs>`;
  function edge(from, to, path, kind, live = false) {
    html += `<path data-from="${from}" data-to="${to}" d="${path}" class="wire ${kind} ${live ? 'moving' : ''}" stroke="${colors[kind]}" marker-end="url(#tip-${kind})"/>`;
  }
  const steps = Object.keys(nodes);
  const tasks = run.history.findLast(h => h.document.role === 'project-manager')?.document.tasks;
  const builders = steps.filter(s => ['database','frontend','backend'].includes(s));
  const parents = new Map(builders.map(role => {
    const deps = tasks?.find(t => t.owner === role)?.depends_on ??
      (role === 'backend' && nodes.database ? ['database'] : []);
    return [role, deps.length ? deps : ['brief']];
  }));
  if (builders.length) {
    parents.set(nodes.built ? 'built' : 'test-verifier',
      builders.filter(role => !builders.some(other => parents.get(other).includes(role))));
  }
  for (const [i, to] of steps.entries()) {
    if (!i) continue;
    for (const from of parents.get(to) || [steps[i - 1]]) {
      const a = nodes[from],
        b = nodes[to];
      const live =
        run.active &&
        (to === run.stage || (run.parallel || []).includes(to)) &&
        (to === 'validator' || !run.flow.repairs.some((r) => !r.rechecked));
      const kind = live ? 'active' : a.done && (b.done || to === run.stage) ? 'done' : 'next';
      const skip = Math.abs(steps.indexOf(from) - i) > 1;
      const path = skip && narrow
        ? `M${a.right} ${a.y} H${a.right + 11} V${b.y} H${b.right + 3}`
        : skip && from === 'brief'
          ? `M${a.x} ${a.bottom} V${b.top - 11} H${b.x} V${b.top - 3}`
          : skip
            ? `M${a.x} ${a.bottom} V${a.bottom + 11} H${b.x} V${b.bottom + 3}`
            : a.y !== b.y
          ? `M${a.x} ${a.bottom} V${b.top - 3}`
          : a.x < b.x
            ? `M${a.right} ${a.y} H${b.left - 3}`
            : `M${a.left} ${a.y} H${b.right + 3}`;
      edge(from, to, path, kind, live);
    }
  }

  // Use a shared return rail with rounded corners. On phones it sits to
  // the side of the steps, keeping every route inside the scrollable canvas.
  function loop(from, to, rail, side, kind, live = false, offset = 0) {
    const a = nodes[from],
      b = nodes[to];
    const start = (n, off) =>
      narrow ? [n.y + off, side > 0 ? n.right : n.left] : [n.x + off, side > 0 ? n.bottom : n.top];
    const [x, y] = start(a, offset),
      [tx, ty] = start(b, 0);
    const point = (p, q) => (narrow ? `${q} ${p}` : `${p} ${q}`);
    const direction = Math.sign(tx - x);
    const r = 9;
    const path = `M${point(x, y)} L${point(x, rail - side * r)}
      Q${point(x, rail)} ${point(x + direction * r, rail)}
      L${point(tx - direction * r, rail)} Q${point(tx, rail)} ${point(tx, rail - side * r)}
      L${point(tx, ty + side * 3)}`;
    edge(from, to, path, kind, live);
  }
  const last = run.flow.repairs.at(-1);
  const mid = narrow ? nodes.story.left - 20 : nodes.story.bottom + 22;
  const tail = narrow ? nodes.story.right + 20 : nodes.validator?.bottom + 24;
  const fromGate = run.decisions.findLast((d) => d.action === 'revise')?.gate;
  if (!last || last.owner === 'test-verifier') {
    for (const gate of ['story', 'brief']) {
      loop(
        gate,
        'story-writer',
        mid,
        narrow ? -1 : 1,
        gate === fromGate ? 'repair' : 'revise',
        false,
        gate === 'brief' && !narrow ? -22 : 0,
      );
    }
    if (nodes.review) {
      if (narrow) loop('review', 'story-writer', mid, -1, fromGate === 'review' ? 'repair' : 'revise');
      else {
        const a = nodes.review,
          b = nodes['story-writer'];
        edge(
          'review',
          'story-writer',
          `M${a.x} ${a.top}V${mid + 9} Q${a.x} ${mid} ${a.x + 9} ${mid} H${b.x - 9} Q${b.x} ${mid} ${b.x} ${mid - 9} V${b.bottom + 3}`,
          fromGate === 'review' ? 'repair' : 'revise',
        );
      }
    }
  }
  if (run.mode === 'build') {
    for (const target of ['database', 'backend', 'frontend', 'test-verifier']) {
      if (!nodes[target]) continue;
      loop('validator', target, tail, 1, 'revise');
    }
    for (const repair of run.flow.repairs) {
      const live = run.active && !repair.rechecked;
      loop('validator', repair.owner, tail, 1, 'repair', live && run.stage === repair.owner);
      if (repair.owner !== 'test-verifier') {
        loop(
          repair.owner,
          'test-verifier',
          mid,
          -1,
          'repair',
          live && run.stage === 'test-verifier',
          narrow ? 0 : -22,
        );
      }
    }
  }
  svg.innerHTML = html;
}
