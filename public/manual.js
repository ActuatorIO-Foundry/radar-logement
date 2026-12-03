/* Capture an advertisement from any public source, including sites without an automatic feed. */
(() => {
  'use strict';

  const dialog = document.createElement('dialog');
  dialog.setAttribute('aria-labelledby', 'manual-title');
  dialog.innerHTML = `
    <form>
      <div class="dialog-body">
        <h2 id="manual-title">Ajouter une annonce</h2>
        <p class="hint">Copiez les informations publiées par l’annonceur. L’ajout fonctionne hors ligne avec le service local.</p>
        <label class="form-field"><span>Lien public de l’annonce *</span>
          <input name="url" type="url" maxlength="2048" placeholder="https://…" required autofocus></label>
        <div class="form-grid">
          <label class="form-field"><span>Titre *</span><input name="title" maxlength="200" required></label>
          <label class="form-field"><span>Commune *</span><input name="city" maxlength="90" required></label>
          <label class="form-field"><span>Durée de location annoncée</span><select name="lease">
            <option value="unknown">À confirmer</option><option value="annual">À l’année · résidence principale</option>
            <option value="temporary">Temporaire · étudiant, mobilité ou durée limitée</option>
            <option value="seasonal">Saisonnière · vacances</option>
            <option value="limited">Durée limitée, type à préciser</option></select></label>
          <label class="form-field"><span>Disponible à partir du</span><input name="availableFrom" type="date"></label>
          <label class="form-field"><span>Loyer mensuel (€)</span><input name="price" type="number" step="0.01" min="0.01"></label>
          <label class="form-field"><span>Charges du loyer</span><select name="priceBasis">
            <option value="unknown">À confirmer</option><option value="CC">Charges comprises</option>
            <option value="HC">Hors charges</option></select></label>
          <label class="form-field"><span>Surface habitable (m²)</span><input name="area" type="number" step="0.01" min="0.01"></label>
          <label class="form-field"><span>Type de bien</span><select name="propertyType">
            <option value="unknown">À confirmer</option><option value="apartment">Appartement</option><option value="house">Maison</option></select></label>
          <label class="form-field"><span>Pièces principales (séjour compris)</span><input name="rooms" type="number" step="1" min="1" max="100"></label>
          <label class="form-field"><span>Chambres distinctes</span><input name="bedrooms" type="number" step="1" min="0"></label>
          <label class="form-field"><span>Étage (0 pour le RDC)</span><input name="floor" type="number" step="1"></label>
          <label class="form-field"><span>Stationnement</span><select name="garage">
            <option value="unknown">À confirmer</option><option value="none">Aucun</option>
            <option value="space">Place</option><option value="garage">Garage, fermeture à vérifier</option>
            <option value="closed">Box privatif fermé</option></select></label>
        </div>
      </div>
      <details class="form-section">
        <summary>Dimensions du garage</summary>
        <p class="hint">Indiquez les mesures connues. La pente de la rampe et l’espace de manœuvre se vérifient en visite.</p>
        <div class="form-grid">
          <label class="form-field"><span>Longueur intérieure (m)</span>
            <input name="garageLength" type="number" step="any" min="0.1" max="30" inputmode="decimal"></label>
          <label class="form-field"><span>Largeur intérieure (m)</span>
            <input name="garageWidth" type="number" step="any" min="0.1" max="30" inputmode="decimal"></label>
          <label class="form-field"><span>Largeur de passage de la porte (m)</span>
            <input name="garageDoorWidth" type="number" step="any" min="0.1" max="30" inputmode="decimal"></label>
        </div>
      </details>
      <details class="form-section">
        <summary>Confort et description</summary>
        <div class="form-grid">
          <label class="form-field"><span>Ameublement</span><select name="furnishing">
            <option value="unknown">À confirmer</option><option value="unfurnished">Location vide</option>
            <option value="furnished">Location meublée</option></select></label>
          <label class="form-field"><span>Ascenseur</span><select name="elevator">
            <option value="">À confirmer</option><option value="yes">Oui</option><option value="no">Non</option></select></label>
          <label class="form-field"><span>Jardin privatif</span><select name="privateGarden" data-equipment>
            <option value="">À confirmer</option><option value="yes">Oui</option><option value="no">Non</option></select></label>
          <label class="form-field"><span>Local à vélos</span><select name="bikeStorage" data-equipment>
            <option value="">À confirmer</option><option value="yes">Oui</option><option value="no">Non</option></select></label>
          <label class="form-field"><span>Classe DPE</span><select name="dpe">
            <option value="unknown">À confirmer</option>
            <option>A</option><option>B</option><option>C</option><option>D</option>
            <option>E</option><option>F</option><option>G</option></select></label>
        </div>
        <label class="form-field"><span>Description et équipements mentionnés</span>
          <textarea name="text" rows="3" maxlength="5000" placeholder="Ex. Plaques de cuisson, four et lave-vaisselle."></textarea></label>
      </details>
      <div class="form-section">
        <div role="alert" class="hint" data-error></div>
        <div class="form-foot">
          <button type="submit" class="primary">Enregistrer l’annonce</button>
          <button type="button" class="secondary" data-close>Annuler</button>
        </div>
      </div>
    </form>`;
  document.body.append(dialog);

  const form = dialog.querySelector('form');
  const submit = form.querySelector('[type=submit]');
  const error = form.querySelector('[data-error]');
  document.addEventListener('click', (event) => {
    if (event.target.closest?.('[data-manual-open]') && !dialog.open) {
      error.textContent = '';
      dialog.showModal();
    }
  });
  form.querySelector('[data-close]').addEventListener('click', () => dialog.close());
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    const payload = Object.fromEntries(new FormData(form));
    if (!payload.availableFrom) delete payload.availableFrom;
    for (const { name: key } of form.querySelectorAll('input[type="number"]')) {
      if (payload[key] === '') delete payload[key];
      else payload[key] = Number(payload[key]);
    }
    if (!payload.elevator) delete payload.elevator;
    else payload.elevator = payload.elevator === 'yes';
    const amenities = {};
    for (const { name } of form.querySelectorAll('[data-equipment]')) {
      if (payload[name]) amenities[name] = payload[name] === 'yes';
      delete payload[name];
    }
    if (Object.keys(amenities).length) payload.amenities = amenities;

    submit.disabled = true;
    error.textContent = '';
    try {
      const response = await fetch('/api/listings/manual', {
        method: 'POST', credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const row = await response.json();
      if (!response.ok) throw new Error(row.error || 'Enregistrement refusé.');
      const created = response.status === 201;
      form.reset();
      for (const section of form.querySelectorAll('details')) section.open = false;
      dialog.close();
      window.dispatchEvent(new CustomEvent('radar:manual-saved', { detail: { id: row.id, created, row } }));
    } catch (reason) {
      error.textContent = reason instanceof TypeError
        ? 'Service local inaccessible. Vérifiez que Radar Logement est lancé, puis réessayez.'
        : reason.message || 'Impossible d’enregistrer cette annonce.';
    } finally {
      submit.disabled = false;
    }
  });
})();
