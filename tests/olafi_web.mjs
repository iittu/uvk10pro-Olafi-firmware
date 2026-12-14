import {releaseFile, releaseForRadio} from '../web/releases.js';
import {sha} from '../web/backup.js';
import {supportsRuntime, withOlafi, withPort, bytes} from '../web/radio.js';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {attachAssets, bootPicture, centerInk, logoRect, crc32, encodeText, makeContacts, makePass, readLosehuPass, view, writeLCD, writeStartup} from '../web/olafi.js';

import {makeCatalogue,readLosehuCatalogue} from '../web/tle.js';


// One failed greeting, then a delayed duplicate across the XOR boundary.
// Keep the same read and session. A mismatched write reply must still fail.
{
  const sent=[];
  let rx;
  const port={
    getInfo:()=>({usbVendorId:0x36b7,usbProductId:65535}),
    async open(){}, async setSignals(){}, async close(){},
    readable:new ReadableStream({start(c){rx=c;}}),
    writable:new WritableStream({write(data){sent.push(data);if(sent.length===2)rx.enqueue(hello);}})
  };
  const payload=new Uint8Array(36);
  payload.set(new TextEncoder().encode('Olafi v1.1.0'));
  const hello=bytes([171,205,40,0,189,2,36,0],payload,[255,255,220,186]);
  const key=[22,108,20,230,46,145,13,64,33,53,213,64,19,3,233,128];
  const version=bytes([171,205,40,0],bytes([21,5,36,0],payload,[255,255]).map((v,i)=>v^key[i%16]),[220,186]);
  await withPort(port,65535,async link=>{
    assert.deepEqual(await link.ask(0x02bc,new Uint8Array(12),'plain'),payload);
    assert.deepEqual(sent[0],sent[1]);
    rx.enqueue(bytes(hello,version));
    assert.deepEqual(await link.ask(0x0514,new Uint8Array(4)),payload);
    rx.enqueue(version);
    await assert.rejects(link.ask(0x051d,new Uint8Array(12)),/应答命令不匹配/);
    assert.equal(sent.length,4);
  });
}

// Model three USB IN packets per slot response. Bad trailers, delayed
// duplicates, embedded sync markers and a lost prefix must not shift the
// next slot. Mutating requests must never be replayed.
{
  const mask=[22,108,20,230,46,145,13,64,33,53,213,64,19,3,233,128];
  function response(slot) {
    const raw=bytes([97,7,136,0,slot,0,128,0,0,0,0,0],new Uint8Array(128).fill(slot),[255,255]);
    return bytes([171,205,140,0],raw.map((v,i)=>v^mask[i%16]),[220,186]);
  }
  let rx;
  const requests=[];
  const port={
    getInfo:()=>({usbVendorId:0x36b7,usbProductId:65535}),
    async open(){}, async setSignals(){}, async close(){},
    readable:new ReadableStream({start(c){rx=c;}}),
    writable:new WritableStream({write(data){
      requests.push(data);
      const slot=data[8]^mask[4];
      const raw=response(slot);
      if(requests.length===1 || slot>=4){raw[144]^=1;raw.set([171,205,252,1],80);}
      if(requests.length===3)rx.enqueue(response(1));
      if(requests.length===4)raw[147]=0;
      rx.enqueue(raw.slice(0,1));
      rx.enqueue(raw.slice(1,64));
      rx.enqueue(raw.slice(64,128));
      rx.enqueue(raw.slice(128));
    }})
  };
  await withPort(port,65535,async link=>{
    const req=slot=>bytes([slot],new Uint8Array(11));
    for(const slot of [1,2,3]){
      const result=await link.ask(0x0760,req(slot));
      assert.equal(result[0],slot);
      assert.ok(result.slice(8).every(v=>v===slot));
    }
    assert.equal(requests.length,5);
    await assert.rejects(link.ask(0x0760,req(4)),/校验异常.*0x0760.*槽位 4.*第 2 次/);
    assert.equal(requests.length,7);
    for(const code of [0x0732,0x0734,0x051d,0x02e2]){
      const n=requests.length;
      await assert.rejects(link.ask(code,req(5),code===0x02e2?'plain':'runtime'),/校验异常/);
      assert.equal(requests.length,n+1);
    }
  });
}

