"""Run the new radio apps, receiver, BLE bridge and real log writer in Thumb.
Replace only peripherals. Drop power at each page-program byte boundary."""
from pathlib import Path
import sys, zlib, struct
from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
from olafi_geo import setup, sample_battery, afsk, png, REGS, RETURN, SCRATCH

build = Path(sys.argv[1])
(build/'screens').mkdir(exist_ok=True)
base = 0x160000
blank = b'\xff'*256
def frame(info):
    def address(name, last):
        return bytes(c<<1 for c in name.ljust(6)) + bytes([96+last])
    return address(b'APRS',0)+address(b'N0TEST',1)+b'\x03\xf0'+info
body=frame(b'!3100.01N/12100.02E[')
message=frame(b':TEST-15  :HELLO{17')
def launch(r, slot=0):
    c=r.cpu
    c.reg_write(REGS[0],slot)
    c.reg_write(UC_ARM_REG_SP,0x20004000-768)
    c.reg_write(UC_ARM_REG_LR,RETURN|1)
    c.emu_start(r.sym['APP_LaunchOverlay']|1,RETURN,count=25000000)
    assert c.reg_read(UC_ARM_REG_PC)==RETURN and c.reg_read(REGS[0])==0

def journal():
    r,c,word,stub,dest=setup(build,('aprslog',))
    sample_battery(r)
    pack=(build/'OlafiLCD.bin').read_bytes()
    r.nor[0x102000:0x102000+len(pack)]=pack
    r.call('ZH_RefreshLanguage')
    s=r.sym['aprs_log']
    keys=[]
    def key():
        k=keys.pop(0)
        if isinstance(k,str):
            png(build/'screens'/('field-'+k+'.png'),r.frame())
            return 19
        return k
    def run(*actions):
        keys.extend([19,*actions])
        launch(r)
        assert not keys
    stub('key',key)
    stub('K10_Clock_Utc',lambda:1739999900)
    c.mem_write(s,bytes(24))
    run(2,13,19,3,13,19,13)
    assert not any(c.mem_read(s,24))
    r.nor[base+61439]=0x81
    run(3,10,13)
    assert c.mem_read(s+21,2)==b'\0\1' and r.nor[base+61439]==0x81
    r.nor[base+61439]=255
    run(1,2,10,3,10,'home',13)
    assert word(s)==14464000 and c.mem_read(s+20,3)==b'\1\1\0'
    budget=256
    erase=4096
    def program(addr,buf,n,cmd):
        nonlocal budget
        assert base<=addr<addr+n<=base+61440 and (addr%256,n) in [(4,252),(0,4)]
        size=min(n,budget)
        assert r.nor[addr:addr+size]==b'\xff'*size
        r.nor[addr:addr+size]=c.mem_read(buf,size)
        budget-=size
    def sector(addr,*_):
        assert addr%4096==0 and base<=addr<base+61440
        r.nor[addr:addr+erase]=b'\xff'*erase
    r.hook('SectorProgram',program)
    r.hook('SectorErase',sector)
    def push(b=body,tx=0,cut=256):
        nonlocal budget
        budget=cut
        c.mem_write(SCRATCH,b+b'\0\0')
        r.call('APRS_Record',SCRATCH,len(b)+2,tx)
    push()
    assert not r.replies
    r.set_byte('gOn',1); r.set_byte('gBleLinked',1)
    push(message);push(message,1)
    assert len(r.replies)==1
    assert r.replies[0]==struct.pack('<HHHH',0x02e1,132,len(message),0)+message.ljust(128,b'\0')
    assert list(struct.unpack('<III',c.mem_read(s+4,12)))==[1,1,1]
    run(5,'message',15,13,19,13)
    assert c.mem_read(s+33,1)==b'\0'  # not addressed to us
    r.nor[0xa180:0xa1a4]=b'\x03\x00TEST\0\0\0'+bytes(27)
    c.mem_write(r.sym['profile'],b'\x03\0TEST\0\0\0'+bytes(27)+b'AS\x0f')
    r.sym['station']=word(r.sym['app_api']+508)
    stub('station',lambda:r.sym['profile'])
    run(5,15,13,19,13)
    assert bytes(c.mem_read(s+33,6))==b'ack17\0' and len(r.replies)==1
    c.mem_write(s+20,b'\0')
    r.set_byte('gOn',0);r.set_byte('gBleLinked',0)
    for j in range(1,80): push()
    older=bytes(r.nor[base:base+4096])
    recent=bytes(r.nor[base+4096:base+61440])
    def restart():
        c.mem_write(s+4,struct.pack('<I',80))
        c.mem_write(s+21,b'\1\0')
    for n in range(257):
        restart()
        r.nor[base:base+4096]=older
        push(cut=n)
        assert word(s+4)==80+(n==256)
        assert bytes(r.nor[base+4096:base+61440])==recent
        assert (r.nor[base:base+4]==older[:4])==(n==256)
        if n in (0,19,255):
            c.mem_write(s,bytes(24))
            run(3,10,13)
            assert word(s+4)==80 and c.mem_read(s+21,2)==(b'\0\1' if n else b'\1\0')
            if not n:
                push()
                assert word(s+4)==81
    for erase in (0,1,27,258,1572,4095):
        restart()
        r.nor[base:base+4096]=older
        push()
        assert bytes(r.nor[base+4096:base+61440])==recent
        assert word(s+4)==80
    erase=4096
    restart()
    r.nor[base:base+4096]=older
    r.nor[base+337]^=1
    foreign=bytes(r.nor[base:base+4096])
    push()
    assert word(s+4)==80 and bytes(r.nor[base:base+4096])==foreign
    restart()
    r.nor[base:base+4096]=older
    for j in range(80,310): push()
    assert word(s+4)==310
    for j in range(246,310):
        off=base+(j%80)*256
        rec=r.nor[off:off+256]
        assert struct.unpack_from('<I',rec,4)[0]==j and zlib.crc32(rec[:252])==struct.unpack_from('<I',rec,252)[0]
    (build/'field-log.bin').write_bytes(r.nor[base:base+61440])
    print('ARM log: opt-in, refusal, BLE payload, three rings, 257 program cuts, 6 erase cuts, readback, 310 frames passed')

