import {encodeConfig, parseBackup, snapshot, differences, restore} from './restore.js?studio=5';
import {makeCatalogue, readLosehuCatalogue} from './tle.js';
import {choose, detectBL, flash, install, installedApps, removeApp, readBootVersion, withOlafi} from './radio.js?studio=12';
import {loadRelease, releaseFile, releaseForRadio} from './releases.js?studio=10';
import {readBackup, sha} from './backup.js?studio=9';
import {bytesEqual, attachAssets, bootPicture, centerInk, logoPixelWidthOverHeight, logoRect, makeContacts, makePass, readLosehuPass, writeLCD, writeStartup} from './olafi.js?studio=4';

const $ = id => document.getElementById(id);
const supported = Boolean(navigator.serial);
const selected = new Set();
const groups = {shortwave: ['siradio'], radio: ['aprstx', 'aprsedit', 'aprsrx', 'geonav']};
let busy = false;
let manifest;
let releases;
const dialog = $('transfer');
let picture;
let logoBitmap;
let logoLoading = false;
let calibrationGrid = false;

// Existing bookmarks can point at the disclosure itself or at an inner tool.
function showTool(hash) {
  const section = $(hash.slice(1))?.closest('.tools > details');
  if (!section) return;
  section.open = true;
  section.scrollIntoView();
}
window.addEventListener('hashchange', () => showTool(location.hash));
document.querySelector('a[href="#restore"]').onclick = () => showTool('#restore');
showTool(location.hash);

function report(message, fraction) {
  $('status').textContent = message;
  const bar = dialog.open ? $('transfer-bar') : $('progress');
  if (dialog.open) {
    $('transfer-stage').textContent = message;
    $('transfer-percent').textContent = Number.isFinite(fraction) ? Math.round(fraction * 100) + '%' : '';
    $('progress').hidden = true;
  } else bar.hidden = fraction === undefined;
  if (Number.isFinite(fraction)) bar.value = fraction;
  else bar.removeAttribute('value');
}

dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
$('transfer-close').onclick = () => dialog.close();

function updateButtons() {
  for (const button of document.querySelectorAll('button')) {
    button.disabled = busy || (button.id === 'write-startup' && (logoLoading || !picture)) || (button.hasAttribute('data-serial') && !supported) ||
      (button.hasAttribute('data-build') && !manifest);
  }
}

async function task(work, title) {
  if (busy) return;
  busy = true;
  updateButtons();
  try {
    if (title) {
      $('transfer-title').textContent = title;
      dialog.dataset.state = 'working';
      dialog.showModal();
      report('请选择 USB 设备');
    }
    await work();
    if (title) dialog.dataset.state = 'done';
  } catch (error) {
    const cancelled = error.name === 'NotFoundError';
    if (title) dialog.dataset.state = cancelled ? 'cancelled' : 'failed';
    report(cancelled ? '已取消设备选择。' : error.message);
  } finally {
    busy = false;
    updateButtons();
    if (title && dialog.open) $('transfer-close').focus();
  }
}

