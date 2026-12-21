"""Replay the shipped overlays and resident IRQ handler, substituting only board I/O."""
import argparse
import struct
from pathlib import Path

from k10_panel_elf import REGS, layout
from olafi_lcd import OlafiDisplay, RESOURCE, png
from unicorn import UC_HOOK_CODE


def check(build, catalogue):
    screen=OlafiDisplay(build)
    cpu=screen.cpu
    from unicorn import UC_HOOK_MEM_INVALID
    from unicorn.arm_const import UC_ARM_REG_PC
    def unmapped(cpu,access,addr,size,value,_):
        pc=cpu.reg_read(UC_ARM_REG_PC)
        funcs=[(v,k) for k,v in screen.sym.items() if 0x08002000<=v<=pc]
        print(f"PC {pc:#x} near {max(funcs,default=None)}, access {addr:#x}")
        return False
    cpu.hook_add(UC_HOOK_MEM_INVALID,unmapped)
    pack=(build/"OlafiLCD.bin").read_bytes()
    screen.nor[RESOURCE:RESOURCE+len(pack)]=pack
    screen.call("ZH_RefreshLanguage")

    def stub(name, func):
        def callback(*args):
            value=func(*args)
            if value is not None:
                cpu.reg_write(REGS[0], value & 0xffffffff)
        screen.hook(name, callback)

    # Use the resident interrupt dispatcher with its normal register sequence.
    active=next(n for n in screen.sym if n.split(".")[0]=="fskActive")
    screen.set_byte(active,1)
    irq=[]; fifo=[]; inverted=False; registers={}
    def bk_read(reg,*_):
        if reg==0x0c: return int(bool(irq))
        if reg==2: return irq.pop(0)
        if reg==0x0b: return 128 if inverted else 0
        if reg==0x5f: return fifo.pop(0) if fifo else 0
        return registers.get(reg,0)
    stub("BK4819_ReadRegister", bk_read)
    stub("BK4819_WriteRegister", lambda reg,v,*_: registers.update({reg:v}))
    for index in range(12):
        inverted=bool(index%2)
        msg = ("已到山顶，信号良好" if index == 11 else "FROM%02d" % index).encode("gb2312")
        frame=b"MS"+msg.ljust(30,b"\0")+b"ID0"+bytes(16)+b"#"
        fifo.extend(v^(65535 if inverted else 0) for v in struct.unpack("<26H",frame))
        irq.extend([2]+[4096]*24+[8192])
        screen.call("CheckRadioInterrupts")
        assert not irq and not fifo
    mailbox=bytes(cpu.mem_read(screen.sym["gOlafiMailbox"],323))
    assert mailbox[-3:]==bytes((2,10,10))
    assert mailbox[32:64].startswith("<已到山顶，信号良好".encode("gb2312"))

    # Enter through the panel, visit every public category, then launch Apps.
    apps, key, tools, all_items, service, back = layout(build, [
        "MENU_OLAFI_APPS", "KEY_MENU", "CAT_APPS", "CAT_ALL", "CAT_SERVICE", "KEY_EXIT"])
    screen.call("RADIO_SelectVfos")
    screen.call("MAIN_ProcessKeys",key,0,0)
    assert screen.byte("gMenuLevel")==0
    retired = set(layout(build, ["MENU_SET_MET", "MENU_SET_GUI"]))
    groups=list(cpu.mem_read(screen.sym["gCatOrder"],screen.byte("gMenuListCount")))
    assert groups[0]==tools and groups[-1]==all_items and service not in groups
    visible=set()
    for cursor,category in enumerate(groups):
        screen.set_byte("gMenuCursor",cursor)
        screen.call("MENU_ProcessKeys",key,1,0)
        assert screen.byte("gMenuLevel")==1 and screen.byte("gMenuCategory")==category
        items=set()
        for pos in range(screen.byte("gMenuListCount")):
            screen.set_byte("gMenuCursor",pos)
            items.add(screen.call("UI_MENU_GetCurrentMenuId"))
        assert items and items.isdisjoint(retired)
        if category==all_items:
            assert items==visible,(items-visible,visible-items)
            print(f"Menu: {len(groups)} groups including All, {len(items)} settings/launchers")
        else:
            visible.update(items)
        screen.call("MENU_ProcessKeys",back,1,0)
        assert screen.byte("gMenuLevel")==0 and screen.byte("gMenuCursor")==cursor
    screen.set_byte("gMenuCursor",0)
    screen.call("MENU_ProcessKeys",key,1,0)
    assert screen.byte("gMenuCursor")==3   # last position in Tools
    screen.set_byte("gMenuCursor",0)
    assert screen.call("UI_MENU_GetCurrentMenuId")==apps
    launches=[]
    stub("APP_MenuOpen",lambda slot,*_: launches.append(slot))
    screen.call("MENU_ProcessKeys",key,1,0)
    assert launches==[255]

    # Execute the compiled FAP1 payload with its linked firmware API. Real text
    # drawing, packed resources, orbit operators and overlay math run as Thumb.
    def string(address):
        return bytes(cpu.mem_read(address,60)).split(b"\0")[0].decode("gb2312",errors="replace")
    labels=[]
    for symbol in ("UI_PrintStringSmallNormal","GUI_DisplaySmallest","ZH_Draw","ZH_DrawSmall"):
        addr=screen.sym[symbol]&~1
        def trace(cpu,address,size,data):
            labels.append(string(cpu.reg_read(REGS[0])))
        cpu.hook_add(UC_HOOK_CODE,trace,begin=addr,end=addr)
    for name in ("app_audio_path","app_backlight_update","app_set_af","app_tx_end","SYSTEM_DelayMs"):
        stub(name,lambda *_: None)
    keys=[]
    assets=catalogue
    screen.sym["app_get_key"]=struct.unpack("<I",cpu.mem_read(screen.sym["app_api"]+44,4))[0]
    def get_key(*_):
        if keys == [13,19,13] and "已到山顶，信号良好" in labels:
            png(build/"screens"/"olafi-sms.png",screen.frame())
        return keys.pop(0)
    stub("app_get_key",get_key)
    clock=[100]
    stub("app_ticks_ms",lambda *_: clock[0])
    def run(app):
        raw=(build/"apps"/(app+".app")).read_bytes()
        size=struct.unpack_from("<I",raw,8)[0]
        dest=struct.unpack_from("<I",raw,52)[0]
        cpu.mem_write(dest,raw[64:64+size].ljust(4096,b"\0"))
        cpu.ctl_remove_cache(dest,dest+4096)
        screen.sym["overlay"]=dest
        screen.call("overlay",screen.sym["app_api"])
        assert not keys

    keys.extend([19,13,19,13])  # history -> welcome -> exit
    run("olafi_sms")
    assert "已到山顶，信号良好" in labels and screen.byte("gOlafiMailbox") == ord("<")
    assert cpu.mem_read(screen.sym["gOlafiMailbox"]+322,1)[0]==0

    # Enter the SMS composer, select the second reading on 26 (ao), commit
    # the first character, delete it whole, then compose zhong and display it.
    def taps(seq):
        return [event for key in seq for event in (19, key)]
    labels.clear()
    keys.extend(taps([10,2,6,1,15,2,6,10,11,1,15,9,4,6,6,4,10,11,1,13,13]))
    run("olafi_sms")
    assert "xiong" in labels and "zhong" in labels
    assert "按" in labels and "袄" in labels and "中" in labels and "袄中" not in labels
    live = [line for line in labels if line.startswith(("1胸2雄", "1中2重"))]
    assert live[0].startswith("1胸2雄") and live[-1].startswith("1中2重")

    reads = []
    def asset(offset,dest,n,*_):
        reads.append((offset,n))
        part=assets[offset:offset+n]
        if part: cpu.mem_write(dest,part)
        return len(part)
    stub("app_asset_read",asset)
    stub("app_gps_position",lambda *_: 0)
    epoch=struct.unpack_from("<I",catalogue,40)[0]
    stub("K10_Clock_Utc",lambda *_: epoch+60)
    stub("app_rx_freq",lambda *_: 14580000)
    stub("app_tx_freq",lambda *_: 43500000)
    stub("app_tx_frequency_allowed",lambda *_: 0)
    stub("app_rssi_dbm",lambda *_: -121)
    labels.clear()
    keys.extend([19,10,19,12,19,10,19,15,19,15,19,13])
    run("olafi_sat")
    assert {"SAMPLE A","SAMPLE B","EL deg","AZ deg","km"}<=set(labels),labels
    assert labels.count("EL deg")>=2
    assert {"Uplink MHz","RX only"}<=set(labels),labels
    actual=registers[0x38] | (registers[0x39]<<16)
    assert abs(actual-14590000)<1000, actual
    png(build/"screens"/"olafi-satellite.png",screen.frame())
    # Use actual shortcut flags with SW installed first, then add FM.
    def install(slot, app):
        base = 0x1a2000 + slot*8192
        screen.nor[base:base+64] = (build/"apps"/(app+".app")).read_bytes()[:64]
        screen.call("APP_NotifySlotChanged")
    install(0, "siradio")
    assert screen.call("APP_LaunchOverlayShortcut", 1) & 255 == 2  # APP_ERR_MAGIC
    install(1, "fm")
    chosen = []
    stub("APP_LaunchOverlay", lambda slot,*_: chosen.append(slot) or 0)
    screen.set_byte("gScreenToDisplay",0)
    screen.call("MAIN_ProcessKeys",15,0,0)
    screen.call("MAIN_ProcessKeys",0,1,0)
    screen.call("MAIN_ProcessKeys",0,0,0)
    assert chosen == [1], chosen

    # Keep Si4732 sequencing in the ELF. Supply simulated
    # GET_REV, tune and RSQ responses at the I2C boundary.
    raw=(build/"apps/siradio.app").read_bytes()
    assets=raw[64+struct.unpack_from("<I",raw,8)[0]:]
    commands=[]; samples=[(40,12), (35,1), (38,10), (39,11)]
    fault = None
    attempts = 0
    def command(src,n,*_):
        nonlocal attempts
        cmd = bytes(cpu.mem_read(src,n))
        commands.append(cmd)
        if cmd[0] == 1:
            attempts += 1
            if fault == "POWER" or (fault == "transient" and attempts == 1):
                return 0
        if cmd[0] == 0x40:
            assert len(cmd) == 6
            if fault == "TUNE": return 0
        if cmd[0] == 0x80 and fault == "SETUP": return 0
        return 1
    def response(dest,size,*_):
        cmd=commands[-1]
        reply=bytearray(size)
        if size:
            reply[0]=0x80
            if cmd[0]==0x10: reply[1]=0xff if fault == "GET REV" else 0x20
            if cmd[0]==0x43:
                reply[4:6]=bytes(samples.pop(0) if samples else (0,0))
            cpu.mem_write(dest,bytes(reply))
        return 1
    for name in ("app_backlight_on","app_cfg_save","ST7565_BlitScreen","app_draw_battery","app_serial_ctl","app_cycles_48mhz"):
        stub(name,lambda *_: 0)
    stub("K10_PROTO_SiRefclk",lambda *_: 32768)
    stub("SI4732_LoadSsbPatch",lambda *_: int(fault != "PATCH"))
    stub(next(n for n in screen.sym if n.split(".")[0]=="si_run"),command)
    for name in ("I2C_Start","I2C_Stop","I2C_Write","SCHEDULER_Cycles","SYSTICK_DelayUs"):
        stub(name,lambda *_: 0)
    stub(next(n for n in screen.sym if n.split(".")[0]=="I2C_ReadBuffer"),response)
    # Legacy FM state falls back to the saved AM frequency and 5 kHz step.
    saved = struct.pack("<HHIIBBB",9800,9650,7100000,14200000,0,4,0x80)
    # Test the resident configuration migration used even by an old overlay.
    base = 0x1a2000
    screen.nor[base:base+64] = raw[:64]
    screen.nor[base+64:base+79] = saved
    screen.nor[base+80:base+96] = raw[20:36]
    screen.call("app_cfg_load", 0x20005000, 15)
    migrated = bytes(cpu.mem_read(0x20005000, 15))
    assert migrated == saved[:12] + bytes([1]) + saved[13:], migrated
    assert screen.nor[base+64:base+79] == saved
    stub("app_cfg_load",lambda addr,n,*_: cpu.mem_write(addr,saved))
    labels.clear()
    keys.extend(taps([0,0,0,14])+[19]*22+[13,19])
    run("siradio")
    assert {cmd[1] for cmd in commands if cmd[0]==1}=={0x11,0x31}
    assert {cmd[1] for cmd in commands if cmd[0]==0x40}>={0x40,0x80}
    assert {"AM","LSB","USB","SCAN >"}<=set(labels),labels
    assert "FM" not in labels and not samples
    def am_tunes():
        return [int.from_bytes(c[2:4],"big") for c in commands if c[:2]==b"\x40\x01"]
    assert am_tunes() == [9650,9650,9655,9660], am_tunes()
    png(build/"screens"/"olafi-sw.png",screen.frame())
    commands.clear()
    # Start only with star, reverse with the navigation keys and wrap.
    keys.extend(taps([5,1,5,0,10,14,12,12,11,14,13])+[19])
    run("siradio")
    assert am_tunes()==[9650,150,155,150,30000,150], am_tunes()
    assert "SCAN <" in labels
    commands.clear()
    keys.extend(taps([0,15,15,13])+[19])
    run("siradio")
    assert [cmd[1] for cmd in commands if cmd[0]==0x40] == [1,0x40,0x80,0x40]
    # 3/9 no longer initiate a seek, and star stops on the current
    # station without a further retune after the sample timeout.
    commands.clear()
    labels.clear()
    keys.extend(taps([3,9,14,14])+[19]*15+[13,19])
    run("siradio")
    assert am_tunes() == [9650,9655], am_tunes()
    assert labels.count("* STOP") == 1
    # Verify actual strings passed to the frequency renderer at 10 Hz steps.
    freq = []
    entry = screen.sym["UI_DisplayFrequency"] & ~1
    cpu.hook_add(UC_HOOK_CODE,lambda c,*_: freq.append(string(c.reg_read(REGS[0]))),
                 begin=entry,end=entry)
    keys.extend(taps([0,14])+[19]*11+taps([14,13])+[19])
    run("siradio")
    assert freq[:5] == ["9.650","7.10000","7.10001","7.10002","7.10003"], freq
    # If the SSB patch is unavailable, restore AM and show the failing
    # stage without forcing the user through another non-working sideband.
    commands.clear()
    labels.clear()
    fault = "PATCH"
    keys.extend(taps([0,13])+[19])
    run("siradio")
    assert am_tunes() == [9650,9650] and "PATCH" in labels, labels
    assert [c[1] for c in commands if c[0]==1] == [0x11,0x31,0x11]
    # Persistent faults stop cleanly, never tune on failed identification.
    # A failed boot can be retried via MENU and does not consume EXIT.
    for fault in ("POWER","GET REV","PATCH","SETUP","TUNE","transient"):
        attempts = 0
        commands.clear()
        labels.clear()
        saved = struct.pack("<HHIIBBB",9800,9650,7100000,14200000,
                            2 if fault=="PATCH" else 1,4,0x80)
        keys.extend(taps([13] if fault=="transient" else [10,13])+[19])
        run("siradio")
        assert attempts == (2 if fault in ("PATCH", "transient") else 4), (fault,attempts)
        if fault == "transient":
            assert am_tunes() == [9650] and "AM" in labels
        else:
            assert fault in labels, (fault,labels)
            assert commands[-1] == b"\x11"
            if fault != "TUNE": assert not am_tunes()
    fault = None
    reads.clear()
    labels.clear()
    keys.extend(taps([11]*10+[13])+[19])
    run("siradio")
    lookups = sum(n == 32 for off,n in reads)
    assert 0 < lookups <= 6, reads
    assert any("31M Bcast" in s for s in labels)
    print("SW: POWER/GET REV/PATCH/SETUP/TUNE, transient retry, band reads for 11 frames:", lookups)

    # Exercise the separate BK1080 app with its real UI and resident API.
    raw=(build/"apps/fm.app").read_bytes()
    assets=raw[64+struct.unpack_from("<I",raw,8)[0]:]
    fm=[]
    stub("app_fm_enter",lambda f,band,*_: fm.append((f,band)))
    stub("app_fm_exit",lambda *_: fm.append("exit"))
    labels.clear()
    keys.extend([19,13,19,19,19])
    run("fm")
    assert fm and fm[-1]=="exit" and "FM" in labels, (fm,labels)
    png(build/"screens"/"olafi-fm.png",screen.frame())
    # Replay all stored APRS TX interval indices, including the old minute slots.
    from olafi_geo import idle_clock
    raw=(build/"apps/aprstx.app").read_bytes()
    clock=idle_clock(cpu,raw)
    assets=raw[64+struct.unpack_from("<I",raw,8)[0]:]
    stub("app_battery_sample", lambda *_: None)
    for index, countdown in enumerate(("1:00","5:00","15:00","30:00","60:00","0:05","0:10","0:03","0:30"), 1):
        saved = bytes([0xaa, 1, 0, 0, index]) + bytes(8)
        labels.clear()
        keys.extend([19,13])
        run("aprstx")
        assert countdown in labels, (index,labels)
    cpu.mem_write(screen.sym["gRxVfo"],struct.pack("<I",0x20005000))
    cpu.mem_write(screen.sym["fMeasure"],struct.pack("<I",14550000))
    stub("RADIO_SetupAGC",lambda *_: None)
    for field,reg,mask,inc in ((1,0x13,0x300,0x100),(2,0x13,0xe0,0x20),
                                (3,0x13,7,1),(4,0x3d,65535,0x2aaa)):
        screen.call("OnKeyDownStill",10)
        assert screen.byte("menuState")==field
        screen.call("OnKeyDownStill",11)
        assert registers[reg]&mask==inc
        screen.call("OnKeyDownStill",12)
        assert registers[reg]&mask==0
    screen.call("UI_DisplayClear")
    screen.call("UI_StatusClear")
    labels.clear()
    screen.call("RenderStill")
    assert {"LNAs","LNA","PGA","IF"}<=set(labels),labels
    png(build/"screens"/"olafi-spectrum.png",screen.frame())
    print("ARM: background SMS IRQ in both polarities, ten-message rollover, real SMS history, Apps menu, TLE import, multi-satellite list, SGP4 sky plot, SW/SSB scan, independent FM and four spectrum gains passed")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build",type=Path)
    parser.add_argument("catalogue",type=Path)
    args=parser.parse_args()
    check(args.build,args.catalogue.read_bytes())
