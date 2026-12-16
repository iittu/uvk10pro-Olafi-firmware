"""Drive the Olafi UART DMA and APRS panel to save, edit and reload a GNSS fix."""
from functools import reduce
from operator import xor
from pathlib import Path
import struct
import sys

from unicorn import UC_HOOK_CODE
from k10_panel_elf import REGS, SCRATCH, layout
from olafi_lcd import OlafiDisplay, RESOURCE, pixel, png


def check(build):
    address = 0xa180
    class Handheld(OlafiDisplay):
        def write(self, addr, data, size, append):
            assert (addr, size, append) == (address, 140, 0)
            self.nor[addr:addr + size] = self.cpu.mem_read(data, size)
            self.writes.append(addr)

    r = Handheld(build)
    r.cpu.mem_map(0x40000000, 0x30000)
    r.cpu.mem_write(0x40012400, b"\x02")  # ADC end of conversion
    r.cpu.mem_map(0x50000000, 0x3000)
    r.cpu.mem_map(0x48000000, 0x3000)
    screens = build / "screens"
    screens.mkdir(exist_ok=True)
    pack = (build / "OlafiLCD.bin").read_bytes()
    r.nor[RESOURCE:RESOURCE + len(pack)] = pack
    r.call("ZH_RefreshLanguage")
    writes = []
    r.hook("UART_Send", lambda addr, n, *_: writes.append(bytes(r.cpu.mem_read(addr, n))))
    for name in ("SYSTEM_DelayMs", "SYSTICK_DelayUs", "BK4819_WriteRegister"):
        r.hook(name, lambda *_: None)
    def result(value):
        r.cpu.reg_write(REGS[0], value)
    r.hook("BK4819_ReadRegister", lambda *_: result(0))
    now = 400
    def tick(t):
        nonlocal now
        now = t
        r.cpu.mem_write(r.sym["gGlobalSysTickCounter"], struct.pack("<I", t))
    tick(now)
    r.set_byte("gSetting_k10_gps", 1)
    service = "K10_GPS_Service10ms"
    r.call(service)
    r.call("RADIO_SelectVfos")
    vfo = struct.unpack("<I", r.cpu.mem_read(r.sym["gRxVfo"], 4))[0]
    r.call("RADIO_InitInfo", vfo, 1000, 14439000)
    cycles = 0
    def advance(*_):
        nonlocal cycles
        tick(now + 1)
        cycles += 80000
        result(cycles)
    r.hook("SCHEDULER_Cycles", advance)
    r.hook("KEYBOARD_GetKey", lambda *_: result(next(keys)))
    def panel(*presses):
        nonlocal keys
        keys = iter([19, *presses, 13, 19])
        r.call("K10_APRS_Page")
    keys = iter(())
    cursor = 0
    def nmea(body, corrupt=False):
        nonlocal cursor
        body = body.encode()
        frame = b"$" + body + f"*{reduce(xor,body) ^ int(corrupt):02X}\r\n".encode()
        for byte in frame:
            r.cpu.mem_write(r.sym["UART_DMA_Buffer"] + cursor, bytes([byte]))
            cursor = (cursor + 1) % 256
        r.cpu.mem_write(0x40020020, struct.pack("<I", 256 - cursor))
        r.call(service)
    def position():
        if r.call("K10_GPS_AprsPos", SCRATCH, SCRATCH + 16):
            return bytes(r.cpu.mem_read(SCRATCH, 9) + r.cpu.mem_read(SCRATCH + 16, 10))

    panel(6, 19)
    assert not r.writes and not position()
    tick(500)
    r.call("K10_GPS_ServiceRX", 1)
    assert not writes, "GPS setup interrupted a packet"
    r.call(service)
    assert writes == [b"$PCAS03,1,0,0,0,1,0,0,0*02\r\n"]
    gga = "GNGGA,115959,3823.12345,N,10454.56789,W,1,09,1.2,14.0,M,0,M,,"
    nmea(gga, True)
    assert not position()
    for bad in (gga.replace(",1,09", ",0,00"), gga.replace(",1,09", ",6,09"),
                gga.replace("3823.", "3860."), gga.replace("3823.", "9000."),
                gga.replace(",W,", ",X,"), gga.replace(".12345", ".12Z45")):
        nmea(bad)
        assert not position()
    gps_cat, pos_item = layout(build, ["CAT_K10", "MENU_K10_POSITION"])
    r.set_byte("gMenuLevel", 1)
    r.set_byte("gMenuCategory", gps_cat)
    r.call("UI_MENU_BuildView")
    r.set_byte("gMenuCursor", r.call("UI_MENU_GetViewPos", pos_item))
    assert r.call("UI_MENU_GetCurrentMenuId") == pos_item
    r.call("MENU_ShowCurrentSetting")
    rendered = {}
    def capture(cpu, addr, size, _):
        if cpu.reg_read(REGS[1]) >= 34:
            raw = bytes(cpu.mem_read(cpu.reg_read(REGS[0]), 40)).split(bytes(1))[0]
            rendered[raw.decode("gb2312").replace("\x7f","°").lstrip()] = cpu.reg_read(REGS[3])
    draw = r.sym["ZH_Draw"] & ~1
    r.cpu.hook_add(UC_HOOK_CODE, capture, begin=draw, end=draw)

    def check_dms(*lines):
        assert all(line in rendered for line in lines), (lines,rendered)
        assert rendered[lines[0]] < rendered[lines[1]] and "已定位" not in rendered
        # The LCD uses a private degree glyph in ASCII slot 127. Verify ink
        # for all marks and the last hemisphere character on both lines.
        frame = r.frame()
        for line in lines:
            y = 8 + rendered[line] + 2
            for col in (3,6,12,14):
                x = 34 + 6 * col
                assert any(pixel(frame,x+i,y+j) for i in range(5) for j in range(7)),(line,col)

    def preview(*lines):
        rendered.clear()
        r.call("UI_DisplayMenu")
        if len(lines) == 2:
            check_dms(*lines)
        else:
            assert lines[0] in rendered, rendered
            assert not any(text.endswith(("N", "S", "W", "E")) for text in rendered)

    tick(625)
    r.set_byte("gScreenToDisplay", 1)  # DISPLAY_MENU, showing GPS status
    r.set_byte("gUpdateDisplay", 0)
    nmea(gga)
    assert r.byte("gUpdateDisplay")
    nw = ("38°23'07.41\" N", "104°54'34.07\" W")
    preview(*nw)
    png(screens / "olafi-position-menu.png", r.frame())
    # A new position arrives while the user stays on this item and keeps a fix.
    r.set_byte("gUpdateDisplay", 0)
    nmea(gga.replace("3823.12345,N,10454.56789,W", "3456.78900,S,01823.45678,E"))
    assert r.byte("gUpdateDisplay")
    preview("34°56'47.34\" S", "18°23'27.41\" E")
    # Round into the next minute, across a degree and up to the extrema.
    for raw, lat, lon in [
        ("1259.99992,N,00708.99991,W", "13°00'00.00\" N", "7°08'59.99\" W"),
        ("8959.99999,S,17959.99999,E", "90°00'00.00\" S", "180°00'00.00\" E"),
        ("9000.00,N,18000.00,W", "90°00'00.00\" N", "180°00'00.00\" W"),
        ("0000.0,S,00000.00000,W", "0°00'00.00\" S", "0°00'00.00\" W"),
        ("0101.123456,N,01212.99999,E", "1°01'07.41\" N", "12°13'00.00\" E"),
    ]:
        nmea(gga.replace("3823.12345,N,10454.56789,W", raw))
        preview(lat,lon)
        if raw.startswith("8959"):
            assert position() == b"8959.99S\x0017959.99E\0"
    nmea(gga)
    r.set_byte("gScreenToDisplay", 0)
    loc = b"3823.12N\x0010454.56W\0"
    assert position() == loc and r.call("K10_GPS_State") == 3
    assert r.cpu.mem_read(r.sym["firstFixTicks"], 4) == struct.pack("<I", 225)
    assert not r.cpu.mem_read(r.sym["gGps"], 1)[0]  # GGA has no dated RMC time
    panel(6, 19)
    png(screens / "olafi-aprs-position.png", r.frame())
    assert len(r.writes) == 1 and r.nor[address + 1] == 1
    assert r.nor[address + 9:address + 28] == loc
    profile = next(n for n in r.sym if n.split(".")[0] == "profile")
    r.set_byte(profile, 0)  # next screen reloads from synthetic NOR
    panel()
    assert r.cpu.mem_read(r.sym[profile] + 9, 19) == loc
    nmea("GPRMC,120003,A,3456.7,S,01823.4,E,0,0,121226")
    assert position() == b"3456.70S\x0001823.40E\0"
    assert bytes(r.cpu.mem_read(r.sym["gGps"], 8)) == b"12:00:03"
    probe = []
    def detect(*_):
        probe.append(r.byte("gApplied"))
        result(1)
    r.hook("SI4732_Detect", detect)
    r.hook("KEYBOARD_Poll", lambda *_: result(next(gps_keys)))

    def location(*lines):
        nonlocal gps_keys
        rendered.clear()
        gps_keys = iter([19, 13, 19])
        r.call("K10_GPS_Page")
        if lines:
            check_dms(*lines)
        else:
            assert "--" in rendered and not any("°" in text for text in rendered), rendered

    location("34°56'42.00\" S", "18°23'24.00\" E")
    r.set_byte("gK10English",1)
    preview("34°56'42.00\" S", "18°23'24.00\" E")
    location("34°56'42.00\" S", "18°23'24.00\" E")
    png(screens / "olafi-gps-position-en.png", r.frame())
    r.set_byte("gK10English",0)
    nmea(gga)
    location(*nw)
    png(screens / "olafi-gps-position.png", r.frame())
    nmea("GPRMC,120003,A,3456.7,S,01823.4,E,0,0,121226")
    assert not probe
    gps_keys = iter([19, 12, 19, 13, 19])
    r.call("K10_GPS_Page")
    assert not probe  # Neither GPS page should access the shortwave chip.
    png(screens / "olafi-gps-details.png", r.frame())
    panel(3, 19, 14, 13, 19)   # import into draft, EXIT discards it
    assert len(r.writes) == 1 and r.nor[address + 9:address + 28] == loc
    panel(3, 19, 14, 10, 19)
    assert len(r.writes) == 2 and r.nor[address + 9:address + 28] == position()
    stored = bytes(r.nor[address:address + 36])
    tick(now + 1500)
    r.set_byte("gScreenToDisplay", 1)
    r.set_byte("gUpdateDisplay", 0)
    r.call(service)
    assert r.byte("gUpdateDisplay")
    preview("搜星中")
    location()
    png(screens / "olafi-gps-search.png", r.frame())
    r.set_byte("gScreenToDisplay", 0)
    panel(6, 19)
    assert not position() and r.nor[address:address + 36] == stored and len(r.writes) == 2
    nmea(gga)
    nmea("GPRMC,120004,V,,,,,,,121226")
    assert not position()
    r.set_byte("gSetting_k10_gps", 0)
    r.call(service)
    assert r.call("K10_GPS_State") == 0
    r.set_byte("gSetting_k10_gps", 1)
    r.call(service)
    assert not r.byte("firstFixSeen") and not position() and len(writes) == 1
    print("Position menu acquired, refreshed and expired coordinates through UART in both hemispheres")
    print("GGA-first/RMC, invalid/expired fixes, first-fix timer, six-key save, manual edit, "
          "cancel, flash reload, DMA wrap and GPS power cycle passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
