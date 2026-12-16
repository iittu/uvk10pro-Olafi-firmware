/* SPDX-License-Identifier: Apache-2.0 */
'use strict';
const $=id=>document.getElementById(id);
const fmt=t=>t ? new Date(t*1000).toLocaleString('zh-CN',{hour12:false}) : '时间未知';
const coord=p=>(p.approx?'约 ':'')+p.lat.toFixed(6)+', '+p.lon.toFixed(6);
function say(id,text,err=false) {
  $(id).textContent=text;
  $(id).classList.toggle('error',err);
}
function save(file,type,data) {
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([data],{type}));
  link.download=file; link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
function table(id,headers,rows,empty) {
  const container=$(id);
  container.replaceChildren();
  if(!rows.length) {
    if(empty) {
      const p=document.createElement('p');
      p.className='empty'; p.textContent=empty; container.append(p);
    }
    return;
  }
  const t=document.createElement('table');
  const row=(area,values,name)=>{
    const tr=area.insertRow();
    for(const v of values) {
      const cell=document.createElement(name);
      cell.textContent=v;
      tr.append(cell);
    }
  };
  row(t.createTHead(),headers,'th');
  const body=t.createTBody();
  for(const item of rows) row(body,item,'td');
  container.append(t);
}
function plot(id) {
  const canvas=$(id),ctx=canvas.getContext('2d'),dpr=Math.min(devicePixelRatio,3);
  const w=canvas.clientWidth,h=canvas.clientHeight;
  canvas.width=w*dpr;canvas.height=h*dpr;
  ctx.scale(dpr,dpr);
  ctx.lineWidth=1;ctx.strokeStyle='#38394f';ctx.font='12px monospace';
  ctx.beginPath();
  for(let i=-8;i<=8;i++) {
    ctx.moveTo(w/2+i*36,0);ctx.lineTo(w/2+i*36,h);
    ctx.moveTo(0,h/2+i*36);ctx.lineTo(w,h/2+i*36);
  }
  ctx.stroke();
  return {ctx,w,h};
}
let historyRows=[],liveRows=[],stations=[],device,activeReader,samples;
function positions() {
  const {ctx,w,h}=plot('sky');
  ctx.save();ctx.translate(w/2,h/2);
  for(const r of [36,72]) {
    ctx.beginPath();ctx.arc(0,0,r,0,2*Math.PI);ctx.stroke();
  }
  ctx.fillStyle='#abaac5';ctx.fillText('N',-3,13-h/2);
  if(stations.length) {
    const center=stations[0].position;
    const points=stations.map(({position:p,call})=>({
      x:((p.lon-center.lon+540)%360-180)*111.32*Math.cos(center.lat*Math.PI/180),
      y:(center.lat-p.lat)*111.32,call}));
    const step=Math.max(.01,...points.map(p=>Math.max(Math.abs(p.x)/Math.max(w/2-25,1),Math.abs(p.y)/(h/2-26))));
    points.reverse().forEach((p,i)=>{
      const x=p.x/step,y=p.y/step;
      ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);
      ctx.fillStyle=i===points.length-1?'#baff68':'#65ecd5';
      ctx.fill();
      if(points.length-i<=8) ctx.fillText(p.call,Math.min(w/2-ctx.measureText(p.call).width-3,x+7),y-7);
    });
    say('scale','中心 '+stations[0].call+' · 每格约 '+(36*step).toLocaleString('zh-CN',{maximumFractionDigits:2})+' km');
  } else say('scale','等待接收位置');
  ctx.restore();
}
function render() {
  const rows=[...liveRows,...historyRows],seen=new Map();
  for(const p of rows) if(!p.tx && p.position && !seen.has(p.call)) seen.set(p.call,p);
  stations=[...seen.values()];
  $('export').disabled=!stations.length;
  say('count',rows.length+' 条');
  say('stations',stations.length+' 个呼号');
  positions();
  table('points',['呼号','纬度, 经度','最近收到'],stations.map(p=>[p.call,coord(p.position),fmt(p.utc)]));
  table('messages',['呼号','来源','时间','内容'],rows.map(p=>[p.call,p.live?'蓝牙':p.tx?'已发':p.receipt?'回执':p.to?'消息':'收包',
    fmt(p.utc),p.info+(p.clipped?' …':'')]),'连接蓝牙或导入历史后，收发记录会出现在这里。');
}
$('clear').onclick=()=>{liveRows=[];historyRows=[];say('importStatus','');render();};
$('export').onclick=()=>save('Olafi-APRS.kml','application/vnd.google-earth.kml+xml',OlafiField.kml(stations));
$('connect').onclick=async()=>{
  if(device?.gatt?.connected) {device.gatt.disconnect();return;}
  $('connect').disabled=true;
  try {
    if(!navigator.bluetooth) throw Error('当前浏览器不支持网页蓝牙。可使用支持 Web Bluetooth 的 Chrome 或导入备份。');
    const peer=await navigator.bluetooth.requestDevice({acceptAllDevices:true,optionalServices:[0xff12]});
    device=peer;
    const stream=OlafiField.bleStream(p=>{liveRows.unshift(p);liveRows.length=Math.min(liveRows.length,256);render();});
    peer.addEventListener('gattserverdisconnected',()=>{
      if(device===peer) {device=null;say('ble','蓝牙已断开');$('connect').textContent='连接蓝牙';}
    },{once:true});
    const server=await peer.gatt.connect();
    const service=await server.getPrimaryService(0xff12);
    const rx=await service.getCharacteristic(0xfff3);
    rx.addEventListener('characteristicvaluechanged',e=>{
      const v=e.target.value;
      if(peer===device) stream(new Uint8Array(v.buffer,v.byteOffset,v.byteLength));
    });
    await rx.startNotifications();
    $('connect').textContent='断开蓝牙';
    say('ble','已连接 '+(peer.name||'UV-K10 Pro')+'，只接收通知。保留最近 256 条蓝牙记录。');
  } catch(e) {
    const peer=device;device=null;peer?.gatt?.disconnect();
    $('connect').textContent='连接蓝牙';say('ble',e.message,true);
  } finally { $('connect').disabled=false; }
};
function input(id,status,fn,max=4194304) {
  $(id).onchange=async()=>{
    const file=$(id).files[0];$(id).value='';
    if(!file) return;
    try {
      if(file.size>max) throw Error('文件过大，请选择指定格式');
      await fn(new Uint8Array(await file.arrayBuffer()),file.name);
    } catch(e) { say(status,e.message,true); }
  };
}
input('backup','importStatus',b=>{
  const {errors,records}=OlafiField.readLog(b);
  historyRows=records;
  say('importStatus','读取 '+records.length+' 条历史'+(errors?'，已跳过 '+errors+' 个无法验证的存储页':''),!!errors);
  render();
});
let channels=[];
input('air','airStatus',b=>{
  channels=[];$('csv').disabled=true;$('channels').replaceChildren();
  channels=OlafiField.airCopy(b);
  say('airStatus','帧组完整，读取 '+channels.length+' 个信道');
  table('channels',['信道','接收频率 / MHz','频段'],channels.map(c=>[c.channel,(c.hz/1e6).toFixed(5),c.band]));
  $('csv').disabled=!channels.length;
});
$('csv').onclick=()=>save('Olafi-channels.csv','text/csv','channel,rx_hz,band\r\n'+channels.map(c=>[c.channel,c.hz,c.band].join(',')).join('\r\n'));