function save(name, data) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([data], {type: 'application/octet-stream'}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function loadApp(build, id) {
  const app = build.apps.find(item => item.id === id);
  if (!app) throw Error(build.version + ' 不支持所选应用 ' + id + '，请先更新主固件');
  return releaseFile(build, app);
}

async function matchDevice(port, onRetry) {
  const version = await withOlafi(port, radio => radio.version, onRetry);
  report('已识别 ' + version + '，正在读取对应版本');
  return {version, build: await releaseForRadio(version, releases)};
}

function selectionCount() {
  const localCount = $('local-apps').files.length;
  const local = localCount ? '，含本地 ' + localCount + ' 个' : '';
  $('app-count').textContent = '已选 ' + (selected.size + localCount) + ' 个' + local + ' · 最多 45 个';
}

function resetSelection(defaults) {
  selected.clear();
  if (defaults) for (const id of manifest.defaultApps) selected.add(id);
  $('local-apps').value = '';
  $('filter').value = '';
  renderApps();
}

$('defaults').onclick = () => resetSelection(true);
$('clear').onclick = () => resetSelection(false);

function renderApps() {
  const query = $('filter').value.trim().toLowerCase();
  const matches = manifest.apps.filter(item => (item.name + ' ' + item.id + ' ' + (item.label || '')).toLowerCase().includes(query));
  selectionCount();
  $('no-matches').hidden = matches.length > 0;
  $('app-list').replaceChildren(...matches.map(item => {
    const label = document.createElement('label'), box = document.createElement('input');
    const title = document.createElement('span'), detail = document.createElement('small');
    box.type = 'checkbox';
    box.checked = selected.has(item.id);
    box.disabled = Boolean(item.needsBeam && !manifest.beam);
    box.onchange = () => {
      if (box.checked) selected.add(item.id);
      else selected.delete(item.id);
      selectionCount();
    };
    title.textContent = item.label || item.name;
    detail.textContent = item.needsBeam && !manifest.beam ? '需 Beam 固件接口' : item.name;
    if (!title.textContent.includes(detail.textContent)) title.append(detail);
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
}, '读取校准');
$('bl-check').onclick = () => task(async () => {
  const port = await choose(1);
  report('等待引导程序应答');
  const version = await detectBL(port);
  const mode = version === '8.02.05' ? '英文版，版本受支持' : '中文版，版本受支持';
  report('检测到引导程序 ' + version + '（' + mode + '）。本次仅检测，未写入固件。', 1);
}, '检测引导程序（只读）');

$('flash-button').onclick = () => task(async () => {
  const port = await choose(1);
  report('下载并校验主固件 ' + manifest.version);
  const image = await releaseFile(manifest, manifest.firmware);
  report('等待引导程序握手');
  await flash(port, image, report, () => window.confirm(
    '检测到英文版 BL 8.02.05。刷写失败可能导致无法正常开机，英文原厂恢复流程尚未验证。\n' +
    '仅限 UV-K10 Pro GPS + Si4732。请确认原机能正常启动、已备份校准和信道，并备有对应英文原厂恢复包。\n' +
    '确定继续刷写 Olafi 中文固件吗？取消不会写入。'));
  report(manifest.version + ' 主固件写入已确认。松开 PTT，正常开机后读取版本。', 1);
}, '刷写主固件');

$('boot-check').onclick = () => task(async () => {
  const version = await readBootVersion(await choose(65535));
  report('正常模式已应答，手台运行 ' + version + '。', 1);
}, '读取开机版本');

async function backupResource(data, base, region, summary = '') {
  const range = '0x' + base.toString(16) + '–0x' + (base + data.length - 1).toString(16);
  const config = base === 0;
  const name = config ? 'Olafi-config-' + Date.now() + '.json' : await resourceName(data);
  const panel = $('resource-conflict'), file = $('resource-file'), hint = $('resource-hint');
  const download = $('resource-save'), check = $('resource-check'), replace = $('resource-replace');
  const cancel = $('resource-cancel');
  file.accept = config ? '.json' : '.bin';
  replace.textContent = summary ? '确认还原所选项' : '覆盖字库区并继续安装';
  cancel.textContent = summary ? '取消还原' : '取消安装';
  report(summary || region + '有未识别的数据，安装已暂停。覆盖范围为 ' + range + '（' + data.length / 1024 + ' KiB）。');
  hint.textContent = '请下载当前' + (config ? '配置' : '字库区数据') + '，再选回该文件核验。请保留此文件以便回退。';
  panel.hidden = false;
  $('transfer-close').hidden = true;
  $('transfer-bar').hidden = true;
  replace.hidden = check.disabled = true;
  cancel.disabled = download.disabled = replace.disabled = false;
  download.focus();
  let backup;
  try {
    return await new Promise((resolve, reject) => {
      cancel.onclick = () => reject(Error('已取消，未写入数据'));
      download.onclick = () => {
        save(name, data);
        check.disabled = false;
        check.focus();
      };
      check.onclick = () => { file.value = ''; file.click(); };
      file.onchange = async () => {
        const selected = file.files[0];
        if (!selected) return;
        check.disabled = cancel.disabled = download.disabled = true;
        try {
          if (selected.size !== data.length) throw Error();
          backup = new Uint8Array(await selected.arrayBuffer());
          if (!bytesEqual(data, backup)) throw Error();
          hint.textContent = '备份逐字节核验通过。确认后将覆盖所选数据，请勿断电。';
          check.hidden = download.hidden = true;
          replace.hidden = false;
          cancel.disabled = false;
          cancel.focus();
        } catch {
          hint.textContent = '文件不匹配或读取失败，请重新选择 ' + name;
        } finally {
          check.disabled = cancel.disabled = download.disabled = false;
        }
      };
      replace.onclick = () => resolve(backup);
    });
  } finally {
    for (const button of [download, check, cancel, replace]) button.onclick = null;
    file.onchange = null;
    file.value = '';
    panel.hidden = true;
    check.hidden = download.hidden = $('transfer-close').hidden = $('transfer-bar').hidden = false;
  }
}

async function resourceName(bytes) {
  return 'Olafi-0x102000–0x' + (0x102000 + bytes.length - 1).toString(16) + '-' + (await sha(bytes)).slice(0,12) + '.bin';
}

let preview;
const info = $('restore-info'), fieldList = $('restore-fields');
function resetPreview(message) {
  preview = null;
  info.textContent = message;
  fieldList.replaceChildren();
  $('restore-actions').hidden = true;
}
function range() {
  return [$('first-channel').valueAsNumber, $('last-channel').valueAsNumber];
}
function renderChanges() {
  if (!preview) return;
  const {source, current} = preview;
  fieldList.replaceChildren();
  $('restore-actions').hidden = true;
  let changes;
  try { changes = differences(source, current, ...range()); }
  catch (error) { info.textContent = error.message; return; }
  if (!changes.length) {
    info.textContent = '所比对的数据一致，无需写入。';
    return;
  }
  if (source.kind === 'cal') {
    info.textContent = '原厂校准与文件有 ' + changes[0].hint + '。此区域只读，请核对设备与备份来源。';
    return;
  }
  info.textContent = changes.length + ' 项有差异，请按需勾选。箭头左侧是机内值，右侧是备份值。';
  for (const {field,index,hint} of changes) {
    const label = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox';
    box.value = index;
    const value = document.createElement('small');
    value.textContent = hint;
    label.append(box,field[0],value);
    fieldList.append(label);
  }
  $('restore-actions').hidden = false;
}

$('restore-file').onchange = () => resetPreview('文件已更换，请重新比对。');
for (const id of ['first-channel','last-channel']) $(id).oninput = renderChanges;
for (const kind of ['config','resource']) {
  $(kind==='config'?'save-config':'save-region').onclick = () => task(async () => {
    const port = await choose(65535);
    const {data, version} = await withOlafi(port,async radio => {
      const first = await snapshot(radio,kind,report,releases);
      if (!bytesEqual(first,await snapshot(radio,kind,report,releases))) throw Error('两次读取不同，请重试');
      return {data:first, version:radio.version};
    });
    if (kind==='config') save('Olafi-config-'+Date.now()+'.json',await encodeConfig(data,version));
    else save(await resourceName(data),data);
    report('已双读核验并请求下载，请保管好备份文件。',1);
  },kind==='config'?'备份 Olafi 配置':'备份字库区');
}

$('restore-preview').onclick = () => task(async () => {
  resetPreview('请先完成比对。');
  const file = $('restore-file').files[0];
  if (!file || file.size > 262144) throw Error('请先选择有效的备份文件');
  const port = await choose(65535);
  let source;
  try { source = await parseBackup(file.name,new Uint8Array(await file.arrayBuffer()),releases); }
  catch (error) {
    if (error instanceof SyntaxError) throw Error('无法解析备份，请选择 Studio 配置 JSON 或字库区 BIN');
    throw error;
  }
  preview = await withOlafi(port,async radio => ({
    port, source, version:radio.version, current:await snapshot(radio,source.kind,report,releases)
  }));
  renderChanges();
  report(info.textContent,1);
},'只读比对');

$('restore-apply').onclick = () => task(async () => {
  if (!preview) throw Error('请先比对');
  const {port,source,current,version} = preview;
  const selected = Array.from(fieldList.querySelectorAll('input:checked'),box=>Number(box.value));
  if (!selected.length) throw Error('请勾选要还原的字段');
  const [first,last] = range();
  const config = source.kind==='config';
  const channel = config && selected.some(i=>i<3) ? '（信道 '+first+'–'+last+'）' : '';
  const summary = '将还原'+channel+'：'+selected.map(i=>source.fields[i][0]).join('、');
  await backupResource(config ? await encodeConfig(current,version) : current,config?0:0x102000,'',summary);
  resetPreview('请重新比对以查看最新状态。');
  await withOlafi(port,radio=>{
    if (radio.version !== version) throw Error('手台版本已变更，请重新比对');
    return restore(radio,source,current,selected,first,last,report);
  });
  report('已还原 '+selected.length+' 项并读回核验。请重新开机使配置生效。',1);
},'分项还原');

function installResources(mode) {
  const upgrade = groups[mode];
  const withFont = !upgrade && mode !== 'apps';
  const title = {shortwave: '更新短波广播', radio: '更新 APRS 与导航', font: '检查并更新字库', apps: '安装所选 App', both: '安装字库与 App'}[mode];
  return task(async () => {
    const ids = upgrade || (mode === 'font' ? [] : [...selected]);
    const files = upgrade || mode === 'font' ? [] : [...$('local-apps').files];
    const count = ids.length + files.length;
    if (count > 45) throw Error('应用数量超过 45 个通用槽');
    if (!withFont && !count) throw Error('请先勾选 App 或添加本地 App 文件');
    if (files.some(file => file.size > 8192)) throw Error('本地 App 超过单槽容量');
    const port = await choose(65535);
    const local = await Promise.all(files.map(async file => ({data:new Uint8Array(await file.arrayBuffer())})));
    if (!withFont && !ids.length) {
      await install(port, local, report);
      return;
    }
    const reconnect = withFont ? retry => report('串口应答超时，正在重连并检查字库（' + retry + ' / 2）') : undefined;
    // The radio upgrade always targets the current release. Verify the
    // device inside install() before the first slot read, on one open port.
    const {build, version} = upgrade
      ? {build:manifest,version:'Olafi '+manifest.version}
      : await matchDevice(port, reconnect);
    report('正在下载并校验 ' + build.version + ' 的安装文件');
    const lcd = withFont ? await releaseFile(build, build.lcd) : null;
    const apps = await Promise.all(ids.map(id => loadApp(build, id)));
    const payloads = [...apps.map(data => ({data, preserveAssets: true})), ...local];
    const fontShare = withFont ? (count ? 0.65 : 1) : 0;
    const results = [];
    if (lcd) {
      const changed = await withOlafi(port, radio => {
        if (radio.version !== version) throw Error('设备运行版本已变更，请重新选择设备');
        return writeLCD(radio, lcd, (msg, n) => report(msg, n * fontShare), backupResource);
      }, reconnect);
      results.push(changed ? '字库已更新并校验' : '字库一致，已跳过写入');
    }
    if (count) {
      await install(port, payloads, (msg, n) => report(msg, fontShare + n * (1 - fontShare)), version);
      results.push(count + ' 个 App 已读回一致');
    }
    report(build.version + ' · ' + results.join('，') + '。', 1);
  }, title);
}
$('font-only').onclick = () => installResources('font');
$('sw-upgrade').onclick = () => installResources('shortwave');
$('radio-upgrade').onclick = () => installResources('radio');
$('apps-only').onclick = () => installResources('apps');
$('install').onclick = () => installResources('both');
$('local-apps').onchange = selectionCount;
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
      }, '删除 App');
    };
    item.append(button);
    return item;
  }));
  report('设备有 ' + apps.length + ' 个通用 App。');
}, '读取已装 App');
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
}, '写入开机图片');
$('write-startup-text').onclick = () => task(async () => {
  const lines = [$('line-one').value, $('line-two').value];
  const port = await choose(65535);
  await withOlafi(port, radio => writeStartup(radio, lines, null));
  report('两行文字已读回校验并启用。重新开机查看。', 1);
}, '写入开机文字');
$('write-app-data').onclick = () => task(async () => {
  const passFile = $('pass').files[0], contacts = $('contacts').value;
  const own = $('mdc-own').value.trim();
  if (own && !/^[0-9a-f]{4}$/i.test(own)) throw Error('本机 MDC ID 需要四位十六进制数字');
  if (!passFile && !contacts.trim() && !own) throw Error('请提供过境数据、联系人或本机 ID');
  const port = await choose(65535);
  const device = (passFile || contacts.trim()) ? await matchDevice(port) : null;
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
    payloads.push({data: attachAssets(await loadApp(device.build, appId), assets)});
  }
  if (contacts.trim())
    payloads.push({data: attachAssets(await loadApp(device.build, 'olafi_mdc'), makeContacts(contacts))});
  if (own) {
    await withOlafi(port, async radio => {
      const record = await radio.logicalRead(0xa178, 8);
      new DataView(record.buffer).setUint16(0, Number.parseInt(own, 16), true);
      await radio.logicalWrite(0xa178, record);
    });
    report('本机 MDC ID 已写入并读回。', payloads.length ? 0 : 1);
  }
  if (payloads.length) await install(port, payloads, report, device.version);
}, '更新 App 数据');

