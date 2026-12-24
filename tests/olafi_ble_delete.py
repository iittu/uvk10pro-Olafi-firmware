"""Exercise the BLE deletion prompt through the linked keypad, LCD and NOR code."""
from pathlib import Path
import struct
import sys

from k10_panel_elf import REGS, layout
from olafi_boot_upload import BootRadio
from olafi_lcd import RESOURCE, OlafiDisplay, png


class Device(BootRadio):
    fail = False

    def erase(self, *args):
        if not self.fail:
            super().erase(*args)

    def program(self, *args):
        if not self.fail:
            super().program(*args)


def check(build):
    elf = build / "f4hwn.k10.elf"
    r = Device(elf)
    r.cpu.mem_map(0x48000000, 0x3000)
    r.cpu.mem_write(0x50000410, b"\xff"*4)
    for name in ("ST7565_BlitFullScreen", "ST7565_BlitStatusLine", "BACKLIGHT_TurnOn",
                 "SYSTICK_DelayUs", "SYSTEM_DelayMs", "BK4819_WriteRegister"):
        if name in r.sym:
            r.hook(name, lambda *_: None)
    r.hook("BK4819_ReadRegister", lambda *_: r.cpu.reg_write(REGS[0], 0))
    pack = (build / "OlafiLCD.bin").read_bytes()
    r.nor[RESOURCE:RESOURCE+len(pack)] = pack
    r.nor[0x16000:0x1a000] = bytes(range(256)) * 64
    r.nor[0xca004] = r.nor[0xca00a] = r.nor[0xca00c] = r.nor[0xca0c3] = 0
    r.nor[0xca17f] = 0x51
    r.call("SETTINGS_InitEEPROM")
    r.call("RADIO_SelectVfos")
    menu, back, idle, lock, tx, vfo, size = layout(build, [
        "KEY_MENU", "KEY_EXIT", "KEY_INVALID", "offsetof(EEPROM_Config_t, KEY_LOCK)",
        "FUNCTION_TRANSMIT", "offsetof(EEPROM_Config_t, VfoInfo)", "sizeof(VFO_Info_t)"])
    ee = r.sym["gEeprom"]
    for i in range(2):
        r.call("RADIO_InitInfo", ee + vfo + size*i, i, 43850000 + 30000*i)
    def put(name, value):
        r.cpu.mem_write(r.sym[name], bytes([value]))
    def pending():
        return int.from_bytes(r.cpu.mem_read(r.sym["gCpsDelete"], 2), "little")
    def key(code, held=False):
        r.call("ProcessKey", code, 1, 0)
        if held:
            r.call("ProcessKey", code, 1, 1)
        r.call("ProcessKey", code, 0, int(held))
    def show():
        r.call("UI_DisplayMain")
        return OlafiDisplay.frame(r)
    token = 0x12345678
    def hello():
        assert r.command(0x02bc, struct.pack("<II", token, 0))
    def request(addr, payload):
        return r.command(0x02c5, struct.pack("<IHHI", addr, len(payload), 1, token) + payload)
    def read(addr, n):
        return r.command(0x02c3, struct.pack("<IHHI", addr, n, 0, token))[12:]
    def ack(addr):
        return struct.pack("<HHI", 0x02c6, 4, addr)

    hello()
    for ch in (0, 1, 12, 13, 14, 1023):
        data = bytearray(64)
        struct.pack_into("<I", data, 0, 43850000 + 1250 * ch)
        data[14] = 3
        data[24:34] = "测试中继台".encode("gb2312")
        assert request(ch * 64, data) == ack(ch * 64)
    attrs = bytearray(read(0x11000, 128))
    attrs[13] = 255
    old = bytes(r.nor)
    def prompt():
        assert not request(0x11000, attrs)
        assert pending() == 14 and r.nor == old
    def unchanged():
        assert not pending() and not r.replies and r.nor == old
    def advance(ticks):
        for _ in range(ticks):
            r.call("SysTick_Handler")
    def expire():
        advance(3000)
    def new_attempt():
        unchanged()
        assert not request(0x11000, attrs)
        unchanged()
        hello()
        expire()
    # UV CPS retries M0013 more than 12 s after EXIT (#5). Check a new
    # handshake as well as the equivalent record form, across tick wrap.
    m13 = bytearray(read(0x11000, 128))
    m13[12] = 255
    r.cpu.mem_write(r.sym["gGlobalSysTickCounter"], struct.pack("<I", 0xfffffc00))
    assert not request(0x11000, m13) and pending() == 13
    show()
    key(back)
    unchanged()
    for ticks, addr, payload in ((1500, 0x11000, m13), (1800, 12*64, bytes(64)),
                                 (2999, 0x11000, m13)):
        advance(ticks)
        assert not request(addr, payload)
        assert not pending(), f"M0013 prompted again after {ticks/100:g}s"
        unchanged()
        assert r.byte("gCpsResult") == ord("X")
        hello()
        assert read(12*64, 64) != bytes([255])*64
    # Reads don't extend the refusal. A fresh prompt is possible only
    # after 30 s without another delete for this channel.
    advance(2999)
    assert read(12*64, 64) != bytes([255])*64
    advance(1)
    assert not request(0x11000, m13) and pending() == 13
    show()
    key(back)
    unchanged()
    # A different target can still be reviewed immediately.
    prompt()
    show()
    r.fail = True
    key(menu)
    r.fail = False
    assert r.byte("gCpsResult") == ord("!")
    new_attempt()
    # A previously held key or a release without a fresh press cannot consent.
    prompt()
    put("gKeyReading1", menu)
    show()
    r.call("ProcessKey", menu, 0, 0)
    put("gKeyReading1", idle)
    new_attempt()
    prompt()
    key(menu)  # no confirmation before anything is visible
    new_attempt()
    prompt()
    for english in (0, 1):
        put("gK10English", english)
        frame = show()
        screens = build / "screens"
        screens.mkdir(exist_ok=True)
        png(screens / f"olafi-ble-delete-{english}.png", frame)
        assert all(any(frame[n*128:(n+1)*128]) for n in (1, 3, 5, 7))
    key(back)
    unchanged()
    # Simulate two immediate retries after EXIT (#5).
    for _ in range(2):
        assert not request(0x11000, attrs)
        unchanged()
        assert r.byte("gCpsResult") == ord("X")
    # A new handshake, an intervening read or a different wire representation
    # for the same channel must not bypass the refusal.
    put("k10_ble_handshake", 0)  # simulate a fresh BLE session
    token += 1
    hello()
    assert not request(0x11000, attrs)
    unchanged()
    assert read(13*64,64) != bytes([255])*64
    advance(1000)
    assert not request(13*64, bytes(64))
    unchanged()
    expire()
    prompt()
    show()
    key(menu, True)
    new_attempt()
    prompt()
    show()
    put("gCpsDisplay_500ms", 1)
    prompt()
    assert r.byte("gCpsDisplay_500ms") == 1
    for _ in range(51):
        r.call("SysTick_Handler")
    key(menu)
    new_attempt()
    prompt()
    show()
    hello()
    assert not pending() and r.nor == old
    expire()
    for field, value in (("gScreenToDisplay", 1), ("gCurrentFunction", tx),
                         ("gLowBattery", 1), ("gK10ChannelProgramming", 0)):
        prompt()
        show()
        previous = r.byte(field)
        put(field, value)
        key(menu)
        put(field, previous)
        new_attempt()
    prompt()
    show()
    r.cpu.mem_write(ee + lock, b"\1")
    key(menu)
    r.cpu.mem_write(ee + lock, b"\0")
    new_attempt()
    prompt()
    show()
    a = 0xc4000 + 16*13
    r.nor[a] ^= 1
    key(menu)
    r.nor[a] ^= 1
    unchanged()
    expire()
    for conflict in (255, 4):
        page = attrs.copy()
        page[14] = conflict
        assert not request(0x11000, page)
        unchanged()
    assert not request(12*64, bytes(128))
    unchanged()
    assert not request(12*64, data + bytes(64))
    unchanged()
    prompt()
    show()
    assert not request(0x16000, bytes(128))
    assert r.byte("gCpsResult") == ord("S")
    unchanged()
    # The real A20527 conflict is byte 46 of the first protected page.
    scan = bytearray(old[0x16000:0x16080])
    scan[46] ^= 1
    assert not request(0x16000, scan)
    assert r.byte("gCpsResult") == ord("S")
    assert int.from_bytes(r.cpu.mem_read(r.sym["gCpsAddress"],4),"little") == 0x1602e
    unchanged()
    expire()
    # Deleting the currently selected channel must reload it, not leave a
    # dismissed entry available to the next PTT.
    r.cpu.mem_write(ee, struct.pack("<HH",13,1))
    prompt()
    show()
    prompt()
    key(menu)
    assert struct.unpack("<HH", r.cpu.mem_read(ee,4)) == (14,1)
    assert not pending() and r.replies == [ack(0x11000)]
    assert r.byte("gCpsResult") == ord("+")
    expected = bytearray(old)
    for start, width in ((0xc0000,16), (0xc4000,16), (0xc8000,2)):
        a = start + width * 13
        expected[a:a+width] = b"\xff" * width
    assert r.nor == expected
    assert request(0x11000, attrs) == ack(0x11000)
    assert not pending() and r.nor == expected
    assert read(13*64,64) == bytes([255])*64
    # Upper bound, an empty peer, and explicit all-FF or all-zero records.
    for addr, data, number in ((0x113ff,b"\xff",1024),
                               (14*64,bytes([255])*64,15), (12*64,bytes(128),13)):
        assert not request(addr,data) and pending() == number
        show()
        key(menu)
        assert r.replies == [ack(addr)]
        assert read((number-1)*64,64) == b"\xff"*64
    # A20527 S can follow an already acknowledged M0013 deletion. Never
    # report a changed scan table as stored or undo an approved deletion.
    deleted = bytes(r.nor)
    assert not request(0x16000, scan)
    assert r.byte("gCpsResult") == ord("S") and not r.replies
    assert int.from_bytes(r.cpu.mem_read(r.sym["gCpsAddress"],4),"little") == 0x1602e
    assert r.nor == deleted and read(12*64, 64) == bytes([255])*64
    assert read(0x16000, 128) == old[0x16000:0x16080]
    assert request(0x16000, old[0x16000:0x16080]) == ack(0x16000)
    assert r.nor == deleted
    assert r.nor[:0xc0000] == old[:0xc0000]
    print("M0013 delayed retries, 30s inactivity, clock wrap and post-delete A20527 S passed")
    print("BLE deletion: explicit confirmation, expiry, cancellation, stale snapshots, page ACK and isolated NOR writes passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
