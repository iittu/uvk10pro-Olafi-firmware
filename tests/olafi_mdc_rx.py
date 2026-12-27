"""Feed BK register events into the resident Thumb image and installed MDC app.

These are FIFO vectors, not a test of the RF front end or demodulator.
"""
from collections import deque
from pathlib import Path
import struct
import sys
from unicorn import UC_HOOK_CODE
from k10_panel_elf import REGS, layout
from olafi_lcd import RESOURCE, OlafiDisplay, png
from olafi_boot_upload import BootRadio

# PTT start/end for 7060 and two independent example payloads for 0740
# from the reference MDC1200_process_rx_data comments (op 01, arg 80/00).
FRAMES = [
    ("7060", "0180", "a233d8c6f628fada7cebf333cf36"),
    ("7060", "0100", "a72c6bf3f02bfcec7aedf336c30a"),
    ("0740", "0180", "40c4b032baf93318350883f60c36"),
    ("0740", "0100", "45db0307bcfa352e330e830e8369"),
]


class Receiver(BootRadio):
    def __init__(self, build):
        super().__init__(build / "f4hwn.k10.elf")
        self.cpu.mem_map(0x48000000, 0x3000)
        pack = (build / "OlafiLCD.bin").read_bytes()
        self.nor[RESOURCE:RESOURCE+len(pack)] = pack
        self.reg = {}
        self.events = deque()
        self.words = deque()
        self.lines = []
        self.hook("BK4819_ReadRegister", self.get_reg)
        self.hook("BK4819_WriteRegister", self.set_reg)
        self.delays = []
        self.hook("SYSTEM_DelayMs", lambda ms, *_: self.delays.append(ms))
        for name in ("SYSTICK_DelayUs", "ST7565_BlitFullScreen",
                     "ST7565_BlitStatusLine"):
            if name in self.sym:
                self.hook(name, lambda *_: None)
        self.cpu.mem_write(self.sym["gGlobalSysTickCounter"], struct.pack("<I", 123))

    def result(self, value):
        self.cpu.reg_write(REGS[0], value)

    def set_reg(self, reg, value, *_):
        if reg != 2:
            self.reg[reg] = value

    def get_reg(self, reg, *_):
        if reg == 0x0c:
            value = int(bool(self.events))
        elif reg == 2:
            value = self.events.popleft() if self.events else 0
        elif reg == 0x5f:
            assert self.words, "FIFO read past end"
            value = self.words.popleft()
        else:
            value = self.reg.get(reg, 0)
        self.result(value)

    def enqueue(self, data, negative, *, finish=False):
        self.reg[11] = 128 if negative else 0
        self.events.append(2)
        self.words.extend(w[0] for w in struct.iter_unpack("<H", data))
        if finish:
            self.events.extend([0x1000, 0x3000])
        else:
            self.events.extend([0x1000] * (len(data)//2))

    def observe_text(self, name):
        addr = self.sym[name] & ~1
        self.cpu.hook_add(UC_HOOK_CODE, lambda cpu, *_: self.text(cpu.reg_read(REGS[0])), begin=addr, end=addr)

    def text(self, addr, *_):
        self.lines.append(bytes(self.cpu.mem_read(addr, 16)).split(b"\0", 1)[0].decode("ascii", "replace"))


def resident(build):
    r = Receiver(build)
    roger, beep = layout(build, ["offsetof(EEPROM_Config_t, ROGER)", "offsetof(EEPROM_Config_t, BEEP_CONTROL)"])
    r.call("RADIO_SelectVfos")
    vfo = int.from_bytes(r.cpu.mem_read(r.sym["gRxVfo"],4), "little")
    r.call("RADIO_InitInfo", vfo, 0, 43850000)
    r.cpu.mem_write(r.sym["gEeprom"] + roger, b"\x02")
    r.cpu.mem_write(r.sym["gEeprom"] + beep, b"\x01")
    r.call("RADIO_SetupRegisters", 1)
    assert r.reg[0x3f] & 0x3002 == 0x3002
    assert (r.reg[0x5a],r.reg[0x5b],r.reg[0x70]) == (0x7240,0x99a7,0xe0)
    r.delays.clear()
    r.call("AUDIO_PlayBeep", 1)
    assert r.delays.count(30) == 1 and r.delays.count(60) == 1, r.delays
    assert r.reg[0x70] == 0xe0, ("tone 2 disabled after beep", r.reg[0x70])
    def feed(payload, neg=False):
        r.cpu.mem_write(r.sym["gOlafiMdcHeard"], bytes(2))
        r.enqueue(payload, neg)
        r.call("CheckRadioInterrupts")
        assert not r.events and not r.words
        return int.from_bytes(r.cpu.mem_read(r.sym["gOlafiMdcHeard"],2), "little")
    for who, op, frame in FRAMES:
        for neg in (False, True):
            assert feed(bytes.fromhex(frame), neg) == int(who,16), (who,op,neg)
    assert feed(bytes.fromhex(FRAMES[0][2])) == 0x7060
    r.observe_text("GUI_DrawTiny")
    r.call("UI_DisplayMain")
    assert "MDC 7060" in r.lines, r.lines
    png(build/"screens"/"olafi-mdc-main.png", OlafiDisplay.frame(r))
    for value in (0x0740, 0xAEF1):
        r.cpu.mem_write(r.sym["gOlafiMdcHeard"], struct.pack("<H",value))
        r.lines.clear()
        r.call("UI_DisplayMain")
        assert f"MDC {value:04X}" in r.lines, r.lines
    r.cpu.mem_write(r.sym["gGlobalSysTickCounter"], struct.pack("<I", 623))
    r.lines.clear()
    r.call("UI_DisplayMain")
    assert not any(t.startswith("MDC ") for t in r.lines)
    assert feed(bytes.fromhex("ab"*14)) == 0
    r.cpu.mem_write(r.sym["gEeprom"] + roger, b"\0")
    assert feed(bytes.fromhex(FRAMES[0][2])) == 0
    # Keep shared SMS reception intact even with MDC display disabled.
    for neg in (False, True):
        text = b"hello" if not neg else b"world"
        payload = (b"MS" + text).ljust(51, b"\0") + b"#"
        if neg:
            payload = bytes(b ^ 255 for b in payload)
        assert feed(payload, neg) == 0
        assert text in bytes(r.cpu.mem_read(r.sym["gOlafiMailbox"], 64))
    print("Resident MDC: beep, both polarities, CRC, off and SMS passed")


def overlay(build, who, opcode, frame, negative, finish):
    r = Receiver(build)
    image = (build / "apps/olafi_mdc.app").read_bytes()
    base, = struct.unpack_from("<I", image, 52)
    offset, = struct.unpack_from("<H", image, 16)
    r.cpu.mem_write(base, image[64:])
    r.sym["entry"] = base + offset
    r.sym["key"] = int.from_bytes(r.cpu.mem_read(r.sym["app_api"]+44,4),"little")
    for name in ("app_audio_path", "app_tx_end", "app_backlight_update"):
        r.hook(name, lambda *_: None)
    r.hook("app_asset_read", lambda *_: r.result(0))
    r.hook("app_cfg_load", lambda addr,*_: r.cpu.mem_write(addr, b"M\x70\x50"))
    r.observe_text("UI_PrintStringSmallNormal")
    r.hook("key", lambda *_: r.result(19 if r.events else 13))
    r.enqueue(bytes.fromhex(frame), negative, finish=finish)
    # Allow one extra display pass after the final word.
    r.events.append(0)
    r.call("entry", r.sym["app_api"])
    assert (r.reg[0x5a],r.reg[0x5b],r.reg[0x5d]) == (0x7240,0x99a7,0x0d00)
    assert not r.words
    assert "7050" in r.lines
    if who:
        assert who in r.lines and opcode in r.lines, r.lines
        if who=="7060" and opcode=="0180" and not finish and not negative:
            png(build/"screens"/"olafi-mdc-app.png", OlafiDisplay.frame(r))
    else:
        assert "PTT begin  * end" in r.lines and "7060" not in r.lines and "0740" not in r.lines


if __name__ == "__main__":
    build = Path(sys.argv[1])
    (build/"screens").mkdir(exist_ok=True)
    if "app" not in sys.argv:
        resident(build)
    if "main" not in sys.argv:
        for vector in FRAMES:
            for neg in (False, True):
                for finish in (False, True):
                    overlay(build, *vector, neg, finish)
        overlay(build, None, None, "ab"*14, False, True)
        print("Installed MDC app: FIFO, coalesced IRQ, both polarities, CRC and IDs passed")
