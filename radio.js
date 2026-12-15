/* Olafi USB transport, adapted from the TonTo Studio USB implementation. Commands match the on-device K10 and F4 serial handlers. */
import {attachAssets, crc32} from "./olafi.js?studio=3";

export const bytes = (...parts) => Uint8Array.from(parts.flatMap(p => Array.from(p)));
const key=Uint8Array.from([22,108,20,230,46,145,13,64,33,53,213,64,19,3,233,128]);
const word=n=>[n&255,n>>>8&255], uint=n=>[...word(n),...word(n>>>16)];
const u16=(a,i)=>a[i]|a[i+1]<<8;
const u32=(a,i)=>(u16(a,i)|u16(a,i+2)<<16)>>>0;
const id=()=>crypto.getRandomValues(new Uint32Array(1))[0] || 1;
const text=a=>new TextDecoder().decode(a).split('\0')[0].trim();
// Releases through v0.2.2 used the legacy handshake. Keep existing radios upgradable.
export const supportsRuntime = name => /^Olafi v[0-9]+\.[0-9]+\.[0-9]+$/.test(name) || name === 'F4HWN v7.0.0';
const equal=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
function check(ok,msg){if(!ok)throw Error(msg);}
export function packet(cmd,data,dialect){
  const body=bytes(word(cmd),word(data.length),data,data.length%2?[0]:[]);
  const stock=dialect!=='runtime'; let crc=stock?65535:0;
  for(const b of body){
    crc^=stock?b:b<<8;
    for(let i=0;i<8;i++)crc=stock?(crc>>>1)^((crc&1)?0x8408:0):((crc<<1)^((crc&0x8000)?0x1021:0))&65535;
  }
  const payload=bytes(body,word(stock?crc^65535:crc));
  if(dialect!=='plain')payload.forEach((b,i)=>payload[i]=b^key[i%16]);
  return bytes([171,205],word(body.length),payload,[220,186]);
}
class FramingError extends Error {}
class ResponseTimeout extends Error {}
const readCommands=new Set([0x02bc,0x0514,0x0760,0x02c3,0x051b]);
// Check echoed addresses before accepting a resource ACK or data block.
// A retry can leave a duplicate in the next command's input stream.
function matchesReply(cmd,request,reply){
  switch(cmd){
    case 0x0760: return reply.length>=8 && reply[0]===request[0] && u32(reply,4)===u32(request,2);
    case 0x02c3: return reply.length===8+u16(request,4) && u32(reply,0)===u32(request,0) && u16(reply,4)===u16(request,4);
    case 0x02e2: return reply.length===4 && u32(reply,0)===u32(request,0);
    case 0x051b: return reply.length>=4 && u16(reply,0)===u16(request,0);
    default: return true;
  }
}
const hex=n=>'0x'+n.toString(16).padStart(4,'0');

