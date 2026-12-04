/* Side-by-side comparison of the listings selected in the current page. */
(() => {
  'use strict';
  const limit = 3;
  const unknown = 'Non renseigné';
  const euro = new Intl.NumberFormat('fr-FR', {style: 'currency', currency: 'EUR'});
  const number = new Intl.NumberFormat('fr-FR', {maximumFractionDigits: 2});
  const parking = {closed: 'Box fermé', garage: 'Garage annoncé', space: 'Place annoncée', none: 'Aucun stationnement annoncé'};
  const origins = {manual: 'Saisie personnelle', baseline: 'Dossier importé', live: 'Recherche en ligne'};
  const confidence = {high: 'Élevée', medium: 'Moyenne', low: 'Faible'};
  const garageDimensions = [
    ['garageLength', 'Longueur intérieure'],
    ['garageWidth', 'Largeur intérieure'],
    ['garageDoorWidth', 'Passage de porte'],
  ];
  const selected = new Set();
  let listings = new Map();
  let dialog;
  let opener;
  let lastContent = '';

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function listCell(items, empty) {
    if (!Array.isArray(items)) return 'Non évalué';
    if (!items.length) return empty;
    const ul = element('ul', undefined, 'compare-facts');
    for (const text of items) ul.append(element('li', text));
    return ul;
  }

  function sourceLink(row) {
    try {
      const url = new URL(row.url);
      if ((url.protocol === 'https:' || url.protocol === 'http:') && !url.username && !url.password) {
        const link = element('a', 'Ouvrir l’annonce');
        link.href = url.href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.setAttribute('aria-label', 'Ouvrir l’annonce : ' + (row.title || row.city || row.id));
        return link;
      }
    } catch { /* Older records may have no source URL. */ }
    return 'Lien indisponible';
  }

  function advertisedRent(row) {
    const price = Number.isFinite(row.listedPrice) ? row.listedPrice : row.price;
    if (!Number.isFinite(price)) return unknown;
    const basis = {CC: 'charges comprises', HC: 'hors charges'}[row.priceBasis] || 'charges à confirmer';
    return euro.format(price) + ' · ' + basis;
  }

  function budget(row) {
    if (row.monthlyCost) return Number.isFinite(row.monthlyCost.housing) && Number.isFinite(row.monthlyCost.parking) ?
      euro.format(row.monthlyCost.housing + row.monthlyCost.parking) + ' / mois' : 'Total à confirmer';
    if (row.priceBasis !== 'CC' || !Number.isFinite(row.price)) return 'Total à confirmer';
    if (row.scoreMode !== 'profile' && row.parkingIncluded === false && !Number.isFinite(row.garageExtra)) {
      return 'Total à confirmer';
    }
    return euro.format(row.price) + ' / mois';
  }

  function parkingCost(row) {
    if (Number.isFinite(row.garageExtra)) return euro.format(row.garageExtra) + ' / mois';
    if (row.parkingIncluded === true) return 'Inclus dans le loyer';
    if (row.parkingIncluded === false) return 'En supplément, montant à confirmer';
    return unknown;
  }

  function hasGarageDimensions(row) {
    if (garageDimensions.some(([key]) => Number.isFinite(row[key]) && row[key] > 0)) return true;
    return ['matched', 'missing', 'conflicts'].some(group => row.match?.[group]?.some(
      label => /^(?:Longueur intérieure|Largeur intérieure|Largeur de passage de la porte) du garage\b/i.test(label)
    ));
  }

  function garageMeasurements(row) {
    return garageDimensions.map(([key, label]) => {
      const value = row[key];
      return label + ' ' + (Number.isFinite(value) && value > 0 ? number.format(value) + ' m' : 'à confirmer');
    }).join(' · ');
  }

  function level(row) {
    if (row.floor === 0) return 'Rez-de-chaussée';
    return Number.isFinite(row.floor) ? String(row.floor) : (row.floor || unknown);
  }

  function published(row) {
    if (row.origin === 'manual') return 'Publication non vérifiée';
    return {active: 'Fiche publiée', unavailable: 'Fiche retirée', unverified: 'À vérifier', blocked: 'Accès bloqué'}[row.verification] || 'À vérifier';
  }

  const fields = [
    ['Commune', row => row.city || unknown],
    ['Type de bien', row => ({apartment: 'Appartement', house: 'Maison'})[row.propertyType] || unknown],
    ['Loyer affiché', advertisedRent],
    ['Loyer CC et stationnement', budget],
    ['Coût mensuel après aides et déplacements', row => Number.isFinite(row.monthlyCost?.total) ? euro.format(row.monthlyCost.total) : 'À compléter'],
    ['Éléments du coût à compléter', row => row.monthlyCost?.missing?.join(', ') || (Number.isFinite(row.monthlyCost?.total) ? 'Aucun' : 'Non évalué')],
    ['Trajet (minutes)', row => Number.isFinite(row.commuteMinutes) ? String(row.commuteMinutes) : unknown],
    ['État', row => ({good:'Bon état',renovated:'Rénové ou neuf',needsWork:'Travaux à prévoir'})[row.condition] || unknown],
    ['Surface', row => Number.isFinite(row.area) ? number.format(row.area) + ' m²' : unknown],
    ['Pièces principales', row => Number.isFinite(row.rooms) ? String(row.rooms) : unknown],
    ['Chambres', row => Number.isFinite(row.bedrooms) ? String(row.bedrooms) : unknown],
    ['Étage', level],
    ['Ascenseur', row => row.elevator === true ? 'Oui' : row.elevator === false ? 'Non' : unknown],
    ['Stationnement', row => parking[row.garage] || unknown],
    ['Dimensions du box', garageMeasurements, hasGarageDimensions],
    ['Coût du stationnement', parkingCost],
    ['Ameublement', row => ({unfurnished: 'Non meublé', furnished: 'Meublé'})[row.furnishing] || unknown],
    ['Durée de location', row => leaseLabels[listingLeasePeriod(row)]],
    ['Mention sur la durée', row => row.leaseEvidence || unknown, row => Boolean(row.leaseEvidence)],
    ['Usage annoncé', row => row.secondaryOnly === true ? 'Résidence secondaire uniquement' : unknown, row => row.secondaryOnly === true],
    ['Disponible à partir du', row => row.availableFrom ? formatDate(row.availableFrom) : 'Date à confirmer'],
    ['DPE', row => row.dpe || unknown],
    ['Note', row => Number.isFinite(row.score) ? number.format(row.score) + '/100' + (row.scoreMode === 'historical' ? ' · note du dossier importé' : '') : 'Non noté'],
    ['Confiance dans les informations', row => confidence[row.confidence] || unknown],
    ['Exigences remplies', row => listCell(row.match?.matched, 'Aucune documentée')],
    ['Exigences à vérifier', row => listCell(row.match?.missing, 'Aucune')],
    ['Exigences incompatibles', row => listCell(row.match?.conflicts, 'Aucune')],
    ['Préférences', row => listCell(row.match?.preferences, 'Aucune demandée')],
    ['Provenance', row => origins[row.origin] || unknown],
    ['Publication', published],
    ['Éditeur', row => row.source || unknown],
    ['Agence de l’annonce', row => row.agency || unknown, row => Boolean(row.agency)],
    ['Date de consultation', row => row.checkedAt ? formatDate(row.checkedAt, true) : unknown],
    ['Source', sourceLink],
  ];

  function tableFor(rows) {
    const table = element('table', undefined, 'compare-table');
    table.setAttribute('aria-label', 'Logements sélectionnés et critères de recherche');
    const header = table.createTHead().insertRow();
    header.append(element('th', 'Critère'));
    for (const row of rows) {
      const th = element('th', row.title || row.city || row.id);
      th.scope = 'col';
      header.append(th);
    }
    const body = table.createTBody();
    for (const [label, read, relevant] of fields) {
      if (relevant && !rows.some(relevant)) continue;
      const tr = body.insertRow();
      const th = element('th', label);
      th.scope = 'row';
      tr.append(th);
      for (const row of rows) tr.insertCell().append(read(row));
    }
    return table;
  }

  function makeDialog() {
    const modal = element('dialog', undefined, 'compare-dialog');
    modal.setAttribute('aria-labelledby', 'radar-compare-heading');
    const head = element('header', undefined, 'compare-head');
    const title = element('h2', 'Comparer les logements');
    title.id = 'radar-compare-heading';
    const actions = element('div', undefined, 'compare-actions');
    const close = element('button', 'Fermer', 'secondary');
    close.type = 'button';
    close.autofocus = true;
    close.addEventListener('click', () => modal.close());
    const clear = element('button', 'Vider la sélection', 'ghost');
    clear.type = 'button';
    clear.addEventListener('click', () => {
      selected.clear();
      refreshControls();
      modal.close();
    });
    actions.append(clear, close);
    head.append(title, actions);
    const scroll = element('div', undefined, 'compare-scroll');
    scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region');
    scroll.setAttribute('aria-label', 'Tableau comparatif défilant');
    modal.append(head, scroll);
    modal.addEventListener('close', () => {
      const target = opener?.isConnected ? opener : document.querySelector('[data-compare-open]');
      if (target && !target.disabled) target.focus();
      else document.querySelector('[data-compare-id]:not(:disabled)')?.focus();
    });
    document.body.append(modal);
    return modal;
  }

  function renderTable() {
    const rows = [...selected].map(id => listings.get(id)).filter(Boolean);
    const revision = JSON.stringify(rows);
    if (revision !== lastContent) {
      dialog.querySelector('.compare-scroll').replaceChildren(tableFor(rows));
      lastContent = revision;
    }
  }

  function refreshControls() {
    for (const button of document.querySelectorAll('[data-compare-id]')) {
      const id = button.dataset.compareId;
      const checked = selected.has(id);
      button.setAttribute('aria-pressed', String(checked));
      button.disabled = !listings.has(id) || (!checked && selected.size >= limit);
      button.textContent = checked ? 'Sélectionné' : 'Comparer';
      const name = listings.get(id)?.title || id;
      button.setAttribute('aria-label', (checked ? 'Retirer de la comparaison : ' : 'Ajouter à la comparaison : ') + name);
      button.title = button.disabled && selected.size >= limit ? 'Trois logements sont déjà sélectionnés.' : '';
    }
    for (const button of document.querySelectorAll('[data-compare-open]')) {
      button.disabled = selected.size < 2;
      button.textContent = 'Comparaison (' + selected.size + '/' + limit + ')';
      button.title = selected.size < 2 ? 'Sélectionner deux ou trois logements à comparer.' : 'Ouvrir le tableau comparatif';
    }
  }

  document.addEventListener('click', event => {
    const button = event.target.closest?.('[data-compare-id], [data-compare-open]');
    if (!button || button.disabled) return;
    if (button.hasAttribute('data-compare-open')) {
      if (selected.size < 2) return;
      opener = button;
      dialog ||= makeDialog();
      renderTable();
      if (!dialog.open) dialog.showModal();
      return;
    }
    const id = button.dataset.compareId;
    if (!listings.has(id)) return;
    if (selected.has(id)) selected.delete(id);
    else if (selected.size < limit) selected.add(id);
    refreshControls();
  });

  window.RadarCompare = Object.freeze({
    sync(rows) {
      listings = new Map((rows || []).map(row => [String(row.id), row]));
      for (const id of selected) if (!listings.has(id)) selected.delete(id);
      refreshControls();
      if (dialog?.open) {
        if (selected.size < 2) dialog.close();
        else renderTable();
      }
    },
  });
})();
