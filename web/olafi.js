export const textDecoder = new TextDecoder();
export const bytesEqual = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
export const view = data => new DataView(data.buffer, data.byteOffset, data.byteLength);
const eightKiB = 8192;
const resourceBase = 0x102000;
const sector = 4096;

export function crc32(data) {
  let crc = 0xffffffff;
  for (const byte of data) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export async function writeLCD(radio, pack, report, resolveConflict) {
  const fields = view(pack);
  if (pack.length < 16 || pack.length > 33 * sector || textDecoder.decode(pack.slice(0, 4)) !== 'OLF1' ||
      fields.getUint32(12, true) !== 0x31594452 || fields.getUint32(8, true) !== pack.length - 16 ||
      fields.getUint32(4, true) !== crc32(pack.subarray(16))) throw Error('Olafi LCD 资源包无效');

  const header = await radio.readPhysical(resourceBase, 16);
  const limit = 33 * sector;
  const oldLength = view(header).getUint32(8, true) + 16;
  const recognised = textDecoder.decode(header.subarray(0, 4)) === 'OLF1' &&
    oldLength <= limit && [0xffffffff, 0x31594452].includes(view(header).getUint32(12, true));
  const allocated = Math.ceil(oldLength / sector) * sector;
  const span = Math.ceil(pack.length / sector) * sector;
  async function snapshot(message) {
    const result = new Uint8Array(span);
    for (let off = 0; off < span; off += 128) {
      if (off % sector === 0) report(message, 0.5 * off / span);
      const block = await radio.readPhysical(resourceBase + off, 128);
      if (block.length !== 128) throw Error('字库区读取不完整，已停止安装');
      result.set(block, off);
    }
    return result;
  }
  const current = await snapshot('读取并比对机内字库');
  if (!bytesEqual(current.subarray(0, 16), header)) throw Error('资源头发生变化，请重新安装');
  if (bytesEqual(current.subarray(0, pack.length), pack)) {
    report('字库逐字节一致，已跳过写入', 1);
    return false;
  }

  // If USB was lost between erasing sector zero and restoring its header,
  // the other sectors have already been verified against this exact pack.
  const erased = data => data.every(byte => byte === 255);
  const finishedTail = erased(current.subarray(0, sector)) &&
    bytesEqual(current.subarray(sector, pack.length), pack.subarray(sector)) &&
    erased(current.subarray(pack.length));
  const conflict = recognised ? !erased(current.subarray(allocated)) : !erased(current) && !finishedTail;
  if (conflict) {
    const region = recognised ? '扩展资源区' : '资源区';
    if (!resolveConflict) throw Error(region + '有未识别的数据，请先备份');
    const backup = await resolveConflict(current.slice(), resourceBase, region);
    if (!(backup instanceof Uint8Array) || !bytesEqual(current, backup))
      throw Error('备份文件与机内数据不符，未写入字库或 App');
    // The file picker can stay open while the radio is changed or disconnected.
    if (!bytesEqual(current, await snapshot('再次核对机内数据与备份')))
      throw Error('资源区已变化，未写入。请重新连接并备份');
  }

  const dirty = [];
  for (let off = 0; off < pack.length; off += sector) {
    const start = off === 0 ? 16 : off;
    const end = Math.min(off + sector, pack.length);
    if (!bytesEqual(current.subarray(start, end), pack.subarray(start, end))) dirty.push(off);
  }
  // Copy the first sector last. The firmware's header write preserves the
  // surrounding payload and records the new allocation before any expansion.
  if (dirty[0] === 0) dirty.push(dirty.shift());
  const pending = pack.slice(0, 16);
  pending.fill(255, 12);
  const resuming = bytesEqual(header, pending) || finishedTail;
  async function writePending() {
    await radio.writeResource(resourceBase, pending);
    if (!bytesEqual(await radio.readPhysical(resourceBase, 16), pending))
      throw Error('字库更新标记读回不一致');
  }
  if (!bytesEqual(header, pending)) await writePending();
  for (const [index, off] of dirty.entries()) {
    const end = Math.min(pack.length, off + sector);
    const start = off === 0 ? 16 : off;
    const canContinue = resuming && current.subarray(start, end).every((byte, i) => (byte & pack[start + i]) === pack[start + i]);
    if (!canContinue) {
      await radio.writeResource(resourceBase + off);
      if (off === 0) await writePending();
    }
    for (let pos = start; pos < end; pos += 128) {
      const part = pack.subarray(pos, Math.min(pos + 128, end));
      if (canContinue && bytesEqual(current.subarray(pos, pos + part.length), part)) continue;
      await radio.writeResource(resourceBase + pos, part);
      if (!bytesEqual(await radio.readPhysical(resourceBase + pos, part.length), part))
        throw Error('字库块读回不一致');
    }
    report('写入并核验字库差异扇区 ' + (index + 1) + ' / ' + dirty.length,
      0.5 + 0.49 * (index + 1) / dirty.length);
  }
  await radio.writeResource(resourceBase + 12, pack.slice(12, 16));
  if (!bytesEqual(await radio.readPhysical(resourceBase, 16), pack.subarray(0, 16))) throw Error('字库提交未通过读回');
  report('字库和拼音资源已读回一致', 1);
  return true;
}

let gb2312;
export function encodeText(text, max) {
  if (!gb2312) {
    gb2312 = new Map();
    const decoder = new TextDecoder('gbk');
    for (let hi = 0xb0; hi <= 0xf7; hi++) {
      for (let lo = 0xa1; lo <= 0xfe; lo++) {
        if (hi === 0xd7 && lo > 0xf9) continue;
        const pair = Uint8Array.of(hi, lo);
        const char = decoder.decode(pair);
        if (char !== '\ufffd') gb2312.set(char, pair);
      }
    }
  }
  const result = new Uint8Array(max);
  let size = 0;
  for (const char of text) {
    const byte = char.charCodeAt(0);
    const part = byte >= 32 && byte <= 126 ? [byte] : gb2312.get(char);
    if (!part) throw Error('设备字库不含字符「' + char + '」');
    if (size + part.length > max) throw Error('文字太长，每行最多 ' + max + ' 字节');
    result.set(part, size);
    size += part.length;
  }
  return result;
}

// Centre the complete source on the native 128 × 64 bitmap. A positive
// correction above 100% still fits both edges of the LCD.
// The 48-dot reference measured ~451 × 658 in the K10 Pro panel photograph.
export const logoPixelWidthOverHeight = 0.685;

export function logoRect(width, height, percent) {
  if (!(width > 0 && height > 0 && percent >= 50 && percent <= 150))
    throw Error('图片尺寸或高度补偿无效');
  const vertical = logoPixelWidthOverHeight * percent / 100;
  const scale = Math.min(128 / width, 64 / (height * vertical));
  const w = Math.max(1, Math.round(width * scale));
  const h = Math.max(1, Math.round(height * scale * vertical));
  return [Math.floor((128 - w) / 2), Math.floor((64 - h) / 2), w, h];
}

const bayer4 = [0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5];

export function bootPicture(image, photo = false) {
  const result = new Uint8Array(1024);
  for (let y = 0; y < 64; y++) for (let x = 0; x < 128; x++) {
    const i = (y * 128 + x) * 4;
    const light = (image.data[i] * 54 + image.data[i+1] * 183 + image.data[i+2] * 19) / 256;
    const threshold = photo ? 8 + 16 * bayer4[(y & 3) * 4 + (x & 3)] : 128;
    if (image.data[i + 3] > 127 && light < threshold)
      result[(y >>> 3) * 128 + x] |= 1 << (y & 7);
  }
  return result;
}

// Move the rendered ink as a unit. This preserves every set pixel and keeps
// uneven white or transparent margins in an imported file from shifting a logo.
export function centerInk(bitmap) {
  let left = 128, right = -1, top = 64, bottom = -1;
  for (let y = 0; y < 64; y++) for (let x = 0; x < 128; x++) {
    if (!(bitmap[(y >>> 3) * 128 + x] & (1 << (y & 7)))) continue;
    left = Math.min(x, left); right = Math.max(x, right);
    top = Math.min(y, top); bottom = Math.max(y, bottom);
  }
  if (right < 0) return bitmap;
  const dx = Math.floor((127 - left - right) / 2);
  const dy = Math.floor((63 - top - bottom) / 2);
  const result = new Uint8Array(1024);
  for (let y = top; y <= bottom; y++) for (let x = left; x <= right; x++)
    if (bitmap[(y >>> 3) * 128 + x] & (1 << (y & 7)))
      result[((y + dy) >>> 3) * 128 + x + dx] |= 1 << ((y + dy) & 7);
  return result;
}

export async function writeStartup(radio, lines, image) {
  if (Boolean(lines) === Boolean(image)) throw Error('请选择文字或图片');
  if (image && image.length !== 1024) throw Error('图片必须为 128 × 64 点阵');
  if (lines) {
    const text = new Uint8Array(32);
    text.set(encodeText(lines[0], 16), 0);
    text.set(encodeText(lines[1], 16), 16);
    await radio.logicalWrite(0xa0c8, text);
  }
  if (image) {
    const address = 0xc000;
    const header = new Uint8Array(8);
    header.set(new TextEncoder().encode('OLG1'));
    view(header).setUint32(4, crc32(image), true);
    await radio.logicalWrite(address, new Uint8Array(8));
    for (let i = 0; i < image.length; i += 128)
      await radio.logicalWrite(address + 8 + i, image.slice(i, i + 128));
    // Old firmware can display the bitmap as-is. New firmware recognises the
    // CRC-bound trailer and skips its fallback for older, uncorrected logos.
    const fitted = header.slice();
    fitted.set(new TextEncoder().encode('OFT2'));
    await radio.logicalWrite(address + 8 + image.length, fitted);
    await radio.logicalWrite(address, header);
    // A later write can erase and reprogram the sector. Check all pages once
    // the header is committed, through the physical address used during boot.
    const base = 0xd1000;
    if (!bytesEqual(await radio.readPhysical(base, 8), header)) throw Error('机内图片头校验失败');
    for (let i = 0; i < image.length; i += 128)
      if (!bytesEqual(await radio.readPhysical(base + 8 + i, 128), image.subarray(i, i + 128)))
        throw Error('机内图片第 ' + (1 + i / 128) + ' 页与预览不同，请重新写入');
  }
  const record = await radio.logicalRead(0xa0a8, 8);
  record[7] = image ? 5 : 2;
  await radio.logicalWrite(0xa0a8, record);
}

export function attachAssets(app, assets) {
  const old = view(app);
  if (app.length < 66 || old.getUint32(0, true) !== 0x31504146 || assets.length > 3840)
    throw Error('Olafi App 框架无效');
  const codeEnd = old.getUint32(8, true) + 64;
  if (codeEnd > app.length || codeEnd + assets.length > eightKiB)
    throw Error('App 文件长度错误');
  const result = new Uint8Array(codeEnd + assets.length);
  result.set(app.subarray(0, codeEnd));
  result.set(assets, codeEnd);
  view(result).setUint16(60, assets.length, true);
  view(result).setUint16(62, crc32(assets) & 65535, true);
  return result;
}

export function makePass(name, start, step, points) {
  if (!/^[\x20-\x7e]{1,11}$/.test(name) || !Number.isInteger(start) || start < 946684800 ||
      start > 0xffffffff || !Number.isInteger(step) || step <= 0 || step > 60 ||
      points.length < 1 || points.length > 477)
    throw Error('过境名、UTC、采样间隔或数据点数无效');
  const result = new Uint8Array(24 + points.length * 8);
  const fields = view(result);
  result.set(new TextEncoder().encode('OLP1'));
  fields.setUint32(4, start, true);
  fields.setUint16(8, points.length, true);
  fields.setUint16(10, step, true);
  result.set(new TextEncoder().encode(name), 12);
  points.forEach(([tx, rx], i) => {
    if (!Number.isInteger(rx) || rx < 1800000 || rx > 130000000 ||
        !Number.isInteger(tx) || tx < 0 || tx > 130000000)
      throw Error('第 ' + (i + 1) + ' 组频率超出范围');
    fields.setUint32(24 + 8 * i, tx, true);
    fields.setUint32(28 + 8 * i, rx, true);
  });
  return result;
}

export function readLosehuPass(raw) {
  const fields = view(raw);
  if (raw.length < 0x1e208) throw Error('需要完整的 扩容版 EEPROM 数据');
  const name = textDecoder.decode(raw.subarray(0x2ba0, 0x2baa)).split('\0')[0].trim();
  const duration = fields.getUint16(0x2bb6, true);
  const start = 946684800 + fields.getUint32(0x2bbc, true);
  const count = Math.ceil(duration / 2);
  if (count < 1 || count > 477 || 0x1e200 + 8 * count > raw.length)
    throw Error('过境长度超出当前 App 的采样容量');
  const points = Array.from({length: count}, (_, i) => [
    fields.getUint32(0x1e200 + 8 * i, true),
    fields.getUint32(0x1e204 + 8 * i, true)
  ]);
  return makePass(name, start, 2, points);
}

export function makeContacts(text) {
  const rows = text.trim().split(/\r?\n/).filter(Boolean);
  if (rows.length > 21) throw Error('最多 21 个联系人');
  const result = new Uint8Array(rows.length * 16);
  const seen = new Set();
  rows.forEach((row, i) => {
    const match = /^([0-9a-f]{4}),\s*(.+)$/i.exec(row);
    if (!match) throw Error('第 ' + (i + 1) + ' 行应为四位十六进制 ID,姓名');
    const id = Number.parseInt(match[1], 16);
    if (seen.has(id)) throw Error('联系人 ID 重复');
    seen.add(id);
    view(result).setUint16(i * 16, id);
    result.set(encodeText(match[2], 14), i * 16 + 2);
  });
  return result;
}
