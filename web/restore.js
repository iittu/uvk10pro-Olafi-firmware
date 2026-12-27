// Only fixed, named Olafi fields can be restored. Files never supply write addresses.
import {sha, CAL, SECTOR} from './backup.js?studio=9';
import {bytesEqual} from './olafi.js?studio=4';
import {releaseForRadio} from './releases.js?studio=4';

const encoder = new TextEncoder();
const base = 0x102000;
const span = 33 * SECTOR;
const regions = [[0,0x8870], [0x9000,224], [0xa000,424], [0xc000,1040]];
// [label, logical offset, length, optional bit mask]. Keep secrets, lock codes,
// calibration, the stock-import marker, version and reserved bytes out of exports.
export const fields = [
  ['信道参数',0,16384], ['信道名称',0x4000,16384], ['信道属性与列表归属',0x8000,2048],
  ['VFO 属性',0x8800,14], ['扫描列表名称',0x880e,96], ['VFO 频率与参数',0x9000,224],
  ['A/B 上次选台',0xa010,16], ['跨段收发',0xa00a,1], ['双守',0xa00c,1], ['主通道选择',0xa0c3,1],
  ['静噪',0xa001,1], ['发射限时',0xa002,1], ['气象自动扫描',0xa003,1],
  ['声控开关',0xa005,1], ['声控灵敏度',0xa006,1], ['麦克风灵敏度',0xa007,1],
  ['信道显示方式',0xa009,1], ['省电',0xa00b,1], ['背光时间',0xa00d,1],
  ['尾音消除',0xa00e,1,1], ['提示音',0xa0a8,1,1], ['菜单键长按',0xa0a8,1,254],
  ['侧键 1 短按',0xa0a9,1], ['侧键 1 长按',0xa0aa,1], ['侧键 2 短按',0xa0ab,1],
  ['侧键 2 长按',0xa0ac,1], ['侧键 3 短按',0xa158,1], ['侧键 3 长按',0xa159,1],
  ['扫描恢复',0xa0ad,1], ['自动锁键',0xa0ae,1], ['开机显示方式',0xa0af,1],
  ['开机文字第一行',0xa0c8,16], ['开机文字第二行',0xa0d8,16], ['开机图片',0xc000,1040],
  ['结束音',0xa0c1,1], ['中继尾音',0xa0c2,1], ['扫描列表开关与编号',0xa130,1],
  ['优先信道 1',0xa131,2], ['优先信道 2',0xa133,2], ['呼叫信道',0xa135,2],
  ['混合扫描列表',0xa170,7], ['实时 DTMF 显示',0xa157,1,2], ['电池显示',0xa157,1,12],
  ['麦克风电平条',0xa157,1,16], ['收发背光',0xa157,1,192], ['蓝牙',0xa15a,1,128],
  ['背光颜色',0xa15a,1,112], ['语言',0xa15a,1,8], ['键盘模式',0xa15b,1],
  ['自动关机',0xa15c,1,254], ['GPS',0xa15d,1,32], ['对比度',0xa15d,1,15],
  ['DTMF 侧音',0xa0e8,1], ['DTMF 预载时间',0xa0ed,1], ['DTMF 首码时长',0xa0ee,1],
  ['DTMF 井号时长',0xa0ef,1], ['DTMF 码时长',0xa0f0,1], ['DTMF 码间隔',0xa0f1,1],
  ['DTMF 上线码',0xa110,16], ['DTMF 下线码',0xa120,16], ['收发计时',0xa15c,1,1],
  ['屏幕反色',0xa15d,1,16], ['限时提示',0xa15e,1,240], ['结束提示',0xa15e,1,15],
  ['PTT 模式',0xa15f,1,1], ['扫描速度',0xa15f,1,2], ['锁键范围',0xa15a,1,7],
  ['默认功率',0xa15f,1,240], ['MDC 本机 ID',0xa178,2], ['APRS 信标与定位配置',0xa180,36],
];
const resource = ['原字库资源区 · 132 KiB',0,span];
const calibration = ['原厂校准 · 仅比对',0,SECTOR];
const legacy = {schema:'Olafi-K10-Pro/1', fields, regions};
const station = {
  schema:'Olafi-K10-Pro/2',
  fields:[...fields, ['APRS 路径、SSID、符号、设备与备注',0xa1a4,104]],
  regions:regions.map(([start,n]) => [start, start===0xa000 ? 528 : n])
};
const lighting = {
  schema:'Olafi-K10-Pro/3',
  fields:[...station.fields, ['背光亮度、暗光与收发灯',0xa210,8]],
  regions:regions.map(([start,n]) => [start, start===0xa000 ? 536 : n])
};
// These two archived manifests predate configSchema. Never infer EEPROM
// compatibility from a higher version number or a user-supplied JSON file.
const compatible = new Map([['Olafi v1.2.1',legacy], ['Olafi v1.2.2',legacy]]);
async function checkLayout(version, releases) {
  if (compatible.has(version)) return compatible.get(version);
  if (releases && typeof version === 'string' && /^Olafi v[0-9]+\.[0-9]+\.[0-9]+$/.test(version)) {
    const build = await releaseForRadio(version, releases);
    const layout = [legacy,station,lighting].find(item => item.schema===build.configSchema);
    if ('Olafi ' + build.version === version && layout) {
      compatible.set(version,layout); // Do not fetch again during writes or verification.
      return layout;
    }
  }
  throw Error('无法确认配置格式兼容，请检查手台版本和备份来源');
}

