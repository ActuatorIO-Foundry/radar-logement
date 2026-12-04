(() => {
  'use strict';
  const eventNames = {
    firstSeen: 'Première observation', manual: 'Ajout manuel', priceDrop: 'Baisse de prix',
    priceRise: 'Hausse de prix', unavailable: 'Fiche retirée', available: 'Fiche de nouveau publiée',
    sourceAdded: 'Nouvelle source', observed: 'Relevé de la fiche'
  };
  const costs = {rent: 'Loyer hors charges', charges: 'Charges', housing: 'Loyer charges comprises',
    parking: 'Stationnement retenu', aid: 'Aides estimées', travel: 'Déplacements estimés'};

  function photoUrl(row) {
    const expected = '/api/listings/' + encodeURIComponent(row.id) + '/photo';
    return row.photoUrl === expected ? expected : '';
  }
  function detail(row, {safe, money}) {
    const bill = row.monthlyCost;
    const history = '<details class="score-detail" data-listing-history><summary>Historique et sources</summary><div data-events></div></details>';
    if (!bill) return history;
    const missing = (Array.isArray(bill.missing) ? bill.missing : []).join(', ');
    return '<section class="cost-breakdown"><h3>Coût mensuel estimé</h3>' +
      '<strong>' + (Number.isFinite(bill.total) ? safe(money(bill.total)) + ' / mois' : 'À compléter') + '</strong>' +
      (missing ? '<p class="hint">À renseigner pour obtenir le total : ' + safe(missing) + '.</p>' : '') +
      '<dl>' + Object.entries(costs).map(([field,label]) =>
        '<dt>' + label + '</dt><dd>' + (Number.isFinite(bill[field]) ? (field === 'aid' && bill[field] > 0 ? '− ' : '') +
          safe(money(bill[field])) : 'À confirmer') + '</dd>').join('') + '</dl></section>' + history;
  }

  function loadHistory(container, id, api, safe, money, formatDate) {
    const details = container.querySelector('[data-listing-history]');
    const body = details.querySelector('[data-events]');
    let loaded = false, pending = false;
    async function read() {
      if (!details.open || loaded || pending) return;
      pending = true;
      body.textContent = 'Chargement des observations…';
      try {
        const {events} = await api('/api/listings/' + encodeURIComponent(id) + '/history');
        if (!Array.isArray(events)) throw new Error('Données manquantes.');
        const rows = [...events].sort((a,b) => String(b.at).localeCompare(String(a.at)));
        body.innerHTML = rows.length ? '<ol class="listing-history">' + rows.map(e => {
          const sources = [...new Set([e.url, ...(Array.isArray(e.sources) ? e.sources : [])])].flatMap(value => {
            if (typeof value !== 'string') return [];
            try {
              const url = new URL(value);
              if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return [];
              return [url];
            } catch { return []; }
          });
          const links = sources.map(url => '<a target="_blank" rel="noopener noreferrer" href="' + safe(url.href) + '">' +
            safe(url.hostname + (sources.length > 1 ? url.pathname : '')) + '</a>').join(' · ');
          const verification = {blocked:'Accès restreint', unverified:'Contrôle incertain', active:'Fiche publiée',
            unavailable:'Fiche retirée', manual:'Saisie personnelle'}[e.verification];
          const price = Number.isFinite(e.price) ? (Number.isFinite(e.previousPrice) ? money(e.previousPrice) + ' → ' : '') +
            money(e.price) + (['CC','HC'].includes(e.priceBasis) ? ' ' + e.priceBasis : '') : '';
          return '<li><strong>' + safe(eventNames[e.kind] || 'Observation') + '</strong><small>' + safe(formatDate(e.at, true)) +
            (price ? ' · ' + safe(price) : '') + (verification ? ' · ' + verification : '') + '</small>' + links + '</li>';
        }).join('') + '</ol>' : '<p class="hint">Aucune observation enregistrée.</p>';
        loaded = true;
      } catch {
        body.innerHTML = '<p>Historique indisponible. <button class="link" type="button">Réessayer</button></p>';
        body.querySelector('button').onclick = read;
      } finally { pending = false; }
    }
    details.addEventListener('toggle', read);
  }
  window.RadarAnalysis = Object.freeze({detail, loadHistory, photoUrl, eventNames});
})();
