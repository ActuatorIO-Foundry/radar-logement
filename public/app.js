'use strict';

const $ = (selector) => document.querySelector(selector);
const safe = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char],
  );
const numeric = (value) =>
  (typeof value === 'number' || (typeof value === 'string' && value.trim() !== '')) &&
  Number.isFinite(Number(value));
const plain = (value) => (typeof value === 'string' ? value : '');
const errorMessage = (error) => String(error?.message || error || 'Erreur non précisée.');
const list = (value) => (Array.isArray(value) ? value : []);
const moneyFormat = new Intl.NumberFormat('fr-FR', {
  style: 'currency',
  currency: 'EUR',
  maximumFractionDigits: 2,
});
const money = (value) => (numeric(value) ? moneyFormat.format(Number(value)) : 'Non indiqué');
const formatDate = (value, withTime = false) => {
  if (!value) return 'Non communiqué';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('fr-FR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
    timeZone: 'Europe/Paris',
  }).format(date);
};
function webUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return '';
  try {
    const url = new URL(value, location.href);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return '';
    if (!/^https?:\/\//i.test(value) && !value.startsWith('/')) return '';
    return url.href;
  } catch {
    return '';
  }
}

const drawings = {
  radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="m12 12 7-7"/>',
  map: '<path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3Zm6-3v15m6-12v15"/>',
  archive: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11h14V8m-10 4h6"/>',
  history: '<path d="M3 11a9 9 0 1 1 1 6M3 5v6h6m3-4v5l3 2"/>',
  tune: '<path d="M3 7h5m5 0h8M3 17h10m5 0h3"/><circle cx="10.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
  play: '<path fill="currentColor" stroke="none" d="M6 4.7c0-.8.9-1.3 1.6-.9l12 7.3a1 1 0 0 1 0 1.8l-12 7.3c-.7.4-1.6-.1-1.6-.9Z"/>',
  open: '<path d="M13 5h6v6m0-6-9 9m-1-8H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3"/>',
  file: '<path d="M12 3v12m-5-5 5 5 5-5m-13 6v3h16v-3"/>',
  caret: '<path d="m6 9 6 6 6-6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  home: '<path d="m3 11 9-7 9 7M5 10v10h14V10m-9 10v-6h4v6"/>',
  arrow: '<path d="M4 12h15m-5-5 5 5-5 5"/>',
  alert: '<path d="m12 3 10 17H2L12 3z"/><path d="M12 9v5m0 2v.1"/>',
  activity: '<path d="M2 12h5l3-7 4 14 3-7h5"/>',
};
const icon = (name) =>
  '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  (drawings[name] || drawings.radar) +
  '</svg>';
const pages = {
  veille: ['Veille immobilière', 'radar'],
  carte: ['Carte', 'map'],
  dossier: ['Archives', 'archive'],
  journal: ['Journal', 'history'],
  reglages: ['Mon profil', 'tune'],
};
function hasArchive() {
  return Boolean(ui.data?.listings.some(row => row.origin === 'baseline'));
}
function currentPage() {
  const page = location.hash.slice(1);
  if (page === 'dossier' && !hasArchive()) return 'veille';
  return Object.hasOwn(pages, page) ? page : 'veille';
}
const labels = {
  run: {
    queued: ['En attente', 'amber'],
    pending: ['En attente', 'gray'],
    running: ['En cours', 'blue'],
    completed: ['Terminée', 'green'],
    partial: ['Partielle', 'amber'],
    failed: ['Échec', 'red'],
    interrupted: ['Interrompue', 'amber'],
    skipped: ['Ignorée', 'gray'],
    done: ['Terminée', 'green'],
    ok: ['Terminée', 'green'],
    success: ['Terminée', 'green'],
    warning: ['À vérifier', 'amber'],
    error: ['Échec', 'red'],
  },
  match: {
    candidate: ['Exigences remplies', 'green'],
    review: ['À documenter', 'amber'],
    excluded: ['Critère incompatible', 'red'],
  },
  home: {
    candidate: ['À contacter', 'green'],
    review: ['À vérifier', 'amber'],
    excluded: ['Écartée', 'gray'],
    unavailable: ['Indisponible', 'red'],
  },
  garage: {
    closed: 'Box fermé annoncé',
    garage: 'Garage annoncé',
    space: 'Place annoncée',
    none: 'Aucun annoncé',
    unknown: 'Non renseigné',
  },
  trust: { high: 'Élevée', medium: 'Moyenne', low: 'Faible', unknown: 'Non établie' },
};
const chip = (value, family) => {
  const match = labels[family][value] || ['Non renseigné', 'gray'];
  return (
    '<span class="chip ' + match[1] + '"><b aria-hidden="true"></b>' + safe(match[0]) + '</span>'
  );
};
const knownBudgetTotal = (row) => row.monthlyCost
  ? numeric(row.price) && numeric(row.monthlyCost.housing) && numeric(row.monthlyCost.parking)
  : numeric(row.price) &&
  row.priceBasis === 'CC' &&
  (row.scoreMode === 'profile' || !(row.parkingIncluded === false && !numeric(row.garageExtra)));
const priceCellLabel = (row) =>
  knownBudgetTotal(row)
    ? 'Total CC'
    : row.monthlyCost && !numeric(row.monthlyCost.parking) ? 'Stationnement à chiffrer'
    : row.parkingIncluded === false && !numeric(row.garageExtra) && row.priceBasis === 'CC'
      ? 'CC · garage à chiffrer'
      : row.priceBasis === 'HC'
        ? 'HC · total inconnu'
        : 'Charges à vérifier';
const priceBasisText = (row) =>
  row.priceBasis === 'CC' ? 'CC' : row.priceBasis === 'HC' ? 'HC' : 'Charges à vérifier';
const verificationText = {
  active: 'Fiche publiée',
  unavailable: 'Fiche retirée',
  blocked: 'Accès bloqué',
  manual: 'Saisie personnelle · publication non vérifiée',
  unverified: 'Contrôle incertain',
};
const leaseLabels = {
  annual: 'Location à l’année',
  temporary: 'Bail temporaire',
  seasonal: 'Location saisonnière',
  limited: 'Durée limitée, type à préciser',
  unknown: 'Durée à confirmer',
};
function listingLeasePeriod(row) {
  if (Object.hasOwn(leaseLabels, row.leasePeriod)) return row.leasePeriod;
  if (row.seasonal === true || row.longTerm === false) return 'limited';
  return row.longTerm === true ? 'annual' : 'unknown';
}
const scoreCriteria = {
  requirements: 'Exigences du profil',
  preferences: 'Préférences',
  budget: 'Budget',
  parking: 'Stationnement',
  environment: 'Tranquillité',
  commute: 'Trajet',
  condition: 'État général',
  layout: 'Agencement',
  energy: 'Énergie et confort',
};
const scoreText = (value) => (numeric(value) ? Number(value) + '/100' : 'Non noté');
const qualified = (row) => row.status === 'candidate' || row.status === 'review';
const inView = (row, origin) => row.origin === origin || (origin === 'live' && row.origin === 'manual');
const addListingButton = '<button type="button" class="secondary" data-manual-open>Ajouter une annonce</button>';
const knownGarage = (row) => row.garage === 'closed' || row.garage === 'garage';
const activeStatus = (status) => ['queued', 'running', 'pending'].includes(status);
const defaultFilters = () => ({
  text: '',
  budget: 'all',
  garage: 'all',
  leasePeriod: 'all',
  status: 'open',
  dpe: 'all',
  floor: 'all',
  cost: 'all',
  change: 'all',
  expanded: false,
  followup: 'all',
  sort: 'match',
  page: 1,
});
const filters = { live: defaultFilters(), baseline: { ...defaultFilters(), status: 'all' } };
const ui = {
  data: null,
  pendingRun: false,
  pendingClear: false,
  searchRevision: 0,
  pendingSettings: false,
  loginRequired: false,
  error: '',
  message: '',
  settingsDraft: null,
  openHistory: new Set(),
  openDiagnostics: new Set(),
  coverageQueries: new Map(),
  leadPages: new Map(),
  mapCenter: '',
  mapMemory: {},
  localRun: null,
  pollTimer: null,
  pollErrors: 0,
  lastOpened: null,
};
const resultSize = 20;