function check(ok, message) { if (!ok) throw Error(message); }
function extract(data, [,offset,n,mask=255]) {
  return data.slice(offset, offset+n).map(b => b & mask);
}
function merge(data, field, value) {
  const [,offset,n,mask=255] = field;
  for (let i=0; i<n; ++i) data[offset+i] = (data[offset+i] & ~mask) | (value[i] & mask);
}
function binary(data) { return btoa(String.fromCharCode(...data)); }

export async function encodeConfig(data, version) {
  const {schema,fields} = await checkLayout(version);
  const payload = {schema, version, created:new Date().toISOString(),
    values:fields.map(field => binary(extract(data, field)))};
  const body = encoder.encode(JSON.stringify(payload));
  return encoder.encode(JSON.stringify({payload, sha256:await sha(body)}));
}

export async function parseBackup(name, bytes, releases) {
  check(bytes.length <= 256*1024, '文件过大，请选 Studio 配置或资源备份');
  if (/\.bin$/i.test(name)) {
    if (bytes.length === SECTOR) return {kind:'cal', data:bytes, fields:[calibration]};
    const digest = await sha(bytes);
    check(bytes.length === span && new RegExp('^Olafi-0x102000–0x122fff-'+digest.slice(0,12)+'( \\(\\d+\\))?\\.bin$', 'i').test(name),
      '字库备份长度或摘要不符，请使用下载时的原文件名');
    return {kind:'resource',data:bytes,fields:[resource]};
  }
  const {payload, sha256} = JSON.parse(new TextDecoder().decode(bytes));
  check(Array.isArray(payload?.values) && await sha(encoder.encode(JSON.stringify(payload)))===sha256,
    '配置文件版本或 SHA-256 校验失败，请选择 Olafi 配置 JSON');
  const {schema,fields} = await checkLayout(payload.version, releases);
  check(payload.schema===schema && payload.values.length===fields.length, '配置文件与固件版本不匹配');
  const data = new Uint8Array(0x10000);
  fields.forEach((field,i) => {
    const decoded = Uint8Array.from(atob(payload.values[i]), c=>c.charCodeAt(0));
    check(decoded.length===field[2], '字段长度错误');
    merge(data,field,decoded);
  });
  return {kind:'config',data,fields};
}

export async function snapshot(radio, kind, progress, releases) {
  let ranges;
  if (kind==='config') ranges=(await checkLayout(radio.version, releases)).regions;
  else check(/^Olafi v1\./.test(radio.version), '当前设备不支持此项备份');
  ranges ??= [[0,kind==='cal'?SECTOR:span]];
  const result = new Uint8Array(kind==='config'?65536:ranges[0][1]);
  let done=0;
  const total=ranges.reduce((n,[,size])=>n+size,0);
  for (const [start,n] of ranges) {
    for (let i=0;i<n;i+=128) {
      const size=Math.min(128,n-i);
      const block=kind==='config' ? await radio.logicalRead(start+i,size)
        : await radio.readPhysical((kind==='cal'?CAL:base)+i,size);
      check(block.length===size, '读取不完整，已停止');
      result.set(block,start+i);
      done+=size;
      if (!(i%4096) || done===total) progress('读取手台数据',done/total);
    }
  }
  // Early local v1.2.1 builds predate the extended mapping. Locked reads return zeros.
  if (kind==='config') check(result[0xa17f]===0x51,
    '未读取到配置标记，请确认设备已解锁并使用兼容的正式版固件');
  return result;
}

