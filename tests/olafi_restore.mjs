import assert from 'node:assert/strict';
import {encodeConfig,parseBackup,snapshot,differences,restore,fields} from '../web/restore.js';
import {sha} from '../web/backup.js';
const ram=new Uint8Array(65536).fill(0x55), base=0x102000;
const nor=new Uint8Array(33*4096).fill(0xaa);
let writes=0;
const progress=()=>{};
const radio={version:'Olafi v1.2.1',
  logicalRead:async(a,n)=>ram.slice(a,a+n),
  async logicalWrite(a,data) {
    assert.equal(a%8,0); assert.equal(data.length,8);
    assert.ok(a<0xa0b0 || a>=0xa0b8);
    assert.ok(a<0xa138 || a>=0xa148);
    assert.ok(a<0xb000 || a>=0xc000);
    ram.set(data,a); writes++;
  },
  async readPhysical(a,n){assert.ok(a>=base && a+n<=base+nor.length);return nor.slice(a-base,a-base+n)},
  async writeResource(a,data) {
    const off=a-base;
    assert.ok(off>=0 && off+(data?.length??4096)<=nor.length);
    if(data) {
      for(const [i,b] of data.entries())assert.equal(nor[off+i]&b,b);
      nor.set(data,off);
    } else {assert.equal(off%4096,0); nor.fill(255,off,off+4096)}
    writes++;
  }
};
await assert.rejects(snapshot(radio,'config',progress),/配置标记/);
ram[0xa17f]=0x51;
const original=await snapshot(radio,'config',progress);
assert.deepEqual(await snapshot({...radio,version:'Olafi v1.2.2'},'config',progress),original);
const backup=await encodeConfig(original,radio.version);
assert.equal(JSON.parse(new TextDecoder().decode(backup)).payload.version,radio.version);
await assert.rejects(encodeConfig(original,'Olafi v1.2.0'),/配置格式/);
const source=await parseBackup('test.json',backup);
assert.equal(source.data[0xa138],0);assert.equal(source.data[0xa0b0],0);
assert.equal(source.data[0xa17f],0);
const bad=JSON.parse(new TextDecoder().decode(backup));
bad.payload.values[0]='';
await assert.rejects(parseBackup('bad.json',new TextEncoder().encode(JSON.stringify(bad))),/校验/);
await assert.rejects(snapshot({...radio,version:'Olafi v1.2.0'},'config',progress),/配置格式/);

