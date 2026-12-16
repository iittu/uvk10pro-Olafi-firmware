/* FT8 parity matrix and protocol constants from kgoba/ft8_lib via
 * guanzi008/uv-k10pro-firmware v7. Decoder implemented for Olafi Studio.
MIT License

Copyright (c) 2018 Kārlis Goba

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
 */
(function (host) {
"use strict";
const checks=[
  [3, 30, 58, 90, 91, 95, 152],
  [4, 31, 59, 92, 114, 145],
  [5, 23, 60, 93, 121, 150],
  [6, 32, 61, 94, 95, 142],
  [7, 24, 62, 82, 92, 95, 147],
  [5, 31, 63, 96, 125, 137],
  [4, 33, 64, 77, 97, 106, 153],
  [8, 34, 65, 98, 138, 145],
  [9, 35, 66, 99, 106, 125],
  [10, 36, 66, 86, 100, 138, 157],
  [11, 37, 67, 101, 104, 154],
  [12, 38, 68, 102, 148, 161],
  [7, 39, 69, 81, 103, 113, 144],
  [13, 40, 70, 87, 101, 122, 155],
  [14, 41, 58, 105, 122, 158],
  [0, 32, 71, 105, 106, 156],
  [15, 42, 72, 107, 140, 159],
  [16, 36, 73, 80, 108, 130, 153],
  [10, 43, 74, 109, 120, 165],
  [44, 54, 63, 110, 129, 160, 172],
  [7, 45, 70, 111, 118, 165],
  [17, 35, 75, 88, 112, 113, 142],
  [18, 37, 76, 103, 115, 162],
  [19, 46, 69, 91, 137, 164],
  [1, 47, 73, 112, 127, 159],
  [20, 44, 77, 82, 116, 120, 150],
  [21, 46, 57, 117, 126, 163],
  [15, 38, 61, 111, 133, 157],
  [22, 42, 78, 119, 130, 144],
  [18, 34, 58, 72, 109, 124, 160],
  [19, 35, 62, 93, 135, 160],
  [13, 30, 78, 97, 131, 163],
  [2, 43, 79, 123, 126, 168],
  [18, 45, 80, 116, 134, 166],
  [6, 48, 57, 89, 99, 104, 167],
  [11, 49, 60, 117, 118, 143],
  [12, 50, 63, 113, 117, 156],
  [23, 51, 75, 128, 147, 148],
  [24, 52, 68, 89, 100, 129, 155],
  [19, 45, 64, 79, 119, 139, 169],
  [20, 53, 76, 99, 139, 170],
  [34, 81, 132, 141, 170, 173],
  [13, 29, 82, 112, 124, 169],
  [3, 28, 67, 119, 133, 172],
  [0, 3, 51, 56, 85, 135, 151],
  [25, 50, 55, 90, 121, 136, 167],
  [51, 83, 109, 114, 144, 167],
  [6, 49, 80, 98, 131, 172],
  [22, 54, 66, 94, 171, 173],
  [25, 40, 76, 108, 140, 147],
  [1, 26, 40, 60, 61, 114, 132],
  [26, 39, 55, 123, 124, 125],
  [17, 48, 54, 123, 140, 166],
  [5, 32, 84, 107, 115, 155],
  [27, 47, 69, 84, 104, 128, 157],
  [8, 53, 62, 130, 146, 154],
  [21, 52, 67, 108, 120, 173],
  [2, 12, 47, 77, 94, 122],
  [30, 68, 132, 149, 154, 168],
  [11, 42, 65, 88, 96, 134, 158],
  [4, 38, 74, 101, 135, 166],
  [1, 53, 85, 100, 134, 163],
  [14, 55, 86, 107, 118, 170],
  [9, 43, 81, 90, 110, 143, 148],
  [22, 33, 70, 93, 126, 152],
  [10, 48, 87, 91, 141, 156],
  [28, 33, 86, 96, 146, 161],
  [29, 49, 59, 85, 136, 141, 161],
  [9, 52, 65, 83, 111, 127, 164],
  [21, 56, 84, 92, 139, 158],
  [27, 31, 71, 102, 131, 165],
  [27, 28, 83, 87, 116, 142, 149],
  [0, 25, 44, 79, 127, 146],
  [16, 26, 88, 102, 115, 152],
  [50, 56, 97, 162, 164, 171],
  [20, 36, 72, 137, 151, 168],
  [15, 46, 75, 129, 136, 153],
  [2, 23, 29, 71, 103, 138],
  [8, 39, 89, 105, 133, 150],
  [14, 57, 59, 73, 110, 149, 162],
  [17, 41, 78, 143, 145, 151],
  [24, 37, 64, 98, 121, 159],
  [16, 41, 74, 128, 169, 171]
];
const costas=[3,1,4,0,6,5,2], gray=[0,1,3,2,5,6,4,7];
const letters='ABCDEFGHIJKLMNOPQRSTUVWXYZ', digits='0123456789';

function field(bits,i,n) {
  let v=0;
  for(let j=0;j<n;j++) v=v*2+bits[i+j];
  return v;
}
function call(n,portable,type) {
  if(n<3) return ['DE','QRZ','CQ'][n];
  if(n<=1002) return 'CQ '+String(n-3).padStart(3,'0');
  if(n<2063592) {
    if(n>532443) return '';
    n-=1003;
    let s='';
    for(let i=0;i<4;i++,n=Math.floor(n/27)) s=(' '+letters)[n%27]+s;
    return 'CQ '+s.trim();
  }
  n-=2063592;
  if(n<4194304) return '<#'+n+'>';
  n-=4194304;
  let result='';
  for(const chars of [' '+letters,' '+letters,' '+letters,digits,digits+letters,' '+digits+letters]) {
    result=chars[n%chars.length]+result;
    n=Math.floor(n/chars.length);
  }
  if(n) return '';
  result=result.trim().replace(/^3D0(?=[A-Z])/,'3DA0').replace(/^Q(?=[A-Z])/,'3X');
  return result+(portable?(type===1?'/R':'/P'):'');
}
function decodeMessage(b) {
  const type=field(b,74,3);
  if(!type && !field(b,71,3)) {
    let n=0n,s='';
    for(let j=0;j<71;j++) n=2n*n+BigInt(b[j]);
    for(let i=0;i<13;i++,n/=42n) s=(' '+digits+letters+'+-./?')[Number(n%42n)]+s;
    return s.trim();
  }
  if(type!==1 && type!==2) return '';
  const from=call(field(b,29,28),b[57],type),to=call(field(b,0,28),b[28],type);
  if(!from || !to) return '';
  let g=field(b,59,15), extra='';
  if(g<32400) extra=(b[58]?'R ':'')+letters[Math.floor(g/1800)]+letters[Math.floor(g/100)%18]+String(g%100).padStart(2,'0');
  else if(g<=32404) extra=['','','RRR','RR73','73'][g-32400];
  else {
    const report=g-32435;
    extra=(b[58]?'R':'')+(report<0?'-':'+')+String(Math.abs(report)).padStart(2,'0');
  }
  return [to,from,extra].join(' ').trim();
}
function crcOk(bits) {
  let c=0;
  for(let i=0;i<82;i++) {
    const feed=((c>>13)^(i<77?bits[i]:0))&1;
    c=((c<<1)&16383)^(feed?0x2757:0);
  }
  return c===field(bits,77,14);
}
// Layered normalized min-sum. Both the 83 parity equations and CRC must pass.
function ldpc(llr) {
  const messages=new Float32Array(522), b=new Uint8Array(174), q=new Float32Array(7);
  for(let iter=0;iter<25;iter++) {
    for(let i=0;i<174;i++) b[i]=llr[i]<0?1:0;
    if(checks.every(row=>!row.reduce((v,j)=>v^b[j],0))) return crcOk(b)?decodeMessage(b):'';
    let offset=0;
    for(const row of checks) {
      let least=Infinity,next=Infinity,index=-1,sign=1;
      for(let k=0;k<row.length;k++) {
        q[k]=llr[row[k]]-messages[offset+k];
        if(q[k]<0) sign=-sign;
        const x=Math.abs(q[k]);
        if(x<least) {next=least;least=x;index=k;}
        else if(x<next) next=x;
      }
      for(let k=0;k<row.length;k++) {
        const v=(q[k]<0?-sign:sign)*0.8*Math.min(k===index?next:least,40);
        messages[offset+k]=v;
        llr[row[k]]=q[k]+v;
      }
      offset+=row.length;
    }
  }
  return '';
}

// 8 kHz PCM. One 160 ms symbol, four time phases, two frequency phases.
// Search only the requested audio window. No audio or calls leave the browser.
function decodeFT8(samples,center=1250,width=300) {
  if(!Number.isFinite(center) || center<200 || center>3500 || width<50 || width>600 ||
     !Number.isFinite(width) || samples.length<100000 || samples.length>160000)
    throw Error('请选择 12.5 至 20 秒音频，中心频率 200–3500 Hz');
  const N=1280, step=320, bins=Math.round(width/3.125);
  const low=Math.round((center-width/2)/3.125);
  const rows=Math.floor((samples.length-N)/step)+1;
  const p=Array.from({length:rows},()=>new Float32Array(bins+15));
  for(let f=0;f<bins+15;f++) {
    const c=2*Math.cos(2*Math.PI*(low+f)/2560);
    for(let t=0;t<rows;t++) {
      let x=0,y=0;
      const start=t*step;
      for(let j=start;j<start+N;j++) {const v=c*x-y+samples[j];y=x;x=v;}
      p[t][f]=Math.log(1e-12+Math.max(0,x*x+y*y-c*x*y));
    }
  }
  const candidates=[];
  for(let t=-2;t<=rows-311;t++) for(let f=0;f<=bins;f++) {
    let score=0;
    for(let s=0;s<=72;s+=36) for(let k=0;k<7;k++) {
      const row=p[t+4*(s+k)];
      if(!row) continue;
      const index=f+2*costas[k];
      score+=row[index]-0.5*(row[index+(costas[k]? -2:2)]+row[index+(costas[k]<7?2:-2)]);
    }
    candidates.push({t,f,score});
  }
  const matches=new Map();
  for(const {t,f} of candidates.sort((a,b)=>b.score-a.score).slice(0,60)) {
    const llr=new Float32Array(174);
    let pos=0;
    for(let j=7;j<72;j++) {
      if(j>=36 && j<43) continue;
      const row=p[t+4*j];
      for(const mask of [4,2,1]) {
        let pos0=-Infinity,pos1=-Infinity;
        for(let k=0;k<8;k++) {
          const v=row[f+2*gray[k]];
          if(k&mask) pos1=Math.max(pos1,v); else pos0=Math.max(pos0,v);
        }
        llr[pos++]=pos0-pos1;
      }
    }
    const text=ldpc(llr);
    if(text && !matches.has(text)) matches.set(text,{text,hz:(f+low)*3.125,offset:t*0.04});
  }
  return [...matches.values()];
}
host.decodeFT8=decodeFT8;
if(typeof WorkerGlobalScope!=='undefined' && host instanceof WorkerGlobalScope) {
  host.onmessage=e=>{
    try { host.postMessage({messages:decodeFT8(e.data.samples,e.data.center)}); }
    catch(err) { host.postMessage({error:err.message}); }
  };
}
})(globalThis);
