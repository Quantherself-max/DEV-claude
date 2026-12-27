// Une image d'une page : node atelier/photo.js <port> <image.png> [largeur] [hauteur] [#/page] [échelle]   (Playwright doit être trouvable : NODE_PATH=$(npm root -g))
const { chromium } = require('playwright');
(async () => {
  const [, , port, out, w = 1440, h = 900, hash = '#/desk', scale = 1] = process.argv, errors = [];
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: +w, height: +h }, deviceScaleFactor: +scale, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  p.on('pageerror', e => errors.push(e.message));
  await p.goto(`http://127.0.0.1:${port}/${hash}`); await p.waitForTimeout(3500);
  await p.screenshot({ path: out }); console.log(errors.join('\n') || 'aucune erreur de page'); await b.close();
})();
