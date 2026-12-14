import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {bytes, detectBL, flash, packet} from '../web/radio.js';

const mask = [22,108,20,230,46,145,13,64,33,53,213,64,19,3,233,128];
function reply(cmd, data) {
  const payload = bytes([cmd & 255,cmd >> 8,data.length,0],data,[255,255]);
  return bytes([171,205,data.length+4,0],payload.map((v,i)=>v^mask[i%16]),[220,186]);
}
function greeting(version, unit=1) {
  const data = new Uint8Array(32);
  data[0] = unit;
  data.set(new TextEncoder().encode(version),16);
  return reply(0x2c0,data);
}
function mock(...frames) {
  let rx;
  const sent = [], writes = [];
  const port = {
    sent, writes, getInfo:()=>({usbVendorId:0x36b7,usbProductId:1}),
    opens:0, async open(){
      this.opens++;
      const incoming = this.opens===2 && this.reconnect ? this.reconnect : frames;
      this.readable = new ReadableStream({start(c){rx=c; c.enqueue(bytes(...incoming));}});
    }, async setSignals(){}, async close(){},
    writable:new WritableStream({write(frame){
      const data = frame.slice(4).map((v,i)=>v^mask[i%16]);
      const cmd = data[0]+256*data[1];
      sent.push(cmd);
      writes.push(frame);
      if(cmd===0x2c1) {
        const ack = bytes(data.slice(4,10),[0,0]);
        if (port.badAck !== undefined) ack[port.badAck] ^= 1;
        if (port.extra) rx.enqueue(port.extra);
        rx.enqueue(reply(0x2c2,ack));
      }
    }})
  };
  return port;
}
const image = new Uint8Array(256);
image.set([0,64,0,32,1,32,0,8]);
const ok = greeting('8.01.10');
const probe = mock(ok,ok);
assert.equal(await detectBL(probe),'8.01.10');
assert.deepEqual(probe.sent,[]);
for(const [frames,error] of [
  [[greeting('8.02.99')],/8\.02\.99.*8\.01\.10/],
  [[greeting('')],/无法识别/],
  [[reply(0x2c0,[1,2])],/长度 2/],
  [[reply(0x2c2,new Uint8Array(32))],/命令 0x02c2/],
  [[ok,greeting('8.01.10',2)],/不一致/]
]){
  for(const run of [detectBL,port=>flash(port,image,()=>{})]){
    const port = mock(...frames);
    await assert.rejects(run(port),error);
    assert.deepEqual(port.sent,[]);
  }
}
const en = greeting('8.02.05');
const probeEN = mock(en,en);
assert.equal(await detectBL(probeEN),'8.02.05');
assert.equal(probeEN.sent.length,0);
for (const confirm of [undefined, () => false]) {
  const port = mock(en,en);
  await assert.rejects(flash(port,image,()=>{},confirm),/未写入/);
  assert.equal(port.sent.length,0);
}
for(const [first,second] of [[en,ok],[ok,en],[en,greeting('8.02.05',2)]]){
  const port = mock(...Array(7).fill(first),second);
  await assert.rejects(flash(port,image,()=>{},()=>true),/不一致/);
  assert.ok(!port.sent.includes(0x2c1));
}
const swapped = mock(en,en);
swapped.reconnect = [ok];
await assert.rejects(flash(swapped,image,()=>{},()=>true),/不一致/);
assert.equal(swapped.sent.length,0);
const firmware = process.argv[2] ? new Uint8Array(readFileSync(process.argv[2])) : bytes(image,[7,8,9]);
const pages = Math.ceil(firmware.length/256);
for(const [frame,series] of [[ok,'8.01'],[en,'8.02']]){
  const port = mock(...Array(8).fill(frame));
  let prompts = 0, completed = 0;
  await flash(port,firmware,(_,fraction)=>{completed=fraction;},()=>{
    assert.equal(port.sent.length,0);
    prompts++;
    return true;
  });
  assert.equal(prompts,frame===en ? 1 : 0);
  assert.equal(completed,1);
  assert.equal(port.opens,frame===en ? 2 : 1);
  assert.equal(port.writes.length,3+pages);
  for(const hello of port.writes.slice(0,3))
    assert.deepEqual(hello, packet(0x2d8,new TextEncoder().encode(series),'dfu'));
  const word = n => [n&255,n>>8];
  const cookie = port.writes[3].slice(8,12).map((v,i)=>v^mask[i+4]);
  for(let i=0;i<pages;i++) {
    const block = new Uint8Array(256);
    block.set(firmware.subarray(256*i,256*(i+1)));
    assert.deepEqual(port.writes[i+3],packet(0x2c1,bytes(cookie,word(i),word(pages),[0,0,0,0],block),'dfu'));
  }
  for(const badAck of [0,4,6,'identity']){
    const bad = mock(...Array(8).fill(frame));
    if(badAck==='identity') bad.extra = frame===en ? ok : en;
    else bad.badAck = badAck;
    await assert.rejects(flash(bad,bytes(image,[1]),()=>{},()=>true),/未确认|身份/);
    assert.deepEqual(bad.sent,[0x2d8,0x2d8,0x2d8,0x2c1]);
  }
  console.log(series, pages, 'pages verified');
}