function wave() {
  const {ctx,w,h}=plot('wave');
  if(!samples) return;
  let peak=1;
  for(const x of samples) peak=Math.max(peak,Math.abs(x));
  ctx.strokeStyle='#65ecd5';ctx.beginPath();
  for(let i=0;i<w;i++) {
    let lo=0,hi=0;
    for(let k=Math.floor(i*samples.length/w);k<(i+1)*samples.length/w;k++) {
      lo=Math.min(lo,samples[k]);hi=Math.max(hi,samples[k]);
    }
    ctx.moveTo(i,h/2-h*.42*hi/peak);ctx.lineTo(i,h/2-h*.42*lo/peak);
  }
  ctx.stroke();
}
let gapCount=0;
function decode() {
  $('results').replaceChildren();
  try {
    const found=decodeFT8(samples,Number($('center').value));
    say('ftStatus','通过校验 '+found.length+' 条'+(gapCount?' · 采样缺口 '+(gapCount*100/samples.length).toFixed(2)+'%':''));
    table('results',['音频 / Hz','起点 / 秒','消息'],found.map(m=>[m.hz.toFixed(3),m.offset.toFixed(2),m.text]),'没有可验证的消息。可调整音频中心后重新解码。');
  } catch(e) { say('ftStatus',e.message,true); }
}
function received(buffer,gaps=0) {
  samples=buffer;gapCount=gaps;
  $('again').disabled=false;
  say('duration',(samples.length/8000).toFixed(2)+' s · 8 kHz');
  wave();decode();
}
$('again').onclick=decode;
input('audio','ftStatus',async(b,name)=>{
  if(/\.wav$/i.test(name)) {
    if(String.fromCharCode(...b.slice(0,4))!=='RIFF'||String.fromCharCode(...b.slice(8,12))!=='WAVE') throw Error('WAV 文件头无效');
    const ctx=new OfflineAudioContext(1,1,8000);
    const sound=await ctx.decodeAudioData(b.buffer);
    received(Float32Array.from(sound.getChannelData(0),x=>x*32768));
  } else {
    if(b.length%2) throw Error('PCM 必须为 16 位小端采样');
    received(new Int16Array(b.buffer));
  }
},16000000);
$('usb').onclick=async()=>{
  if(activeReader) {await activeReader.cancel();return;}
  $('usb').disabled=true;
  let port,timer;
  try {
    if(!navigator.serial) throw Error('请使用桌面版 Chrome 或 Edge，或直接导入录音');
    port=await navigator.serial.requestPort({filters:[{usbVendorId:0x36b7,usbProductId:65535}]});
    await port.open({baudRate:38400,bufferSize:16384});
    await port.setSignals({dataTerminalReady:true});
    const read=OlafiField.usbCapture();
    activeReader=port.readable.getReader();
    $('usb').disabled=false;$('usb').textContent='停止采音';
    $('audio').disabled=true;$('again').disabled=true;
    say('ftStatus','已连接，请在 FT8 Link 上按 MENU 开始采音');
    timer=setTimeout(()=>activeReader?.cancel(),60000);
    for(;;) {
      const {done,value}=await activeReader.read();
      if(done) throw Error('采音已停止或超时');
      const state=read(value);
      say('ftStatus','采音中 '+Math.round(state.progress*100)+'%');
      if(state.samples) {received(state.samples,state.gaps);break;}
    }
  } catch(e) {say('ftStatus',e.message,true);}
  finally {
    clearTimeout(timer);
    activeReader?.releaseLock();activeReader=null;
    if(port?.readable) await port.close().catch(()=>{});
    $('usb').disabled=false;$('usb').textContent='连接 USB 采音';
    $('audio').disabled=false;$('again').disabled=!samples;
  }
};
function switchView() {
  const name=['ft8','aircopy'].includes(location.hash.slice(1))?location.hash.slice(1):'aprs';
  for(const a of document.querySelectorAll('nav a')) {
    const id=a.hash.slice(1);
    $(id).hidden=id!==name;
    if(id===name) a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  }
  if(name==='aprs') positions();
  if(name==='ft8') wave();
}
if(location.protocol==='file:') {
  document.querySelector('.install').href='https://iittu.github.io/uvk10pro-Olafi-firmware/?apps=field#apps';
  document.querySelector('.brand').href='https://iittu.github.io/uvk10pro-Olafi-firmware/';
}
window.addEventListener('hashchange',switchView);
window.addEventListener('resize',switchView);
window.addEventListener('pagehide',()=>{device?.gatt?.disconnect();activeReader?.cancel().catch(()=>{});});
render();switchView();
