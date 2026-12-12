import {makeCatalogue, readLosehuCatalogue} from './tle.js';
import {choose, flash, install, installedApps, removeApp, withOlafi} from './radio.js';
import {readBackup, sha} from './backup.js';
import {attachAssets, bootPicture, centerInk, logoPixelWidthOverHeight, logoRect, makeContacts, makePass, readLosehuPass, writeLCD, writeStartup} from './olafi.js';

const $ = id => document.getElementById(id);
const supported = Boolean(navigator.serial);
const selected = new Set();
const requested = [];
let busy = false;
let manifest;
let picture;
let logoBitmap;
let logoLoading = false;
let calibrationGrid = false;

function report(message, fraction) {
  $('status').textContent = message;
  $('progress').hidden = fraction === undefined;
  if (fraction !== undefined) $('progress').value = fraction;
}

function updateButtons() {
  for (const button of document.querySelectorAll('button')) {
    button.disabled = busy || (button.id === 'write-startup' && (logoLoading || !picture)) || (button.hasAttribute('data-serial') && !supported) ||
      (button.hasAttribute('data-build') && !manifest);
  }
}

async function task(work) {
  if (busy) return;
  busy = true;
  updateButtons();
  try {
    await work();
  } catch (error) {
    report(error.name === 'NotFoundError' ? '已取消设备选择。' : error.message);
  } finally {
    busy = false;
    updateButtons();
  }
}

