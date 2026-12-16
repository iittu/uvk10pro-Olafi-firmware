/* SPDX-License-Identifier: Apache-2.0
 * Offline readers. No writer, serial access or external map service. */
(function(host) {
'use strict';
const word=(b,i)=>b[i]|b[i+1]<<8;
const uint=(b,i)=>(word(b,i)|word(b,i+2)<<16)>>>0;
const requireOK=(v,msg)=>{ if(!v) throw Error(msg); };
function crc(bytes,bits=16) {
  let c=-1;
  const poly=bits===16?0x8408:0xedb88320;
  if(bits===16) c=65535;
  for(const b of bytes) {
    c^=b;
    for(let j=0;j<8;j++) c=(c>>>1)^((c&1)?poly:0);
  }
  return bits===16 ? ~c&65535 : ~c>>>0;
}
function point(lat,lon,approx=false) {
  return Math.abs(lat)<=90 && Math.abs(lon)<=180 ? {lat,lon,approx} : null;
}
function position(dest,info) {
  if((info[0]==="'" || info.charCodeAt(0)===96) && info.length>=9 && dest.length===6) {
    let digits='',cell=1;
    for(let i=0;i<6;i++) {
      const c=dest[i];
      if(i>=2 && ('LZ'.includes(c) || (i===2 && c==='K'))) { cell*=10; digits+='0'; continue; }
      const n=c.charCodeAt(0)-(c>='P'?80:c>='A'&&i<3?65:48);
      if(cell>1 || n<0 || n>9 || (i===2 && n>5)) return null;
      digits+=n;
    }
    let [d,m,h]=[1,2,3].map(i=>info.charCodeAt(i)-28);
    if([d,m,h].some(v=>v<0||v>99)) return null;
    if(dest[4]>='P') d+=100;
    if(d>=180) d-=d<190?80:190;
    if(m>=60) m-=60;
    if(cell===10000) cell=6000;
    const mid=cell===1 ? 0 : cell/2;
    const lat=Number(digits.slice(0,2))+(Number(digits.slice(2))+mid)/6000;
    const lon=d+(Math.floor((m*100+h)/cell)*cell+mid)/6000;
    return point(dest[3]>='P'?lat:-lat,dest[5]>='P'?-lon:lon,cell>1);
  }
  if(!/^[!=/@]/.test(info)) return null;
  const str=info.slice('/@'.includes(info[0])?8:1);
  const m=/^(\d{2})(\d{2}\.\d\d)([NS]).(\d{3})(\d{2}\.\d\d)([EW])./.exec(str);
  if(m && +m[2]<60 && +m[5]<60)
    return point((+m[1]+m[2]/60)*(m[3]==='N'?1:-1),(+m[4]+m[5]/60)*(m[6]==='E'?1:-1));
  if(/^[A-Za-z/\\][!-{]{8}[!-~]/.test(str)) {
    const base91=s=>Array.from(s).reduce((n,c)=>n*91+c.charCodeAt(0)-33,0);
    return point(90-base91(str.slice(1,5))/380926,-180+base91(str.slice(5,9))/190463);
  }
  return null;
}
function parseAX(b) {
  if(b.length<17 || b[6]&1) return null;
  const calls=[];
  let i=0;
  do {
    if(i>=70 || i+10>b.length) return null;
    const name=b.slice(i,i+6);
    if(name.some(v=>v&1)) return null;
    const call=String.fromCharCode(...name.map(v=>v>>1)).trimEnd();
    if(!/^[A-Z0-9]{1,6}$/.test(call)) return null;
    const ssid=(b[i+6]>>1)&15;
    calls.push(call+(ssid?'-'+ssid:''));
    i+=7;
  } while(!(b[i-1]&1));
  if(b[i++]!==3 || b[i++]!==240) return null;
  const raw=String.fromCharCode(...b.slice(i));
  const info=raw.replace(/[^ -~]/g,'.');
  const msg=/^:(.{9}):(.+)$/.exec(info);
  const to=msg?.[1].trimEnd();
  const receipt=msg && /^(ack|rej)([a-zA-Z0-9]{1,5})$/.exec(msg[2]);
  return {call:calls[1],info,to,receipt:receipt?receipt[0]:null,position:position(calls[0].split('-')[0],raw)};
}
function bleStream(accept) {
  let rest=[];
  return bytes=>{
    rest.push(...bytes);
    while(rest.length>=4) {
      if(rest[0]!==171 || rest[1]!==205 || word(rest,2)!==136) {rest.shift();continue;}
      if(rest.length<144) return;
      const b=new Uint8Array(rest.slice(0,144));
      if(word(b,142)!==0xbadc || crc(b.subarray(4,140))!==word(b,140)) {rest.shift();continue;}
      rest.splice(0,144);
      if(word(b,4)!==0x2e1 || word(b,6)!==132 || word(b,8)>128) continue;
      const packet=parseAX(b.slice(12,12+word(b,8)));
      if(packet) accept({...packet,utc:Math.floor(Date.now()/1000),live:true,clipped:word(b,8)===128});
    }
  };
}
function readLog(b) {
  if([0x1ff000,0x200000,0x400000].includes(b.length)) b=b.subarray(0x160000,0x16f000);
  requireOK(b.length===61440,'请选择完整片外备份 pass1.bin、pass2.bin 或 60 KiB 日志');
  const lists=[[],[],[]];
  let errors=0;
  for(let slot=0;slot<240;slot++) {
    const p=b.subarray(slot*256,(slot+1)*256);
    if(p.every(v=>v===255)) continue;
    const seq=uint(p,4),ring=Math.floor(slot/80),n=p[12];
    if(uint(p,0)!==0x31474c4f || seq%80!==slot%80 || ring!==p[13] ||
       seq>=0xf0000000 || n<17 || n>236 || crc(p.subarray(0,252),32)!==uint(p,252)) {errors++;continue;}
    const packet=parseAX(p.slice(16,16+n));
    if(!packet) {errors++;continue;}
    lists[ring].push({...packet,seq,utc:uint(p,8),tx:ring===2,ring,clipped:!!p[14]});
  }
  return {errors,records:lists.flatMap(list=>list.sort((a,b)=>b.seq-a.seq).slice(0,64)).sort((a,b)=>b.utc-a.utc)};
}
function kml(stations) {
  const xml=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const marks=stations.map(p=>'<Placemark><name>'+xml(p.call)+'</name><description>'+
    xml((p.position.approx?'近似位置 · ':'')+(p.utc?new Date(p.utc*1000).toISOString():'时间未知'))+
    '</description><Point><coordinates>'+p.position.lon.toFixed(6)+','+p.position.lat.toFixed(6)+',0</coordinates></Point></Placemark>');
  return '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'+marks.join('')+'</Document></kml>';
}

// Chinese stock 8.01.49 FIFO captures. Enforce structural completeness before
// exposing any rows. Discard all settings, identities and non-channel data.
function airCopy(b) {
  requireOK(b.length>0 && b.length%72===0 && b.length<=2**21,'需要 72 字节一帧的原厂 FIFO 录制文件');
  const counts=[5,2,64,6,6,4,45,14,999];
  const mask=[0x14,0xe6,0x2e,0x91,0x0d,0x40,0x21,0x35,0xd5,0x40,0x13,0x03,0xe9,0x80,0x16,0x6c];
  const blocks=new Map(),rows=[];
  let total=0;
  for(let i=0;i<b.length;i+=72) {
    const f=b.subarray(i,i+72),n=i/72+1;
    const p=f.slice(2,70).map((x,j)=>x^mask[j%16]);
    requireOK(word(f,0)===0xabcd && word(f,70)===0xdcba && crc(p.slice(0,66))===word(p,66),'第 '+n+' 帧校验失败');
    const tag=word(p,0),group=tag>>12,slot=tag&4095;
    const old=blocks.get(tag);
    requireOK(!old || old.every((v,j)=>v===p[j]),'重复帧内容冲突');
    if(tag===0xf000) {
      requireOK(p.subarray(4,66).every(x=>x===255) && word(p,2)>0,'结束帧无效');
      total=word(p,2);
    } else requireOK(!total && group<9 && slot<counts[group],'分组或序号错误');
    if(old) continue;
    blocks.set(tag,p);
    if(group===8) {
      const hz=uint(p,2)*10;
      requireOK(hz>0 && hz<2000000000 && (p[65]&15)<7,'信道数据异常');
      rows.push({channel:slot+1,hz,band:(p[65]&15)+1});
    }
  }
  requireOK(total && total===blocks.size && total===147+rows.length,'帧组不完整，已拒绝导出');
  return rows.sort((a,b)=>a.channel-b.channel);
}

function usbCapture() {
  const a=new Uint8Array(648*375);
  let bytes=0,blocks=0,gaps=0;
  const samples=new Int16Array(120000);
  return fragment=>{
    requireOK(bytes+fragment.length<=a.length,'采音数据过长');
    a.set(fragment,bytes);bytes+=fragment.length;
    while((blocks+1)*648<=bytes) {
      const i=blocks*648;
      requireOK(uint(a,i)===0x3138464f && word(a,i+4)===blocks && word(a,i+6)<=320,
                'USB 数据不连续，请重新开始采音');
      gaps+=word(a,i+6);
      for(let j=0;j<320;j++) samples[blocks*320+j]=word(a,i+8+2*j);
      blocks++;
    }
    return {progress:blocks/375,gaps,samples:blocks===375?samples:null};
  };
}
host.OlafiField={parseAX,bleStream,readLog,kml,airCopy,usbCapture};
})(globalThis);
