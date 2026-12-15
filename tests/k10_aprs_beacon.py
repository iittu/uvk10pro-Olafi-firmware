"""Exercise the linked K10 editor, v1 migration and beacon scheduler without transmitting."""
import struct
import sys
from pathlib import Path
from k10_panel_elf import REGS, SCRATCH, layout
from k10_zh_ui import Display


def run(build):
    from olafi_lcd import OlafiDisplay
    olafi = (build / "OlafiLCD.bin").exists()
    class APRSRadio(OlafiDisplay if olafi else Display):
        def write(self, addr, src, size, append):
            assert (addr, size, append) == (0xa180, 140 if olafi else 36, 0)
            self.nor[addr:addr+size] = self.cpu.mem_read(src, size)
    r = APRSRadio(build) if olafi else APRSRadio(build, b"")
    if olafi:
        r.cpu.mem_map(0x50000000,0x3000)
        for gpio in (0x50000410,0x50000810):
            r.cpu.mem_write(gpio,bytes([255]*4))
        r.cpu.mem_map(0x40000000,0x30000)  # GNSS UART and DMA
        r.hook("BK4819_WriteRegister", lambda *_: None)
        r.hook("UART_Send", lambda *_: None)
        r.hook("SYSTEM_DelayMs", lambda *_: None)
        r.hook("SYSTICK_DelayUs", lambda *_: None)
    def symbol(name):
        return next(k for k in r.sym if k == name or k.startswith(name + "."))
    def put(name, value, fmt="<I"):
        r.cpu.mem_write(r.sym[symbol(name)], struct.pack(fmt, value))
    def profile():
        return bytes(r.cpu.mem_read(r.sym[symbol("profile")],36))
    r.cpu.mem_write(r.sym["gK10English"], b"\x01")
    tick = lambda v: put("gGlobalSysTickCounter", v)
    tick(100)
    r.nor[0xa180:0xa19c] = b"\x01\x00TEST01\x00" + bytes(19)
    r.call(symbol("beacon_due"), 0)
    assert profile()[:9] == b"\x03\x00TEST01\x00" and profile()[30:32] == bytes(2)
    r.hook("KEYBOARD_GetKey",lambda *_:r.cpu.reg_write(REGS[0],next(keys)))
    keys = iter([19, 13])
    r.call(symbol("edit_position"))
    assert profile()[9:28] == bytes(19) and r.nor[0xa180] == 1
    keys = iter([19, 10, 13])  # a blank draft cannot accidentally select 0N/0E
    r.call(symbol("edit_position"))
    assert profile()[9:28] == bytes(19) and r.nor[0xa180] == 1
    keys = iter([19] + [key for digit in "3113821212842" for key in (int(digit), 19)] + [10])
    r.call(symbol("edit_position"))
    assert profile()[1:2] == b"\x01" and profile()[9:28] == b"3113.82N\x0012128.42E\x00"
    keys = iter([19, 9, 19, 9, 10, 13])  # 99 degrees, then cancel
    r.call(symbol("edit_position"))
    assert profile()[9:16] == b"3113.82"
    keys = iter([19, 15] + [19, 12]*6 + [15, 10])
    r.call(symbol("edit_position"))
    assert profile()[16] == ord("S") and profile()[26] == ord("W")
    assert r.nor[0xa180:0xa1a4] == profile()
    put("profile",0,"<B")
    r.call(symbol("beacon_due"),0)
    assert profile()[16] == ord("S") and profile()[26] == ord("W")

    def word(address):
        return struct.unpack("<I",r.cpu.mem_read(address,4))[0]
    def pointer(name):
        return word(r.sym[name])
    current, rx, tx = [SCRATCH + offset for offset in (128,256,384)]
    freq = 14439000
    ptx, power, bw = layout(build, ["offsetof(VFO_Info_t,pTX)",
        "offsetof(VFO_Info_t,OUTPUT_POWER)", "offsetof(VFO_Info_t,CHANNEL_BANDWIDTH)"])
    for name,addr in (("gCurrentVfo",current),("gRxVfo",rx),("gTxVfo",tx)):
        put(name,addr)
        r.cpu.mem_write(addr+ptx,struct.pack("<I",addr))
        r.cpu.mem_write(addr,struct.pack("<I",freq))
    r.cpu.mem_write(tx+power,b"\x06")
    r.cpu.mem_write(tx+bw,b"\x01")

    # Upgrade each v2 cadence, retaining position, callsign and frequency.
    for index,seconds in enumerate((0,60,300,600,1800)):
        legacy=bytearray(profile())
        legacy[0]=2
        struct.pack_into("<B3xI",legacy,28,index,freq)
        r.nor[0xa180:0xa1a4]=legacy
        put("profile",0,"<B")
        r.call(symbol("beacon_due"),0)
        assert struct.unpack_from("<HI",profile(),30)==(seconds,freq)
        assert profile()[1:28]==legacy[1:28]
    def edit(presses):
        nonlocal keys
        keys=iter([event for key in presses for event in (19,key)])
        r.call(symbol("edit_interval"))
    if olafi:
        from olafi_lcd import RESOURCE, png
        pack=(build/"OlafiLCD.bin").read_bytes()
        r.nor[RESOURCE:RESOURCE+len(pack)]=pack
        r.call("ZH_RefreshLanguage")
    for seconds in (5, 10, 3600):
        edit([int(digit) for digit in str(seconds)] + [10])
        put("profile",0,"<B")
        r.call(symbol("beacon_due"),0)
        assert struct.unpack_from("<H",profile(),30)[0] == seconds
    for invalid in ([4], [3,6,0,1]):
        edit(invalid + [10,13])
        assert struct.unpack_from("<H",profile(),30)[0] == 3600
    edit([4,2,10])  # 42 seconds, on the original FM channel
    assert struct.unpack_from("<BBHI",profile(),28)==(6,1,42,freq)
    if olafi:
        (build/"screens").mkdir(exist_ok=True)
        png(build/"screens"/"olafi-aprs-timer.png",r.frame())
    saved=profile()
    edit([1,10,13])  # out of range, cancel
    assert saved==profile() and r.nor[0xa180:0xa1a4]==saved
    put("profile",0,"<B")
    r.call(symbol("beacon_due"),0)
    assert profile()==saved

    # Switch to a different voice frequency with three distinct VFO pointers.
    for addr in (current,rx,tx):
        r.cpu.mem_write(addr,struct.pack("<I",43880000))
    r.hook("SCANNER_IsScanning",lambda *_:r.cpu.reg_write(REGS[0],0))
    busy_original=busy_target=denied=False
    attempts=[]
    setups=[]
    def registers(*_):
        target=pointer("gRxVfo")!=rx
        r.cpu.reg_write(REGS[0],2 if (busy_target if target else busy_original) else 0)
    r.hook("BK4819_ReadRegister",registers)
    def radio_setup(*_):
        vfo=pointer("gRxVfo")
        setups.append(word(word(vfo+ptx)))
    r.hook("RADIO_SetupRegisters",radio_setup)
    r.hook("BK4819_SetAF",lambda *_:None)
    expected_lat, expected_lon = b"3113.82S", b"12128.42W"
    def transmit(frame,n,*_):
        vfo=pointer("gCurrentVfo")
        assert vfo==pointer("gRxVfo")==pointer("gTxVfo")
        assert word(word(vfo+ptx))==freq
        assert r.cpu.mem_read(vfo+power,1)[0]==6
        assert r.cpu.mem_read(vfo+bw,1)[0]==1
        data=bytes(r.cpu.mem_read(frame,n))
        assert n==38 and expected_lat in data and expected_lon in data
        attempts.append(data)
        r.cpu.reg_write(REGS[0],SCRATCH if denied else 0)
    r.hook(symbol("transmit"),transmit)
    def service(t,page=0):
        nonlocal keys
        keys=iter([19]*4)
        tick(t)
        r.call(symbol("beacon_due"),page)
        assert [pointer(n) for n in ("gCurrentVfo","gRxVfo","gTxVfo")]==[current,rx,tx]
        assert [word(a) for a in (current,rx,tx)]==[43880000]*3

    service(4299)
    busy_original=True
    service(4300)
    busy_original=False
    for flag in ("gPttIsPressed","gFlagPrepareTX","gScanStateDir","gMonitor","gCssBackgroundScan",
                 "g_SquelchLost","gSerialConfigCountDown_500ms","gSetting_KILLED","gWakeUp"):
        if flag in r.sym:
            put(flag,1,"<B")
            service(4301)
            put(flag,0,"<B")
    put("gScreenToDisplay",2,"<B")  # another modal screen
    service(4302)
    put("gScreenToDisplay",1,"<B")  # settings menu remains open
    assert not attempts and not setups
    busy_target=True
    service(4303)
    assert not attempts and setups==[freq,43880000]
    busy_target=False
    denied=True
    service(4802)
    assert not attempts
    service(4803)
    assert len(attempts)==1 and setups[-2:]==[freq,43880000]
    denied=False
    service(5303)
    assert len(attempts)==2
    service(5304,1)
    assert len(attempts)==2
    service(9503,1)
    assert len(attempts)==3
    put("last_beacon",0xffffff00)
    put("last_attempt",0xffffff00)
    put("gScreenToDisplay",0,"<B")
    service((0xffffff00 + 4200) & 0xffffffff)
    assert len(attempts)==4

    if olafi:
        r.cpu.mem_write(r.sym[symbol("profile")]+1,b"\0")
        r.call("K10_GPS_Service10ms")
        assert r.byte("gApplied")==1
        service(12000)
        assert len(attempts)==4   # no fresh live GPS fix, timer stays due
        expected_lat,expected_lon=b"3823.12N",b"10454.56W"
        payload=b"GPRMC,121212,A,3823.1234,N,10454.5678,W,0,0,121226"
        checksum=0
        for byte in payload: checksum ^= byte
        sentence=b"$"+payload+f"*{checksum:02X}\r\n".encode()
        r.cpu.mem_write(r.sym["UART_DMA_Buffer"],sentence)
        r.cpu.mem_write(0x40020020,struct.pack("<I",256-len(sentence)))  # DMA1 channel 2 CNDTR
        r.call("K10_GPS_Service10ms")
        service(12001)
        assert len(attempts)==5
        edit([0,10])
        r.call("K10_GPS_Service10ms")
        assert r.byte("gApplied")==0 and profile()[30:32]==bytes(2)
    # On the saved position, a new timer must wait a full interval.
    r.cpu.mem_write(r.sym[symbol("profile")]+1,b"\x01")
    expected_lat, expected_lon = b"3113.82S", b"12128.42W"
    freq = 43880000
    for seconds in (5, 10):
        tick(20000)
        edit([int(digit) for digit in str(seconds)] + [10])
        before = len(attempts)
        service(20000 + seconds*100 - 1)
        assert len(attempts) == before
        service(20000 + seconds*100)
        assert len(attempts) == before + 1
    print("APRS editor, v1/v2 migration, interval persistence, GPS ownership, "
          "PTT/busy/scan guards, cross-VFO frequency/power/restore, retry and wrap passed")


if __name__=="__main__":
    run(Path(sys.argv[1]))
