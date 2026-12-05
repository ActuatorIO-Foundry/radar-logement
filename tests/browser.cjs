// Browser acceptance test. Start a real server with a fresh, disposable SQLite profile.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {mkdtemp, rm} = require('node:fs/promises');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {createInterface} = require('node:readline');
const {chromium} = require('playwright');

function serviceUrl(server) {
  return new Promise((resolveUrl, reject) => {
    const lines = createInterface({input: server.stdout});
    const timer = setTimeout(() => reject(new Error('Radar a mis plus de 15 s à démarrer.')), 15000);
    lines.once('close', () => clearTimeout(timer));
    lines.on('line', line => {
      const match = line.match(/http:\/\/127\.0\.0\.1:\d+\//);
      if (match) {
        resolveUrl(match[0]);
        lines.close();
      }
    });
    server.once('error', reject);
    server.once('exit', code => reject(new Error('Arrêt du serveur Radar (' + code + ').')));
  });
}

async function saveProfile(page, buttonName) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url().endsWith('/api/settings') && r.request().method() === 'PUT'),
    page.getByRole('button', {name: buttonName, exact: true}).click(),
  ]);
  assert.equal(response.status(), 200);
  return response.json();
}

async function narrowGeography(page, url) {
  const settingsUrl = url + 'api/settings';
  // 25 centers, three overlapping radii, one excluded town: 31 covered towns.
  const centers = [
    {code: '83090', radiusKm: 10}, {code: '83123', radiusKm: 5}, {code: '83126', radiusKm: 5},
    ...['83071', '83019', '83047', '83034', '83091', '83070', '83130', '83054', '83043',
      '83098', '83062', '83132', '83100', '83049', '83033', '83152', '83144', '83092',
      '83067', '83131', '83079', '83069'].map(code => ({code})),
  ];
  const seed = await page.request.put(settingsUrl, {data: {
    geoAreas: centers, excludedCommuneCodes: ['83009'], budgetMax: 925,
  }});
  assert.equal(seed.status(), 200);
  assert.equal((await seed.json()).communes.length, 31);

  await page.goto(url + '#reglages');
  await page.getByRole('combobox', {name: 'Ajouter une commune'}).fill('Hyères');
  await page.getByRole('option', {name: /Hyères.*83069/}).click();
  await page.getByText(/^31 communes couvertes · 1 exclue$/).waitFor();
  await page.getByRole('button', {name: 'Garder uniquement Hyères', exact: true}).click();
  await page.getByText('1 commune couverte', {exact: true}).waitFor();
  assert.equal((await (await page.request.get(settingsUrl)).json()).communes.length, 31);

  // The committed profile must be visible even when the subsequent state refresh is slow.
  let releaseRefresh;
  const gate = new Promise(resolve => { releaseRefresh = resolve; });
  await page.route(url + 'api/state', async route => { await gate; await route.continue(); }, {times: 1});
  try {
    const saved = await saveProfile(page, 'Enregistrer ces réglages');
    assert.deepEqual(saved.communes, ['Hyères']);
    await page.locator('#rail-area').filter({hasText: /^Hyères$/}).waitFor();
  } finally {
    releaseRefresh();
  }
  await page.getByRole('button', {name: 'Enregistrer mon profil', exact: true}).waitFor();
  await page.reload();
  await page.getByText('1 commune couverte', {exact: true}).waitFor();
  assert.equal(await page.locator('#rail-area').textContent(), 'Hyères');
  assert.equal(await page.locator('#commune-radius').inputValue(), '0');
  assert.equal(await page.getByLabel('Plafond exploratoire (€)').inputValue(), '925');
  const persisted = await (await page.request.get(settingsUrl)).json();
  assert.deepEqual(persisted.geoAreas.map(a => [a.code, a.radiusKm]), [['83069', 0]]);
  assert.deepEqual(persisted.excludedCommuneCodes, []);
  assert.deepEqual(persisted.communes, ['Hyères']);
  assert.equal(persisted.budgetMax, 925);
}

async function journey(browser, url) {
  const page = await browser.newPage({viewport: {width: 1280, height: 900}, locale: 'fr-FR'});
  const problems = [];
  page.on('pageerror', error => problems.push(error.message));
  page.on('response', response => {
    if (response.status() >= 400) problems.push(response.status() + ' ' + new URL(response.url()).pathname);
  });
  const origin = new URL(url).origin;
  await page.route('**/*', route => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    problems.push('Requête externe : ' + new URL(route.request().url()).hostname);
    return route.abort();
  });

  await narrowGeography(page, url);
  await page.getByRole('combobox', {name: 'Ajouter une commune'}).fill('35238');
  await page.getByRole('option', {name: /Rennes.*35238/}).click();
  await page.locator('#commune-radius').selectOption('5');
  const saved = await saveProfile(page, 'Enregistrer mon profil');
  assert.deepEqual(saved.geoAreas.map(a => [a.code, a.radiusKm]), [['83069', 0], ['35238', 5]]);

  await page.goto(url + '#veille');
  await page.locator('[data-manual-open]').first().click();
  const dialog = page.getByRole('dialog', {name: 'Ajouter une annonce'});
  await dialog.locator('[name=url]').fill('https://example.test/location/rennes-e2e');
  await dialog.locator('[name=title]').fill('Appartement témoin à Rennes');
  await dialog.locator('[name=city]').fill('Rennes');
  await dialog.locator('[name=price]').fill('650');
  await dialog.locator('[name=priceBasis]').selectOption('CC');
  await dialog.locator('[name=lease]').selectOption('annual');
  await dialog.getByRole('button', {name: 'Enregistrer l’annonce'}).click();
  const row = page.getByRole('button', {name: 'Appartement témoin à Rennes', exact: true});
  await row.click();
  const detail = page.locator('#detail-dialog');
  await detail.getByLabel('Étape').selectOption('visit');
  await detail.getByLabel('Notes personnelles').fill('Vérifier la largeur du garage');
  await detail.getByRole('button', {name: 'Enregistrer mon suivi'}).click();
  await detail.getByText('Suivi enregistré.', {exact: true}).waitFor();
  await page.reload();
  await row.click();
  assert.equal(await detail.getByLabel('Étape').inputValue(), 'visit');
  assert.equal(await detail.getByLabel('Notes personnelles').inputValue(), 'Vérifier la largeur du garage');
  await detail.getByRole('button', {name: 'Fermer', exact: true}).click();
  await page.setViewportSize({width: 390, height: 844});
  await page.goto(url + '#carte');
  await page.locator('#atlas-map svg').waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    'La carte dépasse la largeur du téléphone.');
  assert.deepEqual(problems, []);
}

async function main() {
  const directory = await mkdtemp(join(tmpdir(), 'radar-browser-'));
  const server = spawn(process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3'),
    ['-u', 'server.py', '--host', '127.0.0.1', '--port', '0'], {
      cwd: resolve(__dirname, '..'), env: {...process.env, RADAR_DATA_DIR: directory, RADAR_TOKEN: ''},
      stdio: ['ignore', 'pipe', 'inherit'],
    });
  const closed = once(server, 'close');
  let browser;
  try {
    const url = await serviceUrl(server);
    browser = await chromium.launch();
    await journey(browser, url);
    console.log('Parcours Chromium validé : réduction de 31 communes à Hyères, ajout avec rayon, import, visite persistée et carte mobile.');
  } finally {
    try {
      if (browser) await browser.close();
    } finally {
      server.kill();
      await closed.catch(() => {});
      await rm(directory, {recursive: true, force: true});
    }
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
