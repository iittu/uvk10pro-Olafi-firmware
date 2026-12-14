import assert from 'node:assert/strict';
import {bytes, detectBL, flash} from '../web/radio.js';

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
  const sent = [];
  return {
    sent, getInfo:()=>({usbVendorId:0x36b7,usbProductId:1}),
    async open(){}, async setSignals(){}, async close(){},
    readable:new ReadableStream({start(c){rx=c; c.enqueue(bytes(...frames));}}),
    writable:new WritableStream({write(frame){
      const data = frame.slice(4).map((v,i)=>v^mask[i%16]);
      const cmd = data[0]+256*data[1];
      sent.push(cmd);
      if(cmd===0x2c1) rx.enqueue(reply(0x2c2,bytes(data.slice(4,10),[0,0])));
    }})
  };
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
const port = mock(...Array(8).fill(ok));
await flash(port,image,()=>{});
assert.deepEqual(port.sent,[0x2d8,0x2d8,0x2d8,0x2c1]);
console.log('BL detection, refusal and supported flash passed');
