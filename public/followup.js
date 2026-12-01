/* Private decision tracking. All edits go to the authenticated same-origin API. */
(() => {
  'use strict';
  const labels = Object.freeze({
    new: 'À étudier',
    saved: 'Favori',
    contacted: 'Contacté',
    visit: 'Visite prévue',
    applied: 'Candidature déposée',
    declined: 'Refusé',
    archived: 'Archivé',
  });
  const filters = [['all', 'Tout le suivi'], ...Object.entries(labels)];
  const stage = (row) => Object.hasOwn(labels, row?.followup?.stage) ? row.followup.stage : 'new';
  const matches = (row, filter) => filter === 'all' || stage(row) === filter;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function field(text, control) {
    const label = element('label', '', 'followup-field');
    label.append(element('span', text), control);
    return label;
  }

  function mount(container, row, save) {
    container.querySelector('.followup-form')?.remove();
    const form = element('form', '', 'followup-form');
    form.setAttribute('aria-label', 'Mon suivi');
    const heading = element('h3', 'Mon suivi');
    const fields = element('div', '', 'followup-fields');
    const status = element('select');
    for (const [value, label] of Object.entries(labels)) {
      const option = element('option', label);
      option.value = value;
      status.append(option);
    }
    status.value = stage(row);
    const date = element('input');
    date.type = 'date';
    date.value = row.followup?.visitDate || '';
    const note = element('textarea');
    note.rows = 3;
    note.value = row.followup?.note || '';
    fields.append(field('Étape', status), field('Date de visite', date));
    const actions = element('div', '', 'followup-actions');
    const button = element('button', 'Enregistrer mon suivi', 'secondary');
    button.type = 'submit';
    const feedback = element('span', '', 'followup-feedback');
    feedback.setAttribute('role', 'status');
    feedback.setAttribute('aria-live', 'polite');
    actions.append(button, feedback);
    form.append(heading, fields, field('Notes personnelles', note), actions);
    let sending = false;
    form.addEventListener('input', () => {
      if (!sending) feedback.textContent = 'Modifications en attente.';
      note.setCustomValidity('');
    });
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (sending) return;
      if ([...note.value].length > 4000) {
        note.setCustomValidity('La note peut contenir jusqu’à 4 000 caractères.');
        note.reportValidity();
        return;
      }
      const payload = {stage: status.value, note: note.value, visitDate: date.value || null};
      sending = true;
      for (const input of [button, status, date, note]) input.disabled = true;
      feedback.textContent = 'Enregistrement…';
      try {
        await save(row.id, payload);
        feedback.textContent = 'Suivi enregistré.';
      } catch (error) {
        feedback.textContent = error?.message || 'Échec de l’enregistrement. Réessaie.';
      } finally {
        sending = false;
        for (const input of [button, status, date, note]) input.disabled = false;
      }
    });
    container.append(form);
  }
  window.RadarFollowup = Object.freeze({filters, matches, stageLabel: (row) => labels[stage(row)], mount});
})();
