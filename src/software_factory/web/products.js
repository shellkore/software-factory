// Product catalogs are local. Starting a run is the explicit source-sharing step.
export function productViews({
  esc,
  badge,
  button,
  fields,
  roleName,
  storyCard,
  decisions,
  status,
  openDialog,
}) {
  function list(products) {
    return `<section class="heading"><div class="row"><h1>Products</h1>
      ${button('add-product', 'Add product', 'plus', 'primary')}</div>
      <p>Group clients, services and shared libraries. Select the repositories to include each time you start a run.</p></section>
      ${
        products.length
          ? products
              .map(
                (p) => `<section class="card pane product">
        <div class="row"><h2>${esc(p.name)}</h2><div class="inline">
        ${button('edit-product-' + p.name, 'Edit repositories', 'edit')}
        ${button('start-product-' + p.name, 'New product run', 'play', 'primary')}</div></div>
        ${p.repositories.map((r) => repository(r)).join('')}</section>`,
              )
              .join('')
          : '<section class="card pane"><h2>No products yet</h2><p>Add a product and list its repositories. Use HTTPS links for planning or share specific committed files for patch generation.</p></section>'
      }`;
  }

  function repository(r) {
    return `<article><div class="row"><h3>${esc(r.id)}</h3>
      ${badge('grey', r.owners.map(roleName).join(' + '))}</div>
      <p>${esc(r.purpose)}</p>
      ${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.url)}</a>` : ''}
      ${fields([
        ['Git root', r.checkout],
        ['Revision', r.commit],
        ['Files', r.files.join(', ')],
      ])}</article>`;
  }

  function repoFields(r = {}) {
    const owners = r.owners?.length === 2 ? 'both' : r.owners?.[0];
    return `<fieldset class="repo-fields">
      <div class="row"><strong>Repository</strong><button type="button" class="btn" data-action="remove-repo">Remove</button></div>
      <div class="pair"><label>Repository ID<input required pattern="[a-z0-9][a-z0-9_\\-]{0,62}" name="repo-id" placeholder="orders-api" value="${esc(r.id)}"></label>
      <label>Can assign to<select name="owners">
        <option value="backend">Backend</option>
        <option value="frontend" ${owners === 'frontend' ? 'selected' : ''}>Frontend</option>
        <option value="both" ${owners === 'both' ? 'selected' : ''}>Both</option>
      </select></label></div>
      <label>Responsibility<input required name="purpose" placeholder="Owns order state and fulfillment" value="${esc(r.purpose)}"></label>
      <label>HTTPS link<input type="url" name="url" placeholder="https://github.com/org/orders-api" value="${esc(r.url)}"></label>
      <label>Local Git root<input name="checkout" placeholder="Absolute path for code changes" value="${esc(r.checkout)}"></label>
      <label>Allowed files · one relative path per line<textarea rows="3" name="files" placeholder="src/orders.py">${esc(r.files?.join('\n'))}</textarea></label>
    </fieldset>`;
  }

  function edit(p) {
    openDialog(
      p ? 'Edit repositories' : 'Add product',
      `<input type="hidden" name="previous" value="${esc(p?.version)}">
      <label>Product ID<input name="product" placeholder="storefront" required pattern="[a-z0-9][a-z0-9_\\-]{0,62}" value="${esc(p?.name)}" ${p ? 'readonly' : ''}></label>
      <p>Use lowercase IDs. Add an HTTPS link, a local Git root, or both. Local checkouts need an explicit file list. Missing paths can become new files. Exclude secrets.</p>
      <div id="repo-list">${(p?.repositories || [{}]).map(repoFields).join('')}</div>
      ${button('add-repo', 'Add repository', 'plus')}
      <p>Saving stores settings locally. Runs already started keep their original repository list.</p>`,
      'save-product',
      'Save product',
    );
  }

  function options(products) {
    return `<div id="product-fields" hidden>
      <label>Product<select name="product" id="product-choice">${products.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join('')}</select></label>
      <label>Request<textarea name="request" rows="3" maxlength="4000" placeholder="What should this product do?"></textarea></label>
      <h3>Include repositories</h3><div id="repo-selection"></div></div>`;
  }

  function selection(p) {
    return (
      `<input type="hidden" name="version" value="${esc(p.version)}">` +
      p.repositories
        .map(
          (
            r,
          ) => `<label class="checkbox"><input name="repos" type="checkbox" value="${esc(r.id)}" checked>
        <span>${esc(r.id)} · ${esc(r.owners.join(' / '))} <small>${r.checkout ? esc(r.files.join(', ')) : 'Link only'}</small></span></label>`,
        )
        .join('')
    );
  }

  function editorPayload(form) {
    const values = new FormData(form);
    const repositories = Array.from(form.querySelectorAll('.repo-fields'), (group) => {
      const get = (name) => group.querySelector(`[name="${name}"]`).value.trim();
      return {
        id: get('repo-id'),
        purpose: get('purpose'),
        owners: get('owners') === 'both' ? ['frontend', 'backend'] : [get('owners')],
        url: get('url'),
        checkout: get('checkout'),
        files: get('files')
          .split(/\r?\n/)
          .map((x) => x.trim())
          .filter(Boolean),
      };
    });
    return {
      previous: values.get('previous'),
      product: { name: values.get('product'), repositories },
    };
  }

  function task(t, r) {
    const state = r.completed.includes(t.id)
      ? ['green', 'Checked']
      : r.running.includes(t.id)
        ? ['blue', 'Running']
        : ['grey', 'Planned'];
    return `<article><div class="row"><h3>${esc(t.repository)} / ${esc(t.id)}</h3>${badge(...state)}</div>
      <p>${esc(t.instructions)}</p>${fields([
        ['Engineer', roleName(t.owner)],
        ['Files', t.paths.join(', ')],
        ['Depends on', t.depends_on.join(', ') || 'Brief approval'],
        ['Criteria', t.criteria.join(', ')],
        ['Planned check', t.check],
      ])}</article>`;
  }

  function detail(r) {
    const plan = r.brief;
    const actions = [];
    if (r.interrupted) actions.push(button('resume', 'Resume run', 'play', 'primary'));
    if (['story', 'brief', 'review'].includes(r.gate)) {
      actions.push(
        button(
          'approve',
          r.gate === 'review' ? 'Approve patches' : 'Approve ' + r.gate,
          'check',
          'primary',
        ),
        button('revise', 'Request changes', 'edit'),
      );
    }
    if (r.gate === 'budget') actions.push(button('extend', 'Extend budget', 'plus', 'primary'));
    if (r.gate === 'blocked') actions.push(button('retry', 'Retry', 'retry', 'primary'));
    if (r.gate) actions.push(button('cancel', 'Cancel run', 'stop', 'danger'));
    const issues =
      r.gate === 'blocked'
        ? r.attempts
            .slice()
            .reverse()
            .filter((a) => a.problem)
            .slice(0, 1)
        : [];
    return `<section class="heading"><div class="row"><h1>${esc(r.label)}</h1>${badge(...status(r))}</div>
      <p>${esc(r.product)} · ${r.implement ? 'Product patches' : 'Product planning'} · ${r.used} / ${r.budget} attempts</p></section>
      <div class="columns"><section class="card review pane product">
      <h2>${esc({ story: 'Review user story', brief: 'Review repository plan', review: 'Review patches', planned: 'Plan approved', complete: 'Patches approved', cancelled: 'Run cancelled' }[r.stage] || (r.active ? 'Running ' + roleName(r.stage) : 'Product run'))}</h2>
      <p class="lead">${esc(r.request)}</p>
      ${issues.map((a) => `<p class="warning">${esc(a.repository || roleName(a.role))} · ${esc(a.problem)}</p>`).join('')}
      ${r.research ? `<details><summary>Research and questions</summary>${[...r.research.observations, ...r.research.questions].map((s) => `<p>${esc(s)}</p>`).join('')}</details>` : ''}
      ${r.story ? storyCard(r.story) : ''}
      ${
        plan
          ? `<h2>Repository assignments</h2><p>${esc(plan.interface)}</p>
        ${plan.new_repositories
          .map(
            (n) => `<article class="sample"><h3>Proposed repository · ${esc(n.id)}</h3>
        <p>${esc(n.purpose)}</p>${fields([
          ['Owner', roleName(n.owner)],
          ['Reason for split', n.rationale],
        ])}
        <small>Approval covers the proposed boundary. No remote repository will be created.</small></article>`,
          )
          .join('')}
        ${plan.tasks.map((t) => task(t, r)).join('')}
        ${fields([
          ['Risk', plan.risk],
          ['Rollback', plan.rollback],
        ])}`
          : ''
      }
      ${Object.entries(r.patches)
        .map(
          ([
            id,
            patch,
          ]) => `<details class="diff" open><summary>${esc(id)}.patch</summary><pre>${esc(patch)}</pre></details>
      ${r.stage === 'complete' ? button('patch-' + id, 'Download ' + id + '.patch', 'download') : ''}`,
        )
        .join('')}
      ${r.changed ? '<p>Git checked patch applicability against the saved files. Project tests have not run.</p>' : ''}
      ${actions.length ? `<div class="actions">${actions.join('')}</div>` : ''}</section>
      <aside><section class="card pane product"><h2>Selected repositories</h2>
      ${r.repositories.map(repository).join('')}</section>
      <section class="card pane product">${decisions()}</section></aside></div>`;
  }

  function agentScope(run, role, catalogs) {
    if (!['frontend', 'backend', 'project-manager'].includes(role)) return '';
    const allowed = (repo) => role === 'project-manager' || repo.owners.includes(role);
    const productRun = run?.kind === 'product';
    const repos = productRun
      ? run.repositories.filter(allowed).map((r) => r.id)
      : catalogs.flatMap((p) => p.repositories.filter(allowed).map((r) => p.name + ' / ' + r.id));
    const tasks =
      run?.brief?.tasks.filter((t) => t.owner === role || role === 'project-manager') || [];
    return `<h3>${productRun ? 'Available in this run' : 'Product repositories'}</h3>
      <p>${esc(repos.join(', ') || 'No repositories assigned.')}</p>
      <a class="inline" href="#products">Manage product repositories</a>
      ${tasks.map((t) => task(t, run)).join('')}`;
  }

  function decide(r, action) {
    const info = {
      story: 'The project manager will map this story to repository tasks.',
      brief: r.implement
        ? 'Authorize the listed assignments, including any new repository starter files. No remote repositories or checkouts will be modified.'
        : 'Approve the plan and finish this run without generating patches.',
      review: 'Make these patches available for export. Project tests have not run.',
    };
    const revise = action === 'revise';
    openDialog(
      revise ? 'Request changes' : 'Confirm approval',
      `<p>${revise ? 'Your instructions will be shared with Codex. A revised plan requires fresh approval and replaces current proposals.' : info[r.gate]}</p>
      <label>${revise ? 'Revision instructions' : 'Decision note (optional)'}<textarea name="comment" rows="3" maxlength="2000" ${revise ? 'required' : ''}></textarea></label>`,
      action,
      revise ? 'Submit changes' : 'Confirm approval',
    );
  }
  return { list, edit, repoFields, editorPayload, options, selection, detail, decide, agentScope };
}