class Link {
  constructor(port){this.port=port;this.buffer=new Uint8Array();this.reader=port.readable.getReader();this.writer=port.writable.getWriter();}
  async fill(n,until){
    while(this.buffer.length<n){
      let timer;
      try{
        // A timeout does not cancel a Web Serial read. Its promise must be
        // reused, or it can silently take the response to the next request.
        this.pending ??= this.reader.read();
        const read=await Promise.race([this.pending,new Promise((_,reject)=>{
          timer=setTimeout(()=>reject(new ResponseTimeout('串口应答超时')),Math.max(0,until-Date.now()));
        })]);
        this.pending=null;
        check(!read.done,'对讲机已断开');
        this.buffer=bytes(this.buffer,read.value);
      }finally{clearTimeout(timer);}
    }
  }
  async frame(dialect,until){
    for(;;){
      if(Date.now()>=until)throw new ResponseTimeout('串口应答超时');
      await this.fill(2,until);
      const offset=this.buffer.indexOf(171);
      if(offset!==0){
        this.buffer=this.buffer.subarray(offset<0 ? this.buffer.length : offset);
        continue;
      }
      if(this.buffer[1]===205)break;
      this.buffer=this.buffer.subarray(1);
    }
    // Reassemble a complete response across USB packet boundaries.
    await this.fill(4,until);
    const n=u16(this.buffer,2);
    if(n<4||n>512)throw new FramingError('帧长度异常');
    await this.fill(n+8,until);
    const data=this.buffer.slice(4,n+6);
    // Late plain resource responses can precede the runtime hello.
    if(dialect!=='dfu' && ((n===8 && u16(data,0)===0x02e3) ||
        (n>=12 && u16(data,0)===0x02c4)))dialect='plain';
    if(dialect!=='dfu' && n===40){
      if(u16(data,0)===0x02bd)dialect='plain';
      if(u16(data,0)===(0x0515^u16(key,0)))dialect='runtime';
    }
    if(dialect!=='plain')data.forEach((b,i)=>data[i]=b^key[i%16]);
    if(u16(this.buffer,n+6)!==0xbadc)throw new FramingError('串口帧尾异常');
    if(u16(data,n)!==0xffff)throw new FramingError('串口帧校验异常');
    const size=u16(data,2);
    if(size+4>n||size+5<n)throw new FramingError('应答长度异常');
    this.buffer=this.buffer.subarray(n+8);
    return [u16(data,0),data.subarray(4,4+size)];
  }
  async send(cmd,data,dialect){
    const frame=packet(cmd,data,dialect);
    // A full 64-byte USB OUT packet alone will not complete the old 128-byte
    // receive request. Padding follows the frame, outside its length and CRC.
    await this.writer.write(cmd===0x02e2 && dialect==='plain' && frame.length===64 ? bytes(frame,[0]) : frame);
  }
  async ask(cmd,data,dialect='runtime'){
    const hello=cmd===0x02bc && dialect==='plain';
    const retryable=readCommands.has(cmd);
    const context=cmd===0x0760 || cmd===0x0734 ? '，槽位 '+data[0]+'，偏移 '+u32(data,2)
      : cmd===0x02e2 || cmd===0x02c3 ? '，资源地址 '+hex(u32(data,0)) : '';
    const until=Date.now()+6000;
    let attempts=0,skipped=0;
    for(;;){
      await this.send(cmd,data,dialect);
      attempts++;
      const deadline=retryable && attempts===1 ? Math.min(until,Date.now()+2000) : until;
      try{
        for(;;){
          const [rc,body]=await this.frame(dialect,deadline);
          // A late read may arrive after a successful retry. Only accept
          // the requested slot/offset or address, never an unrelated read.
          if(rc===cmd+1){
            if(matchesReply(cmd,data,body))return body;
            if(cmd!==0x02e2 && cmd!==0x02c3 && !this.repeated?.has(rc))throw new FramingError('读取地址或槽位不匹配');
          }else if(!(rc===0x02e3 && body.length===4 && dialect!=='dfu')
                   && !(rc===0x02c4 && body.length>=8 && (hello || cmd===0x0514))
                   && !(rc===0x02bd && body.length===36) && !(hello && rc===0x0515 && body.length===36)
                   && !this.repeated?.has(rc)){
            throw Error('应答命令不匹配，收到 '+hex(rc));
          }
          check(++skipped<=8,'过期串口应答过多');
        }
      }catch(error){
        const damaged=error instanceof FramingError || error instanceof ResponseTimeout;
        if(!damaged || !retryable || attempts===2 || Date.now()>=until){
          const hint=hello?'，请确认手台已正常开机并回到主页':'';
          const message=error.message+'（命令 '+hex(cmd)+context+'，第 '+attempts+' 次）'+hint;
          if(error instanceof ResponseTimeout)throw new ResponseTimeout(message);
          throw Error(message);
        }
        // Flush the damaged candidate. Arbitrary slot data may itself
        // contain a sync marker. Only replay an idempotent request.
        this.buffer=new Uint8Array();
        (this.repeated ??= new Set()).add(cmd+1);
      }
    }
  }
  async close(){try{await this.reader.cancel();}finally{this.reader.releaseLock();this.writer.releaseLock();await this.port.close();}}
}
export async function choose(pid){
  check(navigator.serial,'请用支持 Web Serial 的桌面 Chrome 或 Edge 打开');
  return navigator.serial.requestPort({filters:(Array.isArray(pid)?pid:[pid]).map(usbProductId=>({usbVendorId:0x36b7,usbProductId}))});
}
export async function knownRuntimePorts(serial=navigator.serial){
  return (await serial.getPorts()).filter(port=>{
    const info=port.getInfo();
    return info.usbVendorId===0x36b7&&info.usbProductId===65535;
  });
}
export async function waitForRuntime(serial=navigator.serial,timeout=12000){
  const deadline=Date.now()+timeout;
  while(Date.now()<deadline){
    const ports=await knownRuntimePorts(serial);
    if(ports.length>1)return null;
    if(ports.length===1)return ports[0];
    await new Promise(resolve=>setTimeout(resolve,350));
  }
  return null;
}
export async function withPort(port,pid,work,signals=true){
  const info=port.getInfo();
  check(info.usbVendorId===0x36b7&&info.usbProductId===pid,'USB 模式不匹配');
  await port.open({baudRate:38400});
  let link;
  try{await port.setSignals({dataTerminalReady:signals,requestToSend:signals});link=new Link(port);return await work(link);}
  finally{if(link)await link.close().catch(()=>{});else await port.close().catch(()=>{});}
}
export function readBootVersion(port) {
  return withPort(port, 65535, async link => {
    const hello = await link.ask(0x02bc, bytes(uint(id()), uint(0), uint(0)), 'plain');
    const version = text(hello.subarray(0, 16));
    check(hello.length === 36 && supportsRuntime(version), '未收到正常模式固件的版本应答');
    return version;
  });
}
const blSeries = new Map([['8.01.10', '8.01'], ['8.02.05', '8.02']]);
async function readBLFrame(link, identity) {
  const [cmd, data] = await link.frame('dfu', Date.now() + 4500);
  check(cmd === 0x2c0 && data.length === 32,
    '引导程序应答异常（命令 ' + hex(cmd) + '，长度 ' + data.length + '）。请确认已按住 PTT 开机进入 BL。');
  check(!identity || equal(data, identity), '引导程序多次应答不一致，已停止。请重新连接手台再检测。');
  const version = text(data.slice(16));
  check(/^\d+\.\d+\.\d+$/.test(version), '无法识别引导程序版本，请重新进入 BL 检测。');
  check(blSeries.has(version), '检测到引导程序 ' + version + '，目前仅支持 8.01.10 和 8.02.05。未写入固件，请反馈此提示和机型。');
  return {data, version};
}

