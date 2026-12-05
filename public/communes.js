/* French commune picker. The draft stays in memory until the profile is saved. */
(() => {
  'use strict';
  const maximum = 250;
  const nameKey = value => String(value).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/œ/g, 'oe').replace(/[^a-z0-9]+/g, ' ').trim();
  const id = item => item.code || 'name-' + nameKey(item.name);
  const city = item => {
    const row = {name: item.name, code: item.code || '', department: item.department || '', lat: item.lat, lon: item.lon};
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
    const exclusions = Array.isArray(settings.excludedCommuneCodes) ? new Set(settings.excludedCommuneCodes) : null;
    return {areas, exclusions, filter: '', active: areas[0], query: '', results: [], expanded: false,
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
      '<p class="hint" id="geo-hint">Choisissez une commune pour l’ajouter ou régler son rayon. Pour remplacer tout le périmètre, utilisez « Garder uniquement ».</p>' +
      '<details class="geo-group"><summary>Ajouter plusieurs communes par secteur</summary>' +
      '<label class="form-field"><span>Secteur</span><select data-group-select></select></label>' +
      '<div data-group-choices></div></details>' +
      '<p class="geo-status" data-geo-status role="status" aria-live="polite"></p>' +
      '<div id="geo-centers" data-geo-selection></div><div data-geo-toggle></div><div data-geo-area></div>' +
      '<button type="submit" class="secondary" data-save-profile>Enregistrer ces réglages</button>' +
      '<div data-geo-map></div><div data-geo-preview></div>' +
      '<p class="hint geo-attribution">Référentiel 2026 · <a href="/communes-sources.html" target="_blank" rel="noopener noreferrer">Sources géographiques</a></p>';
    const input = host.querySelector('#commune-query');
    const results = host.querySelector('#commune-results');
    const status = host.querySelector('[data-geo-status]');
    const selection = host.querySelector('[data-geo-selection]');
    const toggle = host.querySelector('[data-geo-toggle]');
    const editor = host.querySelector('[data-geo-area]');
    const preview = host.querySelector('[data-geo-preview]');
    const refreshGroups = window.RadarGeoSectors.mount(host.querySelector('.geo-group'), model, api, safe, places => {
      for (const place of places) {
        const legacy = model.areas.findIndex(area => !area.code && nameKey(area.name) === nameKey(place.name));
        const area = makeArea(place);
        if (legacy < 0) model.areas.push(area);
        else {
          if (model.active === model.areas[legacy]) model.active = area;
          model.areas.splice(legacy, 1, area);
        }
        model.exclusions?.delete(place.code);
      }
      model.active = model.active || model.areas[0];
      model.note = places.length + (places.length === 1 ? ' commune ajoutée.' : ' communes ajoutées.');
      onChange();
      draw();
    });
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
      refreshGroups();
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
      const map = host.querySelector('[data-geo-map]');
      if (area?.code) {
        model.mapMemory ||= {};
        window.RadarMap.mount(map, {area, anchors: model.areas, exclusions: model.exclusions || new Set(), listings: [], api, safe, memory: model.mapMemory});
      } else {
        map.mapRequest = null;
        map.replaceChildren();
      }
      if (!area) { editor.innerHTML = ''; return; }
      const keepOnly = model.areas.length > 1 || area.radiusKm
        ? '<button type="button" class="secondary" data-only-center>Garder uniquement ' + safe(area.name) + '</button>' : '';
      if (!area.code) {
        editor.innerHTML = '<p class="hint">' + safe(area.name) + ' provient de votre ancien profil. ' +
          '<button type="button" class="link" data-identify>Identifier la commune pour ajouter un rayon</button></p>' + keepOnly;
        return;
      }
      const radii = Array.from(new Set([0,5,10,15,20,25,30,35,40,45,50,area.radiusKm])).sort((a,b) => a-b);
      editor.innerHTML = '<label class="geo-radius" for="commune-radius"><span>Autour de <strong>' +
        safe(geoLabel(area)) + '</strong></span><select id="commune-radius">' +
        radii.map(km => '<option value="' + safe(km) + '"' + (km === area.radiusKm ? ' selected' : '') + '>' +
          (km ? km + ' km' : 'Sans rayon (0 km)') + '</option>').join('') + '</select></label>' +
        (area.radiusKm ? '<p class="hint">Distance à vol d’oiseau entre les centres des communes.</p>' : '') + keepOnly;
    }
    function drawPreview() {
      const focusedFilter = preview.contains(document.activeElement) && document.activeElement.matches('[data-preview-filter]');
      const cursor = focusedFilter ? document.activeElement.selectionStart : null;
      if (!model.areas.length) {
        preview.innerHTML = '<p class="hint">Choisissez une commune pour pouvoir lancer une recherche.</p>';
        return;
      }
      const towns = new Map();
      const centers = new Set(model.areas.map(id));
      for (const area of model.areas) {
        towns.set(id(area), area);
        for (const item of area.members || []) towns.set(id(item), item);
      }
      const cities = [...towns.values()].sort((a,b) => a.name.localeCompare(b.name, 'fr'));
      const incomplete = model.areas.some(area => !area.members || area.truncated);
      const errors = model.areas.filter(area => area.failed);
      const omitted = cities.filter(item => !centers.has(id(item)) && model.exclusions?.has(item.code)).length;
      const count = cities.length - omitted;
      const title = (incomplete ? 'Aperçu partiel · ' : '') + count + ' commune' + (count > 1 ? 's' : '') +
        (incomplete ? ' affichée' : ' couverte') + (count > 1 ? 's' : '');
      const query = nameKey(model.filter);
      const matches = cities.filter(item => !query || nameKey([item.name, item.department, item.code, ...item.postcodes].join(' ')).includes(query));
      preview.innerHTML = '<details class="geo-preview"' + (model.open ? ' open' : '') + '><summary>' +
        safe(title) + (omitted ? ' · ' + omitted + (omitted === 1 ? ' exclue' : ' exclues') : '') + '</summary>' + (errors.length ? '<p>Calcul du rayon indisponible pour ' +
          safe(errors.map(geoLabel).join(', ')) + '. <button type="button" class="link" data-retry-geo>Réessayer</button></p>' : '') +
        (model.areas.some(area => area.loading) ? '<p>Calcul des communes du périmètre…</p>' : '') +
        (model.areas.some(area => area.truncated) ? '<p>Le catalogue limite la liste affichée pour ce rayon.</p>' : '') +
        '<label class="form-field"><span>Filtrer les communes du périmètre</span><input type="search" data-preview-filter ' +
        'placeholder="Nom ou code postal" value="' + safe(model.filter) + '"></label>' +
        '<ul class="geo-town-list">' + matches.slice(0,model.visible).map(item => {
          const anchor = centers.has(id(item));
          const excluded = model.exclusions?.has(item.code) && !anchor;
          return '<li><span><strong>' + safe(item.name) + '</strong> <small>' +
            safe(item.postcodes[0] || item.department) + (anchor ? ' · Point de départ' : excluded ? ' · Exclue' : ' · Dans le rayon') +
            '</small></span>' + (anchor ? '<button type="button" class="link" data-edit-center="' +
              safe(model.areas.findIndex(area => id(area) === id(item))) + '" aria-label="' + safe('Régler ' + geoLabel(item)) + '">Régler</button>' :
              !model.exclusions ? '' : '<button type="button" class="link" data-exclude-code="' +
              safe(item.code) + '" aria-label="' + safe((excluded ? 'Réintégrer ' : 'Exclure ') + geoLabel(item)) + '">' +
              (excluded ? 'Réintégrer' : 'Exclure') + '</button>') + '</li>';
        }).join('') + '</ul>' + (!matches.length ? '<p class="hint">Aucune commune du périmètre ne correspond.</p>' : '') +
        (matches.length > model.visible ? '<button type="button" class="secondary" data-more-geo>Afficher la suite</button>' : '') + '</details>';
      if (focusedFilter) {
        const filter = preview.querySelector('[data-preview-filter]');
        filter.focus({preventScroll: true});
        if (cursor !== null) filter.setSelectionRange(cursor, cursor);
      }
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
      const alreadySelected = Boolean(area);
      if (!area) {
        const legacy = model.areas.find(item => !item.code && nameKey(item.name) === nameKey(selected.name));
        if (!legacy && model.areas.length >= maximum) {
          model.note = 'La limite de 250 communes de départ est atteinte.'; drawResults(); return;
        }
        area = makeArea(selected);
        model.exclusions?.delete(selected.code);
        if (legacy) model.areas.splice(model.areas.indexOf(legacy), 1, area);
        else model.areas.push(area);
        onChange();
      }
      model.active = area;
      input.value = '';
      query('');
      model.expanded = false;
      model.note = geoLabel(selected) + (alreadySelected ? ' figure déjà dans votre périmètre.' : ' ajoutée au périmètre.');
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
      if ('center' in button.dataset || 'editCenter' in button.dataset) {
        model.active = model.areas[Number(button.dataset.center ?? button.dataset.editCenter)]; drawAreas();
        editor.querySelector('select,button')?.focus();
      } else if ('onlyCenter' in button.dataset) {
        model.active = makeArea({...model.active, radiusKm: 0});
        model.areas = [model.active];
        model.exclusions?.clear();
        model.filter = '';
        model.open = true;
        input.value = '';
        query('');
        model.note = 'Périmètre limité à ' + model.active.name + '. Enregistrez le profil pour appliquer ce choix.';
        onChange();
        draw();
        host.querySelector('[data-save-profile]').focus();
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
      } else if ('excludeCode' in button.dataset && model.exclusions) {
        const code = button.dataset.excludeCode;
        if (model.exclusions.has(code)) model.exclusions.delete(code);
        else model.exclusions.add(code);
        model.open = true; onChange(); drawAreas(); drawPreview();
        preview.querySelector('[data-exclude-code="' + code + '"]')?.focus({preventScroll: true});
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
    preview.addEventListener('input', ev => {
      if (!ev.target.matches('[data-preview-filter]')) return;
      model.filter = ev.target.value; model.visible = 50; model.open = true; drawPreview();
    });
    for (const area of model.areas) loadRadius(area);
    draw();
  }
  window.RadarCommunes = Object.freeze({draft, payload, validation, mount});
})();
