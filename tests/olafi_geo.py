"""Run APRS RX -> GeoNav -> RX via the resident launcher in the built image."""
import itertools
import struct
import sys
from pathlib import Path
from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR
from k10_panel_elf import REGS, RETURN, SCRATCH
from elftools.elf.elffile import ELFFile
from olafi_lcd import OlafiDisplay, png


class AppRadio(OlafiDisplay):
    def write(self, addr, buf, size, append):
        assert not append and (addr == 0xa180 or 0x1a2000 <= addr < 0x1a4000)
        self.writes.append((addr,size))
        self.nor[addr:addr+size] = self.cpu.mem_read(buf, size)


def setup(build, apps, audio=None, *, radio=False):
    r = AppRadio(build)
    cpu = r.cpu
    cpu.mem_map(0xe000e000, 0x1000)
    cpu.mem_map(0x40000000, 0x30000)
    cpu.mem_map(0x50000000, 0x3000)
    def word(addr):
        return int.from_bytes(cpu.mem_read(addr, 4), "little")
    def stub(name, fn=lambda: 0):
        def run(*args):
            cpu.reg_write(REGS[0], fn() or 0)
        r.hook(name, run)
    for i, name in enumerate(apps):
        data = (build/"apps"/(name+".app")).read_bytes()
        n = int.from_bytes(data[8:12], "little")
        base = 0x1a2000 + i*8192
        for off, part in [(0, data[:64]), (256, data[64+n:]), (4096, data[64:64+n])]:
            r.nor[base+off:base+off+len(part)] = part
    dest = int.from_bytes(data[52:56], "little")
    for name in ("app_audio_path", "app_backlight_update", "app_set_af", "SYSTEM_DelayMs",
                 "app_battery_sample", "app_af_capture_open", "app_af_capture_close",
                 "ST7565_BlitScreen", "RADIO_SetupRegisters",
                 "BK4819_ReadRegister", "BK4819_WriteRegister", "app_backlight_on",
                 "app_serial_flush"):
        if radio and name in ("RADIO_SetupRegisters", "BK4819_ReadRegister", "BK4819_WriteRegister"):
            continue
        if name in r.sym:
            stub(name)
    stub("app_af_capture_sample", lambda: audio.popleft() if audio else 2048)
    stub("SCHEDULER_Cycles", itertools.count(0, 5010).__next__)
    stub("KEYBOARD_Poll", lambda: 19)
    stub(next(s for s in r.sym if s.startswith("GPIO_IsPttPressed")))
    def flush(cpu, addr, size, data):
        cpu.ctl_remove_cache(dest, dest+4096)
    a = r.sym["RADIO_SetupRegisters"] & ~1
    cpu.hook_add(UC_HOOK_CODE, flush, begin=a, end=a)
    r.sym["key"] = word(r.sym["app_api"]+44)
    r.call("RADIO_SelectVfos")
    r.call("RADIO_InitInfo", word(r.sym["gRxVfo"]),1000,14464000)
    return r, cpu, word, stub, dest


def sample_battery(r):
    r.set_byte("gBatteryDisplayLevel", 4)
    r.cpu.mem_write(r.sym["gBatteryVoltageAverage"], struct.pack("<H", 785))