// Fixed-width elements based on the upstream near-Earth SGP4 test cases.
function line(s) {
  assert.equal(s.length,68);
  return s+[...s].reduce((n,c)=>n+(c==='-'?1:Number(c)||0),0)%10;
}
const row1='1 06251U 62025E   26345.00000000  .00008885  00000-0  12808-3 0  398';
const row2='2 06251  58.0579  54.0425 0030035 139.1568 221.1854 15.56387291  677';
const elements = (id) => [row1,row2].map(s=>line(s.replace('06251',id))).join('\n');
const cat = makeCatalogue('0 SAMPLE A\n'+elements('06251')+'\nSAMPLE B\n'+elements('22312'), {lat:0,lon:0,height:0});
assert.equal(cat.length,140);
assert.equal(view(cat).getUint32(4,true),2);
assert.equal(view(cat).getUint32(40,true),Date.UTC(2026,0,345)/1000);
assert.ok(Math.abs(view(cat).getFloat32(44,true)-.00012808)<1e-9);
assert.throws(()=>makeCatalogue(elements('06251').replace('139.1568','139.1567')),/校验/);
assert.throws(()=>makeCatalogue(elements('06251')+'\n'+elements('06251')),/重复/);
assert.throws(()=>makeCatalogue(elements('06251'),{lat:'0'}),/经纬度/);
assert.equal(makeCatalogue(elements('06251')).length,80);
assert.equal(makeCatalogue(Array.from({length:45},(_,i)=>elements(String(i).padStart(5,'0'))).join('\n')).length,2720);
assert.throws(()=>makeCatalogue(Array.from({length:46},(_,i)=>elements(String(i).padStart(5,'0'))).join('\n')),/45/);
const configured = makeCatalogue('0 SAMPLE A\n'+elements('06251')+'\nSAMPLE B\n'+elements('22312'),
  {lat:4,lon:-23,height:0},'06251,145.8,435,67\n22312,145.9,0');
assert.equal(view(configured).getUint32(140,true),14580000);
assert.equal(view(configured).getUint32(144,true),43500000);
assert.equal(view(configured).getUint16(148,true),670);
assert.equal(view(configured).getUint32(156,true),0);
const image = new Uint8Array(0x20000).fill(255), off=0x1e200;
const enc=new TextEncoder(); image.set(enc.encode('SAMPLE A\0'),off);
const [a,b]=elements('06251').split('\n');image.set(enc.encode(a+b),off+9);
view(image).setUint16(off+147,670,true);view(image).setUint32(off+151,43500000,true);view(image).setUint32(off+155,14580000,true);
assert.deepEqual(readLosehuCatalogue(image,{lat:0,lon:0}),makeCatalogue('SAMPLE A\n'+elements('06251'), {lat:0,lon:0}, '06251,145.8,435,67'));
if (process.argv[4]) writeFileSync(process.argv[4],configured);

