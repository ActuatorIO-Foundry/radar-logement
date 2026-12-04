(() => {
  'use strict';
  const pageSize = 25;
  const keys = new Map(Object.entries({
    planned: 'Prévues', attempted: 'Tentées', read: 'Lues', empty: 'Vides', error: 'En erreur',
    restricted: 'Restreintes', unknown: 'Indéterminées', unavailable: 'Retirées', remaining: 'Restantes'
  }));
  const filters = new Map();
  function entries(run) {
    return run.taskProgress ?? run.stats?.taskProgress;
  }
  function totals(rows) {
    const sums = {};
    for (const key of keys.keys()) sums[key] = rows.reduce((count,row) => count + (Number.isInteger(row[key]) ? row[key] : 0), 0);
    return sums;
  }
  function headline(run) {
    const rows = entries(run);
    if (!Array.isArray(rows) || !rows.length) return '';
    const n = totals(rows), done = n.planned - n.remaining;
    return '<div class="queue-progress"><div><strong>' + done + ' / ' + n.planned + ' tâches traitées</strong>' +
      '<span>' + n.remaining + ' restantes</span></div><progress value="' + done + '" max="' + (n.planned || 1) +
      '" aria-label="Tâches traitées"></progress></div>';
  }
  function mount(host, run, safe) {
    const rows = entries(run);
    if (!host || !Array.isArray(rows) || !rows.length) return;
    if (!filters.has(run.id)) filters.set(run.id, {site: '', query: '', page: 1});
    const filter = filters.get(run.id), sites = [...new Set(rows.map(r => r.site))].filter(Boolean).sort();
    const counts = totals(rows);
    host.innerHTML = '<section class="task-progress"><h3>Couverture par source et commune</h3>' +
      headline(run) + '<dl class="queue-metrics">' + [...keys].filter(([key]) => !['planned','remaining'].includes(key))
        .map(([key,title]) => '<div><dt>' + title + '</dt><dd>' + counts[key] + '</dd></div>').join('') +
      '</dl><p class="hint">Un catalogue vide a été lu et annonce zéro résultat. Une lecture indéterminée ne permet pas de conclure.</p>' +
      '<div class="queue-controls"><label class="form-field"><span>Source</span><select data-site><option value="">Toutes les sources</option>' +
      sites.map(site => '<option value="' + safe(site) + '">' + safe(site) + '</option>').join('') +
      '</select></label><label class="form-field"><span>Commune</span><input type="search" data-city-query placeholder="Filtrer par commune"></label></div>' +
      '<div data-task-rows></div></section>';
    const source = host.querySelector('[data-site]'), city = host.querySelector('[data-city-query]');
    source.id = 'task-source-' + run.id; city.id = 'task-city-' + run.id;
    source.value = filter.site; city.value = filter.query;
    function paint(focus) {
      const cityName = row => row.city || (row.kind === 'catalogue' ? 'Catalogue partagé' : 'Commune à confirmer');
      const text = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('fr');
      const selected = rows.filter(r => (!filter.site || r.site === filter.site) && text(cityName(r)).includes(text(filter.query.trim())));
      const pages = Math.max(1, Math.ceil(selected.length / pageSize));
      filter.page = Math.min(filter.page, pages);
      const slice = selected.slice((filter.page - 1) * pageSize, filter.page * pageSize);
      host.querySelector('[data-task-rows]').innerHTML = !slice.length ? '<p class="hint">Aucune tâche pour ces filtres.</p>' :
        '<div class="coverage-scroll" role="region" aria-label="Tâches par source et commune" tabindex="0"><table><thead><tr><th scope="col">Commune</th>' +
        '<th scope="col">Source</th><th scope="col">Type</th>' + [...keys.values()].map(label => '<th scope="col">' + label + '</th>').join('') +
        '</tr></thead><tbody>' + slice.map(r => '<tr><th scope="row">' + safe(cityName(r)) + '</th><td>' + safe(r.site) + '</td><td>' +
          (r.kind === 'catalogue' ? 'Catalogue' : 'Fiche') + '</td>' + [...keys.keys()].map(k =>
            '<td>' + (Number.isInteger(r[k]) ? r[k] : '—') + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>' +
          (pages > 1 ? '<div class="queue-pagination"><button type="button" class="secondary" data-step="-1" ' + (filter.page === 1 ? 'disabled' : '') +
            '>Précédente</button><span>Page ' + filter.page + ' sur ' + pages + '</span><button type="button" class="secondary" data-step="1" ' +
            (filter.page === pages ? 'disabled' : '') + '>Suivante</button></div>' : '');
      if (focus) (host.querySelector('[data-step="' + focus + '"]:not(:disabled)') || host.querySelector('[data-step]:not(:disabled)'))?.focus();
    }
    source.onchange = () => { filter.site = source.value; filter.page = 1; paint(); };
    city.oninput = () => { filter.query = city.value; filter.page = 1; paint(); };
    host.onclick = e => { const step = e.target.closest('[data-step]')?.dataset.step; if (step) { filter.page += Number(step); paint(step); } };
    paint();
  }
  window.RadarProgress = Object.freeze({headline, mount});
})();
