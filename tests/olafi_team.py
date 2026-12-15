"""Built-in APRS to both overlays, source keys and local message editing on ARM."""
from pathlib import Path
import struct
import sys
from unicorn import UC_HOOK_CODE, UC_HOOK_BLOCK
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
from olafi_geo import setup, sample_battery, png, REGS, RETURN, SCRATCH


def check(build):
    r,cpu,word,stub,dest=setup(build,("aprsrx","geonav"))
    sample_battery(r)
    cpu.mem_map(0x48000000,0x3000)
    cpu.mem_write(0x40012400,b"\x02")
    r.nor[0xa180:0xa1a4]=b"\x03\x00TEST01\x003114.00N\x0012130.00E\0"+bytes(8)
    pack=(build/"OlafiLCD.bin").read_bytes()
    r.nor[0x102000:0x102000+len(pack)]=pack
    r.call("ZH_RefreshLanguage")
    clock=0
    def advance(cpu,*_):
        nonlocal clock
        clock+=1
        cpu.mem_write(r.sym["gGlobalSysTickCounter"],struct.pack("<I",clock))
    def watch(name,fn):
        a=r.sym[name]&~1
        cpu.hook_add(UC_HOOK_CODE,fn,begin=a,end=a)
    watch("SCHEDULER_Cycles",advance)
    live=True
    def gps(lat,lon,*_):
        if live:
            cpu.mem_write(lat,b"3114.10N\0")
            cpu.mem_write(lon,b"12130.10E\0")
        cpu.reg_write(REGS[0],int(live))
    r.hook("K10_GPS_AprsPos",gps)
    def addr(call,ssid=0,last=False):
        return bytes(c<<1 for c in call.ljust(6))+bytes([96+ssid*2+last])
    def packet(i):
        loc=[b"",b"3115.10N/12131.10E",b"3112.80N/12131.40E",b"3112.40N/12129.60E",
             b"3114.00N/12128.50E",b"3115.40N/12129.40E"][i]
        return addr(b"APRS")+addr(b"TEAM",i,True)+b"\x03\xf0!"+loc+b">New\0\0"
    frames=[packet(i) for i in [1,2,3,4,5,5,5,5,5,5]]
    def sample(rx,adc,out,*_):
        n=0
        if frames:
            packet=frames.pop(0)
            cpu.mem_write(rx,packet)
            cpu.mem_write(out,b"TEAM-5\0")
            n=len(packet)
        cpu.reg_write(REGS[0],n)
    r.hook("aprs_receive_sample",sample)
    launches=[]
    low=0x20004000
    def stack(cpu,addr,*_):
        nonlocal low
        low=min(low,cpu.reg_read(UC_ARM_REG_SP))
        if addr==dest: launches.append(r.byte("gAppLastSlot"))
    cpu.hook_add(UC_HOOK_BLOCK,stack)
    def panel():
        if launches: return 19
        if frames or clock==0: return 19
        return next(open_keys)
    open_keys=iter([10,19,19,19])
    stub("KEYBOARD_GetKey",panel)
    labels={}
    def label(cpu,*_):
        x=cpu.reg_read(REGS[1])
        text=bytes(cpu.mem_read(cpu.reg_read(REGS[0]),20)).split(b"\0")[0]
        labels[x,cpu.reg_read(REGS[2])]=text
    watch("GUI_DisplaySmallest",label)
    geo=iter([1,19,0,19,0,19,13])
    rx=iter([19,0,19,0,19,3,19,13])
    def key():
        nonlocal live
        if r.byte("gAppLastSlot")==1:
            if len(launches)==4:
                assert labels[10,1]==b"TEAM-5" and labels[48,1]==b"MEM",labels
                return 13
            k=next(geo)
            if k==1:
                assert labels[10,1]==b"TEAM-5" and labels[48,1]==b"GPS",labels
            elif k==0 and live:
                assert [labels[68,3+10*i] for i in range(5)]==[b"TEAM-%d"%i for i in range(1,6)]
                png(build/"screens"/"geo-five.png",r.frame())
                assert labels[83,1].startswith(b"79%")
                cpu.mem_write(r.sym["gBatteryVoltageAverage"],struct.pack("<H",730))
                live=False
            elif k==0:
                assert labels[48,1]==b"MEM" and labels[83,1].startswith(b"30%")
            elif k==13:
                assert labels[48,1]==b"GPS"
            return k
        k=next(rx)
        if k==0:
            assert labels[44,49] in (b"0:GPS?",b"0:A MEM"),labels
        elif k==13:
            assert labels[44,49]==b"0:MEM" and labels[82,49]==b"30%"
        return k
    stub("key",key)
    cpu.reg_write(UC_ARM_REG_SP,0x20004000-768)
    cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
    cpu.emu_start(r.sym["K10_APRS_Page"]|1,RETURN,count=12000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==RETURN and launches==[0,1,0,1,0],(launches,clock)
    assert low-r.sym["_ebss"]>=384,low-r.sym["_ebss"]
    assert not r.writes
    print("Resident MENU, five SSIDs despite repeated packets, GPS/MEM/AUTO, EXIT passed. IRQ headroom",low-r.sym["_ebss"])


def editor(build):
    r,cpu,word,stub,dest=setup(build,("aprsrx",))
    cpu.mem_map(0x48000000,0x3000)
    keys=iter([19,2,19,2,14,3,14,9,12,8,15,10])
    stub("KEYBOARD_GetKey",lambda:next(keys))
    stub("K10_GPS_Service10ms")
    cpu.mem_write(SCRATCH,b"\0"*68)
    cpu.mem_write(SCRATCH+80,b"Message\0MENU SEND  EXIT\0")
    assert r.call("edit_text",SCRATCH+80,SCRATCH,67,SCRATCH+88)
    assert cpu.mem_read(SCRATCH,4)==b"Bd9\0",cpu.mem_read(SCRATCH,5)
    png(build/"screens"/"aprs-message.png",r.frame())
    print("Message ABC/abc/123, cursor insertion and deletion passed")


if __name__=="__main__":
    editor(Path(sys.argv[1]))
    check(Path(sys.argv[1]))
