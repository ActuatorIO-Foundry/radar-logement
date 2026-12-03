/* Preview a group, then add only the selected communes to the profile draft. */
(() => {
  'use strict';
  function mount(panel, model, api, safe, addPlaces) {
    const group = model.group || (model.group = {key: '', open: false, skipped: new Set(), cache: new Map()});
    const options = panel.querySelector('select');
    const choices = panel.querySelector('[data-group-choices]');
    const normalized = name => name.normalize('NFC').replace(/’/g, "'").toLocaleLowerCase('fr');
    const existing = place => model.areas.some(area => area.code === place.code);
    const additions = () => rows.filter(place => !existing(place) && !group.skipped.has(place.code));
    function fits(places) {
      const names = new Set(places.map(place => normalized(place.name)));
      const replaced = model.areas.filter(area => !area.code && names.has(normalized(area.name))).length;
      return model.areas.length + places.length - replaced <= 250;
    }
    let rows = [];
    let request = 0;
    panel.open = group.open;
    function load(url) {
      if (!group.cache.has(url)) {
        const promise = api(url).catch(error => { group.cache.delete(url); throw error; });
        group.cache.set(url, promise);
      }
      return group.cache.get(url);
    }
    function updateCount() {
      const button = choices.querySelector('[data-add-group]');
      if (!button) return;
      const places = additions();
      const count = places.length;
      const enoughRoom = fits(places);
      button.disabled = !count || !enoughRoom;
      button.textContent = count ? 'Ajouter ' + count + (count === 1 ? ' commune' : ' communes') : 'Aucune commune à ajouter';
      choices.querySelector('[data-group-limit]').textContent = !enoughRoom
        ? 'Décochez des communes pour respecter la limite de 250 points de départ.' : '';
    }
    async function render() {
      if (!panel.open || !panel.isConnected) return;
      const current = ++request;
      const previousFocus = panel.contains(document.activeElement) ? document.activeElement?.dataset?.groupCode : '';
      const active = model.active;
      const nearbyKey = active?.code ? 'near:' + active.code : '';
      const varProfile = !model.areas.length || model.areas.some(area => area.department === '83');
      let sectors = [];
      let error = false;
      if (varProfile) {
        try { sectors = (await load('/api/communes/sectors')).sectors; }
        catch { error = true; }
      }
      if (!panel.isConnected || current !== request) return;
      const groups = new Map((sectors || []).map(sector => [sector.name, sector.communes]));
      if (!group.key || (group.key !== nearbyKey && !groups.has(group.key))) {
        group.key = nearbyKey || groups.keys().next().value || '';
        group.skipped.clear();
      }
      options.innerHTML = (nearbyKey ? '<option value="' + safe(nearbyKey) + '">À 10 km de ' +
        safe(active.name) + '</option>' : '') + [...groups.keys()].map(name =>
        '<option value="' + safe(name) + '">' + safe(name) + '</option>').join('');
      options.value = group.key;
      options.disabled = !group.key;
      let nextRows = [];
      if (group.key && group.key === nearbyKey) {
        choices.textContent = 'Chargement des communes voisines…';
        try { nextRows = (await load('/api/communes/radius?code=' + encodeURIComponent(active.code) + '&km=10')).communes; }
        catch { error = true; }
        if (!panel.isConnected || current !== request) return;
      } else if (group.key) {
        nextRows = groups.get(group.key);
      }
      rows = nextRows;
      if (!Array.isArray(rows) || !rows.length) {
        choices.innerHTML = '<p class="hint">' + (error ? 'Secteur indisponible.' :
          'Choisissez un point de départ pour rechercher les communes voisines.') + '</p>' +
          (error ? '<button class="link" data-retry-group type="button">Réessayer</button>' : '');
        return;
      }
      choices.innerHTML = '<fieldset class="geo-batch"><legend>Communes du secteur (' + rows.length + ')</legend>' +
        rows.map(place => {
          const selected = existing(place);
          return '<label><input type="checkbox" data-group-code="' + safe(place.code) + '" ' +
            (selected ? 'checked disabled' : group.skipped.has(place.code) ? '' : 'checked') +
            '><span>' + safe(place.name) + ' <small>' + safe(place.postcodes[0] || place.department) +
            (selected ? ' · déjà choisie' : '') + '</small></span></label>';
        }).join('') + '</fieldset><p class="hint" data-group-limit></p>' +
        '<button type="button" class="secondary" data-add-group></button>';
      updateCount();
      if (previousFocus) choices.querySelector('[data-group-code="' + previousFocus + '"]:not(:disabled)')?.focus();
    }
    panel.addEventListener('toggle', () => { group.open = panel.open; render(); });
    options.addEventListener('change', () => { group.key = options.value; group.skipped.clear(); render(); });
    choices.addEventListener('change', event => {
      const input = event.target.closest('[data-group-code]');
      if (!input) return;
      if (input.checked) group.skipped.delete(input.dataset.groupCode);
      else group.skipped.add(input.dataset.groupCode);
      updateCount();
    });
    choices.addEventListener('click', event => {
      if (event.target.closest('[data-retry-group]')) render();
      if (!event.target.closest('[data-add-group]')) return;
      const added = additions();
      if (added.length && fits(added)) {
        addPlaces(added);
        options.focus();
      }
    });
    return render;
  }
  window.RadarGeoSectors = Object.freeze({mount});
})();
