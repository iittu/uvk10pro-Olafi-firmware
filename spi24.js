// Stock LCD trial. Use the main Studio's transport and digest checks.
import {choose, detectBL, flash, readBootVersion} from './radio.js?studio=12';
import {loadRelease, releaseFile} from './releases.js?studio=10';
import {readBackup} from './backup.js?studio=9';

const $ = id => document.getElementById(id);
const supported = Boolean(navigator.serial);
const dialog = $('transfer');
let busy = false;
let manifest;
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
    button.disabled = busy || (button.hasAttribute('data-serial') && !supported) ||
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
  const match = manifest && version === 'Olafi ' + manifest.version;
  report('手台运行 ' + version + (match ? '，与所选固件一致。' : '，请核对页面所选版本。'), 1);
}, '读取开机版本');


const restore = new URL(location.href).searchParams.get('restore');
const rollback = restore === '139';
const version = rollback ? 'v1.3.9' : 'v1.3.10';
const digest = rollback
  ? '0cc9a76bb2926558074e94da6be63c207ae6e3cb1b5b42ec5b7102ea745bc71d'
  : '82daa7f88d201440708304e7425c0f0387f3c26627d6d1c520adc2be6dd61001';
$('page-title').textContent = rollback ? '原屏 750 kHz 回退' : '原屏 24 MHz 测试';
document.title = $('page-title').textContent + ' · Olafi Studio';
$('switch-build').href = rollback ? './spi24.html#flash' : './spi24.html?restore=139#flash';
$('switch-build').textContent = rollback ? '切换到 24 MHz 测试版 →' : '回刷 v1.3.9 · 750 kHz →';
$('flash-label').textContent = '刷写 ' + version;
updateButtons();
try {
  if (restore !== null && !rollback) throw Error('回退版本无效，请重新选择。');
  manifest = await loadRelease(digest, version);
  $('build-info').textContent = version;
  $('build-info').href = 'https://github.com/iittu/uvk10pro-Olafi-firmware/releases/tag/' + version;
  $('download-bundle').href = new URL(manifest.bundle, manifest.base);
  $('download-bundle').download = 'Olafi-K10-Pro-' + version + '.zip';
  report(supported ? '请用桌面 Chrome 或 Edge。两版切换只需刷主固件。'
                   : '此浏览器不支持 Web Serial。请用桌面 Chrome 或 Edge 刷写。');
} catch (error) {
  manifest = undefined;
  $('build-info').textContent = '版本不可用';
  report(error.message);
}
updateButtons();
