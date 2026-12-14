// Normal-mode K10 stock CPS protocol. Only hello and physical read requests.
import {supportsRuntime, withPort} from './radio.js?studio=8';

export const SECTOR=4096, COUNT=511, LIMIT=COUNT*SECTOR, CAL=0x020000;
const BLOCK=128;
const excluded=[
  '片外 NOR 0x1FF000–0x1FFFFF（普通 CPS 读窗以外）',
  '若装有 4 MiB NOR，0x200000–0x3FFFFF 也在读窗以外',
  'MCU 片内引导程序、主固件、系统区、UID 和选项字节',
  'BLE 模块 NVM 及独立 OTP / 安全寄存器'
];
export const uncovered=excluded.join('；');
export const sha=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
const hex=n=>'0x'+n.toString(16).toUpperCase().padStart(6,'0');
const view=b=>new DataView(b.buffer,b.byteOffset,b.byteLength);
export function calibrationInfo(data){
  if(data.length!==SECTOR)throw Error('校准文件须为 4096 字节。');
  return {battery:Array.from({length:6},(_,i)=>view(data).getUint16(0x118+2*i,true)),
    uniform:data.every(b=>b===255)||data.every(b=>b===0)};
}
export function compare(a,b){
  if(a.length!==b.length)throw Error('文件长度不一致');
  let changed=0,first=-1;
  for(let i=0;i<a.length;i++)if(a[i]!==b[i]){changed++;if(first<0)first=i;}
  return {changed,first};
}
export async function readBackup(port,mode,progress,signal){
  if(mode!=='full'&&mode!=='calibration')throw Error('未知备份范围');
  const pid=port.getInfo().usbProductId;
  if(![1,65535].includes(pid))throw Error('请选择正常开机的 UV-K10 Pro');
  return withPort(port,pid,async link=>{
    const session=crypto.getRandomValues(new Uint32Array(1))[0];
    const hello=new Uint8Array(12);
    view(hello).setUint32(0,session,true);
    view(hello).setUint32(4,Math.floor(Date.now()/1000),true);
    const reply=await link.ask(0x02bc,hello,'plain');
    const version=new TextDecoder().decode(reply.slice(0,16)).split('\0')[0].trim();
    if(!(reply.length===52&&/^8\.\d{2}\.\d{2}$/.test(version)&&pid===1)&&!(reply.length===36&&supportsRuntime(version)&&pid===65535))
      throw Error('正常模式握手不匹配。请检查机型并退出 DFU。');
    const total=mode==='full'?COUNT*2+1:2;
    let done=0;
    async function region(start,sectors,label){
      const out=new Uint8Array(sectors*SECTOR);
      const request=new Uint8Array(12),fields=view(request);
      fields.setUint16(4,BLOCK,true);fields.setUint32(8,session,true);
      for(let off=0;off<out.length;off+=BLOCK){
        signal?.throwIfAborted();
        const addr=start+off;
        fields.setUint32(0,addr,true);
        if(off%SECTOR===0)progress({version,label,sector:off/SECTOR+1,sectors,address:hex(addr),done,total});
        try{
          const response=await link.ask(0x02c3,request,'plain');
          if(response.length!==8+BLOCK||view(response).getUint32(0,true)!==addr||view(response).getUint16(4,true)!==BLOCK||view(response).getUint16(6,true)!==0)
            throw Error('应答地址或块长度不匹配');
          out.set(response.subarray(8),off);
        }catch(e){throw Error(label+' · '+hex(addr)+' · '+e.message);}
        if((off+BLOCK)%SECTOR===0)done++;
      }
      return out;
    }
    const files={},diff=[],rows=['sector,start,pass1_sha256,pass2_sha256,differing_bytes'];
    let cal,match;
    if(mode==='full'){
      files['pass1.bin']=await region(0,COUNT,'第一遍片外读取');
      files['pass2.bin']=await region(0,COUNT,'第二遍片外读取');
      cal=await region(CAL,1,'独立读取校准区');
      for(let i=0;i<COUNT;i++){
        const start=i*SECTOR,a=files['pass1.bin'].subarray(start,start+SECTOR),b=files['pass2.bin'].subarray(start,start+SECTOR);
        const {changed}=compare(a,b);
        if(changed)diff.push(i);
        const [h1,h2]=await Promise.all([sha(a),sha(b)]);
        rows.push([i,hex(start),h1,h2,changed].join(','));
      }
      files['sectors.csv']=new TextEncoder().encode(rows.join('\n')+'\n');
      match=['pass1.bin','pass2.bin'].every(k=>!compare(cal,files[k].subarray(CAL,CAL+SECTOR)).changed);
    }else{
      cal=await region(CAL,1,'第一遍校准读取');
      const check=await region(CAL,1,'第二遍校准读取');
      match=!compare(cal,check).changed;
      if(!match)files['calibration-second.bin']=check;
    }
    signal?.throwIfAborted();
    files['calibration.bin']=cal;
    const info=calibrationInfo(cal), hashes={};
    for(const [name,content] of Object.entries(files))hashes[name]=await sha(content);
    const verified=match&&!info.uniform&&!diff.length;
    const manifest={model:'UV-K10 Pro',firmware:version,created:new Date().toISOString(),mode,verified,
      start:hex(mode==='full'?0:CAL),end_exclusive:hex(mode==='full'?LIMIT:CAL+SECTOR),calibration_start:hex(CAL),
      compared_sectors:mode==='full'?COUNT:1,differing_sectors:mode==='full'?diff:match?[]:[CAL/SECTOR],
      independent_calibration_matches:match,uniform_calibration:info.uniform,battery_adc:info.battery,
      excluded:mode==='full'?excluded:['仅校准扇区，其余片外地址均未读取',...excluded],sha256:hashes};
    files['manifest.json']=new TextEncoder().encode(JSON.stringify(manifest,null,2)+'\n');
    return {manifest,files};
  },pid!==1);
}