const data = Uint8Array.from(readFileSync(process.argv[2]));
// A delayed write ACK can be queued ahead of a new handshake, and an older
// receiver waits for a second USB packet when a resource frame is 64 bytes.
{
  const testAddress = [0x10, 0x20, 0x10, 0];
  const baseAddress = [0, 0x20, 0x10, 0];
  const reply = (command, payload) => bytes(
    [0xab, 0xcd, payload.length + 4, 0, command & 255, command >> 8, payload.length, 0],
    payload, [255, 255, 0xdc, 0xba]);
  const hello = new Uint8Array(36);
  hello.set(new TextEncoder().encode('Olafi v0.3.4'));
  const mask = [22,108,20,230,46,145,13,64,33,53,213,64,19,3,233,128];
  let receive, opens = 0, closes = 0, paddedWrites = 0;
  const port = {
    getInfo: () => ({usbVendorId: 0x36b7, usbProductId: 65535}),
    async open() {
      opens++;
      this.readable = new ReadableStream({start: controller => { receive = controller; }});
      this.writable = new WritableStream({write(frame) {
        const cmd = view(frame).getUint16(4, true);
        if (cmd === 0x02bc) {
          receive.enqueue(reply(0x02e3, testAddress));
          const response = reply(0x02bd, hello);
          receive.enqueue(response.subarray(0, 20));
          receive.enqueue(response.subarray(20));
        } else if (cmd === 0x6902) {
          receive.enqueue(reply(0x02e3, baseAddress));
          receive.enqueue(reply(0x02c4, bytes(baseAddress, [2, 0, 0, 0, 0, 0])));
          const runtime = reply(0x0515, hello);
          for (let i = 4; i < runtime.length - 2; i++) runtime[i] ^= mask[(i - 4) % 16];
          receive.enqueue(runtime);
        } else if (cmd === 0x02c3) {
          receive.enqueue(reply(0x02c4, bytes(baseAddress, [2, 0, 0, 0, 0, 0])));
          receive.enqueue(reply(0x02c4, bytes(testAddress, [4, 0, 0, 0, 1, 2, 3, 4])));
          receive.enqueue(reply(0x02c4, bytes(testAddress, [2, 0, 0, 0, 7, 8])));
        } else {
          assert.equal(cmd, 0x02e2);
          if (view(frame).getUint16(12, true) === 0) {
            receive.enqueue(reply(0x02e3, baseAddress));
            return;
          }
          assert.deepEqual(Array.from(frame.subarray(62)), [0xdc, 0xba, 0]);
          paddedWrites++;
          if (paddedWrites === 1) return;
          receive.enqueue(reply(0x02e3, baseAddress));
          receive.enqueue(reply(0x02e3, testAddress));
        }
      }});
    },
    async setSignals() {},
    async close() { closes++; },
  };
  const retries = [];
  await withOlafi(port, async radio => {
    assert.deepEqual(await radio.readPhysical(0x102010, 2), Uint8Array.of(7, 8));
    await radio.writeResource(0x102010, new Uint8Array(40));
  }, n => retries.push(n));
  assert.deepEqual(retries, [1]);
  assert.equal(paddedWrites, 2);
  assert.equal(opens, 2);
  assert.equal(closes, 2);
}
// A tab opened on the recovery build must still resolve the connected
// radio's assets even after the site's unversioned filenames are replaced.
{
  const releases = {}, files = new Map();
  const origin = 'https://studio.test/radio/';
  for (const version of ['v0.2.5-dev', 'v0.2.6-dev', 'v0.3.0']) {
    const lcd = new TextEncoder().encode(version);
    const manifest = new TextEncoder().encode(JSON.stringify({version,
      lcd: {file: 'OlafiLCD.bin', bytes: lcd.length, sha256: await sha(lcd)}}));
    const digest = await sha(manifest);
    releases[version] = digest;
    files.set(origin + 'releases/' + digest + '/manifest.json', manifest);
    files.set(origin + 'releases/' + digest + '/OlafiLCD.bin', lcd);
  }
  const originalFetch = globalThis.fetch;
  globalThis.document = {baseURI: origin};
  globalThis.fetch = async url => new Response(files.get(url.href), {status: files.has(url.href) ? 200 : 404});
  try {
    assert.equal((await releaseForRadio('Olafi v0.3.0', releases)).version, 'v0.3.0');
    await assert.rejects(releaseForRadio('Olafi v0.3.0', {...releases, 'v0.3.0-dev': releases['v0.3.0']}), /匹配/);
    const build = await releaseForRadio('Olafi v0.2.6', releases);
    assert.equal(new TextDecoder().decode(await releaseFile(build, build.lcd)), 'v0.2.6-dev');
    files.set(new URL(build.lcd.file, build.base).href, new TextEncoder().encode('v0.2.5-dev'));
    await assert.rejects(releaseFile(build, build.lcd), /下载校验失败/);
    await assert.rejects(releaseForRadio('Olafi v8.8.8', releases), /匹配/);
  } finally {
    globalThis.fetch = originalFetch;
    delete globalThis.document;
  }
}
const base = 0x102000;
const memory = new Uint8Array(33 * 4096).fill(255);
let writes = 0;
const erases = [];
const radio = {
  async readPhysical(address, size) { return memory.slice(address - base, address - base + size); },
  async writeResource(address, src) {
    writes++;
    if (src) {
      const i = address - base;
      // The header command preserves the whole sector across zero-to-one transitions.
      if (i >= 16) for (let j = 0; j < src.length; j++) assert.equal(src[j] & memory[i+j], src[j]);
      memory.set(src, i);
    } else {
      assert.equal(address % 4096, 0);
      erases.push(address - base);
      memory.fill(255, address - base, address - base + 4096);
    }
  },
};
const progress = () => {};
// Upgrading a recognised v0.1 header must also preflight the added sector.
memory.set(data.subarray(0,16));
view(memory).setUint32(8,true,32*4096-16);
memory[32*4096+32]=0;
await assert.rejects(writeLCD(radio,data, progress), /扩展资源区/);
assert.equal(writes,0);
memory.fill(255);
memory[0x8000] = 3;
await assert.rejects(writeLCD(radio, data, progress), /未识别/);
assert.equal(writes, 0);
await assert.rejects(writeLCD(radio, data, progress, () => { throw Error("cancelled"); }), /cancelled/);
await assert.rejects(writeLCD(radio, data, progress, copy => copy.fill(0)), /不符/);
await assert.rejects(writeLCD(radio, data, progress, copy => {
  memory[27] = 0;
  return copy;
}), /已变化/);
assert.equal(writes, 0);
memory[27] = 255;
const original = memory.slice();
await writeLCD(radio, data, progress, (copy, address) => {
  assert.equal(address, base);
  assert.deepEqual(copy, original);
  return copy;
});
assert.deepEqual(memory.slice(0, data.length), data);
assert.ok(erases.every(off => off >= 0 && off < memory.length));
memory.fill(255);
writes = erases.length = 0;
memory[0x8000] = 255;
const failAfter = {
  ...radio,
  async writeResource(address, src) {
    if (writes === 9) throw Error('interrupted');
    await radio.writeResource(address, src);
  }
};
await assert.rejects(writeLCD(failAfter, data, progress), /interrupted/);
assert.equal(view(memory).getUint32(12, true), 0xffffffff);
const erasesBeforeResume = erases.length;
const resumed = [];
await writeLCD({...radio, async writeResource(address, src) {
  resumed.push(address - base);
  await radio.writeResource(address, src);
}}, data, progress);
assert.ok(!resumed.includes(0) && !resumed.includes(4096), 'matching pending header and completed block rewritten');
assert.deepEqual(memory.slice(0, data.length), data);
assert.equal(erases.length, erasesBeforeResume);
writes = 0;
await writeLCD(radio, data, progress);
assert.equal(writes, 0);