// Future releases must explicitly declare this layout in a digest-checked manifest.
{
  const previous = globalThis.fetch;
  let version = 'v9.8.7';
  const future = {...radio,version:'Olafi '+version};
  const index = {};
  const manifest = async configSchema => {
    const raw = new TextEncoder().encode(JSON.stringify({version,configSchema}));
    index[version] = await sha(raw);
    globalThis.fetch = async () => new Response(raw);
  };
  globalThis.document = {baseURI:'https://studio.test/'};
  try {
    for (const schema of [undefined,'Olafi-K10-Pro/4']) {
      await manifest(schema);
      await assert.rejects(snapshot(future,'config',progress,index),/配置格式/);
    }
    await manifest('Olafi-K10-Pro/1');
    await assert.rejects(snapshot(future,'config',progress,{[version]:'0'.repeat(64)}),/清单校验/);
    assert.deepEqual(await snapshot(future,'config',progress,index),original);
    globalThis.fetch = () => assert.fail('layout must be cached during restore');
    const next = await encodeConfig(original,future.version);
    assert.deepEqual(await parseBackup('test.json',next),source);
    assert.deepEqual(await snapshot(future,'config',progress),original);
    version='v9.8.8';
    await manifest('Olafi-K10-Pro/2');
    const current={...radio,version:'Olafi '+version};
    const full=await snapshot(current,'config',progress,index);
    const updated=await parseBackup('new.json',await encodeConfig(full,current.version));
    assert.equal(updated.fields.length,fields.length+1);
    assert.equal(updated.data[0xa20b],0x55);
    assert.equal(updated.data[0xa20c],0);
    const shared=[fields.length];
    await assert.rejects(restore(radio,updated,original,shared,1,1024,progress),/共享 APRS/);
    assert.equal(writes,0);
    ram[0xa1a4]=0; ram[0xa20b]=0; ram[0xa20c]=0xab;
    const changed=await snapshot(current,'config',progress);
    assert.deepEqual(differences(source,changed),[]);
    await restore(current,updated,changed,shared,1,1024,progress);
    assert.equal(writes,2);
    assert.equal(ram[0xa1a4],0x55); assert.equal(ram[0xa20b],0x55);
    assert.equal(ram[0xa20c],0xab);
    ram[0xa20c]=0x55; writes=0;
    version='v9.8.9';
    await manifest('Olafi-K10-Pro/3');
    const pwm={...radio,version:'Olafi '+version};
    const lights=Uint8Array.of(75,10,2,1,45,6,90,0xb1);
    ram.set(lights,0xa210);
    const ready=await snapshot(pwm,'config',progress,index);
    const saved=await parseBackup('pwm.json',await encodeConfig(ready,pwm.version));
    const slot=[fields.length+1];
    assert.deepEqual(saved.data.slice(0xa210,0xa218),lights);
    assert.equal(saved.data[0xa218],0);
    await assert.rejects(restore(current,saved,full,slot,1,1024,progress),/背光/);
    assert.equal(writes,0);
    ram.fill(0xff,0xa210,0xa218);
    const empty=await snapshot(pwm,'config',progress);
    assert.deepEqual(differences(updated,empty),[]);
    await restore(pwm,saved,empty,slot,1,1024,progress);
    assert.equal(writes,1);
    assert.deepEqual(ram.slice(0xa210,0xa218),lights);
    assert.equal(ram[0xa218],0x55);
    ram.fill(0x55,0xa210,0xa218); writes=0;
  } finally { globalThis.fetch = previous; delete globalThis.document; }
}
const cal=await parseBackup('calibration.bin',new Uint8Array(4096));
await assert.rejects(restore(radio,cal,new Uint8Array(4096),[0],1,1024,progress),/仅支持比对/);
ram[0xa15a]^=0xf8; ram[0x4000]=1;ram[0x4010]=2;
const before=await snapshot(radio,'config',progress);
const selected=[1,fields.findIndex(([name])=>name==='语言')];
ram[0x123]++;
await assert.rejects(restore(radio,source,before,selected,2,2,progress),/已变化/);
ram[0x123]--;
assert.equal(writes,0);
await restore(radio,source,before,selected,2,2,progress);
assert.equal(writes,2);assert.equal(ram[0xa15a],0x55^0xf0);
assert.equal(ram[0x4000],1);assert.equal(ram[0x4010],0x55);
ram.fill(0xaa);ram[0xa17f]=0x51;
const changed=await snapshot(radio,'config',progress);
const all=differences(source,changed);
assert.equal(all.length,fields.length);
await restore(radio,source,changed,all.map(c=>c.index),1,1024,progress);
assert.equal(differences(source,ram).length,0);
for(const off of [0x886e,0xa0b0,0xa138,0xa160,0xa1a4,0xb000,0xc410])assert.equal(ram[off],0xaa);
assert.equal(ram[0xa17f],0x51);
const binary=Uint8Array.from(nor,(_,i)=>i%251);
const name='Olafi-0x102000–0x122fff-'+(await sha(binary)).slice(0,12)+'.bin';
await assert.rejects(parseBackup(name,nor),/摘要/);
const resource=await parseBackup(name,binary);
let fail=true;
await assert.rejects(restore({...radio,writeResource:async(a,b)=>{
  if(a>base+5000 && fail) {fail=false;throw Error('offline')}
  await radio.writeResource(a,b);
}},resource,nor.slice(),[0],1,1024,progress),/offline/);
assert.ok(nor.slice(0,16).every(b=>b===255));
await restore(radio,resource,nor.slice(),[0],1,1024,progress);
assert.deepEqual(nor,binary);
console.log(fields.length,'fields, protected bytes, range, masked update, stale state, hash, calibration refusal, resource interruption and retry passed');
