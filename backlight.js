// Backlight trial. Use the main Studio's transport and digest checks.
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


// Keep the unversioned v1.3.12 release link pinned for existing users.
const params = new URL(location.href).searchParams;
const restore = params.get('restore');
const requested = params.get('v');
const rollback = restore === '1311';
const latest = requested === '1313';
const version = rollback ? 'v1.3.11' : latest ? 'v1.3.13' : 'v1.3.12';
const digest = {
  'v1.3.11': '2b080bab5aebe3ca05178e2cc10fb7f7caad706f52a6eab066bd85bcb27e3b19',
  'v1.3.12': '787f2d403abe9d673a511ef879834f6a37c6550d7fc5b9d9e38da22fa8eae42c',
  'v1.3.13': '2c33ee307b1bb2fbc8a99621acfd126e1fcf8848288b4f08ce62b44fa7e71f06'
}[version];
$('page-title').textContent = rollback ? '回刷正式版' : '背光测试';
if (rollback) $('light-check').textContent = '松开 PTT，正常开机后读取版本，确认已回到 v1.3.11。';
if (latest) $('light-check').textContent = '松开 PTT，正常开机后读取版本。连续调节亮度，切换红、绿、蓝三色，观察有无闪烁。';
$('manual').href = 'https://github.com/iittu/uvk10pro-Olafi-firmware/blob/' + version + '/docs/olafi.md';
document.title = $('page-title').textContent + ' · ' + version + ' · Olafi Studio';
$('switch-build').href = rollback ? './backlight.html?v=1313#flash' : './backlight.html?restore=1311#flash';
$('switch-build').textContent = rollback ? '测试 v1.3.13 →' : '回刷 v1.3.11 正式版 →';
$('compare-build').href = latest || rollback ? './backlight.html?v=1312#flash' : './backlight.html?v=1313#flash';
$('compare-build').textContent = latest || rollback ? '对比 v1.3.12 →' : '测试 v1.3.13 预览修复 →';
$('flash-label').textContent = '刷写 ' + version;
updateButtons();
try {
  if ((restore !== null && (!rollback || requested !== null)) ||
      (requested !== null && !latest && requested !== '1312')) {
    throw Error('固件版本无效，请重新选择。');
  }
  manifest = await loadRelease(digest, version);
  $('build-info').textContent = version;
  $('build-info').href = 'https://github.com/iittu/uvk10pro-Olafi-firmware/releases/tag/' + version;
  $('download-bundle').href = new URL(manifest.bundle, manifest.base);
  $('download-bundle').download = 'Olafi-K10-Pro-' + version + '.zip';
  const description = rollback ? '回刷 v1.3.11，保留已保存的设置。'
    : latest ? '修复调色闪烁。亮度 10% 对应原来 50% 的输出。'
    : '默认亮度 70%，10 秒后降至 10%，再过 15 秒熄灭。';
  report(supported ? description : '此浏览器不支持 Web Serial。请用桌面 Chrome 或 Edge 刷写。');
} catch (error) {
  manifest = undefined;
  $('build-info').textContent = '版本不可用';
  report(error.message);
}
updateButtons();
