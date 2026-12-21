"""Exercise both real APRS overlays and the resident page, with RF disabled."""
import struct
import sys
import zlib
from pathlib import Path

from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR
from olafi_geo import setup, idle_clock, fcs, png, sample_battery, REGS, RETURN, SCRATCH

STATION = 0xa180
TX = 0x1a2000
MENU, EXIT, STAR, DEL, RELEASE = 10, 13, 14, 15, 19


def check(build):
    r, cpu, word, stub, dest = setup(build, ("aprstx", "aprsedit"))
    sample_battery(r)
    cpu.mem_map(0x48000000, 0x3000)
    cpu.mem_write(0x40012400, b"\x02")
    r.set_byte("gK10English", 1)
    r.set_byte("gSetting_k10_gps", 0)
    clock = idle_clock(cpu, (build/"apps/aprstx.app").read_bytes())
    stub("app_ticks_ms", lambda:clock[0])
    def forbidden(*args):
        raise AssertionError("RF must stay off")
    r.hook("RADIO_SetTxParameters", forbidden)
    stub("UART_Send")
    down = next(k for k in (11,12) if r.call("app_nav_dir", k)==1)
    back = 23-down
    low = 0x20004000
    def stack(cpu, addr, *_):
        nonlocal low
        low = min(low, cpu.reg_read(UC_ARM_REG_SP))
    cpu.hook_add(UC_HOOK_BLOCK, stack)
    def advance(cpu,*_):
        cpu.mem_write(r.sym["gGlobalSysTickCounter"], struct.pack("<I",word(r.sym["gGlobalSysTickCounter"])+1))
    a = r.sym["SCHEDULER_Cycles"] & ~1
    cpu.hook_add(UC_HOOK_CODE,advance,begin=a,end=a)
    live = False
    def fix(lat,lon,*_):
        if live:
            cpu.mem_write(lat,b"4050.42N\0")
            cpu.mem_write(lon,b"11642.77E\0")
        cpu.reg_write(REGS[0],int(live))
    r.hook("K10_GPS_AprsPos",fix)
    power = []
    capture = False
    frames = []
    def key():
        if len(power)%2==0: frames.append(r.frame())
        if capture and len(power)==6:
            png(build/"screens"/"aprs-source.png",r.frame())
        power.append(r.byte("gApplied"))
        return next(keys)
    stub("key",key)
    stub("KEYBOARD_GetKey",lambda:next(panel))
    def run(presses, slot=1):
        nonlocal keys, panel
        power.clear()
        frames.clear()
        keys = iter([x for k in presses for x in (k, RELEASE)])
        panel = iter([RELEASE,0,RELEASE,RELEASE,EXIT,RELEASE])
        entry = "K10_APRS_Page" if slot is None else "APP_LaunchOverlay"
        cpu.ctl_remove_cache(dest,dest+4096)
        cpu.reg_write(UC_ARM_REG_SP,0x20004000-768)
        cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
        cpu.reg_write(REGS[0],slot or 0)
        cpu.emu_start(r.sym[entry]|1,RETURN,count=9000000)
        assert cpu.reg_read(UC_ARM_REG_PC)==RETURN
        assert list(keys)==([RELEASE] if slot==0 else [])
        if slot is None:
            assert not list(panel)
            png(build/"screens"/"aprs-station.png",r.frame())
        else:
            assert cpu.reg_read(REGS[0])==0
    keys = panel = iter(())
    def frame():
        size = r.call("K10_APRS_Frame",SCRATCH)
        packet = bytes(cpu.mem_read(SCRATCH,size)) if size else b""
        if size:
            assert fcs(packet[:-2])==int.from_bytes(packet[-2:],"little")
        return packet
    def addr(name, ssid=0, last=False):
        return bytes(c<<1 for c in name.ljust(6))+bytes([96+ssid*2+last])
    # A fresh radio must never import or send the example coordinates.
    run([EXIT])
    assert not r.writes and not frame()
    run([EXIT],0)
    assert all(power) and not r.byte("gApplied")
    assert not frame() and not any(a==STATION for a,n in r.writes)
    # Edit runs before the new TX. Import extensions from a customized APC7
    # while retaining resident identity, saved point and non-default timer.
    old = b"\x03\x01TEST01\x003114.00N\x0012130.00E\0"+struct.pack("<BBHI",6,1,60,14464000)
    r.nor[STATION:STATION+36]=old
    r.set_byte("profile",0)
    asset=TX+256
    n=int.from_bytes(r.nor[TX+60:TX+62],"little")
    r.nor[asset+4:asset+6]=bytes([4,0x1a])
    r.nor[asset+21:asset+25]=b"TEAM"
    r.nor[asset+110:asset+117]=b"\x06N0CALL"
    struct.pack_into("<H",r.nor,TX+62,zlib.crc32(r.nor[asset:asset+n])&65535)
    run([EXIT])
    assert r.nor[STATION:STATION+36]==old and not any(power)
    assert frame()[:-2]==addr(b"APZK10")+addr(b"TEST01",10)+addr(b"WIDE1",1,True)+b"\x03\xf0!3114.00N/12130.00E[TEAM"
    # Resident 0 -> Edit -> resident. Change callsign, SSID, path, comment
    # and device. APP_KEY_F deletes a previous character.
    run([MENU,DEL,STAR,2,MENU, down,MENU,9,MENU, down,down,down,MENU,down,MENU,
         down,down,MENU,STAR,STAR,5,MENU, down,MENU,DEL,DEL,STAR,5,MENU,EXIT],None)
    assert r.nor[STATION+28:STATION+36]==old[28:]
    r.set_byte("profile",0)
    r.call("K10_APRS_Station",0)
    head=addr(b"APZK5")+addr(b"TEST02",9)+addr(b"WIDE1",1)+addr(b"WIDE2",1,True)+b"\x03\xf0!"
    assert frame()[:-2]==head+b"3114.00N/12130.00E[TEAM5",frame()
    # GPS auto power, no MEM fallback on loss, MEM takes precedence on fix.
    capture=True
    run([back,MENU,down,MENU,EXIT])
    capture=False
    assert power[0]==0 and power[-1]==1 and r.byte("gApplied")==1 and not frame()
    run([MENU,EXIT],0)
    assert all(power)
    live=True
    assert frame()[:-2]==head+b"4050.42N/11642.77E[TEAM5"
    live=False
    assert not frame()
    live=True
    run([back,MENU,down,MENU,EXIT])
    assert not r.byte("gApplied") and frame()[:-2]==head+b"3114.00N/12130.00E[TEAM5"
    # A cancelled field and switching the App schedule never alter the station.
    before = bytes(r.nor[STATION:STATION+140])
    run([back,MENU,down,EXIT,EXIT])
    run([3,EXIT],0)
    assert r.nor[TX+68]==8 and r.nor[STATION:STATION+140]==before
    run([DEL,3,EXIT],0)
    assert r.nor[TX+68]==0 and r.nor[STATION:STATION+140]==before
    # Compare the actual overlay pixels and keep radio profile bytes unchanged.
    from olafi_lcd import RESOURCE, ROOT, glyph_pixel, pixel
    pack = (build/"OlafiLCD.bin").read_bytes()
    r.nor[RESOURCE:RESOURCE+len(pack)] = pack
    for lang in (1, 0):
        r.set_byte("gK10EnglishPreference",lang)
        r.call("ZH_RefreshLanguage")
        assert r.byte("gK10English")==lang
        run([EXIT])
        assert r.nor[STATION:STATION+140]==before
        png(build/"screens"/("aprs-edit-en.png" if lang else "aprs-edit-cn.png"),frames[0])
        if lang:
            en=frames[0]
    assert en!=frames[0]
    raw=(ROOT/"App/ui/fonts/losehu/gb2312.dat").read_bytes()
    for x in range(11):
        for y in range(12):
            assert pixel(frames[0],x,26+y)==glyph_pixel(raw,"呼",x,y),(x,y)
    # Reproduce #8. MENU adds two guidance lines beneath the value.
    # The index, EXIT, and the saved station must remain untouched.
    for lang in (0, 1):
        r.set_byte("gK10EnglishPreference",lang)
        r.call("ZH_RefreshLanguage")
        for idx,name in enumerate(("ssid","lat","lon","path"),1):
            run([down]*idx+[MENU,EXIT,EXIT])
            index,edit,cancel = frames[idx:idx+3]
            def line(f,y):
                return [pixel(f,x,k) for k in range(y,y+8) for x in range(50,128)]
            for y in (42,56):
                assert not any(line(index,y)) and any(line(edit,y)),(name,lang,y)
                assert not any(line(cancel,y))
            assert r.nor[STATION:STATION+140]==before
            png(build/"screens"/f"edit-{name}-{lang}.png",edit)
            if name in ("lat","lon"):
                assert all(pixel(edit,x,33) for x in range(54 if name=="lat" else 50,60 if name=="lat" else 56))
    # Reject an invalid latitude, then correct and save both hemispheres.
    r.set_byte("gK10EnglishPreference",0)
    r.call("ZH_RefreshLanguage")
    run([down,down,MENU,9,MENU,EXIT,EXIT])
    assert r.nor[STATION:STATION+140]==before
    assert not any(line(frames[-2],42)) and any(line(frames[-2],56))
    run([down,down,MENU,4,STAR,MENU,down,MENU,STAR,MENU,EXIT])
    assert b"4114.00S/12130.00W" in frame()
    # All four compact presets must still read exactly their original bytes.
    for n,tag in enumerate((b"Portable",b"Mobile",b"QRP",b"APRS test"),1):
        run([down]*6+[MENU,16]+[down]*n+[MENU,MENU,EXIT])
        assert frame()[:-2].endswith(tag+b", Olafi UV-K10 Pro"),n
    print("ARM bilingual edit hints, EXIT, invalid coordinates, both hemispheres and four presets passed")
    assert low-r.sym["_ebss"]>=384,low-r.sym["_ebss"]
    print("ARM station migration, panel 0, device, call, path, SSID, comment, FCS, GPS lock/loss, MEM and both timers passed. IRQ headroom",low-r.sym["_ebss"])


if __name__ == "__main__":
    check(Path(sys.argv[1]))