function display([label,offset,n,mask=255], bytes) {
  const value = bytes[0] / (mask & -mask);
  if (label==='语言') return value ? '英文' : '中文';
  if (label==='GPS') return value ? '关' : '开';
  if (label==='键盘模式') return value===165 ? '功能优先' : '数字优先';
  if (label==='信道显示方式') return ['频率','信道号','名称','名称和频率'][value] ?? '默认';
  if (label==='MDC 本机 ID') return '0x'+(bytes[0]+bytes[1]*256).toString(16).toUpperCase().padStart(4,'0');
  if ((mask & (mask-1))===0) return value ? '开' : '关';
  return String(n===2 ? bytes[0]+bytes[1]*256 : value);
}

export function differences(source, current, first=1, last=1024) {
  check(Number.isInteger(first) && Number.isInteger(last) && first>=1 && first<=last && last<=1024,'信道范围应为 1 至 1024');
  return source.fields.flatMap((entry,index)=>{
    const field=entry.slice();
    if(source.kind==='config' && index<3) {
      const stride=entry[2]/1024;
      field[1]+=(first-1)*stride;
      field[2]=(last-first+1)*stride;
    }
    const from=extract(current,field), to=extract(source.data,field);
    const count=to.reduce((n,v,i)=>n+(v!==from[i]),0);
    const hint=to.length<=2 ? [from,to].map(a=>display(field,a)).join(' → ') : count+' 字节不同';
    return count ? [{index,field,hint}] : [];
  });
}

async function writeRegion(radio, before, target, progress) {
  // Invalidate the old font before modifying its payload. Commit sector 0 last.
  const dirty=[];
  for(let off=SECTOR;off<span;off+=SECTOR)
    if(!bytesEqual(before.subarray(off,off+SECTOR),target.subarray(off,off+SECTOR))) dirty.push(off);
  await radio.writeResource(base);
  check((await radio.readPhysical(base,16)).every(b=>b===255),'资源头擦除失败');
  dirty.push(0);
  for (const [i,off] of dirty.entries()) {
    if(off) await radio.writeResource(base+off);
    for(let j=off || 16;j<off+SECTOR;j+=128) {
      const chunk=target.subarray(j,Math.min(j+128,off+SECTOR));
      if(!chunk.every(b=>b===255)) await radio.writeResource(base+j,chunk);
      check(bytesEqual(await radio.readPhysical(base+j,chunk.length),chunk),'资源区写后校验失败，请保留备份并重新还原');
    }
    progress('还原字库资源区',(i+1)/dirty.length);
  }
  await radio.writeResource(base,target.slice(0,16));
}

export async function restore(radio, source, before, selected, first, last, progress) {
  check(source.kind==='config'||source.kind==='resource','原厂校准仅支持比对');
  const changes=differences(source,before,first,last).filter(c=>selected.includes(c.index));
  check(changes.length && changes.length===selected.length,'请重新预览差异并选择字段');
  const current=await snapshot(radio,source.kind,progress);
  check(bytesEqual(before,current),'机内数据已变化，未写入。请重新比对');
  const target=current.slice();
  for (const {field} of changes) merge(target,field,extract(source.data,field));
  if(source.kind==='resource') await writeRegion(radio,current,target,progress);
  else {
    const layout=await checkLayout(radio.version);
    check(changes.every(c=>c.index<layout.fields.length), '手台不支持所选的共享 APRS 配置或背光设置，请升级主固件或取消勾选该项');
    const blocks=[];
    for(const [start,n] of layout.regions)
      for(let off=start;off<start+n;off+=8)
        if(!bytesEqual(current.subarray(off,off+8),target.subarray(off,off+8))) blocks.push(off);
    // Publish a changed logo header after its bitmap. Each write is one EEPROM record.
    if(blocks.includes(0xc000)) blocks.push(blocks.splice(blocks.indexOf(0xc000),1)[0]);
    for(const [i,off] of blocks.entries()) {
      check(bytesEqual(await radio.logicalRead(off,8),current.slice(off,off+8)),'配置在写入中发生变化，已停止，请重新比对');
      await radio.logicalWrite(off,target.slice(off,off+8));
      progress('还原配置块 '+(i+1)+' / '+blocks.length,(i+1)/blocks.length);
    }
  }
  check(bytesEqual(await snapshot(radio,source.kind,progress),target),'最终读回不一致，请保留原备份并重新比对');
}
