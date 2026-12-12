/* Decode NORAD's fixed columns. Only orbital elements are transferred. The
 * handheld evaluates SGP4, the observer geometry and the Doppler shift. */
const recordSize = 60;
function checkLine(line, number) {
  if (line.length !== 69 || !line.startsWith(number + ' ') || !/\d/.test(line[68]))
    throw Error('TLE 每行须为 69 列并含校验位');
  let sum = 0;
  for (const ch of line.slice(0, 68)) sum += ch === '-' ? 1 : /\d/.test(ch) ? Number(ch) : 0;
  if (sum % 10 !== Number(line[68])) throw Error('TLE 行校验失败');
}
function field(str, min, max) {
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(str.trim())) throw Error('TLE 数字字段无效');
  const n = Number(str);
  if (!Number.isFinite(n) || n < min || n > max) throw Error('轨道参数超出近地 SGP4 范围');
  return n;
}
function frequency(str) {
  const f = Math.round(field(str,18,1300)*100000);
  if (f>=63000000 && f<84000000) throw Error('接收机不支持此频段');
  return f;
}

export function makeCatalogue(text, site = {}, channels = '') {
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).map(x => x.trimEnd()).filter(Boolean);
  const sats = [], ids = new Set();
  for (let i = 0; i < lines.length;) {
    const name = lines[i].startsWith('1 ') ? '' : lines[i++].replace(/^0 /, '').trim();
    const a = lines[i++] || '', b = lines[i++] || '';
    checkLine(a, '1'); checkLine(b, '2');
    const id = a.slice(2, 7);
    if (id !== b.slice(2, 7) || ids.has(id)) throw Error('TLE 编号不同或卫星重复');
    ids.add(id);
    const year2 = field(a.slice(18,20), 0, 99);
    const year = year2 + (year2 < 57 ? 2000 : 1900);
    const days = (Date.UTC(year+1,0,1)-Date.UTC(year,0,1))/86400000;
    const day = field(a.slice(20,32), 1, days+1);
    if (day >= days+1) throw Error('TLE 历元日期无效');
    const epoch = Date.UTC(year,0,1)/1000 + (day-1)*86400;
    if (epoch < 0 || epoch > 0xffffffff) throw Error('TLE 历元超出手台 RTC 范围');
    const drag = /^([ +-])(\d{5})([+-]\d)$/.exec(a.slice(53,61));
    if (!drag || !/^\d{7}$/.test(b.slice(26,33))) throw Error('TLE BSTAR 或偏心率字段无效');
    const e = Number('0.'+b.slice(26,33));
    const elem = [Number((drag[1]==='-'?'-':'')+'0.'+drag[2]+'e'+drag[3]),
      field(b.slice(8,16),0,180),field(b.slice(17,25),0,360),Math.max(e,1e-7),
      field(b.slice(34,42),0,360),field(b.slice(43,51),0,360),field(b.slice(52,63),6.4,18)];
    if (elem[1] > 179.9) throw Error('近 180° 的逆行轨道超出此解算器的范围');
    const d = epoch/86400 - 10957.5, t = d/36525;
    const degrees = 280.46061837 + 360.98564736629*d + .000387933*t*t - t*t*t/38710000;
    sats.push({id, name: (name||id).replace(/[^\x20-\x7e]/g,'?').slice(0,19), epoch, elem,
      gmst: (((degrees%360)+360)%360)*Math.PI/180});
  }
  if (sats.length < 1 || sats.length > 45) throw Error('请选择 1 至 45 颗近地卫星');
  const pairs = new Map();
  for (const row of channels.trim().split(/\r?\n/).filter(Boolean)) {
    const cols=row.split(',').map(s=>s.trim());
    const [id,rx,tx,tone='0']=cols;
    if (cols.length<3 || cols.length>4 || !ids.has(id) || pairs.has(id))
      throw Error('频率表需要唯一且与 TLE 对应的卫星编号、下行 MHz、上行 MHz，可选发射亚音 Hz');
    const down=frequency(rx), up=tx && tx!=='0' ? frequency(tx) : 0;
    const txTone=Math.round(field(tone,0,254.1)*10);
    pairs.set(id,{down,up,txTone});
  }
  const end=20+recordSize*sats.length;
  const out = new Uint8Array(end+(pairs.size?12*sats.length:0)), v = new DataView(out.buffer);
  out.set(new TextEncoder().encode('TLE2')); v.setUint32(4,sats.length,true);
  const hasLat = site.lat != null && site.lat !== '', hasLon = site.lon != null && site.lon !== '';
  if (hasLat !== hasLon) throw Error('固定站点需要同时填写经纬度');
  v.setInt32(8,hasLat?Math.round(field(String(site.lat),-90,90)*360000):0x7fffffff,true);
  v.setInt32(12,hasLon?Math.round(field(String(site.lon),-180,180)*360000):0x7fffffff,true);
  v.setInt32(16,Math.round(field(String(site.height||0),-500,10000)),true);
  sats.forEach(({id,name,epoch,elem,gmst},i) => {
    const o=20+i*recordSize;
    out.set(new TextEncoder().encode(name),o); v.setUint32(o+20,Math.floor(epoch),true);
    [...elem,epoch%1,gmst].forEach((n,j)=>v.setFloat32(o+24+4*j,n,true));
    if (pairs.has(id)) {
      const {down,up,txTone}=pairs.get(id), pos=end+12*i;
      v.setUint32(pos,down,true); v.setUint32(pos+4,up,true); v.setUint16(pos+8,txTone,true);
    }
  });
  return out;
}

// The doppler branch stores 45 independent 160-byte TLE records. The main
// branch's precomputed pass image occupies the same area with another layout.
export function readLosehuCatalogue(bytes, site) {
  if (bytes.length < 0x1e200+45*160) return null;
  const ascii=new TextDecoder(), view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  const lines=[], channels=[];
  for (let i=0;i<45;++i) {
    const off=0x1e200+i*160;
    const a=ascii.decode(bytes.subarray(off+9,off+78)), b=ascii.decode(bytes.subarray(off+78,off+147));
    if (!a.startsWith('1 ') || !b.startsWith('2 ')) continue;
    const id=a.slice(2,7);
    const name=ascii.decode(bytes.subarray(off,off+9)).split(/[\0\ufffd]/)[0].trim();
    lines.push(name||id,a,b);
    const rx=view.getUint32(off+155,true), tx=view.getUint32(off+151,true);
    const tone=view.getUint16(off+147,true);
    if (rx) channels.push([id,rx/100000,tx/100000,tone/10].join(','));
  }
  return lines.length ? makeCatalogue(lines.join('\n'),site,channels.join('\n')) : null;
}