// BL announces itself periodically. Never send a handshake or page during detection.
export function detectBL(port) {
  return withPort(port, 1, async link => {
    const first = await readBLFrame(link);
    await readBLFrame(link, first.data);
    return first.version;
  });
}
export async function flash(port,image,progress,confirmEnglish){
  const sp=u32(image,0),reset=u32(image,4);
  check(image.length>=256&&image.length<=122880&&sp>0x20000000&&sp<=0x20004000&&sp%8===0&&reset%2===1&&reset-1>=0x08002000&&reset-1<0x08002000+image.length,'K10 镜像向量表或尺寸无效');
  const pages=Math.ceil(image.length/256),cookie=id();
  async function transfer(l,identity,seen){
    for(let i=seen;i<8;i++){
      const {version} = await readBLFrame(l,identity);
      if (i >= 5) await l.send(0x2d8, new TextEncoder().encode(blSeries.get(version)), 'dfu');
    }
    for(let i=0;i<pages;i++){
      const page=new Uint8Array(256);page.set(image.subarray(i*256,(i+1)*256));
      await l.send(0x2c1,bytes(uint(cookie),word(i),word(pages),uint(0),page),'dfu');
      const until=Date.now()+8000;let reply;
      do {
        reply = await l.frame('dfu',until);
        if (reply[0] === 0x2c0) check(equal(reply[1], identity), '引导程序身份发生变化，已停止写入。');
      } while (reply[0] === 0x2c0);
      const [cmd,b]=reply;
      check(cmd===0x2c2&&b.length===8&&u32(b,0)===cookie&&u16(b,4)===i&&u16(b,6)===0,'固件页 '+i+' 未确认，请重新进入 DFU');
      progress('写入主固件 '+(i+1)+' / '+pages,(i+1)/pages);
    }
  }
  const pending = await withPort(port,1,async link=>{
    const {data,version} = await readBLFrame(link);
    await readBLFrame(link,data);
    if (version === '8.02.05') return data;
    await transfer(link,data,2);
  });
  if (pending) {
    // Close before prompting so queued beacons cannot pace the handshake.
    // Reopen the same port and verify every fresh beacon against the probe.
    check(confirmEnglish?.() === true, '已取消英文版刷写，未写入固件。');
    await withPort(port,1,link=>transfer(link,pending,0));
  }
}
async function appSession(port, work) {
  const ts = id();
  return withPort(port, 65535, async link => {
    const hello = await link.ask(0x02bc, bytes(uint(ts),uint(Math.floor(Date.now()/1000)),uint(0)), 'plain');
    check(hello.length === 36 && supportsRuntime(text(hello.slice(0,16))), '未检测到 K10 双协议固件');
    const version = await link.ask(0x0514, uint(ts));
    check(version.length === 36 && text(version.slice(0,16)) === text(hello.slice(0,16)), 'App 协议版本不匹配');
    async function read(slot, off) {
      const b = await link.ask(0x0760, bytes([slot,0],uint(off),word(128),uint(ts)));
      check(b.length === 136 && b[0] === slot && b[1] === 0 && u16(b,2) === 128 && u32(b,4) === off, '读取槽位失败');
      return b.slice(8);
    }
    async function whole(slot, onRead) {
      const data = new Uint8Array(8192);
      for (let off=0; off<data.length; off+=128) {
        data.set(await read(slot,off),off);
        if (onRead) onRead((off + 128) / data.length);
      }
      return data;
    }
    async function ack(cmd, slot, args, flag=0) {
      const b = await link.ask(cmd, bytes([slot,flag],args));
      check(equal(b,[slot,0]), '槽位 '+slot+' 拒绝操作');
    }
    return work({ts,read,whole,ack,version:text(hello.slice(0,16))});
  });
}

