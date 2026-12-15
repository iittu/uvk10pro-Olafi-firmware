"""Run both Olafi pager overlays on the built Thumb firmware with simulated BK I/O."""

import itertools
import struct
import sys
from collections import deque
from pathlib import Path

from k10_panel_elf import REGS, RETURN
from olafi_geo import sample_battery, setup
from olafi_lcd import RESOURCE, png
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "App/apps/pocsagrx/test"))
import model_rx
import pocsag

ID = 1234567
M, LEFT, RIGHT, EXIT, STAR, DEL, PTT = range(10, 17)
UP = 19  # no key pressed


def digits(s):
    return list(map(int, str(s)))


class Pager:
    def __init__(self, build, tx, cfg=None, english=False, done=True, allowed=True,
                 frequency=43365000, old_api=False, lock=0):
        self.build = build
        self.audio, self.keys, self.tones = deque(), deque(), []
        r, cpu, word, stub, _ = setup(build, ("pager_tx" if tx else "pager_rx",), self.audio)
        self.radio = r
        r.call("RADIO_InitInfo", word(r.sym["gRxVfo"]), 1000, frequency)
        r.set_byte("gSetting_F_LOCK", lock)
        if old_api:
            cpu.mem_write(r.sym["app_api"] + 2, struct.pack("<H", 516))
        sample_battery(r)
        if not english:
            pack = (build / "OlafiLCD.bin").read_bytes()
            r.nor[RESOURCE : RESOURCE + len(pack)] = pack
        r.call("ZH_RefreshLanguage")
        if cfg:
            r.nor[0x1A2040:0x1A2050] = struct.pack("<IBBBBII", *cfg, 0, 0)
        self.frames, self.labels, self.shots = [], [], {}
        self.fifo, self.events, self.regs = [], [], {}
        self.writes = []
        self.time = 0

        # Replace only hardware services in this copy of the jump table.
        # The loader, configuration, display, Pinyin and packet code all run on ARM.
        def mock(offset, fn):
            addr = 0x20005000 + offset
            cpu.mem_write(addr, b"\x70\x47")
            cpu.mem_write(r.sym["app_api"] + offset, struct.pack("<I", addr | 1))
            name = f"mock{offset}"
            r.sym[name] = addr
            r.hook(name, lambda x, y, z, w: cpu.reg_write(REGS[0], fn(x, y) or 0))

        def write(reg, value):
            self.regs[reg] = value
            self.writes.append((reg, value))
            if reg == 0x5F:
                assert self.events[-1] == "prepared"
                self.fifo += [value & 255, value >> 8]
            if reg == 0x59 and value == 0x868:
                assert len(self.fifo) == 1 + (self.regs[0x5D] >> 8) <= 256
                self.events.append("start")

        def read(reg, _):
            if reg == 0x0C:
                return 1
            if reg == 2:
                return 0x8000 if done else 0x2000
            return self.regs.get(reg, 0)

        mock(76, read)
        mock(80, write)
        mock(364, lambda *_: self.events.append("prepared"))
        mock(160, lambda *_: self.events.append("end"))
        mock(164, lambda x, _: self.events.append("pa" + str(x)))
        mock(52, lambda hz, ms: self.tones.append((hz, ms)))
        mock(104, lambda *_: self.events.append("rx"))
        # The simulated ADC has a continuous 9600 Hz stream.
        ticks = itertools.count(0, 2000)
        mock(344, lambda *_: next(ticks))
        if not allowed:
            r.set_byte("gBatteryDisplayLevel", 0)
        stub("app_ticks_ms", lambda: self.time)

        def text_hook(cpu, addr, size, data):
            data = bytes(cpu.mem_read(cpu.reg_read(REGS[0]), 90)).split(b"\0")[0]
            self.labels.append(data.decode("gb2312", "replace"))

        for off in (24, 28, 60, 64, 68, 428):
            a = word(r.sym["app_api"] + off) & ~1
            cpu.hook_add(UC_HOOK_CODE, text_hook, begin=a, end=a)

        def frame(*_):
            self.frames.append((self.labels, r.frame()))
            self.labels = []

        mock(32, frame)

        def key():
            self.time += 100 if tx else 50
            if self.audio:
                return UP
            while self.keys:
                k = self.keys.popleft()
                if isinstance(k, tuple):
                    # VFO contains the RX and TX frequency records, both initialized above.
                    vfo = word(r.sym["gTxVfo"])
                    data = bytes(cpu.mem_read(vfo, 128))
                    offset = data.rindex(struct.pack("<I", frequency))
                    cpu.mem_write(vfo + offset, struct.pack("<I", k[0]))
                elif isinstance(k, str):
                    self.shots[k] = self.frames[-1]
                elif isinstance(k, list):
                    self.audio.extend(k)
                    return UP
                else:
                    return k
            raise AssertionError(("keys exhausted", self.frames[-1][0], self.events))

        stub("key", key)

        def stack(cpu, access, addr, size, v, data):
            raise AssertionError(
                ("IRQ reserve overwritten", hex(addr), hex(cpu.reg_read(UC_ARM_REG_PC)))
            )

        cpu.hook_add(UC_HOOK_MEM_WRITE, stack, begin=r.sym["_ebss"], end=r.sym["_ebss"] + 383)

    def run(self, *commands):
        for k in commands:
            self.keys.append(k)
            if isinstance(k, int) and k != UP:
                self.keys.append(UP)
        self.keys.append(EXIT)
        cpu = self.radio.cpu
        cpu.reg_write(REGS[0], 0)
        cpu.reg_write(UC_ARM_REG_SP, 0x20004000 - 768)
        cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
        try:
            cpu.emu_start(self.radio.sym["APP_LaunchOverlay"] | 1, RETURN, count=400_000_000)
            assert cpu.reg_read(UC_ARM_REG_PC) == RETURN and not cpu.reg_read(REGS[0]) and not self.keys
        except Exception:
            print(
                hex(cpu.reg_read(UC_ARM_REG_PC)),
                hex(cpu.reg_read(UC_ARM_REG_LR)),
                len(self.audio),
                len(self.keys),
                self.events,
                self.frames[-1][0] if self.frames else "no LCD",
            )
            raise
        for name, (_, frame) in self.shots.items():
            png(self.build / "screens" / ("pager-" + name + ".png"), frame)
        return self

    def shows(self, name, *expected):
        labels = self.shots[name][0]
        assert all(v in labels for v in expected), (name, labels, expected)

    def wire(self, ric, func, raw, baud=1200, invert=True):
        expected = pocsag.bits([(ric, func, raw)])
        bits = [((byte >> i) & 1) for byte in self.fifo for i in range(7, -1, -1)]
        assert bits == [b ^ invert for b in expected], (len(bits), len(expected), raw)
        assert self.events == ["prepared", "pa1", "start", "pa0", "end"]
        assert (0x72, 0x3065 if baud == 1200 else 0x14A6) in self.writes
        assert all(not self.regs[reg] for reg in (0x59, 0x58, 0x70, 0x3F, 0x40, 0x2B, 0x72))
        return bits


