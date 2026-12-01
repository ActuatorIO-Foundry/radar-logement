/* French commune picker. The draft stays in memory until the profile is saved. */
(() => {
  'use strict';
  const maximum = 250;
  const nameKey = value => String(value).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/œ/g, 'oe').replace(/[^a-z0-9]+/g, ' ').trim();
  const id = item => item.code || 'name-' + nameKey(item.name);
  const city = item => {
    const row = {name: item.name, code: item.code || '', department: item.department || ''};
    row.postcodes = Array.isArray(item.postcodes) ? item.postcodes : [];
    return row;
  };
  const makeArea = item => {
    const area = {...city(item), radiusKm: item.radiusKm || 0};
    area.members = area.radiusKm ? null : [city(area)];
    return area;
  };
  const draft = settings => {
    const sources = Array.isArray(settings.geoAreas) ? settings.geoAreas :
      (settings.communes || []).map(name => ({name}));
    const areas = sources.filter(item => item && typeof item.name === 'string').map(makeArea);
    return {areas, active: areas[0], query: '', results: [], expanded: false,
      index: -1, generation: 0, note: '', open: false, allCenters: false, visible: 50};
  };
  function payload(model) {
    return model.areas.map(area => area.code ? {code: area.code, radiusKm: area.radiusKm} : {name: area.name, radiusKm: 0});
  }
  function validation(model) {
    if (model.query.trim()) return 'Choisissez une commune dans les suggestions ou effacez votre saisie.';
    if (model.areas.length > maximum) return 'Choisissez au maximum 250 communes de départ.';
    return '';
  }
  const geoLabel = item => [item.name, item.department ? '(' + item.department + ')' : ''].filter(Boolean).join(' ');
  function mount(host, model, api, onChange, safe) {
    host.innerHTML = '<label class="form-field" for="commune-query"><span>Ajouter une commune</span></label>' +
      '<div class="geo-search"><input type="search" id="commune-query" role="combobox" aria-autocomplete="list" aria-expanded="false" ' +
      'aria-controls="commune-results" aria-describedby="geo-hint" autocomplete="off" placeholder="Nom, code postal ou département">' +
      '<ul role="listbox" aria-label="Communes proposées" id="commune-results" hidden></ul></div>' +
      '<p class="hint" id="geo-hint">Par exemple Ollioules, 83190 ou 83. Sélectionnez une commune pour régler son rayon.</p>' +
      '<p class="geo-status" data-geo-status role="status" aria-live="polite"></p>' +
      '<div id="geo-centers" data-geo-selection></div><div data-geo-toggle></div><div data-geo-area></div><div data-geo-preview></div>' +
      '<p class="hint geo-attribution">Référentiel 2026 · <a href="/communes-sources.html" target="_blank" rel="noopener noreferrer">Sources géographiques</a></p>';
    const input = host.querySelector('#commune-query');
    const results = host.querySelector('#commune-results');
    const status = host.querySelector('[data-geo-status]');
    const selection = host.querySelector('[data-geo-selection]');
    const toggle = host.querySelector('[data-geo-toggle]');
    const editor = host.querySelector('[data-geo-area]');
    const preview = host.querySelector('[data-geo-preview]');
    input.value = model.query;
    function drawResults() {
      const shown = model.expanded && model.results.length > 0;
      input.setAttribute('aria-expanded', String(shown));
      results.hidden = !shown;
      results.innerHTML = shown ? model.results.map((item, index) => {
        const codes = item.postcodes.slice(0, 3).join(', ') + (item.postcodes.length > 3 ? '…' : '');
        const meta = [codes, item.department ? 'Dép. ' + item.department : '', 'INSEE ' + item.code].filter(Boolean).join(' · ');
        return '<li role="option" id="commune-option-' + index + '" data-option="' + index +
          '" aria-selected="' + (model.index === index) + '"><strong>' + safe(item.name) + '</strong> <small>' + safe(meta) + '</small></li>';
      }).join('') : '';
      if (shown && model.index >= 0) input.setAttribute('aria-activedescendant', 'commune-option-' + model.index);
      else input.removeAttribute('aria-activedescendant');
      status.textContent = model.note;
    }
    function drawAreas() {
      const visibleCenters = model.allCenters ? model.areas : model.areas.slice(0, 8);
      if (model.active && !visibleCenters.includes(model.active)) visibleCenters[7] = model.active;
      selection.innerHTML = visibleCenters.map(area => {
        const index = model.areas.indexOf(area);
        const label = geoLabel(area);
        return '<div class="geo-chip"><button type="button" data-center="' + index + '" aria-pressed="' +
          (area === model.active) + '" aria-label="' + safe('Régler le périmètre de ' + label) + '">' + safe(label) +
          (area.radiusKm ? ' · ' + safe(area.radiusKm) + ' km' : '') + '</button>' +
          '<button type="button" data-remove="' + index + '" aria-label="' + safe('Retirer ' + label) + '">×</button></div>';
      }).join('');
      toggle.innerHTML = model.areas.length > 8 ? '<button type="button" class="link" data-show-centers ' +
        'aria-controls="geo-centers" aria-expanded="' + model.allCenters + '">' +
        (model.allCenters ? 'Réduire la sélection' : 'Afficher les ' + (model.areas.length - visibleCenters.length) + ' autres communes') +
        '</button>' : '';
      const area = model.active;
      if (!area) { editor.innerHTML = ''; return; }
      if (!area.code) {
        editor.innerHTML = '<p class="hint">' + safe(area.name) + ' provient de votre ancien profil. ' +
          '<button type="button" class="link" data-identify>Identifier la commune pour ajouter un rayon</button></p>';
        return;
      }
      const radii = Array.from(new Set([0,5,10,15,20,25,30,35,40,45,50,area.radiusKm])).sort((a,b) => a-b);
      editor.innerHTML = '<label class="geo-radius" for="commune-radius"><span>Autour de <strong>' +
        safe(geoLabel(area)) + '</strong></span><select id="commune-radius">' +
        radii.map(km => '<option value="' + safe(km) + '"' + (km === area.radiusKm ? ' selected' : '') + '>' +
          (km ? km + ' km' : 'Commune seule') + '</option>').join('') + '</select></label>' +
        (area.radiusKm ? '<p class="hint">Distance à vol d’oiseau entre les centres des communes.</p>' : '');
    }
    function drawPreview() {
      if (!model.areas.length) {
        preview.innerHTML = '<p class="hint">Choisissez une commune pour pouvoir lancer une recherche.</p>';
        return;
      }
      const towns = new Map();
      for (const area of model.areas) {
        towns.set(id(area), area);
        for (const item of area.members || []) towns.set(id(item), item);
      }
      const cities = [...towns.values()].sort((a,b) => a.name.localeCompare(b.name, 'fr'));
      const incomplete = model.areas.some(area => !area.members || area.truncated);
      const errors = model.areas.filter(area => area.failed);
      const count = cities.length;
      const title = (incomplete ? 'Aperçu partiel · ' : '') + count + ' commune' + (count > 1 ? 's' : '') +
        (incomplete ? ' affichée' : ' couverte') + (count > 1 ? 's' : '');
      preview.innerHTML = '<details class="geo-preview"' + (model.open ? ' open' : '') + '><summary>' +
        safe(title) + '</summary>' + (errors.length ? '<p>Calcul du rayon indisponible pour ' +
          safe(errors.map(geoLabel).join(', ')) + '. <button type="button" class="link" data-retry-geo>Réessayer</button></p>' : '') +
        (model.areas.some(area => area.loading) ? '<p>Calcul des communes du périmètre…</p>' : '') +
        (model.areas.some(area => area.truncated) ? '<p>Le catalogue limite la liste affichée pour ce rayon.</p>' : '') +
        '<ul>' + cities.slice(0,model.visible).map(item => '<li>' + safe(geoLabel(item)) + '</li>').join('') + '</ul>' +
        (count > model.visible ? '<button type="button" class="secondary" data-more-geo>Afficher la suite</button>' : '') + '</details>';
    }
    function draw() { drawResults(); drawAreas(); drawPreview(); }
    const paint = (part = 'all') => {
      if (!host.isConnected) return;
      if (part === 'search') drawResults();
      else if (part === 'preview') drawPreview();
      else draw();
    };
    model.paint = paint;
    async function loadRadius(area) {
      if (!area.radiusKm || area.members || area.loading || area.failed) return;
      const km = area.radiusKm;
      area.loading = true;
      try {
        const data = await api('/api/communes/radius?code=' + encodeURIComponent(area.code) + '&km=' + km);
        if (!Array.isArray(data.communes)) throw new Error('Réponse incomplète.');
        if (area.radiusKm === km) {
          area.members = data.communes.map(city);
          area.truncated = Boolean(data.truncated || data.total > data.communes.length);
        }
      } catch {
        if (area.radiusKm === km) area.failed = true;
      } finally {
        if (area.radiusKm === km) area.loading = false;
        model.paint('preview');
      }
    }
    function query(value) {
      const seq = ++model.generation;
      clearTimeout(model.timer);
      model.query = value;
      model.results = [];
      model.expanded = true;
      model.index = -1;
      const q = value.trim();
      model.note = q.length === 1 ? 'Saisissez au moins deux caractères.' : q ? 'Recherche des communes…' : '';
      model.paint('search');
      if (q.length < 2) return;
      model.timer = setTimeout(async () => {
        try {
          const data = await api('/api/communes?q=' + encodeURIComponent(q));
          if (seq !== model.generation) return;
          model.results = data.communes.map(city);
          model.note = !model.results.length ? 'Aucune commune trouvée.' :
            model.results.length + ' suggestion' + (model.results.length > 1 ? 's' : '') + '.';
        } catch {
          if (seq !== model.generation) return;
          model.note = 'Le catalogue des communes est indisponible. Réessayez ou redémarrez le radar mis à jour.';
        }
        model.paint('search');
      }, 160);
    }
    function choose(index) {
      const selected = model.results[index];
      if (!selected) return;
      let area = model.areas.find(item => item.code === selected.code);
      if (!area) {
        const legacy = model.areas.find(item => !item.code && nameKey(item.name) === nameKey(selected.name));
        if (!legacy && model.areas.length >= maximum) {
          model.note = 'La limite de 250 communes de départ est atteinte.'; drawResults(); return;
        }
        area = makeArea(selected);
        if (legacy) model.areas.splice(model.areas.indexOf(legacy), 1, area);
        else model.areas.push(area);
        onChange();
      }
      model.active = area;
      input.value = '';
      query('');
      model.expanded = false;
      model.note = geoLabel(selected) + ' sélectionnée.';
      draw();
      input.focus();
    }
    input.addEventListener('input', () => query(input.value));
    input.addEventListener('focus', () => {
      model.expanded = true; drawResults();
    });
    input.addEventListener('blur', () => {
      model.expanded = false; model.index = -1; drawResults();
    });
    results.addEventListener('mousedown', ev => ev.preventDefault());
    results.addEventListener('click', ev => {
      const option = ev.target.closest('[data-option]');
      if (option) choose(Number(option.dataset.option));
    });
    input.addEventListener('keydown', ev => {
      if (ev.key === 'Escape') {
        model.expanded = false; model.index = -1; drawResults(); ev.preventDefault(); return;
      }
      if (ev.key === 'Enter' && model.query.trim()) {
        ev.preventDefault();
        if (model.expanded && model.results.length) choose(model.index < 0 ? 0 : model.index);
        return;
      }
      if (!['ArrowDown', 'ArrowUp'].includes(ev.key) || !model.results.length) return;
      ev.preventDefault();
      model.expanded = true;
      const last = model.results.length - 1;
      model.index = ev.key === 'ArrowDown' ? Math.min(last, model.index + 1) : model.index < 0 ? last : Math.max(0, model.index - 1);
      drawResults();
      results.children[model.index]?.scrollIntoView?.({block:'nearest'});
    });
    host.addEventListener('click', ev => {
      const button = ev.target.closest('button');
      if (!button) return;
      if ('center' in button.dataset) {
        model.active = model.areas[Number(button.dataset.center)]; drawAreas();
        editor.querySelector('select,button')?.focus();
      } else if ('remove' in button.dataset) {
        const index = Number(button.dataset.remove);
        const [removed] = model.areas.splice(index, 1);
        if (removed === model.active) model.active = model.areas[Math.min(index, model.areas.length - 1)];
        model.note = removed.name + ' retirée.'; onChange(); draw();
        (selection.querySelector('[data-center="' + Math.min(index,model.areas.length-1) + '"]') || input).focus();
      } else if ('showCenters' in button.dataset) {
        model.allCenters = !model.allCenters; drawAreas(); toggle.querySelector('button').focus();
      } else if ('identify' in button.dataset) {
        input.value = model.active.name; input.focus(); query(input.value);
      } else if ('moreGeo' in button.dataset) {
        model.visible += 50; drawPreview();
        (preview.querySelector('[data-more-geo]') || preview.querySelector('summary')).focus();
      } else if ('retryGeo' in button.dataset) {
        for (const area of model.areas.filter(item => item.failed)) { area.failed = false; loadRadius(area); }
        drawPreview();
      }
    });
    editor.addEventListener('change', ev => {
      if (ev.target.id !== 'commune-radius') return;
      const area = model.active;
      area.radiusKm = Number(ev.target.value);
      area.members = area.radiusKm ? null : [city(area)];
      area.loading = area.failed = area.truncated = false;
      model.open = true; model.visible = 50;
      onChange(); loadRadius(area); draw();
      editor.querySelector('select')?.focus();
    });
    preview.addEventListener('toggle', ev => {
      if (ev.target.matches('details') && ev.target.isConnected) model.open = ev.target.open;
    }, true);
    for (const area of model.areas) loadRadius(area);
    draw();
  }
  window.RadarCommunes = Object.freeze({draft, payload, validation, mount});
})();
