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

  await page.goto(url + '#reglages');
  await page.getByRole('combobox', {name: 'Ajouter une commune'}).fill('35238');
  await page.getByRole('option', {name: /Rennes.*35238/}).click();
  await page.locator('#commune-radius').selectOption('5');
  const response = page.waitForResponse(r => r.url().endsWith('/api/settings') && r.request().method() === 'PUT');
  await page.getByRole('button', {name: 'Enregistrer mon profil'}).click();
  const saved = await response;
  assert.equal(saved.status(), 200);
  assert.deepEqual((await saved.json()).geoAreas.map(a => [a.code, a.radiusKm]), [['35238', 5]]);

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
    console.log('Parcours Chromium validé : rayon, import, visite persistée et carte mobile.');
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