updateButtons();
if (!supported) report('此浏览器不支持 Web Serial。可直接下载固件，或用桌面 Chrome / Edge 打开。');
try {
  const [current, index] = await Promise.all(['manifest.json', 'releases.json'].map(
    path => fetch('./' + path, {cache: 'no-store'})));
  if (!current.ok || !index.ok) throw Error('版本清单无法读取，请刷新网页重试');
  releases = await index.json();
  const raw = await current.arrayBuffer();
  const version = JSON.parse(new TextDecoder().decode(raw)).version;
  const recovery = new URL(location.href).searchParams.get('recovery') === '025';
  manifest = recovery ? await loadRelease(releases['v0.2.5-dev'], 'v0.2.5-dev')
                      : await loadRelease(await sha(raw), version);
  $('download-bundle').href = new URL(manifest.bundle || 'Olafi-K10-Pro-test.zip', manifest.base);
  $('build-info').textContent = (recovery ? '恢复版 ' : '') + manifest.version;
  if (!recovery) $('build-info').href = 'https://github.com/iittu/uvk10pro-Olafi-firmware/releases/tag/' + encodeURIComponent(manifest.version);
  for (const [mode, button] of [['shortwave', 'sw-upgrade'], ['radio', 'radio-upgrade']]) {
    $(button).hidden = recovery || !groups[mode].every(id => manifest.apps.some(app => app.id === id));
  }
  // A shared link only selects apps. Installation still requires a click.
  const preset = new URL(location.href).searchParams.get('apps');
  const field=['aprslog','fmwatch','ft8link'];
  if (!recovery && preset === 'aprs-tone') {
    for (const item of manifest.apps) {
      if (['aprstx', 'kisstnc'].includes(item.id)) selected.add(item.id);
    }
    renderApps();
  } else if (!recovery && (preset==='field' || field.includes(preset))) {
    for(const item of manifest.apps)
      if(preset==='field' ? field.includes(item.id) : item.id===preset) selected.add(item.id);
    $('filter').value=preset==='field'?'':preset;
    renderApps();
  } else if (!recovery && ['pager', 'pager_rx', 'pager_tx', 'aprsedit', 'olafi_mdc', 'kisstnc'].includes(preset)) {
    $('filter').value = preset;
    for (const item of manifest.apps) {
      if (preset === 'pager' ? ['pager_tx', 'pager_rx'].includes(item.id) : item.id === preset) selected.add(item.id);
    }
    renderApps();
  } else resetSelection(true);
} catch (error) {
  manifest = undefined;
  $('build-info').textContent = '版本不可用';
  $('app-count').textContent = '应用目录加载失败，请刷新重试。';
  report(error.message);
}
updateButtons();