def signal(bits, baud=1200):
    return (
        model_rx.channel(
            model_rx.nrz_wave(bits, baud=baud, dev=4500),
            hp_hz=750,
            noise_hz=65,
            ppm=210,
            seed=3,
            gap_ms=200,
        )
        + [2048] * 14000
    )


def check(build):
    (build / "screens").mkdir(exist_ok=True)
    # Off-band preview alone, including repeated PTT, must not touch the modem.
    extra = 15262500
    t = Pager(build, True, frequency=extra).run(5, PTT, PTT, "permit", EXIT)
    t.shows("permit", "有授权按MENU")
    assert not t.events and not t.writes
    t = Pager(build, True, frequency=extra).run(
        5, 2, 0, PTT, M, "once", PTT, "paged", PTT, PTT, "again", EXIT
    )
    t.shows("once", "按PTT单发")
    t.shows("paged", "已发射")
    t.shows("again", "有授权按MENU")
    t.wire(ID, 0, "520")
    for seq in ([EXIT], [UP] * 110):
        t = Pager(build, True, frequency=extra).run(1, PTT, M, *seq, PTT, PTT, EXIT)
        assert not t.events and not t.writes
    for f in (12150000, 13702499, 15597501, 15680000, 16349999, 17397501,
              24300000, 40602500, 44997501, 45750000):
        t = Pager(build, True, frequency=f).run(5, PTT, PTT, "protected")
        t.shows("protected", "保护频段禁发")
        assert not t.events and not t.writes
    for f in (13702500, 14399999, 14800000, 15597500, 16350000, 17397500, 44000000, 44997500):
        t = Pager(build, True, frequency=f).run(1, PTT, PTT, "edge", EXIT)
        t.shows("edge", "有授权按MENU")
        assert not t.events and not t.writes
    for kwargs in ({"lock": 1}, {"allowed": False}, {"old_api": True}):
        t = Pager(build, True, frequency=extra, **kwargs).run(1, PTT, PTT, "restricted")
        t.shows("restricted", "请更新固件" if "old_api" in kwargs else "发射受限")
        assert not t.events and not t.writes
    t = Pager(build, True, frequency=extra).run(5, PTT, M, (extra + 1250,), PTT, "retuned")
    t.shows("retuned", "发射受限")
    assert not t.events and not t.writes
    print("Pager TX: one-shot consent, guards, locks, old firmware, retune and expiry passed")

    tx = Pager(build, True).run(UP, "tx", *digits("5201314"), PTT, "review", PTT, "sent")
    bits = tx.wire(ID, 0, "5201314")
    tx.shows("sent", "已发射")
    rx = Pager(build, False).run(UP, "ready", signal(bits), "number", M, "read")
    rx.shows("number", "新传呼", "5201314", "1/1")
    rx.shows("read", "已读")
    assert rx.tones == [(1800, 65), (2200, 85)] and rx.events == ["rx"]
    print("1200, inverse, numeric, ring, read passed")

    # Unmarked GB2312 starts on the first septet. A private prefix would
    # shift every character on a standalone pager. Test both address functions.
    for presses, caption, func in [(0, "BP机", 2), (1, "K5", 3), (3, "BP机", 2)]:
        tx = Pager(build, True).run(
            STAR, STAR, 0, M, *([1] * presses), "format", PTT, 1, "locked", PTT
        )
        tx.shows("format", caption, "请回电")
        tx.shows("locked", caption, "请回电")
        tx.wire(ID, func, "Gk;X5g")
    tx = Pager(build, True).run(STAR, STAR, 1, 1, 0, "preset", M, "phrase", PTT, PTT, "cn-sent")
    raw = "~" + "".join(chr(c & 127) for c in "请回电".encode("gb2312"))
    tx.shows("phrase", "配对", "请回电")
    cn = tx.wire(ID, 2, raw)
    rx = Pager(build, False).run(
        STAR, signal(cn), "message", DEL, "delete", EXIT, "kept", DEL, M, "cleared"
    )
    rx.shows("message", "静音", "请回电", "1/1")
    rx.shows("kept", "请回电")
    rx.shows("cleared", "等待传呼")
    assert not rx.tones
    tx = Pager(build, True).run(STAR, STAR, *digits(94664), "pinyin", M, LEFT, 1, "glyph", PTT, PTT)
    tx.shows("glyph", "中")
    tx.wire(ID, 2, "VP")
    print("GB2312 phrases, quiet mode, delete confirmation and resident Pinyin passed")

    seq = (M, *digits(9999999), "invalid", M, EXIT, M, *digits(2504), "address", M)
    tx = Pager(build, True).run(*seq, STAR, LEFT, RIGHT, 2, 2, 3, 4, DEL, 5, PTT, "abc", PTT)
    tx.shows("invalid", "号码无效")
    tx.shows("abc", "2504", "512", "NOR", "BDJ")
    abc = tx.wire(2504, 3, "BDJ", 512, False)
    assert struct.unpack_from("<IBBBBII", tx.radio.nor, 0x1A2040) == (2504, 1, 1, 0, 0, ID, 0)
    rx = Pager(build, False).run(
        signal(abc, 512),
        "filtered",
        M,
        *digits(2504),
        M,
        signal(abc, 512),
        "letters",
        0,
        LEFT,
        "recent",
        M,
        "new-id",
    )
    rx.shows("filtered", "等待传呼")
    rx.shows("letters", "BDJ", "512")
    rx.shows("recent", str(ID))
    rx.shows("new-id", "等待传呼", str(ID))
    assert len(rx.tones) == 2
    print("512, normal, multi-tap, ID filtering, saved settings and recent ID passed")

    tx = Pager(build, True).run(STAR, STAR, STAR, PTT, PTT)
    tone = tx.wire(ID, 1, "")
    rx = Pager(build, False).run(
        signal(tone), "tone", signal(bits), "newest", RIGHT, "older", LEFT, "again"
    )
    rx.shows("tone", "只响铃")
    rx.shows("newest", "1/2", "5201314")
    rx.shows("older", "2/2", "只响铃")
    rx.shows("again", "1/2")
    assert len(rx.tones) == 4
    for k in ("", "1"):
        t = Pager(build, True).run(*digits(k), PTT, EXIT if k else UP)
        assert not t.events and not t.writes
    t = Pager(build, True, allowed=False).run(9, PTT, PTT, "denied")
    t.shows("denied", "发射受限")
    assert not t.events and not t.writes
    t = Pager(build, True, done=False).run(9, PTT, PTT, "timeout")
    t.shows("timeout", "发射超时")
    t.wire(ID, 0, "9")
    print("Tone, navigation, cancel, empty, TX lock and timeout restoration passed")

    keys = digits("13800138000")
    tx = Pager(build, True).run(*keys, "phone", PTT, PTT)
    phone = tx.wire(ID, 0, "13800138000")
    phone[576 + 32 + 14 * 32 + 5] ^= 1
    rx = Pager(build, False).run(signal(phone), "call")
    rx.shows("call", "新传呼", "1/1")
    assert "".join(c for c in rx.shots["call"][0] if len(c) == 1 and c.isdigit()) == "13800138000"
    for low in range(8):
        ric = (ID & ~7) | low
        tx = Pager(build, True, (ric, 1, 0, 0, 0), english=True).run(*([2, 3] * 20), 9, PTT, "max", PTT)
        tx.wire(ric, 3, "AD" * 20, invert=False)
    tx = Pager(build, True).run(STAR, STAR, 1, 1, *([9, 4, 6, 6, 4, M, LEFT, 1] * 20), PTT, "max-cn", PTT)
    cn = tx.wire(ID, 2, "~" + "VP" * 20)
    rx = Pager(build, False).run(signal(cn), "full")
    rx.shows("full", "中" * 10)
    assert "1/2" not in rx.shots["full"][0]
    print("One-bit BCH correction, 11-digit display, 8 frame slots and maximum messages passed")

    tx = Pager(build, True).run(1, 3, LEFT, "cursor", 2, PTT, PTT)
    tx.wire(ID, 0, "123")
    tx = Pager(build, True).run(STAR, STAR, 0, M, LEFT, DEL, 0, RIGHT, "select", M, "insert", PTT, PTT)
    tx.shows("insert", "请收到电")
    tx.wire(ID, 2, "".join(chr(c & 127) for c in "请收到电".encode("gb2312")))
    legacy = "".join(chr(c & 127) for c in "已出发".encode("gb2312"))
    old = pocsag.bits([(ID, 3, legacy)])
    rx = Pager(build, False).run(signal(old), "legacy")
    rx.shows("legacy", "已出发")
    rx = Pager(build, False, english=True).run(signal(cn), "no-font")
    rx.shows("no-font", "CN - install font")
    print("Cursor, Chinese insertion, legacy short message bytes and missing font passed")

    # K5 function 3 uses SI for ASCII and SO for GB2312 without bit 7.
    # Some all-Chinese pages have no shifts and look like ordinary ASCII.
    def page(raw):
        return signal(pocsag.bits([(ID, 3, raw)]))

    rx = Pager(build, False).run(
        page("\x0fABC123\x0eDc:C"), "mixed", 1, "plain", 1, "decoded",
        page("VPND2bJT"), "unmarked", page("TEST"), "ascii",
        page("VP"), "ambiguous", 1, "manual", RIGHT, "older-ascii", LEFT, "revisit"
    )
    rx.shows("mixed", "ABC123你好")
    rx.shows("plain", "ABC123Dc:C")
    rx.shows("decoded", "ABC123你好")
    rx.shows("unmarked", "中文测试")
    rx.shows("ascii", "TEST")
    rx.shows("ambiguous", "VP")
    rx.shows("manual", "中")
    rx.shows("older-ascii", "TEST")
    rx.shows("revisit", "中")
    mixed = "\x0f" + "A" * 19 + "\x0e" + "VP" * 11
    rx = Pager(build, False).run(page(mixed), "wrap", RIGHT, "tail")
    rx.shows("wrap", "A" * 19 + " ", "中" * 10, "1/2")
    rx.shows("tail", "中", "2/2")
    print("Mixed and unmarked Chinese, ASCII, manual override and glyph wrapping passed")

    long_text = "ABCDEFGHIJKLMNOPQRST" * 2 + "LAST"
    burst = pocsag.bits([(ID, 3, f"PAGE {j:02d}") for j in range(11)] + [(ID, 3, long_text)])
    rx = Pager(build, False).run(
        signal(burst), "first", RIGHT, "second", RIGHT, "previous", *([RIGHT] * 10), "oldest"
    )
    rx.shows("first", "1/10", "1/2")
    rx.shows("second", "LAST", "2/2")
    rx.shows("previous", "PAGE 10", "2/10")
    rx.shows("oldest", "PAGE 02", "10/10")
    assert len(rx.tones) == 2, rx.tones
    # Holding PTT or leaving preview open cannot transmit.
    for seq in ([1, UP, PTT, PTT, PTT, UP, EXIT, UP], [1, UP, PTT] + [UP] * 110):
        tx = Pager(build, True)
        tx.keys.extend(seq)
        tx.run()
        assert not tx.events and not tx.writes
    print("Multi-batch reception, mailbox rollover, PTT hold and preview expiry passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