async function api(url, method = 'GET', payload) {
  const options = {
    method,
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
    cache: 'no-store',
  };
  if (payload !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(url, options);
  let result = null;
  try {
    result = await response.json();
  } catch {
    /* A missing JSON error body still carries a status. */
  }
  if (!response.ok) {
    const e = new Error(
      plain(result?.error) ||
        plain(result?.message) ||
        'Le serveur a répondu ' + response.status + '.',
    );
    e.status = response.status;
    e.response = result;
    throw e;
  }
  if (!result || typeof result !== 'object') throw new Error('Réponse incomplète du serveur.');
  return result;
}
function latestRuns() {
  const runs = [...list(ui.data?.runs)];
  if (ui.localRun) {
    const i = runs.findIndex((r) => r.id === ui.localRun.id);
    if (i < 0) runs.unshift(ui.localRun);
    else runs[i] = { ...runs[i], ...ui.localRun };
  }
  return runs.sort((a, b) => (Date.parse(b.startedAt) || 0) - (Date.parse(a.startedAt) || 0));
}
const activeRun = () => latestRuns().find((run) => activeStatus(run.status));
function hasDnsFailure(run) {
  if (!run || !['failed', 'partial'].includes(run.status) || run.stats?.verified !== 0) return false;
  return run.stats.networkIssue === 'dns' ||
    [run.error, run.stats.error].some(value => plain(value).startsWith('La résolution DNS a échoué pour '));
}
function networkHelp(run) {
  if (!hasDnsFailure(run)) return '';
  const warning = list(run.stats.warnings).map(plain).find(value => value.includes('Résolution DNS impossible pour '));
  const catalogue = warning?.match(/(https:\/\/[^\s]+) : Résolution DNS impossible pour /)?.[1];
  const site = webUrl(catalogue);
  const macLauncher = ui.data?.recovery?.macLauncher === '/api/recovery/macos.zip';
  return '<section class="network-help" aria-label="Diagnostic réseau de la dernière recherche">' +
    '<h2>Les sites des agences sont injoignables depuis le radar</h2>' +
    '<p>La résolution DNS a échoué lors de la dernière recherche. Aucune fiche n’a été vérifiée. Le nombre de logements disponibles reste inconnu.</p>' +
    (macLauncher ? '<a class="secondary" href="/api/recovery/macos.zip" download>Télécharger le lanceur Mac</a>' +
      '<p>Décompressez le fichier, puis double-cliquez sur le lanceur dans le Finder. Gardez Terminal ouvert et lancez une recherche dans la veille.</p>' : '') +
    '<details><summary>Comment rétablir la collecte</summary><ol><li>' +
    (site ? 'Sur l’ordinateur qui exécute le radar, ouvrez le <a href="' + safe(site) +
      '" target="_blank" rel="noopener noreferrer">catalogue de ' + safe(new URL(site).hostname) + '</a> dans le navigateur.' :
      'Sur l’ordinateur qui exécute le radar, ouvrez un des sites d’agence indiqués dans le journal.') +
    ' Si le site est aussi inaccessible, vérifiez la connexion et les réglages DNS de cet ordinateur.</li>' +
    (macLauncher ? '<li>Si le site s’ouvre et que le radar tourne dans une prévisualisation, utilisez le lanceur Mac ci-dessus pour reprendre la collecte depuis Terminal.</li>' :
    '<li>Si le site s’ouvre et que le radar tourne dans une prévisualisation, arrêtez le processus qui héberge le radar. ' +
    'Fermer son onglet laisse ce processus actif.</li>' +
    '<li>Dans le dossier du projet, lancez <code>./Radar.command</code> depuis Terminal sur Mac, ' +
    '<code>Lancer-Radar.cmd</code> sous Windows ou <code>python3 server.py --open</code> sous Linux. ' +
    'Gardez le terminal ouvert, puis lancez une recherche depuis la veille.</li>') + '</ol></details></section>';
}
const announce = (message) => {
  $('#announcer').textContent = message;
};
function renderNotice() {
  const target = $('#notice');
  if (ui.error)
    target.innerHTML =
      '<div class="banner"><span>' +
      safe(ui.error) +
      '</span>' +
      (ui.loginRequired
        ? '<a class="secondary" href="/">Se reconnecter</a>'
        : '<button type="button" class="secondary" data-action="retry">Réessayer</button>') +
      '</div>';
  else if (ui.message)
    target.innerHTML =
      '<div class="banner ok"><span>' +
      safe(ui.message) +
      '</span><button type="button" class="ghost" data-action="clear-message">Fermer</button></div>';
  else target.innerHTML = '';
  if (ui.data?.settings && !ui.data.settings.criteria?.leasePeriod) {
    const macLauncher = ui.data.recovery?.macLauncher === '/api/recovery/macos.zip';
    target.insertAdjacentHTML('beforeend', '<div class="banner"><span>Les nouveaux filtres de durée seront disponibles après le redémarrage du serveur Radar.</span>' +
      (macLauncher ? '<a class="secondary" href="/api/recovery/macos.zip" download>Télécharger le lanceur Mac</a>' : '') + '</div>');
  }
}
async function refresh() {
  const revision = ui.searchRevision;
  try {
    const data = await api('/api/state');
    if (revision !== ui.searchRevision) return false;
    if (!Array.isArray(data.listings) || !Array.isArray(data.runs) || !data.settings)
      throw new Error('Le serveur n’a pas fourni le dossier complet.');
    ui.data = data;
    ui.error = '';
    ui.loginRequired = false;
    ui.pollErrors = 0;
    if (ui.localRun && data.runs.some((run) => run.id === ui.localRun.id)) ui.localRun = null;
    render();
    schedulePoll();
    return true;
  } catch (error) {
    if (revision !== ui.searchRevision) return false;
    ui.loginRequired = error.status === 401;
    ui.error =
      (ui.data
        ? 'Actualisation impossible. Les dernières données reçues restent affichées. '
        : 'Chargement impossible. ') + errorMessage(error);
    render();
    schedulePoll();
    return false;
  }
}
function schedulePoll() {
  clearTimeout(ui.pollTimer);
  ui.pollTimer = null;
  const run = activeRun();
  if (!ui.loginRequired && run?.id)
    ui.pollTimer = setTimeout(
      () => poll(run.id),
      document.hidden ? 9000 : Math.min(8000, 2000 + ui.pollErrors * 1500),
    );
}
async function poll(id) {
  const revision = ui.searchRevision;
  try {
    const result = await api('/api/runs/' + encodeURIComponent(id));
    if (revision !== ui.searchRevision) return;
    const run = result.run || result;
    if (!run?.status) throw new Error('Le suivi de la recherche est incomplet.');
    ui.pollErrors = 0;
    ui.error = '';
    ui.localRun = { ...latestRuns().find((r) => r.id === id), ...run, id };
    if (!activeStatus(run.status)) {
      ui.message = hasDnsFailure(run) ? '' : run.status === 'completed'
          ? 'Recherche terminée. Les résultats ont été actualisés.'
          : 'Recherche clôturée. Le journal détaille les étapes et les éventuelles erreurs.';
      announce(ui.message || 'Recherche interrompue par une erreur DNS. Ouvrez le diagnostic réseau pour reprendre la collecte.');
      if (!(await refresh())) render();
      return;
    }
    if (currentPage() === 'journal') render();
    else {
      renderNotice();
      const tile = currentPage() === 'veille' && $('.run-tile');
      if (tile) {
        const keepJournalFocus = tile.contains(document.activeElement);
        tile.outerHTML = runTile();
        if (keepJournalFocus) $('.run-tile a')?.focus({preventScroll:true});
      }
    }
    schedulePoll();
  } catch (error) {
    if (revision !== ui.searchRevision) return;
    ui.pollErrors++;
    ui.loginRequired = error.status === 401;
    ui.error = 'Le suivi de la recherche est momentanément indisponible. ' + errorMessage(error);
    if (ui.pollErrors === 2) {
      await refresh();
      return;
    }
    renderNotice();
    schedulePoll();
  }
}
async function startRun() {
  if (ui.pendingClear || ui.pendingRun || activeRun() || !ui.data || !list(ui.data.settings?.communes).length) return;
  ui.pendingRun = true;
  ui.message = '';
  ui.error = '';
  render();
  try {
    const result = await api('/api/runs', 'POST', {});
    const run = result.run || result;
    if (!run.id) throw new Error('Le serveur n’a pas transmis de référence de recherche.');
    ui.localRun = { ...run, status: run.status || 'queued', startedAt: run.startedAt || null };
    ui.openHistory.add(String(run.id));
    announce('Recherche lancée.');
    if (!activeStatus(ui.localRun.status)) await refresh();
  } catch (error) {
    ui.loginRequired = error.status === 401;
    if (error.status === 409) {
      await refresh();
      ui.message = 'Une recherche est déjà en cours.';
    } else ui.error = 'La recherche n’a pas pu être lancée. ' + errorMessage(error);
  } finally {
    ui.pendingRun = false;
    render();
    schedulePoll();
  }
}
async function clearSearch() {
  if (!ui.data || ui.pendingClear || ui.pendingRun || activeRun()) return;
  ui.pendingClear = true;
  ui.message = '';
  ui.error = '';
  render();
  try {
    const counts = await api('/api/search/clear', 'POST', { confirm: true });
    ui.searchRevision++;
    clearTimeout(ui.pollTimer);
    ui.localRun = null;
    ui.openHistory.clear();
    ui.openDiagnostics.clear();
    ui.coverageQueries.clear();
    ui.leadPages.clear();
    ui.lastOpened = null;
    filters.live = defaultFilters();
    ui.data = null;
    const numberOf = (n, singular, plural) => n + ' ' + (n === 1 ? singular : plural);
    ui.message = numberOf(counts.clearedRuns, 'recherche effacée', 'recherches effacées') + ' · ' +
      numberOf(counts.clearedListings, 'annonce effacée', 'annonces effacées') + ' · ' +
      numberOf(counts.keptFollowed, 'annonce collectée avec suivi conservée', 'annonces collectées avec suivi conservées') + '.';
    if (await refresh()) {
      window.RadarCompare?.sync(ui.data.listings);
    } else {
      ui.error = 'Effacement enregistré. ' + ui.error;
    }
  } catch (error) {
    if (error.status === 409) await refresh();
    ui.loginRequired = error.status === 401;
    ui.error = error.status === 404 ? 'Redémarrez Radar avec la dernière version pour effacer votre recherche.' :
      'Effacement impossible. ' + errorMessage(error);
  } finally {
    ui.pendingClear = false;
    render();
    announce(ui.error || ui.message);
    const target = $('#view [data-action="clear-search"]:not(:disabled)') || $('#view [data-action="start"]:not(:disabled)') || $('#contenu');
    target.focus({preventScroll: true});
  }
}
function header(kicker, title, subtitle, button = '') {
  return (
    '<header class="page-head"><div><p class="eyebrow">' +
    safe(kicker) +
    '</p><h1>' +
    safe(title) +
    '</h1><p class="lead">' +
    safe(subtitle) +
    '</p></div>' +
    button +
    '</header>'
  );
}
function runButton() {
  const busy = ui.pendingRun || Boolean(activeRun());
  return (
    '<button type="button" class="primary" data-action="start" ' +
    (busy || ui.pendingClear || !list(ui.data?.settings?.communes).length ? 'disabled' : '') +
    '>' +
    icon(busy ? 'activity' : 'play') +
    (ui.pendingRun ? 'Démarrage…' : busy ? 'Recherche en cours' : 'Lancer une recherche') +
    '</button>'
  );
}
function searchActions() {
  const hasResults = latestRuns().length || ui.data.listings.some(row =>
    row.origin === 'live' && (!row.followup?.stage || row.followup.stage === 'new') &&
    !row.followup?.note && !row.followup?.visitDate);
  if (!hasResults) return runButton();
  const busy = ui.pendingRun || activeRun();
  return '<div class="btns">' + runButton() + '<button type="button" class="secondary" data-action="clear-search" ' +
    'aria-haspopup="dialog" aria-controls="clear-search-dialog" ' +
    (busy ? 'disabled title="Attendez la fin de la recherche pour l’effacer."' : ui.pendingClear ? 'disabled' : '') +
    '>' + (ui.pendingClear ? 'Effacement…' : 'Effacer la recherche') + '</button></div>';
}
function renderNav() {
  const counts = ui.data
    ? {
        veille: ui.data.listings.filter((r) => inView(r, 'live') && qualified(r)).length,
        dossier: ui.data.listings.filter((r) => r.origin === 'baseline').length,
        journal: latestRuns().length,
      }
    : {};
  const cities = list(ui.data?.settings?.communes);
  $('#rail-area').textContent = cities.length === 1 ? cities[0] : cities.length ? cities.length + ' communes' : 'À configurer';
  $('#navigation').innerHTML = Object.entries(pages)
    .filter(([id]) => id !== 'dossier' || hasArchive())
    .map(
      ([id, [label, picture]]) =>
        '<a href="#' +
        id +
        '" ' +
        (currentPage() === id ? 'aria-current="page"' : '') +
        '>' +
        icon(picture) +
        '<span>' +
        label +
        '</span>' +
        (counts[id] !== undefined ? '<small>' + safe(counts[id]) + '</small>' : '') +
        '</a>',
    )
    .join('');
}
function metric(label, value) {
  return (
    '<div class="metric"><small>' +
    safe(label) +
    '</small><strong>' +
    safe(value) +
    '</strong></div>'
  );
}
function runTile() {
  const run = activeRun() || latestRuns()[0];
  const errorCount = run ? siteErrorCount(runErrorReport(run)) : null;
  let title = 'Aucune recherche lancée',
    description = 'La première recherche alimentera les annonces suivies.';
  if (run) {
    title = activeStatus(run.status) ? 'Recherche en cours' : 'Dernière recherche';
    const stages = list(run.stages),
      current =
        stages.find((s) => activeStatus(s.status) && s.status !== 'queued') ||
        stages.find((s) => s.status === 'queued');
    description = activeStatus(run.status)
      ? current
        ? textStage(current.name) + ' · ' + (plain(current.detail) || 'Traitement en cours')
        : 'En attente du premier contrôle.'
      : formatDate(run.finishedAt || run.startedAt, true) +
        ' · ' +
        (labels.run[run.status]?.[0] || 'Statut à confirmer');
  }
  return (
    '<section class="run-tile" aria-label="Suivi de la recherche"><span class="ico-wrap">' +
    icon('activity') +
    '</span><div class="run-copy"><h3>' +
    safe(title) +
    '</h3><p>' +
    safe(description) +
    '</p>' + (run ? '<p class="run-coverage">' +
      (numeric(run.stats?.verified) ? safe(run.stats.verified) +
        (run.stats.verified === 1 ? ' fiche publiée vérifiée' : ' fiches publiées vérifiées') + ' dans cette recherche. ' : '') +
      safe(coverageSummary(run)) +
      (errorCount ? ' ' + safe(errorCount) + ' en erreur.' : '') +
      '</p>' + window.RadarProgress.headline(run) : '') + '</div><a class="ghost" href="#journal">Journal ' +
    icon('arrow') +
    '</a></section>'
  );
}
const options = (items, selected) =>
  items
    .map(
      ([v, t]) =>
        '<option value="' +
        safe(v) +
        '" ' +
        (v === selected ? 'selected' : '') +
        '>' +
        safe(t) +
        '</option>',
    )
    .join('');
function filterControl(id, label, choices, value) {
  return (
    '<div class="control"><label for="filter-' +
    id +
    '">' +
    safe(label) +
    '</label><select data-filter="' +
    id +
    '" id="filter-' +
    id +
    '">' +
    options(choices, value) +
    '</select></div>'
  );
}
function listingsPanel(origin) {
  const f = filters[origin],
    s = ui.data.settings;
  return (
    '<section class="panel"><div class="panel-head"><div><h2>' +
    (origin === 'live' ? 'Annonces suivies' : 'Annonces archivées') +
    '</h2></div><div class="btns listing-actions">' +
    (origin === 'live' ? addListingButton : '') +
    '<button type="button" class="secondary" data-compare-open>Comparer</button><button type="button" class="secondary" data-action="export" title="Exporter les résultats filtrés en CSV">' +
    icon('file') +
    'Exporter</button></div></div>' +
    '<div class="toolbar"><div class="control grow"><label for="filter-text">Recherche</label><input id="filter-text" data-filter="text" type="search" placeholder="Commune, titre ou référence" value="' +
    safe(f.text) +
    '"></div>' +
    filterControl(
      'budget',
      'Budget total',
      [
        ['all', 'Tous les prix'],
        ['target', '≤ ' + money(s.budgetTarget)],
        ['stretch', 'Entre les deux plafonds'],
        ['above', '> ' + money(s.budgetMax)],
        ['unknown', 'Total inconnu'],
      ],
      f.budget,
    ) +
    filterControl(
      'garage',
      'Stationnement',
      [
        ['all', 'Tous'],
        ['garage', 'Garage ou box'],
        ['closed', 'Box fermé annoncé'],
        ['space', 'Place annoncée'],
        ['unknown', 'Sans garage établi'],
      ],
      f.garage,
    ) +
    filterControl('leasePeriod', 'Durée annoncée',
      [['all', 'Toutes les durées'], ...Object.entries(leaseLabels)], f.leasePeriod) +
    filterControl(
      'status',
      'Statut',
      [
        ['open', 'À étudier'],
        ['all', 'Tous les statuts'],
        ['candidate', 'À contacter'],
        ['review', 'À vérifier'],
        ['excluded', 'Écartées'],
        ['unavailable', 'Indisponibles'],
      ],
      f.status,
    ) +
    (window.RadarFollowup ? filterControl('followup', 'Suivi personnel', window.RadarFollowup.filters, f.followup) : '') +
    filterControl(
      'sort',
      'Trier par',
      [
        ['match', 'Adéquation au profil'],
        ['score', 'Note décroissante'],
        ['price', 'Prix croissant'],
        ['recent', 'Plus récentes'],
        ['city', 'Commune'],
      ],
      f.sort,
    ) +
    '</div><details class="advanced-filters" data-advanced="' + origin + '" ' + (f.expanded ? 'open' : '') +
    '><summary>Filtres avancés<span data-filter-count></span></summary><div class="toolbar">' +
    filterControl('dpe', 'Classe énergétique', [['all','Toutes les classes'], ...[...'ABCDEFG'].map(grade => [grade,grade]), ['unknown','Non renseignée']], f.dpe) +
    filterControl('floor', 'Étage', [['all','Tous les étages'],['ground','Rez-de-chaussée'],['upper','Étage supérieur'],['unknown','Non renseigné']], f.floor) +
    filterControl('cost', 'Coût mensuel estimé', [['all','Tous'],['known','Chiffré'],['unknown','À compléter']], f.cost) +
    filterControl('change', 'Dernier changement', [['all','Tous'],['priceDrop','Prix en baisse'],['available','De nouveau disponible'],['unavailable','Fiche retirée'],
      ['firstSeen','Première observation']], f.change) + '</div></details><div id="result-area"></div></section>'
  );
}
function normalize(value) {
  return String(value ?? '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLocaleLowerCase('fr')
    .trim();
}
function resultRows(origin) {
  const f = filters[origin],
    settings = ui.data.settings,
    q = normalize(f.text);
  const rows = ui.data.listings.filter((row) => {
    if (!inView(row, origin)) return false;
    const dpe = /^[A-G]$/i.test(row.dpe) ? row.dpe.toUpperCase() : 'unknown';
    if (f.dpe !== 'all' && dpe !== f.dpe) return false;
    if (f.floor === 'ground' && row.floor !== 0 || f.floor === 'upper' && !(numeric(row.floor) && Number(row.floor) > 0) ||
        f.floor === 'unknown' && numeric(row.floor)) return false;
    if (f.cost === 'known' && !numeric(row.monthlyCost?.total) || f.cost === 'unknown' && numeric(row.monthlyCost?.total)) return false;
    if (f.change !== 'all' && row.lastChange?.kind !== f.change) return false;
    if (f.leasePeriod !== 'all' && listingLeasePeriod(row) !== f.leasePeriod) return false;
    if (window.RadarFollowup && !window.RadarFollowup.matches(row, f.followup)) return false;
    if (f.status === 'open' && !qualified(row)) return false;
    if (!['open', 'all'].includes(f.status) && row.status !== f.status) return false;
    if (q && !normalize([row.title, row.city, row.id].join(' ')).includes(q)) return false;
    const known = knownBudgetTotal(row),
      price = Number(row.price);
    if (f.budget === 'target' && (!known || price > settings.budgetTarget)) return false;
    if (
      f.budget === 'stretch' &&
      (!known || price <= settings.budgetTarget || price > settings.budgetMax)
    )
      return false;
    if (f.budget === 'above' && (!known || price <= settings.budgetMax)) return false;
    if (f.budget === 'unknown' && known) return false;
    if (f.garage === 'garage' && !knownGarage(row)) return false;
    if (['closed', 'space'].includes(f.garage) && row.garage !== f.garage) return false;
    if (f.garage === 'unknown' && knownGarage(row)) return false;
    return true;
  });
  const val = (n, missing) => (numeric(n) ? Number(n) : missing);
  return rows.sort((a, b) => {
    if (f.sort === 'match') {
      const rank = (row) => {
        if (row.status === 'unavailable') return 5;
        if (row.match?.status === 'excluded') return 4;
        if (row.verification === 'blocked' || row.verification === 'unverified') return 3;
        return { candidate: 0, review: 1 }[row.match?.status] ?? 2;
      };
      const gap = rank(a) - rank(b) ||
        (settings.criteria?.rankingWeights ? val(b.score, -1) - val(a.score, -1) : 0) ||
        list(a.match?.missing).length - list(b.match?.missing).length ||
        val(b.match?.preferenceHits, -1) - val(a.match?.preferenceHits, -1);
      if (gap) return gap;
    }
    if (f.sort === 'city')
      return (
        String(a.city || '').localeCompare(String(b.city || ''), 'fr') ||
        String(a.title || '').localeCompare(String(b.title || ''), 'fr')
      );
    if (f.sort === 'price')
      return (
        val(a.price, Infinity) - val(b.price, Infinity) || String(a.id).localeCompare(String(b.id))
      );
    if (f.sort === 'recent')
      return (
        (Date.parse(b.addedAt || b.seenAt) || 0) - (Date.parse(a.addedAt || a.seenAt) || 0) ||
        String(a.id).localeCompare(String(b.id))
      );
    return (
      val(b.score, -1) - val(a.score, -1) ||
      val(a.price, Infinity) - val(b.price, Infinity) ||
      String(a.id).localeCompare(String(b.id))
    );
  });
}
function resultRow(row) {
  const link = webUrl(row.url),
    meta = [
      row.city,
      numeric(row.area) ? Number(row.area).toLocaleString('fr-FR') + ' m²' : null,
      leaseLabels[listingLeasePeriod(row)],
      row.availableFrom ? 'Libre à partir du ' + formatDate(row.availableFrom) : null,
      row.verification && row.verification !== 'active' ? verificationText[row.verification] : null,
      plain(row.source) && row.checkedAt ? row.source + ' · ' + formatDate(row.checkedAt) : null,
    ]
      .filter(Boolean)
      .join(' · ');
  return (
    '<tr><td>' + (window.RadarAnalysis.photoUrl(row) ? '<img class="listing-thumb" loading="lazy" alt="" src="' +
      safe(window.RadarAnalysis.photoUrl(row)) + '">' : '') + '<button class="list-title" type="button" data-detail="' +
    safe(row.id) +
    '">' +
    safe(row.title || 'Annonce sans titre') +
    '</button><span class="subline">' +
    safe(meta || 'Localisation non renseignée') + '</span>' +
    (['priceDrop','priceRise','available','unavailable','sourceAdded'].includes(row.lastChange?.kind)
      ? '<small class="event-label">' + safe(window.RadarAnalysis.eventNames[row.lastChange.kind]) + '</small>' : '') +
    (row.match?.status ? '<span class="match-line">' + chip(row.match.status, 'match') +
      (list(row.match.missing).length ? '<small>' + list(row.match.missing).length + ' à confirmer</small>' : '') + '</span>' : '') +
    '</td>' +
    '<td class="amount">' +
    safe(money(numeric(row.price) ? row.price : row.listedPrice)) +
    (numeric(row.price) || numeric(row.listedPrice)
      ? '<span class="subline">' + safe(priceCellLabel(row)) + '</span>'
      : '') +
    '</td><td class="station">' +
    safe(labels.garage[row.garage] || labels.garage.unknown) +
    '</td><td class="score col-score">' +
    safe(scoreText(row.score)) +
    '</td>' +
    '<td class="status-cell">' +
    chip(row.status, 'home') +
    (window.RadarFollowup && row.followup ? '<small class="subline">' + safe(window.RadarFollowup.stageLabel(row)) + '</small>' : '') +
    '</td><td class="source-cell">' +
    '<button type="button" class="compare-toggle" data-compare-id="' + safe(row.id) + '" aria-pressed="false">Comparer</button>' +
    (link
      ? '<a class="icon-btn" href="' +
        safe(link) +
        '" target="_blank" rel="noopener noreferrer" aria-label="Ouvrir l’annonce ' +
        safe(row.title || row.id) +
        '">' +
        icon('open') +
        '</a>'
      : '<span class="subline">Lien inconnu</span>') +
    '</td></tr>'
  );
}
function paintResults() {
  const el = $('#result-area');
  if (!el || !ui.data) return;
  const origin = currentPage() === 'dossier' ? 'baseline' : 'live',
    f = filters[origin],
    rows = resultRows(origin),
    total = ui.data.listings.filter((r) => inView(r, origin)).length;
  const advanced = ['dpe','floor','cost','change'].filter(key => f[key] !== 'all').length;
  const countLabel = document.querySelector('[data-filter-count]');
  if (countLabel) countLabel.textContent = advanced ? ' · ' + advanced + (advanced === 1 ? ' actif' : ' actifs') : '';
  const count = rows.length,
    pages = Math.max(1, Math.ceil(count / resultSize));
  f.page = Math.min(f.page, pages);
  const slice = rows.slice((f.page - 1) * resultSize, f.page * resultSize);
  if (!count) {
    const archived = origin === 'baseline',
      filtered = total > 0,
      lastRun = latestRuns()[0],
      dnsFailure = !archived && hasDnsFailure(lastRun);
    const taskRows = list(lastRun?.taskProgress ?? lastRun?.stats?.taskProgress);
    const incomplete = !archived && (['failed','interrupted','partial'].includes(lastRun?.status) ||
      taskRows.some(row => row.error > 0 || row.restricted > 0 || row.unknown > 0 || row.remaining > 0));
    const allEmpty = taskRows.length > 0 && taskRows.every(row => row.planned > 0 && row.planned === row.empty);
    const heading = filtered
      ? 'Aucune annonce pour ces filtres'
      : archived
        ? 'Aucun dossier initial chargé'
        : dnsFailure ? 'Collecte interrompue' : allEmpty ? 'Les catalogues consultés indiquent zéro résultat' :
          incomplete ? 'Aucune annonce confirmée' : 'Aucune annonce issue des recherches';
    const body = filtered
      ? 'Modifiez les filtres pour revoir les annonces de cette vue.'
      : archived
        ? 'Le dossier historique est vide.'
        : dnsFailure ? 'Vous pouvez ajouter une annonce manuellement pendant l’interruption.' :
          incomplete && !allEmpty ? 'La couverture est incomplète. Le journal indique les accès restreints, les erreurs et les lectures en attente.' :
          list(ui.data.settings?.communes).length ? 'Le journal détaille les sources consultées et le bilan de la recherche.' :
            'Ajoutez vos communes et choisissez vos critères dans le profil avant la première recherche.';
    el.innerHTML =
      '<div class="empty"><span class="empty-ico">' +
      icon('home') +
      '</span><h3>' +
      heading +
      '</h3><p>' +
      body +
      '</p>' +
      (filtered
        ? '<button class="secondary" data-action="reset" type="button">Réinitialiser les filtres</button>'
        : !archived && (dnsFailure || list(ui.data.settings?.communes).length)
          ? '<a class="link" href="#journal">Consulter le journal ' + icon('arrow') + '</a>'
        : !archived
          ? '<a class="link" href="#reglages">Configurer mon profil ' + icon('arrow') + '</a>'
          : '') +
      '</div>';
    window.RadarCompare?.sync(ui.data.listings);
    return;
  }
  el.innerHTML =
    '<div class="result-count">' +
    count +
    ' sur ' +
    total +
    ' annonce' +
    (total > 1 ? 's' : '') +
    '</div><div class="result-wrap"><table><thead><tr><th>Logement</th><th>Prix / total</th><th>Stationnement</th><th class="col-score">Note</th><th>Statut</th><th><span class="sr">Comparaison et lien source</span></th></tr></thead><tbody>' +
    slice.map(resultRow).join('') +
    '</tbody></table></div>' +
    (pages > 1
      ? '<div class="result-foot"><span>Page ' +
        f.page +
        ' sur ' +
        pages +
        '</span><div class="btns"><button type="button" class="secondary" data-page-step="-1" ' +
        (f.page === 1 ? 'disabled' : '') +
        '>Précédente</button><button type="button" class="secondary" data-page-step="1" ' +
        (f.page === pages ? 'disabled' : '') +
        '>Suivante</button></div></div>'
      : '');
  window.RadarCompare?.sync(ui.data.listings);
}
// Verified public rental result pages. SeLoger's opaque place IDs belong to the publisher.
// Qualified names use the same INSEE labels as the effective search perimeter (including its radius).
const localPortalPages = new Map([
  ["Bandol", 'bandol-83150', 'ad08fr34250'],
  ["Le Beausset", 'le-beausset-83330', 'ad08fr34257'],
  ["Belgentier", 'belgentier-83210', 'ad08fr34258'],
  ["Bormes-les-Mimosas", 'bormes-les-mimosas-83230', 'ad08fr34260'],
  ["La Cadière-d'Azur", 'la-cadiere-d-azur-83740', 'ad08fr34267'],
  ["Carnoules", 'carnoules-83660', 'ad08fr34273'],
  ["Carqueiranne", 'carqueiranne-83320', 'ad08fr34274'],
  ["Le Castellet (INSEE 83035)", 'le-castellet-83330', 'ad08fr34275'],
  ["La Crau", 'la-crau-83260', 'ad08fr34287'],
  ["Cuers", 'cuers-83390', 'ad08fr34289'],
  ["Évenos", 'evenos-83330', 'ad08fr34293'],
  ["La Farlède", 'la-farlede-83210', 'ad08fr34294'],
  ["La Garde (INSEE 83062)", 'la-garde-83130', 'ad08fr34302'],
  ["Garéoult", 'gareoult-83136', 'ad08fr34304'],
  ["Hyères", 'hyeres-83400', 'ad08fr34309'],
  ["La Londe-les-Maures", 'la-londe-les-maures-83250', 'ad08fr34311'],
  ["Méounes-lès-Montrieux", 'meounes-les-montrieux-83136', 'ad08fr34317'],
  ["Néoules", 'neoules-83136', 'ad08fr34328'],
  ["Ollioules", 'ollioules-83190', 'ad08fr34330'],
  ["Pierrefeu-du-Var", 'pierrefeu-du-var-83390', 'ad08fr34331'],
  ["Pignans", 'pignans-83790', 'ad08fr34332'],
  ["Le Pradet", 'le-pradet-83220', 'ad08fr34338'],
  ["Puget-Ville", 'puget-ville-83390', 'ad08fr34340'],
  ["Le Revest-les-Eaux", 'le-revest-les-eaux-83200', 'ad08fr34343'],
  ["Rocbaron", 'rocbaron-83136', 'ad08fr34346'],
  ["Sainte-Anastasie-sur-Issole", 'sainte-anastasie-sur-issole-83136', 'ad08fr34351'],
  ["Saint-Cyr-sur-Mer", 'saint-cyr-sur-mer-83270', 'ad08fr34352'],
  ["Sanary-sur-Mer", 'sanary-sur-mer-83110', 'ad08fr34364'],
  ["La Seyne-sur-Mer", 'la-seyne-sur-mer-83500', 'ad08fr34367'],
  ["Signes", 'signes-83870', 'ad08fr34368'],
  ["Six-Fours-les-Plages", 'six-fours-les-plages-83140', 'ad08fr34370'],
  ["Solliès-Pont", 'sollies-pont-83210', 'ad08fr34371'],
  ["Solliès-Toucas", 'sollies-toucas-83210', 'ad08fr34372'],
  ["Solliès-Ville", 'sollies-ville-83210', 'ad08fr34373'],
  ["Toulon", 'toulon-83000', 'ad08fr34378'],
  ["La Valette-du-Var", 'la-valette-du-var-83160', 'ad08fr34385'],
  ["Saint-Mandrier-sur-Mer", 'saint-mandrier-sur-mer-83430', 'ad08fr34394'],
].map(([town, locality, id]) => [normalize(town), {locality, id}]));
let selectedPortalTown = '';

function portalLinks(town) {
  const local = localPortalPages.get(normalize(town));
  const leboncoin = local
    ? 'https://www.leboncoin.fr/cl/locations/cp_' + local.locality.replace(/-(\d{5})$/, '_$1')
    : 'https://www.leboncoin.fr/c/locations';
  const seloger = local
    ? 'https://www.seloger.com/recherche/location/immobilier/provence-alpes-cote-d-azur/' + local.locality + '/' + local.id
    : 'https://www.seloger.com/recherche/location/immobilier/france/ad02fr1';
  return '<p class="hint">' +
    (local ? 'Locations à ' + safe(town.replace(/ \(INSEE [0-9A-Z]{5}\)$/, '')) + '. Affinez les critères sur chaque site.' :
      'Recherche nationale. Choisissez ' + (town ? safe(town) : 'votre commune') + ' sur le portail.') +
    '</p><div class="btns"><a class="secondary" target="_blank" rel="noopener noreferrer" href="' + leboncoin +
    '">Leboncoin ' + icon('open') + '</a><a class="secondary" target="_blank" rel="noopener noreferrer" href="' +
    seloger + '">SeLoger ' + icon('open') + '</a></div>';
}

function manualPortals(cities) {
  const town = cities.includes(selectedPortalTown) ? selectedPortalTown : cities[0] || '';
  return '<section class="panel"><div class="panel-head"><h2>Consulter Leboncoin et SeLoger</h2></div>' +
    '<div class="form-section"><p class="desc">Ouvrez ces portails pour chercher vous-même. Pour garder une annonce dans Radar, utilisez « Ajouter une annonce » et collez son lien.</p>' +
    (cities.length ? '<label class="form-field"><span>Commune suivie</span><select id="portal-town">' +
      options(cities.map(city => [city, city]), town) + '</select></label>' : '') +
    '<div id="portal-links">' + portalLinks(town) + '</div></div></section>';
}

document.addEventListener('change', (event) => {
  if (event.target.id !== 'portal-town') return;
  selectedPortalTown = event.target.value;
  $('#portal-links').innerHTML = portalLinks(selectedPortalTown);
});

function dashboard() {
  const data = ui.data,
    s = data.settings,
    open = data.listings.filter((r) => inView(r, 'live') && qualified(r));
  const cities = list(s.communes);
  if (!data.listings.some(row => inView(row, 'live')) && !latestRuns().length) {
    const configured = cities.length > 0;
    return header('Recherche locative', 'Veille immobilière', 'Votre espace de recherche et de suivi des logements.') +
      '<section class="atlas-welcome"><div class="atlas-intro"><h2>' + (configured ? 'Votre périmètre est prêt.' : 'Où souhaitez-vous habiter ?') + '</h2>' +
      '<p>' + (configured ? 'Lancez la collecte pour vérifier les sources de votre périmètre.' :
        'Choisissez une commune, tracez votre rayon et indiquez ce qui compte pour votre prochain logement.') + '</p>' +
      '<div class="btns">' + (configured ? runButton() : '') +
      '<a class="' + (configured ? 'secondary' : 'primary') + '" href="#reglages">' +
      (configured ? 'Modifier mon profil' : 'Configurer mon profil') + icon('arrow') + '</a></div>' +
      (configured ? '<dl class="start-summary"><div><dt>Périmètre</dt><dd>' + cities.length + (cities.length === 1 ? ' commune' : ' communes') +
      '</dd></div><div><dt>Budget cible</dt><dd>' + safe(money(s.budgetTarget)) + '</dd></div></dl>' : '') + '</div>' +
      '<figure class="atlas-art"><img alt="Répartition des centres communaux en France métropolitaine" src="/atlas-france.svg" width="367" height="342"><figcaption>Centres des communes · <a href="/communes-sources.html" target="_blank" rel="noopener noreferrer">Sources</a></figcaption></figure></section>' +
      '<section class="import-callout"><span class="ico-wrap">' + icon('home') + '</span><div><h2>Vous avez déjà trouvé une annonce ?</h2>' +
      '<p>Gardez son lien, comparez son coût et préparez votre visite.</p></div>' + addListingButton + '</section>' +
      (hasArchive() ? '<a class="link" href="#dossier">Consulter les annonces archivées ' + icon('arrow') + '</a>' : '') +
      manualPortals(cities);
  }
  return (
    header(
      'Recherche locative',
      'Veille immobilière',
      list(s.communes).length +
        ' communes suivies · Budget cible ' +
        money(s.budgetTarget) +
        ' par mois.',
      searchActions(),
    ) +
    networkHelp(latestRuns()[0]) +
    '<div class="metric-grid">' +
    metric('Annonces à étudier', open.length) +
    metric('À contacter', open.filter((r) => r.status === 'candidate').length) +
    metric(
      'Dans la cible CC',
      open.filter((r) => knownBudgetTotal(r) && Number(r.price) <= s.budgetTarget).length,
    ) +
    metric('Écartées du profil', data.listings.filter(row => inView(row, 'live') && row.status === 'excluded').length) +
    '</div>' +
    runTile() +
    (open.length ? '<p class="quality-caption">Parmi les annonces à étudier · Publications vérifiées <strong>' +
      open.filter(row => row.verification === 'active').length + '/' + open.length + '</strong> · Coûts mensuels complets <strong>' +
      open.filter(row => numeric(row.monthlyCost?.total)).length + '/' + open.length + '</strong></p>' : '') +
    listingsPanel('live') +
    manualPortals(cities)
  );
}
function mapPage() {
  const anchors = list(ui.data.settings.geoAreas).filter(area => area.code);
  const title = header('Périmètre de recherche', 'Carte des communes',
    'Explorez les communes suivies autour de chaque point de départ.');
  if (!anchors.length) return title + '<section class="panel map-empty"><h2>Choisir un point de départ</h2>' +
    '<p>Sélectionnez une commune dans le référentiel pour afficher sa position et ses voisines.</p>' +
    '<a class="primary" href="#reglages">Configurer mon périmètre</a></section>';
  const anchor = anchors.find(a => a.code === ui.mapCenter) || anchors[0];
  return title + '<section class="panel atlas-panel"><div class="panel-head"><label class="form-field"><span>Centre affiché sur la carte</span>' +
    '<select id="atlas-center">' + options(anchors.map(a => [a.code, a.name + ' (' + a.department + ')']), anchor.code) + '</select></label>' +
    '<div class="map-radius-label">' + (anchor.radiusKm ? safe(anchor.radiusKm) + ' km de rayon' : 'Sans rayon (0 km)') +
    '<a class="link" href="#reglages">Modifier le périmètre</a></div></div><div id="atlas-map"></div></section>';
}
function mountAtlas() {
  const host = $('#atlas-map');
  if (!host) return;
  const settings = ui.data.settings, anchors = list(settings.geoAreas);
  const area = anchors.find(a => a.code === $('#atlas-center').value);
  window.RadarMap.mount(host, {area, anchors, exclusions: new Set(list(settings.excludedCommuneCodes)),
    listings: ui.data.listings.filter(row => inView(row, 'live')), cities: settings.communes, api, safe, memory: ui.mapMemory});
}
function baseline() {
  const rows = ui.data.listings.filter((r) => r.origin === 'baseline');
  const stamp = ui.data.baselineDate
    ? 'Dossier constitué le ' + formatDate(ui.data.baselineDate) + '. '
    : '';
  return (
    header(
      'Historique importé',
      'Annonces archivées',
      stamp +
        'Les prix et statuts correspondent au contrôle initial. La disponibilité actuelle est à vérifier.',
    ) +
    '<div class="metric-grid">' +
    metric('Annonces recensées', rows.length) +
    metric('À contacter', rows.filter((r) => r.status === 'candidate').length) +
    metric('À vérifier', rows.filter((r) => r.status === 'review').length) +
    metric(
      'Écartées ou indisponibles',
      rows.filter((r) => ['excluded', 'unavailable'].includes(r.status)).length,
    ) +
    '</div>' +
    listingsPanel('baseline')
  );
}
function textStage(name) {
  const words = {
    'Vérification des fiches': 'Contrôle final des fiches',
    discovery: 'Découverte',
    discover: 'Découverte',
    fetch: 'Lecture des sources',
    verify: 'Vérification',
    verification: 'Vérification',
    enrichment: 'Enrichissement',
    analysis: 'Analyse',
    score: 'Notation',
    scoring: 'Notation',
    deduplicate: 'Déduplication',
    deduplication: 'Déduplication',
    persist: 'Enregistrement',
    save: 'Enregistrement',
    publish: 'Publication',
    monitoring: 'Supervision',
    complete: 'Bilan',
  };
  return words[name] || plain(name) || 'Étape';
}
function descriptive(value) {
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map(descriptive).filter(Boolean).join('\n');
  if (value && typeof value === 'object')
    return plain(value.message) || plain(value.detail) || plain(value.error) || '';
  return '';
}
function coverageRows(run) {
  const rows = activeStatus(run.status) ? run.coverage ?? run.stats?.coverage : run.stats?.coverage ?? run.coverage;
  return Array.isArray(rows) ? rows : null;
}
function coverageSummary(run) {
  const rows = coverageRows(run);
  const selected = list(run.settings?.communes);
  if (!rows) {
    if (activeStatus(run.status)) return 'En attente du relevé par commune.';
    const planned = new Set(Object.values(run.settings?.zones || {}).flat()).size;
    return (planned && selected.length ? planned + '/' + selected.length + ' communes programmées. ' : '') +
      'Couverture individuelle non consignée.';
  }
  const count = selected.length || rows.length;
  const attempted = rows.filter(row => row.cataloguesAttempted > 0).length;
  const read = rows.filter(row => row.cataloguesRead > 0).length;
  const verified = rows.filter(row => row.verified > 0).length;
  const stats = run.stats || {};
  const total = [stats.cataloguesAttempted, stats.cataloguesPlanned, stats.detailUrlsChecked, stats.detailUrlsConsidered];
  const checks = total.every(Number.isInteger)
    ? ' ' + total[0] + '/' + total[1] + ' catalogues tentés, agences comprises. ' +
      total[2] + '/' + total[3] + ' liens de fiches contrôlés, refus d’accès compris.'
    : '';
  return 'Catalogue tenté dans ' + attempted + '/' + count + ' communes et lu dans ' + read +
    '/' + count + '. Au moins une fiche vérifiée dans ' + verified + '/' + count + ' communes.' + checks;
}
const coverageLabels = {
  verified: 'Fiche vérifiée', read: 'Catalogue lu', pending: 'Lecture en cours',
  failed: 'Échec de lecture', unattempted: 'Sans tentative',
};
function diagnosticDetails(key, title, contents) {
  return '<details class="coverage-detail" data-diagnostic="' + safe(key) + '" ' +
    (ui.openDiagnostics.has(key) ? 'open' : '') + '><summary id="diag-' + safe(encodeURIComponent(key)) + '">' + safe(title) +
    '</summary>' + contents + '</details>';
}
function siteErrorCount(report) {
  if (!Array.isArray(report?.siteErrors)) return null;
  const count = report.siteErrors.length;
  if (report.siteErrorsPartial && count === 0) return null;
  if (count === 0) return 'Aucun site';
  return (report.siteErrorsPartial ? 'Au moins ' : '') + count + (count > 1 ? ' sites' : ' site');
}
function runErrorReport(run) {
  const stats = run.stats || {};
  return Array.isArray(run.siteErrors) && (activeStatus(run.status) || !Array.isArray(stats.siteErrors)) ? run : stats;
}
function unreadLinks(run) {
  const stats = run.stats || {}, count = stats.detailsNotInspected;
  if (Number.isInteger(count)) {
    if (count <= 0) return '';
    return '<p class="hint">' + count +
      (count === 1 ? ' lien de fiche repéré est resté sans lecture.' : ' liens de fiches repérés sont restés sans lecture.') +
      ' La disponibilité reste inconnue pour ces liens.</p>';
  }
  const zones = Object.entries(stats.detailsNotInspectedByZone || {}).filter(([, n]) => Number.isInteger(n) && n > 0);
  if (!zones.length) return '';
  const total = zones.reduce((sum, [, n]) => sum + n, 0);
  const label = total + (total === 1 ? ' lien signalé' : ' liens signalés') +
    ' sans inspection en cumulant les secteurs (doublons possibles)';
  return diagnosticDetails(run.id + '/liens', label, '<ul class="site-error-list">' +
    zones.map(([zone, n]) => '<li>' + safe(zone) + ' · ' + n + (n === 1 ? ' lien' : ' liens') + '</li>').join('') +
    '</ul><p class="hint">Les secteurs affichés ont atteint leur limite de lecture. Un lien a pu être contrôlé ailleurs ou lors du contrôle final.</p>');
}
function siteErrorCell(report, key, running = false) {
  const label = siteErrorCount(report);
  if (label === null) return '<span class="hint">' + (running ? 'Bilan en attente' : 'Non consigné') + '</span>';
  if (!report.siteErrors.length) return '<span class="coverage-no-error">0</span>';
  const detail = '<ul class="site-error-list">' + report.siteErrors.map(entry =>
    '<li><strong>' + safe(entry.site) + '</strong>' +
    list(entry.reasons).map(reason => '<small>' + safe(reason) + '</small>').join('') + '</li>'
  ).join('') + '</ul>';
  return diagnosticDetails(key, label, detail);
}
function manualLeads(run) {
  const seen = new Set(), entries = [];
  for (const lead of list(run.stats?.detailLeads)) {
    const raw = plain(lead?.url);
    if (!/^https:\/\//i.test(raw)) continue;
    const href = webUrl(raw);
    if (!href || seen.has(href)) continue;
    const url = new URL(href);
    if (url.port || url.origin === location.origin) continue;
    seen.add(href);
    entries.push({href, host: url.hostname, path: url.pathname, site: plain(lead.site), reason: plain(lead.reason)});
  }
  if (!entries.length) return '';
  const key = String(run.id), pages = Math.ceil(entries.length / resultSize);
  const page = Math.min(ui.leadPages.get(key) || 1, pages);
  const start = (page - 1) * resultSize, end = Math.min(start + resultSize, entries.length);
  const rows = entries.slice(start, end).map((lead, offset) =>
    '<li><a href="' + safe(lead.href) + '" target="_blank" rel="noopener noreferrer">' +
    safe(lead.site || lead.host) + ' · fiche ' + (start + offset + 1) + ' ' + icon('open') + '</a>' +
    '<small class="lead-url" title="' + safe(lead.href) + '">' + safe(lead.host + lead.path) + '</small>' +
    (lead.reason ? '<small>' + safe(lead.reason) + '</small>' : '') + '</li>'
  ).join('');
  const pagination = pages < 2 ? '' : '<nav class="btns" aria-label="Pagination des fiches à ouvrir">' +
    '<button type="button" class="secondary" data-lead-page="' + (page - 1) + '" ' +
    (page === 1 ? 'disabled' : '') + '>Précédentes</button><span>Page ' + page + ' sur ' + pages + '</span>' +
    '<button type="button" class="secondary" data-lead-page="' + (page + 1) + '" ' +
    (page === pages ? 'disabled' : '') + '>Suivantes</button></nav>';
  return diagnosticDetails(key + '/a-ouvrir', 'Fiches à ouvrir sur le site (' + entries.length + ')',
    '<p class="hint">La commune et la disponibilité de ces logements restent à confirmer auprès de l’éditeur.</p>' +
    '<ul class="site-error-list manual-leads">' + rows + '</ul>' + pagination);
}
function catalogueLinks(run) {
  const links = list(run.stats?.catalogueLeads).filter(lead => {
    const url = webUrl(lead.url);
    return url && /^https:\/\//i.test(lead.url) && new URL(url).origin !== location.origin;
  });
  if (!links.length) return '';
  return diagnosticDetails(run.id + '/catalogues-manuels', 'Catalogues à consulter manuellement (' + links.length + ')',
    '<ul class="site-error-list manual-leads">' + links.map(lead =>
      '<li><a href="' + safe(lead.url) + '" target="_blank" rel="noopener noreferrer">' + safe(lead.site || new URL(lead.url).hostname) +
      ' ' + icon('open') + '</a><small class="lead-url">' + safe(new URL(lead.url).pathname) + '</small><small>' +
      safe(lead.reason || 'Accès manuel') + '</small></li>').join('') + '</ul>' + addListingButton);
}
function catalogueResult(row, key) {
  const counts = [
    [row.cataloguesEmpty, 'catalogue indique zéro résultat', 'catalogues indiquent zéro résultat'],
    [row.cataloguesUnknown, 'catalogue sans lien identifiable', 'catalogues sans lien identifiable'],
    [row.cataloguesSkipped, 'catalogue non tenté', 'catalogues non tentés'],
  ].filter(([n]) => Number.isInteger(n) && n > 0);
  const summary = counts.map(([n, one, several]) => n + ' ' + (n === 1 ? one : several)).join(' · ');
  const details = row.detail ? diagnosticDetails(key, 'Détail des catalogues', '<p>' + safe(row.detail) + '</p>') : '';
  return safe(coverageLabels[row.status] || 'Suivi non renseigné') +
    (summary ? '<small>' + safe(summary) + '</small>' : '') + details;
}
function coverageTable(run) {
  const rows = coverageRows(run);
  if (!rows) return '';
  const lookup = new Map(rows.map(row => [row.city, row]));
  const selected = list(run.settings?.communes);
  const cities = selected.length ? selected : [...lookup.keys()];
  const query = ui.coverageQueries.get(String(run.id)) || '';
  const needle = normalize(query);
  const number = value => Number.isInteger(value) && value >= 0 ? value : '—';
  const lines = [...cities].sort((a,b) => a.localeCompare(b, 'fr')).map(city => {
    const row = lookup.get(city) || {};
    return '<tr data-city="' + safe(city) + '"' + (normalize(city).includes(needle) ? '' : ' hidden') + '>' +
      '<th scope="row">' + safe(city) + '</th><td>' + catalogueResult(row, run.id + '/catalogues/' + city) + '</td>' +
      [row.cataloguesPlanned, row.cataloguesAttempted, row.cataloguesRead, row.verified]
        .map(n => '<td>' + number(n) + '</td>').join('') +
      '<td class="coverage-errors">' + siteErrorCell(row, run.id + '/errors/' + city, activeStatus(run.status)) + '</td></tr>';
  }).join('');
  const visible = cities.filter(city => normalize(city).includes(needle)).length;
  return '<label class="coverage-find">Chercher une commune<input type="search" id="coverage-' + safe(run.id) +
    '" data-coverage-query="' + safe(run.id) + '" value="' + safe(query) + '"></label>' +
    '<p class="hint">Les catalogues sont comptés pour la commune ciblée et les fiches pour celle du logement. Un même site peut avoir des pages lues et des pages en erreur.</p>' +
    '<p class="hint coverage-counter" role="status">' + visible + ' / ' + cities.length + ' communes affichées</p>' +
    '<div class="coverage-scroll" role="region" aria-label="Résultats par commune" tabindex="0"><table>' +
    '<thead><tr><th scope="col">Commune</th><th scope="col">Résultat</th><th scope="col">Catalogues prévus</th>' +
    '<th scope="col">Tentés</th><th scope="col">Lus</th><th scope="col">Fiches vérifiées</th><th scope="col">Sites en erreur</th></tr></thead><tbody>' +
    lines + '</tbody></table></div>';
}
function journal() {
  const runs = latestRuns();
  const body = runs.length
    ? '<ol class="history-list">' +
      runs
        .map((run) => {
          const time = run.startedAt ? formatDate(run.startedAt, true) : 'En attente du démarrage',
            stages = list(run.stages),
            stats = run.stats || {};
          const figures = [
            ['discovered', 'repérées'],
            ['verified', 'vérifiées'],
            ['new', 'nouvelles'],
            ['changed', 'modifiées'],
          ]
            .filter(([key]) => numeric(stats[key]))
            .map(([key, title]) => stats[key] + ' ' + title);
          const warnings = [
              ...new Set(
                [...list(run.errors), ...list(stats.warnings)].map(descriptive).filter(Boolean),
              ),
            ],
            error = descriptive(run.error);
          const report = runErrorReport(run);
          const errors = siteErrorCount(report);
          if (errors !== null) figures.push(errors.toLocaleLowerCase('fr') + ' en erreur');
          return (
            '<li><details data-run="' +
            safe(run.id) +
            '" ' +
            (ui.openHistory.has(String(run.id)) ? 'open' : '') +
            '><summary><div><strong>' +
            safe(time) +
            '</strong><span class="summary-extra">' +
            safe(hasDnsFailure(run) ? 'DNS en échec · aucune fiche vérifiée' : figures.length ? figures.join(' · ') : 'Bilan en attente') +
            '</span></div><div class="btns">' +
            chip(run.status, 'run') +
            '<span class="caret">' +
            icon('caret') +
            '</span></div></summary>' +
            (run.finishedAt
              ? '<p class="hint">Clôture le ' + safe(formatDate(run.finishedAt, true)) + '.</p>'
              : '') +
            '<div class="run-source-errors"><strong>Sites en erreur</strong>' +
            siteErrorCell(report, run.id + '/sources', activeStatus(run.status)) + '</div>' +
            '<div data-task-progress></div>' + unreadLinks(run) +
            '<div data-leads-body>' + (ui.openHistory.has(String(run.id)) ? manualLeads(run) + catalogueLinks(run) : '') + '</div>' +
            '<section class="commune-coverage"><h3>Vérification par commune</h3><p>' + safe(coverageSummary(run)) +
            '</p><div data-coverage-body>' + (ui.openHistory.has(String(run.id)) ? coverageTable(run) : '') + '</div></section>' +
            (stages.length
              ? '<ol class="stage-list">' +
                stages
                  .map(
                    (stage) =>
                      '<li><div class="step-top"><strong>' +
                      safe(textStage(stage.name)) +
                      '</strong>' +
                      chip(stage.status, 'run') +
                      '</div>' +
                      (descriptive(stage.detail)
                        ? '<span>' + safe(descriptive(stage.detail)) + '</span>'
                        : '') +
                      (report.siteErrorsPartial && stage.name === 'Vérification des fiches' &&
                       /accès bloqué/.test(descriptive(stage.detail))
                        ? '<span>Dans ce journal, le compteur d’accès bloqués porte uniquement sur le contrôle final des fiches.</span>'
                        : '') +
                      '</li>',
                  )
                  .join('') +
                '</ol>'
              : '<p class="hint">Aucune étape détaillée reçue pour cette recherche.</p>') +
            (error && !stages.some(stage => descriptive(stage.detail) === error)
              ? '<div class="err">' + safe(error) + '</div>' : '') +
            (warnings.length
              ? '<details class="source-observations"><summary>' +
                warnings.length +
                ' observation(s) des sources</summary><ul>' +
                warnings.map((w) => '<li>' + safe(w) + '</li>').join('') +
                '</ul></details>'
              : '') +
            '</details></li>'
          );
        })
        .join('') +
      '</ol>'
    : '<div class="empty"><span class="empty-ico">' +
      icon('history') +
      '</span><h3>Le journal est vide</h3><p>Chaque recherche consigne ici ses étapes, le nombre d’annonces vérifiées et les éventuelles erreurs des sources.</p></div>';
  return (
    header(
      'Suivi d’exécution',
      'Journal des recherches',
      'Horaires affichés à l’heure de Paris. Ouvrez une recherche pour consulter ses étapes.',
      searchActions(),
    ) +
    networkHelp(runs[0]) +
    '<section class="panel"><div class="panel-head"><h2>Historique</h2><span class="hint">' +
    runs.length +
    ' recherche' +
    (runs.length === 1 ? '' : 's') +
    '</span></div>' +
    body +
    '</section>'
  );
}
const garageDimensions = [
  { minimum: 'minGarageLength', field: 'garageLength', label: 'Longueur intérieure' },
  { minimum: 'minGarageWidth', field: 'garageWidth', label: 'Largeur intérieure' },
  { minimum: 'minGarageDoorWidth', field: 'garageDoorWidth', label: 'Passage libre de la porte' },
];
const metres = (value) => Number(value).toLocaleString('fr-FR', { maximumFractionDigits: 2 }) + ' m';
const amenityLabels = {
  balcony: 'Balcon', terrace: 'Terrasse', fiber: 'Fibre optique', dishwasher: 'Lave-vaisselle',
  fridge: 'Réfrigérateur', oven: 'Four', hob: 'Plaques de cuisson', airConditioning: 'Climatisation',
  cellar: 'Cave', quiet: 'Environnement calme', privateGarden: 'Jardin privatif', bikeStorage: 'Local à vélos',
};
function draftSettings() {
  const s = ui.data.settings;
  if (!ui.settingsDraft) {
    ui.settingsDraft = {
      budgetTarget: String(s.budgetTarget ?? ''), budgetMax: String(s.budgetMax ?? ''),
      geography: window.RadarCommunes.draft(s),
      criteria: {
        propertyType: 'any', minRooms: null, maxRooms: null,
        minBedrooms: 0, minArea: null, groundFloor: 'allow', furnishing: 'any', parking: 'any',
        maxDpe: null, elevatorFromFloor: null, minGarageLength: null, minGarageWidth: null,
        minGarageDoorWidth: null, moveInBy: null,
        leasePeriod: s.criteria?.longTerm === false ? 'any' : 'annual', ...s.criteria,
        amenities: [...list(s.criteria?.amenities)], requiredAmenities: [...list(s.criteria?.requiredAmenities)],
      },
      dirty: false,
    };
  }
  return ui.settingsDraft;
}
function integrations() {
  const item = ui.data.integrations || {},
    dashboard = webUrl(
      typeof item.dashboard === 'string' ? item.dashboard : item.dashboard?.url || '',
    ),
    metrics = webUrl(item.metricsUrl);
  const links = [
    [dashboard, 'Tableau de supervision'],
    [metrics, 'Métriques JSON'],
  ].filter(([url]) => url);
  const dashboardName =
    !dashboard && typeof item.dashboard === 'string' ? item.dashboard.trim() : '';
  const integrationHelp = dashboardName
    ? 'Le flux de métriques peut être relié à ' +
      dashboardName +
      '. La publication est facultative.'
    : 'Les liens de supervision s’ouvrent à la demande.';
  return (
    '<section class="panel"><div class="panel-head"><h2>Supervision et export</h2></div><div class="form-section">' +
    (links.length
      ? '<p class="desc">' +
        safe(integrationHelp) +
        '</p><div class="btns">' +
        links
          .map(
            ([url, label]) =>
              '<a class="secondary" href="' +
              safe(url) +
              '" target="_blank" rel="noopener noreferrer">' +
              icon('open') +
              safe(label) +
              '</a>',
          )
          .join('') +
        '</div>'
      : '<p class="desc">Aucun service de supervision relié. Les recherches et leur historique restent disponibles dans le journal.</p>') +
    '<p class="hint">Le bouton Exporter de chaque liste télécharge les résultats filtrés au format CSV sur cet appareil.</p></div></section>'
  );
}
function otherRentalSites() {
  const inVar = list(ui.data.settings.geoAreas).some(area => area.department === '83');
  return '<section class="panel"><div class="panel-head"><h2>Logements sociaux et intermédiaires</h2></div>' +
    '<div class="form-section"><p class="desc">Consultez les offres et vérifiez votre éligibilité auprès de ces organismes.</p><div class="btns">' +
    (inVar ? '<a class="secondary" target="_blank" rel="noopener noreferrer" href="https://www.varhabitat.com/annonces/locations/">Locations de Var Habitat</a>' : '') +
    '<a class="secondary" target="_blank" rel="noopener noreferrer" href="https://logement-actionlogement.fr/welcome">Offres Action Logement</a>' +
    '<a class="secondary" target="_blank" rel="noopener noreferrer" href="https://www.actionlogement.fr/guides/trouver-un-logement/faire-sa-demande-de-logement">Demande de logement social et AL’in</a></div></div></section>';
}
function settings() {
  const d = draftSettings(), c = d.criteria;
  const numberField = (id, label, value, min, attrs = '', step = 1) =>
    '<label class="form-field"><span>' + label + '</span><input id="' + id + '" name="' + id +
    '" type="number" step="' + step + '" min="' + min + '" value="' + safe(value) + '" ' + attrs + '></label>';
  const select = (id, label, choices) =>
    '<label class="form-field"><span>' + label + '</span><select id="' + id + '" data-criterion="' + id +
    '">' + options(choices, c[id] ?? '') + '</select></label>';
  return header('Paramètres de recherche', 'Mon profil', 'Choisissez les communes à explorer et les critères de classement de vos annonces.') +
    networkHelp(latestRuns()[0]) +
    '<form id="settings-form" class="panel"' + (ui.pendingSettings ? ' inert aria-busy="true"' : '') +
    '><div class="form-section first-section"><h2>Communes suivies</h2>' +
    '<div id="geo-picker"></div></div>' +
    '<div class="form-section"><h2>Budget mensuel</h2><p class="desc">Indiquez les montants charges comprises, stationnement inclus.</p>' +
    '<div class="form-grid">' + numberField('budgetTarget', 'Budget cible (€)', d.budgetTarget, 1, 'max="20000" required') +
    numberField('budgetMax', 'Plafond exploratoire (€)', d.budgetMax, 1, 'max="20000" required') + '</div>' +
    '<h3>Reste à payer estimé</h3><p class="desc">Renseignez 0 si le montant est nul. Un champ vide gardera le total à confirmer.</p>' +
    '<div class="form-grid">' + numberField('monthlyAid', 'Aides estimées par mois (€)', c.monthlyAid, 0, 'data-criterion="monthlyAid" placeholder="Inconnu"', 0.01) +
    numberField('monthlyTravel', 'Déplacements par mois (€)', c.monthlyTravel, 0, 'data-criterion="monthlyTravel" placeholder="Inconnu"', 0.01) + '</div></div>' +
    '<div class="form-section"><h2>Sources spécialisées</h2><label class="check"><input type="checkbox" data-criterion="studentHousing" ' +
    (c.studentHousing ? 'checked' : '') + '> Inclure les logements étudiants des Crous (usage personnel non lucratif)</label>' +
    '<p class="hint">Places et éligibilité à confirmer auprès du Crous.</p></div>' +
    '<div class="form-section"><h2>Durée et disponibilité</h2><div class="form-grid lease-options">' +
    select('leasePeriod', 'Durée de location recherchée', [['annual', 'À l’année · résidence principale'],
      ['temporary', 'Temporaire · étudiant, mobilité ou durée limitée'], ['seasonal', 'Saisonnière · vacances'], ['any', 'Toutes les durées']]) +
    '<label class="form-field"><span>Emménagement au plus tard le (facultatif)</span><input id="moveInBy" type="date" data-criterion="moveInBy" value="' +
    safe(c.moveInBy) + '"></label></div>' +
    '<p class="hint">Pour vous installer plusieurs années, choisissez « À l’année ». Les baux temporaires et les locations de vacances seront écartés. Une durée non précisée restera à vérifier.</p></div>' +
    '<div class="form-section"><h2>Caractéristiques du logement</h2><div class="form-grid profile-grid">' +
    select('propertyType', 'Type de bien', [['any', 'Indifférent'], ['apartment', 'Appartement'], ['house', 'Maison']]) +
    numberField('minRooms', 'Pièces principales minimum', c.minRooms, 1, 'data-criterion="minRooms" max="100" placeholder="Sans minimum"') +
    numberField('maxRooms', 'Pièces principales maximum', c.maxRooms, 1, 'data-criterion="maxRooms" max="100" placeholder="Sans maximum"') +
    numberField('minBedrooms', 'Nombre minimal de chambres', c.minBedrooms, 0, 'data-criterion="minBedrooms" required') +
    numberField('minArea', 'Surface minimale (m²)', c.minArea, 1, 'data-criterion="minArea" placeholder="Indifférente"') +
    select('groundFloor', 'Rez-de-chaussée', [['allow', 'Accepté'], ['preferAbove', 'Étage supérieur préféré'], ['exclude', 'Exclu']]) +
    select('furnishing', 'Ameublement', [['any', 'Indifférent'], ['preferUnfurnished', 'Non meublé de préférence'], ['unfurnished', 'Non meublé exigé'], ['furnished', 'Meublé exigé']]) +
    select('parking', 'Stationnement minimal', [['any', 'Indifférent'], ['space', 'Place de stationnement'], ['garage', 'Garage'], ['closed', 'Box fermé']]) +
    select('condition', 'État minimal du logement', [['any','Indifférent'],['good','Bon état'],['renovated','Rénové ou neuf']]) +
    numberField('maxCommuteMinutes', 'Durée maximale du trajet (min)', c.maxCommuteMinutes, 1, 'data-criterion="maxCommuteMinutes" max="1440" placeholder="Indifférente"') +
    select('maxDpe', 'Pire classe DPE acceptée', [['', 'Indifférente'], ...Array.from('ABCDEFG', grade => [grade, grade])]) +
    numberField('elevatorFromFloor', 'Ascenseur exigé à partir de l’étage', c.elevatorFromFloor, 1, 'data-criterion="elevatorFromFloor" placeholder="Indifférent"') +
    '</div></div>' +
    '<div class="form-section"><h2>Dimensions minimales du garage</h2>' +
    '<p class="desc">Renseignez les mesures utiles à votre véhicule. Chaque champ est facultatif. Avec une place de stationnement acceptée, ces mesures s’appliquent aux garages et box annoncés.</p>' +
    '<div class="form-grid profile-grid">' + garageDimensions.map(({ minimum, label }) =>
      numberField(minimum, label + ' (m)', c[minimum], 0.1, 'data-criterion="' + minimum + '" max="30" placeholder="Au choix"', 0.01)
    ).join('') + '</div></div>' +
    '<div class="form-section"><fieldset class="amenities"><legend>Équipements et préférences</legend>' +
    '<p class="desc">Une exigence incompatible écarte le logement. Une préférence documentée améliore sa note.</p>' +
    '<div class="form-grid profile-grid">' + Object.entries(amenityLabels).map(([key, title]) =>
      '<label class="form-field"><span>' + title + '</span><select data-amenity="' + key + '">' +
      options([['any','Indifférent'],['prefer','Souhaité'],['require','Exigé']], c.requiredAmenities.includes(key) ? 'require' : c.amenities.includes(key) ? 'prefer' : 'any') +
      '</select></label>').join('') + '</div></fieldset></div>' +
    '<div class="form-section"><h2>Poids dans la note</h2><label class="check"><input type="checkbox" id="custom-weights" ' +
    (c.rankingWeights ? 'checked' : '') + '> Personnaliser la pondération</label><p class="hint">Répartissez 100 points entre les trois critères. Le budget doit recevoir au moins un point.</p>' +
    '<div class="form-grid profile-grid" id="ranking-fields" ' + (c.rankingWeights ? '' : 'hidden') + '>' +
    [['budget','Budget',30],['requirements','Exigences',55],['preferences','Préférences',15]].map(([key,label,initial]) =>
      numberField('weight-' + key, label + ' (%)', c.rankingWeights?.[key] ?? initial, key === 'budget' ? 1 : 0, 'max="100" data-weight="' + key + '"')).join('') + '</div></div>' +
    '<div class="form-section form-foot"><button class="primary" type="submit" ' + (ui.pendingSettings ? 'disabled' : '') + '>' +
    (ui.pendingSettings ? 'Enregistrement…' : 'Enregistrer mon profil') +
    '</button><span class="hint" id="settings-feedback" role="status">' + (d.dirty ? 'Modifications en attente.' : '') +
    '</span></div></form>' + otherRentalSites() + integrations();
}
async function saveSettings() {
  if (ui.pendingSettings) return;
  const d = draftSettings(),
    target = Number(d.budgetTarget),
    max = Number(d.budgetMax),
    feedback = $('#settings-feedback');
  if (
    !Number.isInteger(target) ||
    target < 1 ||
    !Number.isInteger(max) ||
    max < target ||
    max > 20000
  ) {
    feedback.textContent =
      'Le plafond doit être au moins égal au budget cible, avec des montants entiers entre 1 et 20 000 €.';
    $('#budgetMax').focus();
    return;
  }
  if (d.criteria.rankingWeights && Object.values(d.criteria.rankingWeights).reduce((a,b) => a+b, 0) !== 100) {
    feedback.textContent = 'La somme des pondérations doit être égale à 100.';
    $('#weight-budget').focus();
    return;
  }
  const geoError = window.RadarCommunes.validation(d.geography);
  if (geoError) {
    feedback.textContent = geoError;
    $('#commune-query').focus();
    return;
  }
  const criteria = { ...d.criteria, longTerm: d.criteria.leasePeriod === 'annual' };
  if (!ui.data.settings.criteria?.leasePeriod) {
    if (criteria.moveInBy || !['annual', 'any'].includes(criteria.leasePeriod)) {
      feedback.textContent = 'Redémarrez Radar pour enregistrer cette durée ou cette date.';
      return;
    }
    delete criteria.moveInBy;
    delete criteria.leasePeriod;
  }
  ui.pendingSettings = true;
  ui.error = '';
  ui.message = '';
  render();
  try {
    const saved = await api('/api/settings', 'PUT', {
      budgetTarget: target,
      budgetMax: max,
      ...(!Array.isArray(ui.data.settings.geoAreas) && d.geography.areas.every(area => !area.code)
        ? {communes: d.geography.areas.map(area => area.name)}
        : {geoAreas: window.RadarCommunes.payload(d.geography)}),
      ...(d.geography.exclusions ? {excludedCommuneCodes: [...d.geography.exclusions]} : {}),
      criteria,
    });
    ui.searchRevision++;
    ui.data.settings = saved;
    ui.settingsDraft = null;
    const towns = saved.communes;
    const scope = towns.length > 1 ? towns.length + ' communes suivies' : towns[0] || 'Aucune commune suivie';
    ui.message = 'Profil enregistré · ' + scope + '.';
    announce(ui.message);
  } catch (error) {
    ui.loginRequired = error.status === 401;
    ui.error = 'Enregistrement impossible. ' + errorMessage(error);
    return;
  } finally {
    ui.pendingSettings = false;
    render();
  }
  await refresh();
}
function matchDetail(match) {
  if (!match) return '';
  const groups = [
    ['conflicts', 'Incompatibilités'], ['missing', 'À confirmer'],
    ['matched', 'Exigences remplies'], ['preferences', 'Équipements et préférences'],
  ];
  return '<section class="match-detail"><h3>Adéquation à mon profil</h3>' + chip(match.status, 'match') +
    groups.map(([key, title]) => {
      const items = list(match[key]);
      return items.length ? '<h4>' + title + '</h4><ul>' + items.map(item => '<li>' + safe(item) + '</li>').join('') + '</ul>' : '';
    }).join('') + '</section>';
}
function garageDetail(row, criteria) {
  const relevant = knownGarage(row) || garageDimensions.some(({ minimum, field }) => numeric(row[field]) || numeric(criteria[minimum]));
  if (!relevant) return '';
  const unknown = garageDimensions.some(({ field }) => !numeric(row[field]));
  const rows = garageDimensions.map(({ minimum, field, label }) => {
    const value = numeric(row[field]) ? metres(row[field]) : 'Non renseigné';
    const target = numeric(criteria[minimum]) ? ' · minimum souhaité ' + metres(criteria[minimum]) : '';
    return '<dt>' + label + '</dt><dd>' + value + target + '</dd>';
  }).join('');
  return '<section class="match-detail"><h3>Accès au garage</h3>' +
    (unknown ? '<p><strong>Compatibilité à confirmer</strong></p>' : '') +
    '<dl>' + rows + '</dl><p class="hint">En visite, vérifiez la pente, les ruptures de niveau, la manœuvre et l’ouverture des portières.</p></section>';
}
function showDetail(id) {
  const selectedOrigin = currentPage() === 'dossier' ? 'baseline' : 'live';
  const r = ui.data?.listings.find((x) => String(x.id) === id && inView(x, selectedOrigin));
  if (!r) return;
  const link = webUrl(r.url),
    trust =
      labels.trust[r.confidence] ||
      plain(r.confidence) ||
      (numeric(r.confidence) ? String(r.confidence) : 'Non établie');
  const facts = [
    ['Référence', r.id],
    ...(plain(r.source) ? [['Éditeur', r.source + (r.checkedAt ? ' · consulté le ' + formatDate(r.checkedAt, true) : '')]] : []),
    ...(plain(r.agency) ? [['Agence de l’annonce', r.agency]] : []),
    ['Commune', r.city || 'Non renseignée'],
    ['Durée de location', leaseLabels[listingLeasePeriod(r)]],
    ...(r.leaseEvidence ? [['Mention dans l’annonce', r.leaseEvidence]] : []),
    ...(r.secondaryOnly === true ? [['Usage du logement', 'Résidence secondaire uniquement']] : []),
    ['Disponible à partir du', r.availableFrom ? formatDate(r.availableFrom) : 'Date à confirmer'],
    [
      'Prix affiché',
      numeric(r.listedPrice) || numeric(r.price)
        ? money(numeric(r.listedPrice) ? r.listedPrice : r.price) + ' · ' + priceBasisText(r)
        : 'Non indiqué',
    ],
    [
      'Total budgétaire CC',
      knownBudgetTotal(r)
        ? money(r.price)
        : r.parkingIncluded === false && !numeric(r.garageExtra)
          ? 'Supplément de garage à chiffrer'
          : 'À confirmer',
    ],
    ['Stationnement', labels.garage[r.garage] || labels.garage.unknown],
    ['Note', scoreText(r.score)],
    ['Confiance', trust],
    [
      'Surface',
      numeric(r.area) ? Number(r.area).toLocaleString('fr-FR') + ' m²' : 'Non renseignée',
    ],
    ['Type de bien', ({ apartment: 'Appartement', house: 'Maison' })[r.propertyType] || 'Non renseigné'],
    ['Pièces principales', numeric(r.rooms) ? String(r.rooms) : 'Non renseignées'],
    ['Chambres', numeric(r.bedrooms) ? String(r.bedrooms) : 'Non renseignées'],
    [
      'Étage',
      r.floor !== null && r.floor !== undefined && r.floor !== ''
        ? String(r.floor)
        : 'Non renseigné',
    ],
    ['État du logement', ({good:'Bon état',renovated:'Rénové ou neuf',needsWork:'Travaux à prévoir'})[r.condition] || 'À confirmer'],
    ['Durée du trajet', numeric(r.commuteMinutes) ? r.commuteMinutes + ' min' : 'À confirmer'],
    ['Première observation', formatDate(r.firstSeenAt)],
    ['Dernier relevé enregistré', formatDate(r.seenAt)],
  ];
  if (r.addedAt) facts.push(['Date de saisie', formatDate(r.addedAt, true)]);
  if (r.furnishing === 'furnished' || r.furnishing === 'unfurnished')
    facts.push(['Ameublement', r.furnishing === 'furnished' ? 'Meublé' : 'Non meublé']);
  if (typeof r.elevator === 'boolean') facts.push(['Ascenseur', r.elevator ? 'Présent' : 'Absent']);
  for (const [key, label] of Object.entries(amenityLabels)) {
    if (typeof r.amenities?.[key] === 'boolean') facts.push([label, r.amenities[key] ? 'Annoncé' : 'Signalé absent']);
  }
  if (r.checkedAt) facts.push(['Dernier contrôle', formatDate(r.checkedAt, true)]);
  if (r.verification)
    facts.push(['Résultat du contrôle', verificationText[r.verification] || r.verification]);
  if (r.scoreMode === 'historical')
    facts.push(['Origine de la note', 'Évaluation du dossier initial']);
  for (const [field, title] of [
    ['baseRent', 'Loyer hors charges'],
    ['monthlyCharges', 'Charges mensuelles'],
    ['garageExtra', 'Garage en supplément'],
    ['deposit', 'Dépôt'],
    ['fees', 'Honoraires'],
  ]) {
    if (numeric(r[field])) facts.push([title, money(r[field])]);
  }
  for (const [field, title] of [
    ['dpe', 'DPE'],
    ['energyCosts', 'Énergie estimée'],
    ['lease', 'Bail annoncé'],
    ['sourceTiming', 'Datation de la source'],
  ]) {
    if (plain(r[field])) facts.push([title, r[field]]);
  }
  const commute = r.origin === 'baseline' ? r.commuteReference : null,
    routeUrl = webUrl(commute?.url),
    routeLabel = plain(commute?.label);
  const commuteDetails =
    commute && (numeric(commute.minutes) || routeLabel || routeUrl)
      ? '<div class="commute-detail"><h3>Trajet depuis le repère communal</h3>' +
        (routeLabel ? '<p>' + safe(routeLabel) + '</p>' : '') +
        (numeric(commute.minutes)
          ? '<p>' + safe(commute.minutes) + ' min depuis le repère communal.</p>'
          : '') +
        (routeUrl
          ? '<a class="link" href="' +
            safe(routeUrl) +
            '" target="_blank" rel="noopener noreferrer">Itinéraire du repère ' +
            icon('open') +
            '</a>'
          : '') +
        '</div>'
      : '';
  const scores = Object.entries(scoreCriteria)
    .map(([field, title]) => {
      const item = r.scoreMode === 'historical' ? null : r.scoreDetails?.[field],
        pts = item?.points ?? r.scoreBreakdown?.[field],
        max = item?.max ?? r.scoreWeights?.[field];
      if (!numeric(pts) || !numeric(max)) return '';
      return (
        '<li><b>' +
        safe(title) +
        '</b> · ' +
        Number(pts) +
        '/' +
        Number(max) +
        (plain(item?.evidence) ? '<span>' + safe(item.evidence) + '</span>' : '') +
        '</li>'
      );
    })
    .join('');
  $('#dialog-content').innerHTML =
    '<p class="eyebrow">' +
    (r.origin === 'baseline' ? 'Archive' : r.origin === 'manual' ? 'Saisie personnelle' : 'Recherche de veille') +
    '</p><h2 id="dialog-title" tabindex="-1">' +
    safe(r.title || 'Annonce sans titre') +
    '</h2>' + (window.RadarAnalysis.photoUrl(r) ? '<img class="listing-photo" alt="' + safe('Photo de ' + (r.title || 'l’annonce')) +
      '" src="' + safe(window.RadarAnalysis.photoUrl(r)) + '">' : '') +
    chip(r.status, 'home') +
    '<dl>' +
    facts.map(([key, value]) => '<dt>' + safe(key) + '</dt><dd>' + safe(value) + '</dd>').join('') +
    '</dl>' +
    '<section data-visit-guide="' + safe(r.id) + '"></section>' +
    window.RadarAnalysis.detail(r, {safe, money}) +
    matchDetail(r.match) +
    garageDetail(r, ui.data.settings.criteria || {}) +
    commuteDetails +
    (scores
      ? '<details class="score-detail"><summary>Détail de la note</summary><ul>' +
        scores +
        '</ul></details>'
      : '') +
    (plain(r.verificationNote) ? '<p class="hint">' + safe(r.verificationNote) + '</p>' : '') +
    (descriptive(r.notes)
      ? '<h3>Observations</h3><p class="details-notes">' + safe(descriptive(r.notes)) + '</p>'
      : '') +
    '<p class="hint">Disponibilité à confirmer auprès de l’annonceur.</p>' +
    (link
      ? '<p><a class="secondary" target="_blank" rel="noopener noreferrer" href="' +
        safe(link) +
        '">' +
        icon('open') +
        'Ouvrir l’annonce</a></p>'
      : '');
  window.RadarVisitGuide?.mount($('#dialog-content [data-visit-guide]'), r.id);
  window.RadarAnalysis.loadHistory($('#dialog-content'), r.id, api, safe, money, formatDate);
  window.RadarFollowup?.mount($('#dialog-content'), r, async (id, payload) => {
    const saved = await api('/api/listings/' + encodeURIComponent(id) + '/followup', 'PUT', payload);
    const current = ui.data.listings.find(row => row.id === id);
    if (current) current.followup = saved;
    paintResults();
  });
  ui.lastOpened = document.activeElement;
  const dialog = $('#detail-dialog');
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
  $('#dialog-title').focus({ preventScroll: true });
  dialog.scrollTop = 0;
}
function closeDetail() {
  const dialog = $('#detail-dialog');
  if (typeof dialog.close === 'function') dialog.close();
  else {
    dialog.removeAttribute('open');
    restoreDetailFocus();
  }
}
function restoreDetailFocus() {
  const previous = ui.lastOpened?.isConnected ? ui.lastOpened : Array.from(document.querySelectorAll('[data-detail]')).find(button => button.dataset.detail === ui.lastOpened?.dataset.detail);
  (previous || $('#contenu')).focus({ preventScroll: true });
}
function exportCsv() {
  const origin = currentPage() === 'dossier' ? 'baseline' : 'live';
  const rows = resultRows(origin);
  if (!rows.length) {
    ui.message = 'Aucune ligne à exporter avec ces filtres.';
    renderNotice();
    return;
  }
  const cols = [
    'Référence',
    'Titre',
    'Commune',
    'Durée de location',
    'Mention sur la durée',
    'Usage annoncé',
    'Disponible à partir du',
    'Type de bien',
    'Pièces principales',
    'Chambres',
    'Prix affiché (€)',
    'Base du prix',
    'Total budgétaire CC (€)',
    'Stationnement',
    'Note /100',
    'Statut',
    'Confiance',
    'Origine',
    'Adéquation au profil',
    'À confirmer',
    'Incompatibilités',
    'Dernier relevé',
    'Éditeur',
    'Date de consultation',
    'Coût mensuel estimé après aides et déplacements (€)',
    'Postes à confirmer',
    'Lien',
  ];
  const sanitized = (v) => {
    let s = String(v ?? '');
    if (/^[\s]*[=+@-]/.test(s)) s = "'" + s;
    return '"' + s.replace(/"/g, '""') + '"';
  };
  const lines = [
    cols,
    ...rows.map((r) => [
      r.id,
      r.title,
      r.city,
      leaseLabels[listingLeasePeriod(r)],
      r.leaseEvidence ?? '',
      r.secondaryOnly === true ? 'Résidence secondaire uniquement' : '',
      r.availableFrom ?? '',
      ({apartment: 'Appartement', house: 'Maison'})[r.propertyType] || '',
      r.rooms ?? '',
      r.bedrooms ?? '',
      r.listedPrice ?? r.price ?? '',
      priceBasisText(r),
      knownBudgetTotal(r) ? r.price : '',
      labels.garage[r.garage] || labels.garage.unknown,
      r.score ?? '',
      labels.home[r.status]?.[0] || '',
      labels.trust[r.confidence] || r.confidence,
      r.origin === 'baseline' ? 'Archive' : r.origin === 'manual' ? 'Saisie personnelle' : 'Veille',
      labels.match[r.match?.status]?.[0] || '',
      list(r.match?.missing).join(' · '),
      list(r.match?.conflicts).join(' · '),
      r.seenAt,
      r.source ?? '',
      r.checkedAt ?? '',
      r.monthlyCost?.total ?? '',
      list(r.monthlyCost?.missing).join(' · '),
      webUrl(r.url),
    ]),
  ];
  const blob = new Blob(
    ['\uFEFF', lines.map((line) => line.map(sanitized).join(';')).join('\r\n')],
    { type: 'text/csv;charset=utf-8' },
  );
  const url = URL.createObjectURL(blob),
    a = document.createElement('a');
  a.href = url;
  a.download =
    'radar-logement-' +
    (origin === 'baseline' ? 'dossier' : 'veille') +
    '-' +
    new Date().toISOString().slice(0, 10) +
    '.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  announce(rows.length + ' annonces exportées.');
}
function render() {
  const focused = document.activeElement,
    focusedId = focused?.id,
    wasInMain = focused?.closest('main'),
    selection = (focused?.type === 'search' || focused?.tagName === 'TEXTAREA') ? [focused.selectionStart, focused.selectionEnd] : null;
  renderNav();
  renderNotice();
  const view = $('#view');
  if (!ui.data) {
    view.innerHTML = ui.error
      ? '<div class="state-box">Le dossier pourra être ouvert dès que le serveur répondra.</div>'
      : '<div class="loading" role="status">Chargement du dossier…</div>';
    return;
  }
  const route = currentPage();
  document.title = pages[route][0] + ' · Radar logement';
  view.innerHTML = { veille: dashboard, carte: mapPage, dossier: baseline, journal, reglages: settings }[route]();
  if (route === 'carte') mountAtlas();
  if (route === 'reglages') window.RadarCommunes.mount($('#geo-picker'), draftSettings().geography, api, markDirty, safe);
  if (route === 'journal') {
    for (const entry of view.querySelectorAll('details[data-run][open]')) {
      const run = latestRuns().find(item => String(item.id) === entry.dataset.run);
      if (run) window.RadarProgress.mount(entry.querySelector('[data-task-progress]'), run, safe);
    }
  }
  paintResults();
  if (focusedId && wasInMain && !focused.isConnected) {
    const next = document.getElementById(focusedId);
    if (next) {
      next.focus({ preventScroll: true });
      if (selection) next.setSelectionRange(...selection);
    }
  }
}
function setFilter(control) {
  const origin = currentPage() === 'dossier' ? 'baseline' : 'live',
    f = filters[origin];
  f[control.dataset.filter] = control.value;
  f.page = 1;
  paintResults();
}
function markDirty() {
  const d = draftSettings();
  d.dirty = true;
  const feedback = $('#settings-feedback');
  if (feedback) feedback.textContent = 'Modifications en attente.';
}
document.addEventListener('input', (event) => {
  const t = event.target;
  if (t.matches('[data-coverage-query]')) {
    ui.coverageQueries.set(t.dataset.coverageQuery, t.value);
    const needle = normalize(t.value), body = t.closest('[data-coverage-body]');
    const rows = body.querySelectorAll('tr[data-city]');
    let visible = 0;
    for (const row of rows) {
      row.hidden = !normalize(row.dataset.city).includes(needle);
      if (!row.hidden) visible++;
    }
    body.querySelector('.coverage-counter').textContent = visible + ' / ' + rows.length + ' communes affichées';
  }
  if (t.matches('[data-filter="text"]')) setFilter(t);
  if (t.matches('input[type="number"][data-criterion]')) {
    draftSettings().criteria[t.dataset.criterion] = t.value === '' ? null : Number(t.value);
    markDirty();
  }
  if (t.matches('#budgetTarget,#budgetMax')) {
    draftSettings()[t.id] = t.value;
    markDirty();
  }
});
document.addEventListener('change', (event) => {
  const t = event.target;
  if (t.id === 'atlas-center') { ui.mapCenter = t.value; render(); }
  if (t.matches('select[data-filter]')) setFilter(t);
  if (t.matches('[data-criterion]')) {
    const key = t.dataset.criterion;
    const value = t.type === 'checkbox' ? t.checked : t.value === '' ? null : t.type === 'number' ? Number(t.value) : t.value;
    draftSettings().criteria[key] = value;
    markDirty();
  }
  if (t.id === 'custom-weights' || t.matches('[data-weight]')) {
    const enabled = $('#custom-weights').checked;
    $('#ranking-fields').hidden = !enabled;
    draftSettings().criteria.rankingWeights = enabled ? Object.fromEntries([...document.querySelectorAll('[data-weight]')].
      map(input => [input.dataset.weight, Number(input.value)])) : null;
    markDirty();
  }
  if (t.matches('[data-amenity]')) {
    const c = draftSettings().criteria, key = t.dataset.amenity;
    c.amenities = c.amenities.filter(v => v !== key);
    c.requiredAmenities = c.requiredAmenities.filter(v => v !== key);
    if (t.value === 'prefer') c.amenities.push(key);
    if (t.value === 'require') c.requiredAmenities.push(key);
    markDirty();
  }
});
document.addEventListener('submit', (event) => {
  if (event.target.id === 'settings-form') {
    event.preventDefault();
    saveSettings();
  }
});
document.addEventListener(
  'toggle',
  (event) => {
    const t = event.target;
    if (t.matches?.('details[data-advanced]') && t.isConnected) filters[t.dataset.advanced].expanded = t.open;
    if (t.matches?.('details[data-diagnostic]') && t.isConnected) {
      if (t.open) ui.openDiagnostics.add(t.dataset.diagnostic);
      else ui.openDiagnostics.delete(t.dataset.diagnostic);
    }
    if (t.matches?.('details[data-run]') && t.isConnected) {
      if (t.open) {
        ui.openHistory.add(t.dataset.run);
        const run = latestRuns().find(item => String(item.id) === t.dataset.run);
        const body = t.querySelector('[data-coverage-body]'), leads = t.querySelector('[data-leads-body]');
        const progress = t.querySelector('[data-task-progress]');
        if (run && progress && !progress.childElementCount) window.RadarProgress.mount(progress, run, safe);
        if (run && body && !body.childElementCount) body.innerHTML = coverageTable(run);
        if (run && leads && !leads.childElementCount) leads.innerHTML = manualLeads(run) + catalogueLinks(run);
      } else ui.openHistory.delete(t.dataset.run);
    }
  },
  true,
);
document.addEventListener('click', (event) => {
  const target = event.target.closest('button,a');
  if (!target) return;
  if (target.dataset.leadPage) {
    const key = target.closest('[data-run]').dataset.run;
    const run = latestRuns().find(item => String(item.id) === key);
    if (!run) return;
    const body = target.closest('[data-leads-body]');
    ui.leadPages.set(key, Number(target.dataset.leadPage));
    ui.openDiagnostics.add(key + '/a-ouvrir');
    body.innerHTML = manualLeads(run) + catalogueLinks(run);
    body.querySelector('.manual-leads a')?.focus();
    return;
  }
  if (target.classList.contains('skip')) {
    event.preventDefault();
    $('#contenu').focus();
    return;
  }
  if (target.dataset.detail !== undefined) {
    showDetail(target.dataset.detail);
    return;
  }
  const origin = currentPage() === 'dossier' ? 'baseline' : 'live',
    f = filters[origin];
  if (target.dataset.pageStep !== undefined) {
    f.page += Number(target.dataset.pageStep);
    paintResults();
    return;
  }
  switch (target.dataset.action) {
    case 'retry':
      refresh();
      break;
    case 'clear-message':
      ui.message = '';
      renderNotice();
      break;
    case 'start':
      startRun();
      break;
    case 'clear-search': {
      if (!ui.data?.capabilities?.clearSearch) {
        ui.error = 'Redémarrez le serveur Radar pour activer l’effacement. Sur Mac, ouvrez Radar.command.';
        renderNotice();
        break;
      }
      const dialog = $('#clear-search-dialog');
      dialog.returnValue = 'cancel';
      dialog.showModal();
      break;
    }
    case 'reset':
      filters[origin] = { ...defaultFilters(), status: 'all' };
      render();
      break;
    case 'export':
      exportCsv();
      break;

  }
});
$('#clear-search-dialog').addEventListener('close', event => {
  if (event.currentTarget.returnValue === 'clear') clearSearch();
});
$('#dialog-close').addEventListener('click', closeDetail);
$('#detail-dialog').addEventListener('close', restoreDetailFocus);
$('#detail-dialog').addEventListener('click', (event) => {
  if (event.target === $('#detail-dialog')) closeDetail();
});
window.addEventListener('hashchange', () => {
  if ($('#clear-search-dialog').open) $('#clear-search-dialog').close('cancel');
  if ($('#detail-dialog').open) closeDetail();
  render();
  if (location.hash !== '#contenu') window.scrollTo(0, 0);
});
window.addEventListener('radar:manual-saved', (event) => {
  const { row, created } = event.detail || {};
  ui.message = created === false ? 'Cette annonce figure déjà dans votre dossier.' : 'Annonce ajoutée.';
  announce(ui.message);
  if (row?.origin === 'baseline') {
    filters.baseline = { ...defaultFilters(), status: 'all', text: String(row.id) };
    location.hash = 'dossier';
    refresh();
    return;
  }
  filters.live = { ...defaultFilters(), status: 'all', sort: 'recent' };
  location.hash = 'veille';
  refresh();
});
document.addEventListener('visibilitychange', () => {
  if (activeRun()) schedulePoll();
});
render();
refresh();
