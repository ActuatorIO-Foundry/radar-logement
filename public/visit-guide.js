(() => {
  'use strict';

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    return node;
  }

  function mount(container, id) {
    if (!container || !id) return;
    const details = element('details');
    const summary = element('summary', 'Préparer ma visite');
    const status = element('p');
    status.setAttribute('role', 'status');
    const list = element('ol');
    const rank = element('button', 'Prioriser avec mon modèle local');
    rank.className = 'secondary';
    rank.type = 'button';
    rank.hidden = true;
    details.append(summary, list, status, rank);
    container.replaceChildren(details);

    async function load(useModel = false) {
      rank.disabled = true;
      status.textContent = useModel ? 'Classement local en cours…' : 'Chargement des points à vérifier…';
      try {
        const options = useModel ? {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
        } : {};
        const response = await fetch('/api/listings/' + encodeURIComponent(id) + '/visit-guide', options);
        if (!response.ok) throw new Error();
        const guide = await response.json();
        list.replaceChildren(...guide.checks.map(text => element('li', text)));
        status.textContent = guide.notice || (guide.orderedBy === 'model' ? 'Ordre proposé par le modèle local.' : '');
        rank.hidden = !guide.modelEnabled;
      } catch {
        status.textContent = 'Chargement impossible. Fermez puis rouvrez le guide pour réessayer.';
      } finally {
        rank.disabled = false;
      }
    }
    details.addEventListener('toggle', () => {
      if (details.open && !list.childElementCount) load();
    });
    rank.addEventListener('click', () => load(true));
  }
  window.RadarVisitGuide = {mount};
})();
