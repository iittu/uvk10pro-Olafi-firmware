// Run from repo root with Playwright and Chrome. No serial port or network required.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const {join} = require('node:path');

const root = 'https://studio.test/';
const digest = raw => createHash('sha256').update(raw).digest('hex');
const catalogue = ['fm','siradio','aprstx','kisstnc','aprsedit','aprsrx','geonav','olafi_mdc'].map(id => ({id,name:id.toUpperCase()}));
const release = (version,apps) => JSON.stringify({version,apps,defaultApps:['fm'],bundle:'test.zip'});

async function test(page) {
  let current = release('v4.5.6',catalogue), broken = false;
  const errors = [];
  let update;
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'serial', {value:location.search.includes('unsupported') ? null : {
      async requestPort() { throw new DOMException('Cancelled','NotFoundError'); }
    }});
  });
  await page.route('**/*', route => {
    const name = new URL(route.request().url()).pathname.slice(1) || 'index.html';
    if (name==='app-packs.js' && update) {
      const pack = {[digest(current)]: [update]};
      return route.fulfill({contentType:'text/javascript',body:'export const appPacks = '+JSON.stringify(pack)});
    }
    if (name==='releases.json') return route.fulfill({json:{}});
    if (name==='manifest.json') return route.fulfill({body:current});
    if (name==='releases/'+digest(current)+'/manifest.json') return route.fulfill({body:broken ? '{}' : current});
    return route.fulfill({path:join('web',name)});
  });
  const visit = async suffix => {
    await page.goto(root+suffix);
    await page.waitForFunction(() => document.querySelector('#build-info').textContent!=='加载中');
  };
  await visit('');
  assert.equal(await page.textContent('#build-info'),'v4.5.6');
  assert.equal(await page.locator('.tools details[open]').count(),0);
  assert.equal(await page.getAttribute('#download-bundle','href'),root+'releases/'+digest(current)+'/test.zip');
  for (const id of ['boot-check','bl-check','backup','flash-button','font-only']) {
    await page.click('#'+id);
    await page.waitForSelector('#transfer[data-state=cancelled]');
    await page.click('#transfer-close');
  }
  for (const width of [1280,1024,961,760,561,390,320]) {
    await page.setViewportSize({width,height:840});
    assert(await page.evaluate(() => [...document.querySelectorAll('.workflow li, .heading, .status, .top')]
      .every(el => el.scrollWidth <= el.clientWidth + 1)), 'header and steps at '+width);
    for (const id of ['apps','restore','custom','data']) {
      await page.click('#'+id+' > summary');
      assert(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),id+' at '+width);
      await page.click('#'+id+' > summary');
    }
  }
  await visit('?v=old#restore');
  await page.waitForSelector('#save-config');
  await visit('?old#manage');
  await page.waitForSelector('#radio-upgrade');
  await page.click('#clear');
  await page.fill('#filter','aprs');
  await page.locator('#app-list input').first().check();
  await page.fill('#filter','nonexistent');
  assert(await page.isVisible('#no-matches'));
  assert.match(await page.textContent('#app-count'),/已选 1 个/);
  await page.setInputFiles('#local-apps',{name:'test.app',mimeType:'application/octet-stream',buffer:Buffer.alloc(64)});
  await page.getByText(/已选 2 个，含本地 1 个/).waitFor();
  await page.click('#defaults');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  assert.equal(await page.inputValue('#local-apps'),'');
  current = release('v4.5.6',[...catalogue,
    {id:'pager_tx',name:'Pager TX'},{id:'pager_rx',name:'BB Pager RX',sha256:digest('old')}]);
  update = {id:'pager_rx',name:'BB Pager RX',label:'BB Pager RX 1.1',replaces:digest('old'),
    file:'apps/rx.app',sha256:digest('new')};
  await visit('?apps=pager_rx#apps');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  assert.match(await page.textContent('#app-list'),/BB Pager RX 1\.1/);
  await page.fill('#filter','');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  await visit('?apps=olafi_mdc#apps');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  assert.match(await page.textContent('#app-list'),/OLAFI_MDC/);
  await page.fill('#filter','');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  await visit('?apps=aprs-tone#apps');
  const chosen = page.locator('#app-list label:has(input:checked) span');
  assert.deepEqual(await chosen.allTextContents(),['APRSTX','KISSTNC']);
  await page.fill('#filter','kiss');
  assert.deepEqual(await chosen.allTextContents(),['KISSTNC']);
  await page.fill('#filter','');
  assert.deepEqual(await chosen.allTextContents(),['APRSTX','KISSTNC']);
  await visit('?apps=kisstnc#apps');
  assert.deepEqual(await chosen.allTextContents(),['KISSTNC']);
  await page.fill('#filter','');
  assert.deepEqual(await chosen.allTextContents(),['KISSTNC']);
  await visit('?apps=aprsedit#apps');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  assert.match(await page.textContent('#app-list'),/APRSEDIT/);
  await page.fill('#filter','');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  await visit('?apps=pager_tx#apps');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  assert.match(await page.textContent('#app-list'),/Pager TX/);
  await page.fill('#filter','');
  assert.equal(await page.locator('#app-list input:checked').count(),1);
  await visit('?apps=pager#apps');
  assert.equal(await page.locator('#app-list input:checked').count(),2);
  assert.equal(await page.locator('#app-list input').count(),2);
  await page.fill('#filter','');
  assert.equal(await page.locator('#app-list input:checked').count(),2);
  await page.click('#clear');
  assert.equal(await page.locator('#app-list input:checked').count(),0);
  update.replaces = digest('other');
  await visit('?apps=pager_rx#apps');
  assert.match(await page.textContent('#status'),/应用更新与原版不匹配/);
  update = undefined;
  current = release('v5.0.0',catalogue.filter(app=>app.id!=='geonav'));
  await visit('?next#apps');
  assert.equal(await page.textContent('#build-info'),'v5.0.0');
  assert(await page.isHidden('#radio-upgrade'));
  assert(await page.isVisible('#sw-upgrade'));
  assert.equal(await page.getAttribute('#download-bundle','href'),root+'releases/'+digest(current)+'/test.zip');
  await visit('?unsupported');
  assert(await page.isDisabled('#flash-button'));
  assert.match(await page.textContent('#status'),/不支持/);
  broken = true;
  await visit('?broken');
  assert.match(await page.textContent('#status'),/校验失败/);
  assert(await page.isDisabled('#flash-button'));
  assert(await page.isEnabled('#boot-check'));
  assert.deepEqual(errors,[]);
  console.log('Studio layout, bookmarks, serial cancellation, catalogue, release changes and checksum rejection passed');
}

chromium.launch({channel:'chrome',headless:true}).then(async browser => {
  try { await test(await browser.newPage()); }
  finally { await browser.close(); }
}).catch(error => { console.error(error); process.exitCode=1; });