def background():
    r,c,word,stub,dest=setup(build,('aprslog',))
    c.mem_write(0x40012400,b'\x02')
    c.mem_write(0x40012410,b'\x44\x33\x22\x11')
    stub('KEYBOARD_K10TxKeyDown',lambda:abort)
    def adc(cpu,access,addr,*_):
        nonlocal i
        v=samples[i] if i<len(samples) else 2048
        i+=1
        c.mem_write(addr,struct.pack('<I',v))
    c.hook_add(UC_HOOK_MEM_READ,adc,begin=0x40012450,end=0x40012450)
    for abort,bad,count in ((0,False,1),(0,True,1),(1,False,1)):
        samples=list(afsk(body,bad))
        i=0
        c.reg_write(UC_ARM_REG_SP,0x20004000-768)
        c.reg_write(UC_ARM_REG_LR,RETURN|1)
        c.emu_start(r.sym['watch_packet']|1,RETURN,count=12000000)
        assert c.reg_read(UC_ARM_REG_PC)==RETURN
        assert word(r.sym['aprs_log']+16)==count,(i,len(samples),word(r.sym['aprs_log']+16))
        if abort: assert i==0
        assert word(0x40012410)==0x11223344
    print('ARM home ADC: good FCS, bad FCS and immediate key abort passed')

def fm():
    r,c,word,stub,dest=setup(build,('fmwatch',))
    sample_battery(r)
    ticks=0
    edges=[]
    def key():
        nonlocal ticks
        ticks+=10
        return 13 if ticks>6700 else 19
    stub('key',key)
    stub('app_ticks_ms',lambda:ticks)
    stub('app_bk_read',lambda:2 if 80<=ticks<=90 or 200<=ticks<400 or 1200<=ticks<1400 else 0xffff if ticks==150 else 0)
    stub('app_fm_enter',lambda:edges.append(('FM',ticks)))
    stub('app_fm_exit',lambda:edges.append(('off',ticks)))
    stub('BK4819_PickRXFilterPathBasedOnFrequency')
    launch(r)
    assert edges==[('FM',10),('off',220),('FM',6400),('off',6710)],edges
    print('ARM FM: ignore short pulse / invalid read, priority RX, renewed carrier, delayed resume, EXIT passed')

def ft8():
    from collections import deque
    r,c,word,stub,dest=setup(build,('ft8link',),deque([3000,1000]*320))
    sample_battery(r)
    keys=iter([19,10,19,19,13])
    stub('key',lambda:next(keys))
    stub('app_serial_ctl',lambda:3)
    packets=[]
    def push(port,addr,n,_):
        assert port==0 and n==648
        b=bytes(c.mem_read(addr,n))
        assert b[:4]==b'OF81' and struct.unpack_from('<H',b,4)[0]==len(packets)
        packets.append(b)
        c.reg_write(REGS[0],len(packets)<2)
    r.hook('app_serial_write',push)
    launch(r)
    assert len(packets)==2 and any(packets[0][8:])
    print('ARM FT8: two 320-sample USB blocks, host timeout and EXIT passed')

if __name__=='__main__':
    journal()
    background()
    fm()
    ft8()