export function installedApps(port) {
  return appSession(port, async ({read}) => {
    const apps = [];
    for (let slot=0; slot<45; slot++) {
      const header = (await read(slot,0)).slice(0,64);
      if (text(header.slice(0,4)) === 'FAP1' && u16(header,4) === 1 && (header[18] & 1)) {
        apps.push({slot, header, name:text(header.slice(20,36)), version:text(header.slice(36,52))});
      }
    }
    return apps;
  });
}

export function removeApp(port, app) {
  const {slot,header} = app;
  check(Number.isInteger(slot) && slot >= 0 && slot < 45, '只能删除通用 App 槽');
  return appSession(port, async ({ts,read,whole,ack}) => {
    const current = (await read(slot,0)).slice(0,64);
    check(equal(current,header) && text(current.slice(0,4)) === 'FAP1' && u16(current,4) === 1 && (current[18]&1), '槽位内容已变更，请重新读取');
    await ack(0x0736,slot,[]);
    await ack(0x0732,slot,uint(ts),1);
    check((await whole(slot)).every(byte => byte === 255), '删除未通过整槽读回校验');
  });
}

export async function install(port, components, progress, expectedVersion) {
  await appSession(port,async ({ts,read,whole,ack,version})=>{
    check(!expectedVersion || version === expectedVersion, '手台当前为 '+version+'，请先升级主固件到 '+expectedVersion+' 再安装对应 App');
    const slots=[],used=new Set(),plan=[];
    for(let i=0;i<46;i++){slots.push(await read(i,0));progress('检查槽位 '+(i+1)+' / 46',0.1*(i+1)/46);}
    for(const item of components){
      let blob=item.data;
      const size=u32(blob,8), name=text(blob.slice(20,36));
      let res=u16(blob,60);
      check(blob.length>=64&&text(blob.slice(0,4))==='FAP1'&&u16(blob,4)===1&&blob[6]===1&&size>=2&&size<=4096&&res<=3840&&64+size+res===blob.length&&u32(blob,52)===0x20000280,'App 文件结构无效');
      const caps = u32(blob,56);
      if (caps&0xc000) {
        const patch = caps&0x8000 ? 3 : 2;
        const release = /^Olafi v(\d+)\.(\d+)\.(\d+)$/.exec(version);
        check(release && (+release[1]>1 || (+release[1]===1 && (+release[2]>2 ||
          (+release[2]===2 && +release[3]>=patch)))), name+' 需要 Olafi v1.2.'+patch+' 或更新的主固件');
      }
      const matches=[];slots.forEach((h,i)=>{if(i<45&&equal(h.slice(0,4),blob.slice(0,4))&&equal(h.slice(20,36),blob.slice(20,36)))matches.push(i);});
      check(matches.length<=1,'设备上存在同名 App '+name);
      const candidates=item.font?[45]:matches.length?matches:slots.flatMap((h,i)=>i<45&&!used.has(i)&&h.every(b=>b===255)?[i]:[]);
      let assigned=false;
      for(const slot of candidates){
        if(used.has(slot))continue;
        const old = await whole(slot, fraction => progress('比对已装 App · ' + name,
          0.1 + 0.2 * (plan.length + fraction) / components.length));
        const blank = old.every(b=>b===255);
        if(!blank){
          if(!equal(old.slice(0,4),blob.slice(0,4))||!equal(old.slice(20,36),blob.slice(20,36)))continue;
          await ack(0x0736,slot,[]);
          // Keep the legacy APC7 prefix for the one-time station migration.
          // Retain that prefix and take all UI tables from the new package.
          if (item.preserveAssets && name === 'APRS TX') {
            const profileSize = 117;  // App/apps/aprs_profile.h, APC7
            const len = u16(old, 60);
            const saved = old.subarray(256, 256 + len);
            const assets = blob.slice(64 + size);
            check(len >= profileSize && len <= 3840 && (crc32(saved) & 65535) === u16(old, 62),
              'APRS TX 原配置校验失败');
            check(assets.length >= profileSize && text(saved.slice(0, 4)) === 'APC7' &&
              equal(saved.slice(0, 4), assets.slice(0, 4)), 'APRS TX 配置版本不兼容');
            assets.set(saved.subarray(0, profileSize));
            blob = attachAssets(blob, assets);
          }
          if (item.preserveAssets && !res && (name === 'SatPass' || name === 'Sat TLE' || name === 'MDC1200')) {
            const len = u16(old, 60);
            const saved = old.subarray(256, 256 + len);
            check(len <= 3840 && (crc32(saved) & 65535) === u16(old, 62), '已有 App 数据 CRC 不匹配');
            if (len) { blob = attachAssets(blob, saved); res = len; }
          }
        }
        const target=new Uint8Array(8192).fill(255);target.set(old.slice(64,96),64);
        const parts=[[4096,blob.slice(64,64+size)],[256,blob.slice(64+size)],[0,blob.slice(0,64)]];
        for(const [addr,b] of parts)target.set(b,addr);
        const skip=equal(old,target);
        if(!skip&&!blank&&target[80]===255)target.set(old.slice(20,36),80);
        if(!skip&&!blank){
          const oldSize=u32(old,8),oldAssets=u16(old,60);
          check(oldSize<=4096&&oldAssets<=3840&&old.subarray(96,256).every(x=>x===255)&&old.subarray(256+oldAssets,4096).every(x=>x===255)&&old.subarray(4096+oldSize).every(x=>x===255),'已有槽含额外数据，停止更新 '+name);
        }
        plan.push({slot,name,skip,target,parts});used.add(slot);assigned=true;break;
      }
      check(assigned,'无可用槽位，无法安装 '+name);
    }
    let done=0;
    for(const p of plan){
      const advance = (stage, fraction) => progress(stage + ' · ' + p.name,
        0.3 + 0.7 * (done + fraction) / plan.length);
      advance(p.skip ? '内容一致，校验槽位' : '准备写入', 0);
      if(!p.skip){
        await ack(0x0732,p.slot,uint(ts));
        let written = 0;
        const total = p.parts.reduce((sum, [, part]) => sum + part.length, 0);
        for(const [addr,b] of p.parts)for(let i=0;i<b.length;i+=128){
          const chunk=b.subarray(i,i+128);
          await ack(0x0734,p.slot,bytes(uint(addr+i),word(chunk.length),uint(ts),chunk));
          written += chunk.length;
          advance('写入 App', 0.5 * written / total);
        }
      }
      await ack(0x0736,p.slot,[]);
      const verified = await whole(p.slot, fraction =>
        advance('读回校验', p.skip ? fraction : 0.5 + 0.5 * fraction));
      check(equal(verified,p.target),'槽位 '+p.slot+' 读回不一致');done++;
    }
    progress(plan.length+' 个 App 已读回一致',1);
  });
}