def check(build, fix, ambiguous=False):
    r,cpu,word,stub,dest = setup(build,("aprsrx","geonav"))
    sample_battery(r)
    now = 100
    stub("app_ticks_ms", lambda: now)
    live = fix == "fix"
    if fix != "no-fix":
        # A stored point is still usable when the resident timer uses live GPS.
        r.nor[0xa180:0xa1a4] = b"\x03\x00TEST01\x003114.00N\x0012130.00E\0" + bytes(8)
    def gps(lat,lon,*_):
        if live:
            cpu.mem_write(lat, b"3100.00N\0")
            cpu.mem_write(lon, b"12100.00E\0")
        cpu.reg_write(REGS[0], int(live))
    r.hook("K10_GPS_AprsPos", gps)
    sources = []
    markers = []
    def source(cpu, addr, size, data):
        label = bytes(cpu.mem_read(cpu.reg_read(REGS[0]),4))
        if label.startswith(b"~\0"): markers.append(label)
        if label in (b"GPS\0",b"MEM\0"): sources.append(label[:3])
    addr=r.sym["GUI_DisplaySmallest"] & ~1
    cpu.hook_add(UC_HOOK_CODE, source, begin=addr, end=addr)
    low = 0x20004000
    launches = []
    def stack(cpu, addr, size, data):
        nonlocal low
        low = min(low, cpu.reg_read(UC_ARM_REG_SP))
        if addr == dest:
            launches.append(r.byte("gAppLastSlot"))
    cpu.hook_add(UC_HOOK_BLOCK, stack)
    def alignment(cpu, access, addr, size, value, data):
        assert addr % min(size, 4) == 0, (hex(addr), size, hex(cpu.reg_read(UC_ARM_REG_PC)))
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, alignment)
    messages = []
    def handoff(cpu, addr, size, data):
        messages.append(bytes(cpu.mem_read(cpu.reg_read(REGS[1]),cpu.reg_read(REGS[2]))))
    a = r.sym["app_handoff"] & ~1
    cpu.hook_add(UC_HOOK_CODE, handoff, begin=a, end=a)
    # Inject a complete UI frame at the first housekeeping slot, after demodulation.
    with Path("App/apps/aprsrx/aprsrx.elf").open("rb") as stream:
        syms = ELFFile(stream).get_section_by_name(".symtab")
        state = syms.get_symbol_by_name("g")[0]["st_value"]
        r.sym["hdlcBit"] = syms.get_symbol_by_name("hdlcBit")[0]["st_value"]
    def address(name, last):
        return bytes(x<<1 for x in name.ljust(6)) + bytes([96+last])
    packet = address(b"APRS",0)+address(b"TEST01",1)+b"\x03\xf0!3113.82N/12128.42E>Test\x00\x00"
    expected_point=(31*360000+1382*60,121*360000+2842*60)
    if ambiguous:
        # Reconstructed 40 11.??N 116 47.00E, not a capture.
        packet = address(b"TPQQZL",0)+address(b"TEST01",1)+bytes([3,240,96,44,75,28,28,28,49,91,47,0,0])
        expected_point=(40*360000+1150*60,116*360000+4750*60)
    keys = iter([19,10,19,19,19,13,19,10,19,13,19,13])
    checks = 0
    screens = []
    def key():
        nonlocal checks, now, live
        k = next(keys)
        if len(launches) == 1 and k == 19:
            history = word(state+28)
            frame = word(history)
            for i,body in enumerate([packet.replace(address(b"TEST01",1),address(b"NEW",1)),packet]):
                cpu.mem_write(history+4*i,struct.pack("<I",frame+80*i))
                cpu.mem_write(frame+80*i, struct.pack("<Hh",len(body),-93-i)+body)
            cpu.mem_write(history+796,struct.pack("<II",now,now-50))
            cpu.mem_write(state+3,b"\2\1")
            cpu.mem_write(state+12,struct.pack("<HHH",1,0,123))
        if len(launches) in (3,5) and k==19:
            assert bytes(cpu.mem_read(state+3,2)) == b"\2\1"
            assert struct.unpack("<HHH",cpu.mem_read(state+12,6))[::2] == (1,123)
            frame=word(word(state+28)+4)
            assert cpu.mem_read(frame+4,len(packet))==packet
        if k == 10 or (len(launches)==5 and k==13):
            assert cpu.mem_read(word(state+32)+30, 1)[0] & 1
            screens.append(r.frame())
        if len(launches)==2:
            if checks==0:
                png(build/"screens"/("geo-"+fix+("-approx" if ambiguous else "")+".png"),r.frame())
                assert sources == {"fix":[b"GPS"], "saved":[b"MEM"], "no-fix":[]}[fix]
            if checks==1:
                assert sources[-1]==b"GPS"
            if checks==2 and fix!="no-fix":
                assert sources[-1]==b"MEM"
            live = checks==0
            now += 1010
            checks += 1
        return k
    stub("key",key)
    cpu.reg_write(REGS[0],0)
    # Reserve 768 bytes for main, dispatch, MENU_ProcessKeys and APP_MenuOpen.
    cpu.reg_write(UC_ARM_REG_SP, 0x20004000 - 768)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    try:
        cpu.emu_start(r.sym["APP_LaunchOverlay"] | 1, RETURN, count=10000000)
        assert cpu.reg_read(UC_ARM_REG_PC) == RETURN and cpu.reg_read(REGS[0]) == 0
        assert launches == [0,1,0,1,0], launches
        # Auto source can change after a fix is lost. Only the RX source field changes.
        assert len({x[:940]+x[976:] for x in screens})==1
        if fix=="fix" and not ambiguous:
            png(build/"screens"/"olafi-aprs-rx.png",screens[0])
        assert len(messages)==4 and len(set(messages))==1 and messages[0].startswith(b"TEST01")
        assert struct.unpack_from("<ii",messages[0],12)==expected_point
        assert bool(messages[0][30]&4)==bool(markers)==ambiguous
        assert low-r.sym["_ebss"] >= 384, "insufficient IRQ headroom"
    finally:
        print(launches, "low SP",hex(low), "headroom", low-r.sym["_ebss"], "pc",hex(cpu.reg_read(UC_ARM_REG_PC)), "lr",hex(cpu.reg_read(UC_ARM_REG_LR)))


    # Execute the receiver's real HDLC closing flag, duplicate suppression
    # and ring insertion on a mix of odd, even and full AX.25 lengths.
    stub("app_rssi_dbm",lambda: 0xffffffa0)
    raw=(build/"apps/aprsrx.app").read_bytes()
    size=int.from_bytes(raw[8:12],"little")
    cpu.mem_write(dest,raw[64:64+size].ljust(4096,bytes(1)))
    cpu.ctl_remove_cache(dest, dest+4096)
    history, arena = SCRATCH+400, SCRATCH+420
    for off, ptr in [(20,r.sym["app_api"]), (28,history), (32,SCRATCH+360)]:
        cpu.mem_write(state+off,struct.pack("<I",ptr))
    cpu.mem_write(history,struct.pack("<I",arena))
    expected = []
    times=[]
    for number,n in enumerate([45,46,47,48,49]*5+[330,330,330,327,45,46]*4,1):
        now+=1000
        cpu.mem_write(r.sym["gGlobalSysTickCounter"],struct.pack("<I",now//10))
        times.insert(0,now)
        body = packet[:16]+bytes([number])*(n-16)
        for crc in (0,0xf0b8,0xf0b8):
            slicer = bytearray(23)
            struct.pack_into("<HH",slicer,8,n,crc)
            slicer[15],slicer[19] = 0xfc,1
            cpu.mem_write(SCRATCH,bytes(slicer)+body)
            r.call("hdlcBit",SCRATCH,0)
            assert cpu.mem_read(state+16,1)[0] == number-int(crc==0)
        expected.insert(0,body)
        count=cpu.mem_read(state+3,1)[0]
        assert 1<=count<=5 and (number>25 or count==min(number,5))
        for i in range(count):
            assert word(history+796+4*i)==times[i]
            frame = word(history+4*i)
            assert frame%2==0 and arena<=frame<=arena+768-4-len(expected[i])
            assert cpu.mem_read(frame+4,len(expected[i]))==expected[i]


def fcs(frame):
    crc=0xffff
    for byte in frame:
        crc^=byte
        for _ in range(8):
            crc=(crc>>1)^(0x8408 if crc&1 else 0)
    return crc^0xffff


def afsk(frame, corrupt=False):
    """Generate Bell 202 audio, including NRZI, stuffing and X.25 FCS."""
    import math
    flag=[0,1,1,1,1,1,1,0]
    bits=flag*20
    ones=0
    for byte in frame+struct.pack("<H",fcs(frame)^int(corrupt)):
        for i in range(8):
            bit=(byte>>i)&1
            bits.append(bit)
            ones=ones+1 if bit else 0
            if ones==5:
                bits.append(0)
                ones=0
    phase=acc=0
    hz=1200
    for bit in bits+flag*5:
        if not bit:
            hz=3400-hz
        acc+=8000
        while acc>=1200:
            phase+=math.tau*hz/8000
            yield 2048+int(1350*math.sin(phase))
            acc-=1200


def tracking(build,with_log=False):
    """Feed audio at the ADC boundary while GeoNav is on screen."""
    from collections import deque
    audio=deque()
    r,cpu,word,stub,dest=setup(build,("aprsrx","geonav"),audio)
    sample_battery(r)
    if with_log:
        log=r.sym['aprs_log']
        cpu.mem_write(log+20,b"\1\1")
        r.set_byte("gOn",1)
        r.set_byte("gBleLinked",1)
        stub("K10_Clock_Utc",lambda:1739999900)
        def program(addr,ptr,n,_):
            assert 0x160000<=addr<addr+n<=0x16f000
            r.nor[addr:addr+n]=cpu.mem_read(ptr,n)
        r.hook("SectorProgram",program)
        low=0x20004000
        def watch(cpu,*args):
            nonlocal low
            low=min(low,cpu.reg_read(UC_ARM_REG_SP))
        cpu.hook_add(UC_HOOK_MEM_WRITE,watch,begin=r.sym["_ebss"]-512,end=low-1)
    now=100
    stub("app_ticks_ms",lambda:now)
    stub("app_rssi_dbm",lambda:0xffffffa0)
    r.nor[0xa180:0xa1a4]=b"\x03\x00TEST01\x003114.00N\x0012130.00E\0"+bytes(8)
    def addr(call,ssid=0,last=False):
        return bytes(c<<1 for c in call.ljust(6))+bytes([96+ssid*2+last])
    def frame(call=b"TEST01",ssid=9,info=b"!3115.10N/12130.50E>New",dest=b"APRS"):
        return addr(dest)+addr(call,ssid,True)+b"\x03\xf0"+info
    first=frame(info=b"!3113.82N/12128.42E>Old")+b"\x00\x00"
    frames=[frame(b"OTHER",info=b"!3114.30N/12128.70E>W"),frame(ssid=1,info=b"!3113.10N/12129.50E>S"),frame(info=b"!3161.00N/12130.00E>Bad"),
            frame(info=b">text"),frame(),frame(info=b"=3117.00N/12132.00E>BadCRC"),
            frame(dest=b"311TP0",info=bytes([96,49,58,78,29,30,31,62,47])),frame(b"ABC123",15,info=b"!3115.10N/12129.90E>N"),
            frame(dest=b"311TP0",info=bytes([96,49,58,78,29,30,31,62,47]))]
    with Path("App/apps/aprsrx/aprsrx.elf").open("rb") as stream:
        state=ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name("g")[0]["st_value"]
    labels={}
    def tiny(cpu,addr,size,data):
        if r.byte("gAppLastSlot")==1 and cpu.reg_read(REGS[3]):
            x=cpu.reg_read(REGS[1])
            label=bytes(cpu.mem_read(cpu.reg_read(REGS[0]),12)).split(b"\0")[0]
            labels[x]=label
            assert x+len(label)*4 <= {0:10,10:48,48:62,62:83,83:111}[x],(x,label)
    a=r.sym["GUI_DisplaySmallest"]&~1
    cpu.hook_add(UC_HOOK_CODE,tiny,begin=a,end=a)
    key_steps=iter([(1,b"TEST01-9"),(19,b"TEST01-9"),(1,b"TEST01-9"),(19,b"TEST01-9"),(11,b"TEST01-9"),(11,b"ABC123-15"),(19,b"ABC123-15"),
                    (12,b"ABC123-15"),(19,b"TEST01-9"),(12,b"TEST01-9"),
                    (19,b"OTHER-9"),(12,b"OTHER-9"),(19,b"TEST01-1"),
                    (12,b"TEST01-1"),(19,b"ABC123-15"),(12,b"ABC123-15"),
                    (19,b"TEST01-9"),(13,b"TEST01-9")])
    started=returned=step=0
    screens=[]
    handoffs=[]
    def handoff(cpu,addr,size,data):
        handoffs.append(bytes(cpu.mem_read(cpu.reg_read(REGS[1]),32)))
    a=r.sym["app_handoff"]&~1
    cpu.hook_add(UC_HOOK_CODE,handoff,begin=a,end=a)
    def key():
        nonlocal started,returned,step,now
        if r.byte("gAppLastSlot")==0:
            if not started:
                history=word(state+28)
                cpu.mem_write(word(history),struct.pack("<Hh",len(first),-93)+first)
                cpu.mem_write(history+796,struct.pack("<I",now))
                cpu.mem_write(state+3,b"\1\0")
                cpu.mem_write(state+16,b"\1\0")
                started=1
                return 19
            if not screens: return 10
            returned+=1
            if returned==1:
                assert cpu.mem_read(state+3,2)==b"\5\0"
                assert cpu.mem_read(state+16,2)==b"\x09\0"
                hist=word(state+28)
                for j,idx in enumerate([8,7,6,4,3]):
                    assert cpu.mem_read(word(hist+4*j)+4,len(frames[idx]))==frames[idx]
                return 19
            return 13
        now+=50
        cpu.mem_write(r.sym["gGlobalSysTickCounter"],struct.pack("<I",now//10))
        if audio: return 19
        if step==len(frames):
            k,expected=next(key_steps)
            assert labels[10]==expected,(k,labels)
            if len(screens)==len(frames):
                assert labels[62]==b"0s", labels
                screens.append(r.frame())
                now+=9999000
            elif k==1:
                png(build/"screens"/"geo-team.png",r.frame())
            elif expected==b"ABC123-15" and k==11:
                assert labels[62]==b"9999s",labels
                png(build/"screens"/"geo-max.png",r.frame())
            return k
        screens.append(r.frame())
        if step==7: now+=4000
        if step==8: assert labels[62]==b"4s",labels
        cpu.mem_write(r.sym["gGlobalSysTickCounter"],struct.pack("<I",now//10))
        audio.extend(afsk(frames[step],step==5))
        audio.extend([2048]*600)
        step+=1
        return 19
    stub("key",key)
    cpu.reg_write(REGS[0],0)
    cpu.reg_write(UC_ARM_REG_SP,0x20004000-768)
    cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
    cpu.emu_start(r.sym["APP_LaunchOverlay"]|1,RETURN,count=50000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==RETURN and returned==2,(step,returned,hex(cpu.reg_read(UC_ARM_REG_PC)))
    png(build/"screens"/"geo-live.png",screens[8])
    screens=[s[128:] for s in screens]
    assert len(screens)==10 and screens[0]!=screens[1]!=screens[2]==screens[3]==screens[4]
    assert screens[4]!=screens[5]==screens[6]!=screens[7]!=screens[8]==screens[9]
    assert len(handoffs)==2 and all(m.startswith(b"TEST01-9\0") for m in handoffs)
    assert struct.unpack_from("<ii",handoffs[1],12)==(31*360000+1400*60,121*360000+3050*60)
    assert not r.writes
    if with_log:
        print("GeoNav with BLE and log: stack margin",low-r.sym["_ebss"],"bytes, frames",len(r.replies))
        assert low-r.sym["_ebss"]>=384
        assert len(r.replies)==word(log+16)==word(log+4)+word(log+8)==8
    print("Live ADC: SSID, invalid position, text, FCS, plain and Mic-E movement, history wrap and EXIT passed")


def usb_exit(build):
    """A wrapped Studio hello must release the overlay before NOR access."""
    r,cpu,word,stub,dest=setup(build,("aprsrx","geonav"))
    body=struct.pack("<HHIII",0x02bc,12,1234,0,0)
    packet=b"\xab\xcd\x10\x00"+body+struct.pack("<H",fcs(body))+b"\xdc\xba"
    start=248
    def inject(data):
        cpu.mem_write(r.sym["VCP_ReadIndex"],struct.pack("<H",start))
        for i,b in enumerate(data):
            cpu.mem_write(r.sym["VCP_RxBuf"]+((start+i)%256),bytes([b]))
        cpu.mem_write(r.sym["VCP_RxBufPointer"],struct.pack("<I",(start+len(data))%256))
    r.set_byte("studio_can_exit",1)
    for data in (packet[:-1],packet[:9]+b"X"+packet[10:]):
        inject(data)
        assert r.call("key")!=13 and not r.byte("gAppVfoExit")
    inject(packet)
    assert r.call("APP_LaunchOverlay",0)==0 and r.byte("gAppVfoExit")
    assert r.byte("VCP_ReadIndex")==start and not r.writes
    assert r.call("UART_IsCommandAvailable",1)==1
    assert r.byte("VCP_ReadIndex")==16
    r,cpu,word,stub,dest=setup(build,("aprstx",))
    def unexpected_tx():
        raise AssertionError("Studio handshake must not start a beacon")
    stub("RADIO_SetTxParameters",unexpected_tx)
    inject(packet)
    assert r.call("APP_LaunchOverlay",0)==0 and r.byte("gAppVfoExit")
    assert r.call("UART_IsCommandAvailable",1)==1
    print("Studio hello: partial, bad CRC, wrapped, RX/TX exit and main-loop consumption passed")


def idle_clock(cpu,raw):
    """Model a 10 ms wake. The CPU emulator does not run SysTick in WFI."""
    dest=int.from_bytes(raw[52:56],"little")
    code=raw[64:64+int.from_bytes(raw[8:12],"little")]
    pc=dest+code.index(b"\xbf\xf3\x4f\x8f\x30\xbf")+4
    clock=[100]
    def wake(cpu,addr,*_):
        if bytes(cpu.mem_read(addr,2))==b"\x30\xbf":
            clock[0]+=10
            cpu.reg_write(UC_ARM_REG_PC,(addr+2)|1)
    cpu.hook_add(UC_HOOK_CODE,wake,begin=pc,end=pc)
    return clock


def shared_position(build):
    import zlib
    r,cpu,word,stub,dest=setup(build,("aprstx","aprsedit"))
    clock=idle_clock(cpu,(build/"apps/aprstx.app").read_bytes())
    stub("app_ticks_ms",lambda:clock[0])
    # No real TX access, including on erroneous beacon attempts.
    def forbidden(*args):
        raise AssertionError("unexpected TX")
    r.hook("RADIO_SetTxParameters",forbidden)
    with Path("App/apps/aprstx/aprstx.elf").open("rb") as f:
        g=ELFFile(f).get_section_by_name(".symtab").get_symbol_by_name("g")[0]["st_value"]
    base=0x1a2000
    n=int.from_bytes(r.nor[base+60:base+62],"little")
    assets=base+256
    r.nor[assets+110:assets+117]=b"\x06N0CALL"
    def update_crc():
        struct.pack_into("<H",r.nor,base+62,zlib.crc32(r.nor[assets:assets+n])&65535)
    update_crc()
    original=bytes(r.nor[assets:assets+117])
    packets=[]
    timers=[]
    def key():
        if r.byte("gAppLastSlot")==0:
            packets.append(bytes(cpu.mem_read(word(g+24),cpu.mem_read(g,1)[0])))
            timers.append((cpu.mem_read(g+17,1)[0],word(g+40)-clock[0]+(40 if packets[1:] else 0)))
        return next(keys)
    stub("key",key)
    def run(presses):
        nonlocal keys
        keys=iter([v for k in presses for v in (k,19)])
        packets.clear()
        timers.clear()
        cpu.ctl_remove_cache(dest,dest+4096)
        cpu.reg_write(REGS[0],0)
        cpu.reg_write(UC_ARM_REG_SP,0x20004000-768)
        cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
        cpu.emu_start(r.sym["APP_LaunchOverlay"]|1, RETURN, count=8000000)
        assert cpu.reg_read(UC_ARM_REG_PC)==RETURN and not cpu.reg_read(REGS[0]),(hex(cpu.reg_read(UC_ARM_REG_PC)),cpu.reg_read(REGS[0]))
        assert list(keys)==[19]
    keys=iter(())
    run([13])
    assert packets==[b""] and r.nor[0xa182:0xa189]==b"N0CALL\0"
    assert r.writes.count((0xa180,140))==1
    r.writes.clear()
    old=b"\x03\x01TEST01\x003823.12N\x0010454.56W\0"+struct.pack("<BBHI",6,1,60,14464000)
    r.nor[0xa180:0xa1a4]=old
    r.set_byte("profile",0)
    run([3]*10+[3,15,3,13])
    assert b"!3823.12N/10454.56W" in packets[0],packets
    assert [timers[i] for i in (0,1,3,5,7,9,11,13,15,17,19,21,25)]==[
        (i,sec*1000) for i,sec in zip([0,8,6,7,9,1,2,3,4,5,0,8,0],
                                     [0,3,5,10,30,60,300,900,1800,3600,0,3,0])],timers
    down=next(k for k in (11,12) if r.call("app_nav_dir",k)==1)
    run([0,down,down,10,9,13,13,13])  # cancel a field
    assert bytes(r.nor[0xa180:0xa1a4])==old
    run([0,down,down,10,3,1,1,3,8,2,14,10,down,10,1,2,1,2,8,4,2,14,10,13,13])
    assert b"!3113.82S/12128.42E" in packets[-1],packets
    expected=old[:9]+b"3113.82S\x0012128.42E\0"+old[28:]
    assert bytes(r.nor[0xa180:0xa1a4])==expected
    assert r.writes.count((0xa180,140))==1
    assert r.nor[assets:assets+7]==original[:7] and r.nor[assets+21:assets+117]==original[21:]
    r.set_byte("profile",0)
    assert r.call("K10_APRS_ReadPosition",SCRATCH,0)==1
    assert cpu.mem_read(SCRATCH,19)==expected[9:28]
    cpu.mem_write(SCRATCH,b"9161.00N\x0018100.00E\0")
    assert not r.call("K10_APRS_StagePosition",SCRATCH)
    run([13])
    assert b"!3113.82S/12128.42E" in packets[-1]
    print("APRS TX 10 intervals, #3, Edit cancel/save, shared S/E coordinates, reload and profile isolation passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]), "fix", True)
    usb_exit(Path(sys.argv[1]))
    tracking(Path(sys.argv[1]))
    tracking(Path(sys.argv[1]),with_log=True)
    shared_position(Path(sys.argv[1]))
    for fix in ("fix","no-fix","saved"):
        check(Path(sys.argv[1]), fix)
