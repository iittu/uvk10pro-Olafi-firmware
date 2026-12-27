"""Replay the K10 Thumb firmware with synthetic NOR and a captured BLE transport.
uv run --with unicorn==2.1.4 --with pyelftools tests/k10_panel_elf.py path/to/firmware.elf
"""
import json
import shlex
import struct
import subprocess
import tempfile
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_SP,
)

REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
RETURN = 0x08001ff0
SCRATCH = 0x20005000


class Radio:
    def __init__(self, path):
        self.cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.cpu.mem_map(0x08000000, 0x20000)
        self.cpu.mem_map(0x20000000, 0x6000)
        with path.open("rb") as f:
            elf = ELFFile(f)
            for section in elf.iter_sections():
                if section["sh_flags"] & 2 and section["sh_type"] == "SHT_PROGBITS":
                    self.cpu.mem_write(section["sh_addr"], section.data())
            symbols = list(elf.get_section_by_name(".symtab").iter_symbols())
            self.sym = {s.name: s["st_value"] for s in symbols}
            cache = next(s for s in symbols if s.name == "gMR_ChannelAttributes_Cache")
            # The reset/EEPROM initializer marks each entry's channel_id as 0xffff.
            self.cpu.mem_write(cache["st_value"], b"\xff" * cache["st_size"])
        self.nor = bytearray(b"\xff"*0x20000)
        self.writes = []
        self.replies = []
        self.hook("PY25Q16_ReadBuffer", self.read)
        self.hook("PY25Q16_WriteBuffer", self.write)
        self.hook("K10_BLE_SendFrame", self.reply)

    def hook(self, symbol, handler):
        def callback(cpu, addr, size, data):
            handler(*[cpu.reg_read(r) for r in REGS])
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        address = self.sym[symbol] & ~1
        return self.cpu.hook_add(UC_HOOK_CODE, callback, begin=address, end=address)

    def read(self, addr, buf, size, _):
        assert addr + size <= len(self.nor)
        self.cpu.mem_write(buf, bytes(self.nor[addr:addr+size]))

    def write(self, addr, buf, size, append):
        assert not append and addr + size <= 0x8800
        self.writes.append((addr, size))
        self.nor[addr:addr+size] = self.cpu.mem_read(buf, size)

    def reply(self, buf, size, *_):
        self.replies.append(bytes(self.cpu.mem_read(buf, size)))

    def call(self, name, *args):
        for reg, value in zip(REGS, args):
            self.cpu.reg_write(reg, value)
        if len(args) > 4:
            self.cpu.mem_write(0x20004000, struct.pack("<" + "I" * (len(args) - 4), *args[4:]))
        self.cpu.reg_write(UC_ARM_REG_SP, 0x20004000)
        self.cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.cpu.emu_start(self.sym[name] | 1, RETURN, count=1_000_000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == RETURN, name
        return self.cpu.reg_read(REGS[0])

    def command(self, cmd, body):
        self.replies.clear()
        self.cpu.mem_write(self.sym["BLE_Command"], struct.pack("<HH", cmd, len(body)) + body)
        self.call("UART_HandleCommand", 2)
        if self.replies:
            assert len(self.replies) == 1
            return self.replies[0]

    def byte(self, symbol):
        return self.cpu.mem_read(self.sym[symbol], 1)[0]


def layout(build, fields=None):
    # Ask the target compiler for this preset's layout (NOAA changes EEPROM_t).
    entry = next(e for e in json.loads((build / "compile_commands.json").read_text())
                 if e["file"].endswith("/App/app/main.c"))
    args = shlex.split(entry["command"])
    args = args[:args.index("-o")]
    fields = fields or ["offsetof(__typeof__(gEeprom), SET_NAV)", "offsetof(__typeof__(gEeprom), VFO_OPEN)",
              "offsetof(__typeof__(gEeprom), FreqChannel)", "offsetof(__typeof__(gEeprom), NoaaChannel)",
              "offsetof(VFO_Info_t, CHANNEL_SAVE)", "KEY_K10_VM", "offsetof(VFO_Info_t, StepFrequency)",
              "offsetof(VFO_Info_t, Band)", "GPIOA_BASE", "GPIOB_BASE", "offsetof(GPIO_TypeDef, BSRR)",
              "offsetof(GPIO_TypeDef, BRR)"]
    src = '#include "py32f0xx.h"\n#include <stddef.h>\n#include "misc.h"\n#include "settings.h"\n#include "ui/menu.h"\n#include "driver/keyboard.h"\n#include "functions.h"\n'
    src += 'const unsigned vals[] __attribute__((section(".layout"))) = {' + ','.join(fields) + '};'
    with tempfile.TemporaryDirectory() as d:
        obj = Path(d) / "layout.o"
        subprocess.run(args + ["-fno-lto", "-x", "c", "-c", "-", "-o", str(obj)],
                       cwd=entry["directory"], input=src, text=True, check=True)
        with obj.open("rb") as f:
            return struct.unpack(f"<{len(fields)}I", ELFFile(f).get_section_by_name(".layout").data())


def check(path):
    r = Radio(path)
    token = 0x12345678
    record = bytearray(64)
    struct.pack_into("<II", record, 0, 43880000, 60000)
    record[10:14] = bytes([1, 0, 2, 1])
    record[16], record[23] = 1, 4
    if (path.parent / "OlafiLCD.bin").exists():
        record[14] = 9  # K8 mirror for native step 4 (12.5 kHz)
    record[24:28] = b"TEST"
    struct.pack_into("<I", record, 40, 1000)

    def body(addr, n, session=token):
        return struct.pack("<IHHI", addr, n, 0, session)

    assert r.byte("gK10ChannelProgramming") == 1
    assert not r.command(0x02c5, body(0, 64)+record)
    assert r.command(0x02bc, struct.pack("<II", token, 0))[:2] == b"\xbd\x02"
    r.cpu.mem_write(r.sym["gK10ChannelProgramming"], b"\x00")
    assert not r.command(0x02c5, body(0, 64)+record)
    r.cpu.mem_write(r.sym["gK10ChannelProgramming"], b"\x01")
    assert not r.command(0x02c5, body(0, 64, token+1)+record)
    assert not r.command(0x02c5, body(0, 128)+record)
    assert not r.writes
    assert r.command(0x02c5, body(0, 64)+record) == struct.pack("<HHI", 0x2c6, 4, 0)
    assert r.command(0x02c5, body(0x11000, 1)+b"\x05")
    assert r.command(0x02c3, body(0, 64))[12:] == record
    assert r.command(0x02c3, body(0x11000, 1))[12:] == b"\x05"
    assert r.nor[:8] == record[:8] and r.nor[0x4000:0x4004] == b"TEST"
    assert {addr for addr, n in r.writes} == {0, 0x4000, 0x8000}
    previous = r.nor[:]
    # Both records must validate before programming the first one.
    invalid = bytearray(record)
    invalid[13] = 2
    assert not r.command(0x02c5, body(64, 128)+record+invalid)
    for addr in (1, 0xffc1, 0x13000, 0x20000, 0xa0000, 0xc0000, 0x1ff000, 0xffffffff):
        assert not r.command(0x02c5, body(addr, 64)+record)
    assert r.nor == previous
    def deleted(reply, addr):
        if 'gCpsDelete' in r.sym:
            # Exercise the wire framing here. olafi_ble_delete.py drives
            # the actual display, key events and physical NOR mapping.
            assert not reply and r.byte("gCpsDelete") == 1 + addr // 64
            r.cpu.mem_write(r.sym["gCpsPhase"], b"\x02")
            r.call("UART_K10_DeleteDecision", 1)
            assert r.replies == [struct.pack("<HHI", 0x02c6, 4, addr)]
        else:
            assert reply
    if "gCpsDelete" in r.sym:
        light = r.hook("BACKLIGHT_TurnOn", lambda *_: None)
    deleted(r.command(0x02c5, body(0, 64)+b"\xff"*64), 0)
    assert r.command(0x02c3, body(0, 64))[12:] == b"\xff"*64

    # Official CPS 0.56 declares only the fixed header, unlike the compact client.
    r.cpu.mem_map(0x40020000, 4096)
    r.cpu.mem_write(r.sym[next(name for name in r.sym if name == "gOn" or name == "gOn.lto_priv.0")], b"\x01")
    cursor = 0
    def receive(cmd, declared, payload):
        nonlocal cursor
        raw = struct.pack("<HH",cmd,declared) + payload
        crc = 0xffff
        for value in raw:
            crc ^= value
            for _ in range(8): crc = (crc >> 1) ^ (0x8408 if crc & 1 else 0)
        frame = b"\xab\xcd"+struct.pack("<H",len(raw))+raw+struct.pack("<H",crc^0xffff)+b"\xdc\xba"
        for value in frame:
            r.cpu.mem_write(r.sym["BLE_DMA_Buffer"]+cursor, bytes([value]))
            cursor=(cursor+1)%256
        r.cpu.mem_write(0x40020070,struct.pack("<I",256-cursor))
        r.replies.clear()
        if r.call("UART_IsCommandAvailable",2): r.call("UART_HandleCommand",2)
        return r.replies
    # Android's K8 parser requires the 52-byte 0x02BD payload, including the
    # zero UUID sent by stock firmware and parameter version 0 at offset 18.
    hello = struct.pack("<II", token, 0) + bytes(16)
    for declared in (4, 24):
        reply, = receive(0x02bc, declared, hello)
        assert len(reply) == 56 and reply[:4] == struct.pack("<HH", 0x02bd, 52)
        expected_version = b"Olafi v1.3.13" if (path.parent / "OlafiLCD.bin").exists() else b"F4HWN v7.0.0"
        assert reply[4:20].rstrip(b"\0") == expected_version
        assert reply[22:24] == bytes(2) and reply[40:56] == bytes(16)
    assert receive(0x02c5,12,body(64,64)+record+bytes(64)) == [struct.pack("<HHI",0x2c6,4,64)]
    assert r.command(0x02c3,body(64,64))[12:] == record
    assert not receive(0x02c5,12,body(64,64)+bytes(2))
    deleted(receive(0x02c5,12,body(64,64)+bytes([255])*64+bytes(64)), 64)
    # WeChat UV CPS declares the entire padded 128-byte array and sets the
    # advance flag even when a single channel record is being written.
    fixed = struct.pack("<IHHI", 64, 64, 1, token)
    ack = [struct.pack("<HHI", 0x2c6, 4, 64)]
    assert not receive(0x02c5,140,fixed+record)
    assert receive(0x02c5,140,fixed+record+bytes(64)) == ack
    assert r.command(0x02c3,body(64,64))[12:] == record
    reserved_flag = struct.pack("<IHHI", 64, 64, 0x0101, token)
    assert not receive(0x02c5,140,reserved_flag+bytes(128))
    assert not receive(0x02c5,140,fixed+bytes(63)+b"\x01"+bytes(64))
    assert r.command(0x02c3,body(64,64))[12:] == record
    deleted(receive(0x02c5,140,fixed+bytes(128)), 64)
    assert r.command(0x02c3,body(64,64))[12:] == b"\xff"*64

    # Key identities and short / long handling at the resident dispatcher.
    press = lambda key, down, held: r.call("MAIN_ProcessKeys", key, down, held)
    press(15, 1, 0)
    press(15, 0, 0)
    assert r.byte("gK10DialArmed")
    assert not r.byte("gWasFKeyPressed")
    press(15, 1, 0)
    press(15, 0, 0)
    assert not r.byte("gK10DialArmed")
    launches = []
    r.hook("K10_APRS_Page", lambda *_: launches.append("APRS"))
    r.hook("APP_MenuOpen", lambda *_: launches.append("Apps"))
    def shortcut():
        if "gSetting_function_first" in r.sym:
            press(15, 1, 0)
            press(15, 0, 0)

    shortcut()
    press(2, 1, 0)
    assert not launches
    press(2, 0, 0)
    shortcut()
    press(6, 1, 0)
    press(6, 1, 1)
    press(6, 0, 1)
    assert launches == ["APRS", "Apps"]

    nav, vfo_open, freq, wx, saved, vm_key, step, band, gpio_a, gpio_b, set_pin, clear_pin = layout(path.parent)
    eeprom = r.sym["gEeprom"]
    r.cpu.mem_write(eeprom + nav, b"\x01")
    # app_get_key exposes the right arrow as list-DOWN, and left as list-UP.
    assert r.call("app_nav_dir", 12) & 255 == 1
    assert r.call("app_nav_dir", 11) & 255 == 255
    r.cpu.mem_write(eeprom + vfo_open, b"\x01")
    r.cpu.mem_write(eeprom + freq, struct.pack("<H", 1029))
    r.cpu.mem_write(eeprom + wx, struct.pack("<H", 1031))
    r.cpu.mem_write(eeprom, struct.pack("<H", 1029))
    r.cpu.mem_write(r.sym["gTxVfo"], struct.pack("<I", SCRATCH))
    r.cpu.mem_write(SCRATCH + saved, struct.pack("<H", 1029))
    assert r.command(0x02c5, body(0, 64) + record)
    press(vm_key, 1, 0)
    press(vm_key, 0, 0)
    assert r.cpu.mem_read(eeprom, 2) == b"\0\0"
    r.cpu.mem_write(SCRATCH + saved, b"\0\0")  # complete resident VFO reload
    press(vm_key, 0, 0)
    assert r.cpu.mem_read(eeprom, 2) == struct.pack("<H", 1029)
    r.cpu.mem_write(SCRATCH + saved, struct.pack("<H", 1029))
    shortcut()
    press(6, 0, 0)
    assert r.cpu.mem_read(eeprom, 2) == struct.pack("<H", 1031)
    r.cpu.mem_write(SCRATCH + saved, struct.pack("<H", 1031))
    shortcut()
    press(6, 0, 0)
    assert r.cpu.mem_read(eeprom, 2) == struct.pack("<H", 1029)
    assert launches == ["APRS", "Apps"]

    # Frequency computation and state updates are real, RF register I/O is stubbed.
    r.hook("BK4819_SetFrequency", lambda *_: None)
    r.hook("BK4819_RX_TurnOn", lambda *_: None)
    r.cpu.mem_write(SCRATCH, struct.pack("<I", 43880000))
    r.cpu.mem_write(SCRATCH+saved, struct.pack("<H", 1029))
    r.cpu.mem_write(SCRATCH+step, struct.pack("<H", 1250))
    r.cpu.mem_write(SCRATCH+band, b"\x05")
    press(11, 1, 0)
    assert struct.unpack("<I",r.cpu.mem_read(SCRATCH,4))[0] == 43881250
    press(12, 1, 0)
    assert struct.unpack("<I",r.cpu.mem_read(SCRATCH,4))[0] == 43880000

    # Replay the empty bank found in the operator's saved K10 image.
    deleted(r.command(0x02c5, body(0, 64) + b"\xff"*64), 0)
    for name in ("UI_DisplayClear", "UI_PrintStringSmallBold", "UI_PrintStringSmallNormal",
                 "ST7565_BlitFullScreen", "SYSTEM_DelayMs", "SYSTICK_DelayUs"):
        r.hook(name, lambda *_: None)
    keys = iter([13, 19, 10, 19])  # EXIT/release, then MENU/release
    r.hook("KEYBOARD_GetKey", lambda *_: r.cpu.reg_write(REGS[0], next(keys)))
    writes = len(r.writes)
    press(vm_key, 0, 0)
    assert len(r.writes) == writes and r.cpu.mem_read(eeprom, 2) == struct.pack("<H", 1029)
    press(vm_key, 0, 0)
    assert r.cpu.mem_read(eeprom, 2) == b"\0\0"
    assert struct.unpack_from("<I", r.nor)[0] == 43880000

    if "gCpsDelete" in r.sym:
        r.cpu.hook_del(light)
    r.cpu.mem_map(gpio_a, 4096)
    pins = [(gpio_b, 6), (gpio_a, 15), (gpio_b, 5), (gpio_a, 13)]
    state = {}
    def gpio_write(cpu, access, addr, size, value, user):
        for bank, pin in pins:
            if addr in (bank+set_pin,bank+clear_pin) and value & (1<<pin):
                state[bank,pin] = addr == bank+set_pin
    r.cpu.hook_add(UC_HOOK_MEM_WRITE,gpio_write,begin=gpio_a,end=gpio_a+4095)
    olafi = (path.parent / "OlafiLCD.bin").exists()
    if olafi:
        # TIM1_CH3, TIM2_CH1 and TIM3_CH2 now drive the three LCD channels.
        r.cpu.mem_map(0x40000000, 4096)
        r.cpu.mem_map(0x40012000, 4096)
        def compare(cpu, access, addr, size, value, user):
            for i,reg in enumerate((0x40012c3c,0x40000034,0x40000438)):
                if addr == reg:
                    assert value in (0,2000,2400)
                    state[pins[i]] = bool(value)
        r.cpu.hook_add(UC_HOOK_MEM_WRITE,compare,begin=0x40000000,end=0x40012cff)
    for index in range(7):
        r.cpu.mem_write(r.sym["gSetting_k10_rgb"], bytes([index]))
        r.call("K10_RgbState", 128, 1)
        observed = sum(int(state[pin]) << bit for bit,pin in enumerate(pins[:3]))
        assert observed == (index or 7) and state[pins[3]]
    for flag, expected in [(1,2),(2,1)]:
        r.call("K10_RgbState", flag, 1)
        assert sum(int(state[p])<<i for i,p in enumerate(pins[:3])) == expected

    if olafi:
        assert state[pins[3]]
        for index in range(8):
            r.cpu.mem_write(r.sym["gSetting_k10_rgb"], bytes([index]))
            r.call("K10_RgbState", 4, 1)  # suppress both pending RX and TX
            for lit in (0, 1, 1, 0, 1):
                r.call("K10_RgbState", 128, lit)
                rgb = sum(int(state[p])<<i for i,p in enumerate(pins[:3]))
                assert rgb == ((index or 7) if lit and index != 7 else 0)
                assert state[pins[3]] == lit
            r.call("K10_RgbState", 4, 0)
            assert state[pins[0]]
        r.call("K10_RgbState", 2, 0)
        r.call("K10_RgbState", 1, 0)
        assert state[pins[3]] and not any(state[p] for p in pins[:3])

        # Replay the actual backlight switch, including off and always-on.
        # Neither received nor transmitted traffic owns PA13.
        (timeout,) = layout(path.parent, ["offsetof(__typeof__(gEeprom), BACKLIGHT_TIME)"])
        r.cpu.mem_write(r.sym["gK5startup"], b"\0")
        for index in range(8):
            r.cpu.mem_write(r.sym["gSetting_k10_rgb"], bytes([index]))
            for interval in (0, 1, 61):
                r.cpu.mem_write(eeprom + timeout, bytes([interval]))
                r.call("BACKLIGHT_TurnOn")
                assert state[pins[3]] == bool(interval), (index, interval)
                timer = r.cpu.mem_read(r.sym["gBacklightCountdown_500ms"], 2)
                assert struct.unpack("<H", timer)[0] == (11 if interval == 1 else 0)
                assert r.byte("k10_rgb_flags") & 3 == 0
                for flag in (1, 2):
                    r.call("K10_RgbState", flag, 1)
                    assert state[pins[3]] == bool(interval)
                    r.call("BACKLIGHT_TurnOff")
                    assert not state[pins[3]]
                    r.call("K10_RgbState", flag, 0)
                    assert not any(state.values())
                    r.call("BACKLIGHT_TurnOn")
        r.call("BACKLIGHT_TurnOff")
        print("K10 keypad: all panel settings, timed/off/always-on, RX/TX and broadcast passed")

        # Use the separate indicator-only RGB path to observe activity
        # without the idle LCD colour mixing in. Never touch real radio I/O.
        r.hook("BK4819_WriteRegister", lambda *_: None)
        r.call("app_led", 1)
        assert r.byte("k10_rgb_flags") & 3 == 0
        assert not any(state.values())
        r.call("K10_RgbState", 1, 1)
        assert [state[p] for p in pins] == [False, True, False, False]
        r.call("K10_RgbState", 1, 0)
        r.call("BK4819_ToggleGpioOut", 1, 1)
        assert [state[p] for p in pins] == [True, False, False, False]
        r.call("K10_RgbState", 4, 1)
        assert not any(state.values())
        r.call("BK4819_ToggleGpioOut", 1, 0)
        r.call("K10_RgbState", 4, 0)
        assert not any(state.values())

        # A complete low window followed by 8.14 V skips display level 2.
        r.cpu.mem_write(r.sym["gBatteryCalibration"], struct.pack("<6H", 1500, 1725, 1825, 1900, 2000, 2300))
        def sample(*readings):
            r.cpu.mem_write(r.sym["gBatteryVoltages"], struct.pack("<4H", *readings))
            r.call("BATTERY_GetReadings", 0)
        sample(2035, 2035, 0, 2035)
        assert not r.byte("gLowBattery")
        for confirmed in (0, 1):
            sample(*([1650]*4))
            assert r.byte("gLowBattery")
            r.cpu.mem_write(r.sym["gLowBatteryConfirmed"], bytes([confirmed]))
            r.cpu.mem_write(r.sym["gLowBatteryBlink"], bytes([1]))
            sample(*([2035]*4))
            assert r.cpu.mem_read(r.sym["gBatteryVoltageAverage"], 2) == struct.pack("<H", 814)
            assert r.byte("gBatteryDisplayLevel") == 6
            assert not any(r.byte(name) for name in ("gLowBattery", "gLowBatteryConfirmed", "gLowBatteryBlink"))
        sample(*([2300]*4))
        assert r.byte("gBatteryDisplayLevel") == 7

    def gps(lat, lon):
        r.cpu.mem_write(SCRATCH, lat+b"\0"+lon+b"\0")
        return r.call("K10_GPS_ParseAprs", SCRATCH, SCRATCH+len(lat)+1, SCRATCH+32, SCRATCH+36)
    assert gps(b"3100.01N", b"12100.02E")
    assert struct.unpack("<ii", r.cpu.mem_read(SCRATCH + 32, 8)) == (31000166, 121000333)
    assert gps(b"9000.00S", b"18000.00W")
    assert struct.unpack("<ii", r.cpu.mem_read(SCRATCH + 32, 8)) == (-90000000, -180000000)
    assert not gps(b"0000.00N", b"18000.01E")
    assert not gps(b"0000.00N", b"01059.99N")
    assert not gps(b"9000.01N", b"12100.02E")
    assert not gps(b"3161.00N", b"12100.02E")
    assert not gps(b"3X00.01N", b"12100.02E")
    print("K10 ELF: BLE channel program/read/delete and bounds, V/M, WX, Dial, app shortcuts, VFO/app direction, RGB GPIO and GPS parsing passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