function save(name, data) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([data], {type: 'application/octet-stream'}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function file(item) {
  const url = new URL(item.file, document.baseURI);
  url.searchParams.set('sha', item.sha256);
  const response = await fetch(url);
  if (!response.ok) throw Error('下载失败 ' + item.file);
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (bytes.length !== item.bytes || await sha(bytes) !== item.sha256)
    throw Error('下载文件校验失败 ' + item.file);
  return bytes;
}

function loadApp(id) {
  const app = manifest.apps.find(item => item.id === id);
  if (!app) throw Error('当前版本没有 ' + id);
  return file(app);
}

function renderApps() {
  const query = $('filter').value.trim().toLowerCase();
  const matches = manifest.apps.filter(item => (item.name + ' ' + item.id + ' ' + (item.label || '')).toLowerCase().includes(query));
  $('app-count').textContent = '已选 ' + (selected.size + requested.length) + ' 个 · 最多 45 个通用槽';
  $('app-list').replaceChildren(...matches.map(item => {
    const label = document.createElement('label'), box = document.createElement('input');
    const title = document.createElement('span'), detail = document.createElement('small');
    box.type = 'checkbox';
    box.checked = selected.has(item.id);
    box.disabled = Boolean(item.needsBeam && !manifest.beam);
    box.onchange = () => {
      if (box.checked) selected.add(item.id);
      else selected.delete(item.id);
      $('app-count').textContent = '已选 ' + (selected.size + requested.length) + ' 个 · 最多 45 个通用槽';
    };
    title.textContent = item.label || item.name;
    detail.textContent = item.needsBeam && !manifest.beam ? '需 Beam 固件接口' : item.name;
    title.append(detail);
    label.append(box, title);
    return label;
  }));
}

$('filter').oninput = () => manifest && renderApps();
$('backup').onclick = () => task(async () => {
  const port = await choose([1, 65535]);
  const {manifest: backup, files} = await readBackup(port, 'calibration', ({label, done, total}) => report(label, done / total));
  save('K10-Pro-calibration.bin', files['calibration.bin']);
  save('K10-Pro-calibration.json', files['manifest.json']);
  if (!backup.verified && files['calibration-second.bin'])
    save('K10-Pro-calibration-second.bin', files['calibration-second.bin']);
  report(backup.verified ? '校准备份已下载，两遍一致。' : '校准已下载，未通过双读核验。', 1);
});
$('flash-button').onclick = () => task(async () => {
  const port = await choose(1);
  const image = await file(manifest.firmware);
  await flash(port, image, report);
  report('主固件写入完成。正常开机后继续安装字库与 App。', 1);
});
$('install').onclick = () => task(async () => {
  if (selected.size + requested.length > 45) throw Error('应用数量超过 45 个通用槽');
  const port = await choose(65535);
  const lcd = await file(manifest.lcd);
  const built = await Promise.all([...selected].map(loadApp));
  const payloads = [...built.map(data => ({data, preserveAssets: true})), ...requested.map(data => ({data}))];
  await withOlafi(port, radio => writeLCD(radio, lcd, report));
  if (payloads.length) await install(port, payloads, report);
  report('字库及 ' + payloads.length + ' 个 App 已读回一致。', 1);
});
$('local-apps').onchange = async event => {
  requested.length = 0;
  try {
    for (const f of event.target.files) requested.push(new Uint8Array(await f.arrayBuffer()));
    if (manifest) renderApps();
    report('已添加 ' + requested.length + ' 个本地 App 文件');
  } catch (error) { report(error.message); }
};
$('list-installed').onclick = () => task(async () => {
  const apps = await installedApps(await choose(65535));
  $('installed').replaceChildren(...apps.map(app => {
    const item = document.createElement('li'), button = document.createElement('button');
    item.textContent = app.name + ' · ' + app.version;
    button.textContent = '删除';
    button.onclick = () => {
      if (!confirm('删除 ' + app.name + '？')) return;
      task(async () => {
        await removeApp(await choose(65535), app);
        item.remove();
        report('已删除 ' + app.name + ' 并核验槽位。');
      });
    };
    item.append(button);
    return item;
  }));
  report('设备有 ' + apps.length + ' 个通用 App。');
});
function renderLogo() {
  const canvas = $('logo-preview');
  const percent = Number($('logo-height').value);
  $('logo-percent').value = percent + '%';
  picture = undefined;
  canvas.hidden = !logoBitmap;
  if (!logoBitmap) return;
  const context = canvas.getContext('2d', {willReadFrequently: true});
  context.fillStyle = '#fff';
  context.fillRect(0, 0, 128, 64);
  context.imageSmoothingQuality = 'high';
  canvas.style.aspectRatio = String(2 * logoPixelWidthOverHeight);
  if (calibrationGrid) {
    // Keep the corner marks at the LCD limits. Only the test square is fitted.
    context.drawImage(logoBitmap, 0, 0);
    const height = Math.round(48 * logoPixelWidthOverHeight * percent / 100);
    const y = Math.floor((64 - height) / 2);
    context.fillStyle = '#000';
    context.fillRect(40, y, 48, height);
    context.fillStyle = '#fff';
    context.fillRect(42, y + 2, 44, height - 4);
  } else {
    context.drawImage(logoBitmap, ...logoRect(logoBitmap.width, logoBitmap.height, percent));
  }
  const pixels = context.getImageData(0, 0, 128, 64);
  picture = bootPicture(pixels, !calibrationGrid && $('logo-photo').checked);
  if ($('center-ink').checked) picture = centerInk(picture);
  for (let y = 0; y < 64; y++) for (let x = 0; x < 128; x++) {
    const dark = picture[(y >>> 3) * 128 + x] & (1 << (y & 7));
    pixels.data.set(dark ? [19,45,34,255] : [209,226,175,255], (128 * y + x) * 4);
  }
  context.putImageData(pixels, 0, 0);
}
$('logo-height').oninput = renderLogo;
$('center-ink').onchange = renderLogo;
$('logo-photo').onchange = renderLogo;
$('logo-grid').onclick = () => {
  $('logo').value = '';
  calibrationGrid = true;
  logoLoading = false;
  logoBitmap?.close?.();
  logoBitmap = document.createElement('canvas');
  logoBitmap.width = 128;
  logoBitmap.height = 64;
  const ctx = logoBitmap.getContext('2d');
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, 128, 64);
  ctx.fillStyle = 'black';
  for (const x of [0, 122]) for (const y of [0, 58]) {
    ctx.fillRect(x, y === 0 ? 0 : 63, 6, 1);
    ctx.fillRect(x === 0 ? 0 : 127, y, 1, 6);
  }
  $('logo-height').value = 100;
  $('center-ink').checked = false;
  renderLogo();
  updateButtons();
};
$('logo').onchange = async () => {
  const file = $('logo').files[0];
  calibrationGrid = false;
  logoBitmap?.close?.();
  logoBitmap = undefined;
  renderLogo();
  logoLoading = Boolean(file);
  updateButtons();
  if (!file) return;
  try {
    const bitmap = await createImageBitmap(file, {imageOrientation: 'from-image'});
    if (file !== $('logo').files[0]) { bitmap.close(); return; }
    logoBitmap = bitmap;
    renderLogo();
  } catch (error) {
    if (file === $('logo').files[0]) report('开机图片读取失败：' + error.message);
  } finally {
    if (file === $('logo').files[0]) { logoLoading = false; updateButtons(); }
  }
};
$('write-startup').onclick = () => task(async () => {
  const bitmap = picture;
  const port = await choose(65535);
  await withOlafi(port, radio => writeStartup(radio, null, bitmap));
  report('机内 8 页点阵与预览一致，已启用图片。重新开机查看。', 1);
});
$('write-startup-text').onclick = () => task(async () => {
  const lines = [$('line-one').value, $('line-two').value];
  const port = await choose(65535);
  await withOlafi(port, radio => writeStartup(radio, lines, null));
  report('两行文字已读回校验并启用。重新开机查看。', 1);
});
$('write-app-data').onclick = () => task(async () => {
  const passFile = $('pass').files[0], contacts = $('contacts').value;
  const own = $('mdc-own').value.trim();
  if (own && !/^[0-9a-f]{4}$/i.test(own)) throw Error('本机 MDC ID 需要四位十六进制数字');
  if (!passFile && !contacts.trim() && !own) throw Error('请提供过境数据、联系人或本机 ID');
  const port = await choose(65535);
  const payloads = [];
  if (passFile) {
    let assets;
    let appId = 'olafi_passes';
    const site = {lat: $('site-lat').value, lon: $('site-lon').value, height: $('site-height').value};
    if (/\.(tle|txt)$/i.test(passFile.name)) {
      appId = 'olafi_sat';
      assets = makeCatalogue(await passFile.text(),site,$('sat-frequencies').value);
    } else if (/\.json$/i.test(passFile.name)) {
      const {name, utc, step, points} = JSON.parse(await passFile.text());
      assets = makePass(name, Math.floor(Date.parse(utc) / 1000), step, points);
    } else {
      const bytes = new Uint8Array(await passFile.arrayBuffer());
      assets = readLosehuCatalogue(bytes,site);
      if (assets) appId = "olafi_sat";
      else assets = readLosehuPass(bytes);
    }
    payloads.push({data: attachAssets(await loadApp(appId), assets)});
  }
  if (contacts.trim())
    payloads.push({data: attachAssets(await loadApp('olafi_mdc'), makeContacts(contacts))});
  if (own) {
    await withOlafi(port, async radio => {
      const record = await radio.logicalRead(0xa178, 8);
      new DataView(record.buffer).setUint16(0, Number.parseInt(own, 16), true);
      await radio.logicalWrite(0xa178, record);
    });
    report('本机 MDC ID 已写入并读回。', 1);
  }
  if (payloads.length) await install(port, payloads, report);
});

updateButtons();
if (!supported) report('此浏览器不支持 Web Serial。可直接下载固件，或用桌面 Chrome / Edge 打开。');
try {
  const response = await fetch('./manifest.json', {cache: 'no-cache'});
  if (!response.ok) throw Error('版本清单无法读取');
  manifest = await response.json();
  for (const id of manifest.defaultApps) selected.add(id);
  $('build-info').textContent = manifest.version + ' · ' + manifest.firmware.bytes.toLocaleString() + ' B · ' + manifest.commit.slice(0, 7);
  renderApps();
} catch (error) {
  report(error.message);
}
updateButtons();