async function olafiSession(port, work) {
  const ts = id();
  return withPort(port, 65535, async link => {
    const hello = await link.ask(0x02bc, bytes(uint(ts), uint(Math.floor(Date.now() / 1000)), uint(0)), 'plain');
    check(hello.length === 36 && supportsRuntime(text(hello.slice(0, 16))), '请先刷写 Olafi 主固件');
    await link.ask(0x02e2, bytes(uint(0x102000), word(0), word(0x100), uint(ts)), 'plain');

    async function readPhysical(addr, size = 128) {
      const reply = await link.ask(0x02c3, bytes(uint(addr), word(size), word(0), uint(ts)), 'plain');
      return reply.subarray(8);
    }
    async function writeResource(addr, chunk = new Uint8Array()) {
      await link.ask(0x02e2, bytes(uint(addr), word(chunk.length), word(0), uint(ts), chunk), 'plain');
    }
    const runtime = await link.ask(0x0514, uint(ts));
    check(runtime.length === 36 && text(runtime.slice(0,16)) === text(hello.slice(0,16)), 'App 协议版本不匹配');
    async function logicalRead(addr, size) {
      const reply = await link.ask(0x051b, bytes(word(addr), [size, 0], uint(ts)));
      check(u16(reply, 0) === addr && reply[2] === size && reply.length === size + 4, '配置读回应答不匹配');
      return reply.slice(4);
    }
    async function logicalWrite(addr, data) {
      check(data.length <= 128 && data.length > 0 && data.length % 8 === 0, '配置块尺寸无效');
      const reply = await link.ask(0x051d, bytes(word(addr), [data.length, 0], uint(ts), data));
      check(u16(reply, 0) === addr && equal(await logicalRead(addr, data.length), data), '配置写入读回不一致');
    }

    return work({version: text(hello.slice(0, 16)), readPhysical, writeResource, logicalRead, logicalWrite});
  });
}

// Only opt in for version discovery and a read-back-based LCD installation.
export async function withOlafi(port, work, onRetry) {
  for (let retries = 0; ; retries++) {
    try {
      return await olafiSession(port, work);
    } catch (error) {
      if (!onRetry || !(error instanceof ResponseTimeout) || retries === 2) throw error;
      onRetry(retries + 1);
    }
  }
}