// One damaged data sector must not cause the entire font to be rewritten.
memory[8192 + 720] ^= 1;
erases.length = 0;
assert.equal(await writeLCD(radio, data, progress), true);
assert.deepEqual(erases, [8192]);
assert.deepEqual(memory.slice(0, data.length), data);
writes = 0;
assert.equal(await writeLCD(radio, data, progress), false);
assert.equal(writes, 0);
// Disconnect after the final sector-zero erase, before the header ACK.
memory.fill(255, 0, 4096);
await writeLCD(radio, data, progress);
assert.deepEqual(memory.slice(0, data.length), data);

assert.equal(crc32(new TextEncoder().encode('123456789')), 0xcbf43926);
assert.deepEqual([...encodeText('中A', 4)], [0xd6, 0xd0, 65, 0]);
assert.throws(() => encodeText('中文', 3));
assert.throws(() => encodeText('🛰', 16));
assert.ok(supportsRuntime('Olafi v1.0.0') && supportsRuntime('Olafi v0.2.3') && supportsRuntime('F4HWN v7.0.0'));
assert.ok(!supportsRuntime('Olafi') && !supportsRuntime('8.01.49'));
// Emulate the rectangular LCD pixels measured on the panel. Rounding to one
// dot is the only aspect error allowed after fitting any source orientation.
for (const [w,h] of [[128,64],[200,200],[320,80],[60,180],[6016,4016]]) {
  const [x,y,width,height] = logoRect(w,h,100);
  assert.ok(Math.abs(height - width*h/w*0.685) <= Math.max(1,h/w));
  assert.ok(x >= 0 && y >= 0 && Math.abs(128-2*x-width)<=1 && Math.abs(64-2*y-height)<=1);
}
assert.deepEqual(logoRect(6016,4016,100), [0,2,128,59]);
assert.deepEqual(logoRect(200,200,100), [17,0,93,64]);
const bitmap = new Uint8ClampedArray(128 * 64 * 4).fill(255);
bitmap.fill(0, 4 * (128 * 9 + 3), 4 * (128 * 9 + 3) + 3);
const packed = bootPicture({data: bitmap});
assert.equal(packed[128 + 3], 2);
assert.equal(packed.reduce((x, y) => x + y), 2);

