/* Local, north-up azimuthal equidistant projection around one selected commune.
   Distances from the centre and the radius ring share the same scale. */
(() => {
  'use strict';
  const radians = Math.PI / 180;
  const earth = 6371.0088;
  const contexts = new Map();

  function offset(center, place) {
    const a = center.lat * radians, b = place.lat * radians;
    const longitude = (place.lon - center.lon) * radians;
    const east = Math.cos(b) * Math.sin(longitude);
    const north = Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(longitude);
    const sin = Math.hypot(east, north);
    const arc = Math.atan2(sin, Math.sin(a) * Math.sin(b) + Math.cos(a) * Math.cos(b) * Math.cos(longitude));
    return sin ? [earth * arc * east / sin, earth * arc * north / sin] : [0, 0];
  }

  function nearby(api, code, km) {
    const key = code + '/' + km;
    if (!contexts.has(key)) {
      if (contexts.size >= 24) contexts.delete(contexts.keys().next().value);
      const request = api('/api/communes/radius?code=' + encodeURIComponent(code) + '&km=' + km)
        .then(data => data.communes).catch(error => { contexts.delete(key); throw error; });
      contexts.set(key, request);
    }
    return contexts.get(key);
  }

  function mount(host, {area, anchors, exclusions, listings, cities = [], api, safe, memory}) {
    if (!host) return;
    if (!area?.code) {
      host.textContent = area ? 'Identifiez cette commune dans votre profil pour la placer sur la carte.' : '';
      return;
    }
    const token = Symbol();
    host.mapRequest = token;
    const radius = area.radiusKm || 0;
    const extent = Math.min(50, Math.max(12, Math.ceil(radius * 1.3)));
    const stateKey = area.code + '/' + radius;
    const state = memory[stateKey] || (memory[stateKey] = {zoom: 1, code: area.code});
    host.innerHTML = '<div class="map-loading" role="status">Chargement de la carte…</div>';
    const active = () => host.isConnected && host.mapRequest === token;

    async function drawMap() {
      let places;
      try {
        places = await nearby(api, area.code, extent);
      } catch {
        if (active()) {
          host.innerHTML = '<p class="hint">Les coordonnées sont indisponibles. <button type="button" class="link">Réessayer</button></p>';
          host.querySelector('button').onclick = drawMap;
        }
        return;
      }
      if (!active()) return;
      const center = places.find(place => place.code === area.code);
      if (!center) { host.textContent = 'Coordonnées du centre indisponibles.'; return; }
      const anchorsByCode = new Map(anchors.filter(a => a.code).map(a => [a.code, a]));
      const points = places.map(place => {
        const [x,y] = offset(center, place);
        const anchor = anchorsByCode.has(place.code);
        // Membership shown here is local to this radius and the explicitly selected anchors.
        const inRange = anchor || Math.hypot(x, y) <= radius + 1e-6;
        const excluded = inRange && !anchor && exclusions.has(place.code);
        return {...place, x, y, kind: excluded ? 'excluded' : inRange ? 'included' : 'nearby'};
      });
      const byCode = new Map(points.map(place => [place.code, place]));
      const sorted = points.slice().sort((a,b) => a.name.localeCompare(b.name, 'fr'));
      if (!byCode.has(state.code)) state.code = area.code;
      host.innerHTML = '<div class="map-viewport">' +
        '<svg class="local-map" viewBox="0 0 640 330" role="img" aria-label="Centres des communes autour de ' + safe(center.name) + '"></svg>' +
        '<span class="map-north" aria-hidden="true">↑ N</span><div class="map-zoom" role="group" aria-label="Zoom de la carte">' +
        '<button type="button" data-zoom="in" aria-label="Agrandir">+</button><button type="button" data-zoom="out" aria-label="Réduire">−</button></div></div>' +
        '<div class="map-legend"><span><i class="inside"></i>Dans ce périmètre</span><span><i class="outside"></i>Autre commune</span>' +
        (points.some(p => p.kind === 'excluded') ? '<span><i class="excluded"></i>Exclue</span>' : '') + '</div>' +
        '<div class="map-readout"><label class="form-field"><span>Inspecter une commune</span><select data-place>' +
        sorted.map(p => '<option value="' + safe(p.code) + '">' + safe(p.name) + ' (' + safe(p.code) + ')</option>').join('') +
        '</select></label><div class="map-place" data-description role="status"></div></div>' +
        '<p class="map-credit">Centres communaux à moins de ' + extent + ' km de ' + safe(center.name) + ' · Distances à vol d’oiseau · <a href="/communes-sources.html" target="_blank" rel="noopener noreferrer">Sources</a></p>';
      const svg = host.querySelector('svg');
      const select = host.querySelector('[data-place]');
      const description = host.querySelector('[data-description]');
      function paint() {
        const factor = 138 * state.zoom / extent;
        const selected = byCode.get(state.code);
        const focusX = state.zoom > 1 ? selected.x : 0, focusY = state.zoom > 1 ? selected.y : 0;
        const cx = 320 - focusX * factor, cy = 165 + focusY * factor;
        const projected = points.map(p => ({p, x: cx + p.x * factor, y: cy - p.y * factor}));
        const circle = radius ? '<circle class="map-radius" cx="' + cx + '" cy="' + cy + '" r="' + (factor * radius).toFixed(2) + '"/>' : '';
        const visible = projected.filter(dot => dot.x >= 4 && dot.y >= 5 && dot.x <= 636 && dot.y <= 325);
        const dots = visible.map(({p,x,y}) => '<g class="map-dot ' + p.kind + '" data-point="' + safe(p.code) + '">' +
          '<title>' + safe(p.name) + '</title><circle class="hit" cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) +
          '" r="8"/><circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (p.code === area.code ? 5 : 3.5) + '"/></g>').join('');
        const ring = projected.find(dot => dot.p.code === state.code);
        const labelBoxes = [];
        const labels = visible.slice().sort((a,b) => Number(b.p.code === state.code) - Number(a.p.code === state.code) ||
          Number(b.p.code === center.code) - Number(a.p.code === center.code) || Number(b.p.kind === 'included') - Number(a.p.kind === 'included'));
        const texts = [];
        for (const {p,x,y} of labels) {
          const width = 8 * p.name.length + 8;
          const tx = Math.max(4, Math.min(636 - width, x + 8)), ty = Math.max(16, y - 6);
          if (labelBoxes.some(box => tx < box.x + box.w && tx + width > box.x && Math.abs(ty - box.y) < 21)) continue;
          labelBoxes.push({x:tx, y:ty, w:width});
          texts.push('<text x="' + tx.toFixed(1) + '" y="' + ty.toFixed(1) + '">' + safe(p.name) + '</text>');
          if (texts.length >= 12) break;
        }
        const scaleKm = [1, 2, 5, 10, 20].filter(km => km * factor < 78).at(-1) || 1;
        svg.innerHTML = circle + dots +
          '<g class="map-place-labels">' + texts.join('') + '</g>' +
          '<circle class="map-selected" cx="' + ring.x.toFixed(1) + '" cy="' + ring.y.toFixed(1) + '" r="8"/>' +
          '<g class="map-scale"><path d="M22 301v5h' + (scaleKm*factor).toFixed(1) + 'v-5"/><text x="22" y="296">' + scaleKm + ' km</text></g>';
        select.value = state.code;
        const label = {included: 'Dans ce périmètre', excluded: 'Exclue du rayon', nearby: 'Hors de ce périmètre'}[selected.kind];
        const distance = Math.hypot(selected.x, selected.y).toLocaleString('fr-FR', {maximumFractionDigits: 1});
        const normalize = value => String(value || '').normalize('NFC').toLocaleLowerCase('fr');
        const qualified = normalize(selected.name + ' (INSEE ' + selected.code + ')');
        const plainName = normalize(selected.name);
        // Unqualified names on a listing are only assigned if the effective profile also resolved that name.
        const unambiguous = cities.some(city => normalize(city) === plainName);
        const homes = listings.filter(row => row.cityCode ? row.cityCode === selected.code :
          normalize(row.city) === qualified || (unambiguous && normalize(row.city) === plainName));
        description.innerHTML = '<strong>' + safe(label) + '</strong> · ' + (selected.code === area.code ? 'Centre' : distance + ' km') +
          (homes.length ? '<ul>' + homes.map(row => '<li><button type="button" class="link" data-detail="' + safe(row.id) + '">' +
            safe(row.title || row.id) + '</button></li>').join('') + '</ul>' : '');
        host.querySelector('[data-zoom="in"]').disabled = state.zoom >= 4;
        host.querySelector('[data-zoom="out"]').disabled = state.zoom <= 0.5;
      }
      svg.onclick = e => { const code = e.target.closest('[data-point]')?.dataset.point; if (byCode.has(code)) { state.code = code; paint(); } };
      host.querySelector('.map-zoom').onclick = e => {
        const dir = e.target.closest('[data-zoom]')?.dataset.zoom;
        if (dir) { state.zoom = Math.max(0.5, Math.min(4, state.zoom * (dir === 'in' ? 1.5 : 1/1.5))); paint(); }
      };
      select.onchange = () => { state.code = select.value; paint(); };
      paint();
    }
    drawMap();
  }
  window.RadarMap = Object.freeze({mount});
})();
