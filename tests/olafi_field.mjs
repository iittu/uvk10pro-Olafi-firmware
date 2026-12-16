// node tests/olafi_field.mjs build/Olafi [capture.of81] [stock-fifo.bin]
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import '../web/field-core.js';
import '../web/ft8.js';
const {readLog,bleStream,kml,parseAX,usbCapture,airCopy}=globalThis.OlafiField;
const read=path=>Uint8Array.from(readFileSync(path));
const input=read(process.argv[2]+'/field-log.bin');
const result=readLog(input);
assert.deepEqual([result.errors,result.records.length],[0,66]);
assert.equal(result.records.filter(r=>r.tx).length,1);
assert.equal(result.records.filter(r=>r.to==='TEST-15').length,2);
assert.equal(result.records[0].seq,309);
assert.match(kml(result.records.slice(0,1)),/121.000333,31.000167,0/);
const full=new Uint8Array(0x1ff000).fill(255);
full.set(input,0x160000);
assert.deepEqual(readLog(full),result);
full[0x160013]^=1;
assert.equal(readLog(full).errors,1);
assert.throws(()=>readLog(input.subarray(1)));
const ax=input.slice(16,16+input[12]);
const encode=s=>Uint8Array.from(s,x=>x.charCodeAt(0));
const raw=s=>new Uint8Array([...ax.slice(0,16),...encode(s)]);
assert.equal(parseAX(raw('@123456z3100.01S/12100.02W[')).position.lat,-31.000166666666665);
assert.equal(parseAX(raw('!3160.00N/12100.00E>')).position,null);
assert.equal(parseAX(raw(':TEST-15  :ack17')).receipt,'ack17');
const ble=new Uint8Array(144);
ble.set([171,205,136,0,225,2,132,0,ax.length]);
ble.set(ax,12);
let crc=0xffff;
for(const x of ble.slice(4,140)) {
  crc^=x;
  for(let i=0;i<8;i++) crc=(crc>>>1)^((crc&1)*0x8408);
}
ble.set([~crc&255,(~crc>>>8)&255,220,186],140);
const bad=ble.slice();bad[40]^=1;
for(const size of [1,7,20,23,144,512]) {
  const events=[],stream=bleStream(x=>events.push(x));
  const bytes=new Uint8Array([10,171,...bad,...ble,...ble]);
  for(let i=0;i<bytes.length;i+=size) stream(bytes.slice(i,i+size));
  assert.equal(events.length,2);
  assert.equal(events[0].call,'N0TEST');
}
assert.deepEqual(decodeFT8(new Int16Array(120000)),[]);
if(process.argv[3]) {
  const data=read(process.argv[3]);
  const accept=usbCapture();
  let state;
  for(let i=0;i<data.length;i+=237) state=accept(data.subarray(i,i+237));
  const decoded=decodeFT8(state.samples);
  assert(decoded.some(x=>x.text==='GJ0KYZ RK9AX MO05' && x.hz===1234.375));
  console.log('FT8 Link',state.gaps,'skipped instants',decoded);
  data[652]^=1;
  assert.throws(()=>usbCapture()(data));
}
if(process.argv[4]) {
  const frames=read(process.argv[4]);
  assert.deepEqual(airCopy(frames).map(x=>x.channel),[3,65,999]);
  assert.throws(()=>airCopy(frames.slice(72)));
  assert.throws(()=>airCopy(frames.slice(0,-72)));
  frames[6]^=1;
  assert.throws(()=>airCopy(frames));
}
console.log('APRS backup, CRC, BLE fragmentation, locations, receipts, KML and silence passed');