// A mid-grey photograph covers half the LCD with ink in photo mode.
const grey = new Uint8ClampedArray(128 * 64 * 4).fill(128);
for (let i = 3; i < grey.length; i += 4) grey[i] = 255;
const dots = bootPicture({data: grey}, true);
assert.equal(dots.reduce((n, b) => n + b.toString(2).replaceAll('0', '').length, 0), 4096);
assert.ok(bootPicture({data: grey}, false).every(b => b === 0));

const centered = centerInk(packed);
assert.equal(centered.reduce((a,b) => a+b), 128);
assert.equal(centered[3 * 128 + 63], 128);
assert.deepEqual(centerInk(new Uint8Array(1024)), new Uint8Array(1024));
const logical = new Uint8Array(65536);
logical.set([1, 28, 7, 27, 9, 8, 3, 0], 0xa0a8);
const commands = [];
const startupRadio = {
  logicalRead: async (a, n) => logical.slice(a, a+n),
  logicalWrite: async (a, data) => {
    logical.set(data, a);
    commands.push([a, Array.from(data)]);
  },
  readPhysical: async (a, n) => {
    assert.ok(a >= 0xd1000 && a+n <= 0xd1408);
    return logical.slice(a-0xd1000+0xc000, a-0xd1000+0xc000+n);
  }
};
await writeStartup(startupRadio, ['中国', 'Olafi'], null);
assert.deepEqual(Array.from(logical.slice(0xa0a8, 0xa0b0)), [1, 28, 7, 27, 9, 8, 3, 2]);
const previousText = logical.slice(0xa0c8, 0xa0e8);
await assert.rejects(writeStartup({...startupRadio, readPhysical: async () => new Uint8Array(8)}, null, packed));
assert.equal(logical[0xa0af], 2);
await writeStartup(startupRadio, null, packed);
assert.deepEqual(Array.from(logical.slice(0xa0a8, 0xa0b0)), [1, 28, 7, 27, 9, 8, 3, 5]);
assert.deepEqual(logical.slice(0xa0c8, 0xa0e8), previousText);

assert.deepEqual(logical.subarray(0xa0c8, 0xa0cc), encodeText('中国', 4));
assert.equal(view(logical).getUint32(0xc004, true), crc32(packed));
assert.deepEqual(logical.slice(0xc008, 0xc408), packed);

assert.equal(new TextDecoder().decode(logical.slice(0xc408,0xc40c)), 'OFT2');
assert.equal(view(logical).getUint32(0xc40c,true), crc32(packed));

if (process.argv[5]) {
  // Asymmetric corner markers and the 48 × 33 dot, physically square panel target.
  const rgba = new Uint8ClampedArray(128 * 64 * 4).fill(255);
  for (let y = 0; y < 64; y++) for (let x = 0; x < 128; x++) {
    const outer = x >= 40 && x < 88 && y >= 15 && y < 48;
    const inner = x >= 42 && x < 86 && y >= 17 && y < 46;
    if ((outer && !inner) || ((x < 3 || x > 122) && (y < 2 || y > 60)))
      rgba.fill(0, 4 * (128*y+x), 4 * (128*y+x) + 3);
  }
  commands.length = 0;
  await writeStartup(startupRadio, null, bootPicture({data: rgba}));
  writeFileSync(process.argv[5], JSON.stringify(commands));
}

const pass = makePass('SAT', 1800000000, 2, [[0, 14580000], [0, 14579999]]);
assert.equal(view(pass).getUint32(28, true), 14580000);
const up = new Uint8Array(0x20000);
up.set(new TextEncoder().encode('SAT'), 0x2ba0);
view(up).setUint32(0x2bbc, 1800000000 - 946684800, true);
view(up).setUint16(0x2bb6, 4, true);
view(up).setUint32(0x1e204, 14580000, true);
view(up).setUint32(0x1e20c, 14579999, true);
assert.deepEqual(readLosehuPass(up), pass);
const mdc = makeContacts('1234,中国\n4321,TEST');
assert.equal(view(mdc).getUint16(0), 0x1234);
assert.throws(() => makeContacts('1234,A\n1234,B'));
const app = Uint8Array.from(readFileSync(process.argv[3]));
const newApp = attachAssets(app, mdc);
assert.equal(view(newApp).getUint16(60, true), mdc.length);
assert.equal(view(newApp).getUint16(62, true), crc32(mdc) & 65535);
assert.deepEqual(newApp.slice(app.length), mdc);
console.log('Studio resource bounds, interrupted install, boot logo/text, losehu pass import and App assets passed');
