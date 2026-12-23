import {appPacks} from './app-packs.js?studio=6';
import {sha} from './backup.js';

async function download(url) {
  const response = await fetch(url, {cache: 'no-store'});
  if (!response.ok) throw Error('下载失败 ' + url.pathname.split('/').pop() + '（HTTP ' + response.status + '）');
  return new Uint8Array(await response.arrayBuffer());
}

export async function loadRelease(digest, version) {
  if (!/^[a-f0-9]{64}$/.test(digest)) throw Error('版本清单地址无效');
  const base = new URL('./releases/' + digest + '/', document.baseURI);
  const raw = await download(new URL('manifest.json', base));
  if (await sha(raw) !== digest) throw Error('版本清单校验失败，请刷新网页后重试');
  const release = JSON.parse(new TextDecoder().decode(raw));
  if (release.version !== version) throw Error('版本清单与所选固件不一致');
  // Use the same pinned selection for the catalogue and for a connected radio.
  // A same-slot update must also pin the archived app it supersedes.
  for (const {replaces, ...item} of appPacks[digest] || []) {
    const index = release.apps.findIndex(app => app.id === item.id || app.name === item.name);
    const file = new URL(item.file, document.baseURI).href;
    if (replaces) {
      const prior = release.apps[index];
      if (!prior || prior.id !== item.id || prior.name !== item.name || prior.sha256 !== replaces)
        throw Error('应用更新与原版不匹配，请刷新后重试');
      release.apps[index] = {...prior, ...item, file};
    } else if (index < 0) {
      release.apps.push({...item, file});
    }
  }
  return {...release, base};
}

export async function releaseForRadio(runtime, index) {
  const reported = runtime.replace(/^Olafi /, '');
  const matches = [reported, reported + '-dev'].filter(version => Object.hasOwn(index, version));
  if (matches.length !== 1)
    throw Error('设备报告 ' + runtime + '，无法唯一匹配资源。请先确认主固件版本。');
  return loadRelease(index[matches[0]], matches[0]);
}

export async function releaseFile(release, item) {
  const url = new URL(item.file, release.base);
  const data = await download(url);
  if (data.length !== item.bytes || await sha(data) !== item.sha256)
    throw Error(release.version + ' 的 ' + item.file + ' 下载校验失败，请刷新后重试。');
  return data;
}
