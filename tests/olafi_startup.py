"""Run the release reset vector and K10 STOP path with controlled peripheral timing."""
import argparse
import struct
import zlib
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M0, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK,
                              UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

FLASH, RAM, SWITCH, SCR = 0x08002000, 0x20000000, 0x50000410, 0xE000ED10


class Boot:
    def __init__(self, build, pack=None):
        with (build / "f4hwn.k10.elf").open("rb") as stream:
            self.sym = {s.name: s["st_value"] for s in ELFFile(stream).get_section_by_name(".symtab").iter_symbols()}
        self.cpu = c = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        c.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M0)
        for address, length in [(FLASH - 8192, 0x20000), (RAM, 0x4000), (0x40000000, 0x30000),
                                (0x50000000, 0x6000), (0xE000E000, 0x2000), (0x1FFF0000, 0x10000)]:
            c.mem_map(address, length)
        image = (build / "f4hwn.k10.bin").read_bytes()
        c.mem_write(FLASH, image)
        c.mem_write(RAM, bytes([0xa5]) * 0x4000)  # RAM retained across BL handoff
        sp, self.reset = struct.unpack_from("<II", image)
        c.reg_write(UC_ARM_REG_SP, sp)
        self.nor = bytearray(b"\xff" * 0x200000)
        if pack:
            self.nor[0x102000:0x102000+len(pack)] = pack
        for addr, value in [(SWITCH, 0xffff), (0x50000010, 0xffff), (0x50000810, 0xffff),
                            (0x40013008, 3), (0x40003808, 3), (0x4002105c, 0x8103),
                            (0x40012400, 2), (0x40002804, 0x28), (0x40013800, 0xc0)]:
            self.put(addr, value)
        def adc(cpu, *args):
            self.put(0x40012408, self.word(0x40012408) & ~4)
        c.hook_add(UC_HOOK_MEM_READ, adc, begin=0x40012408, end=0x40012408)
        def read_nor(addr, dst, n):
            assert addr+n <= len(self.nor)
            c.mem_write(dst, bytes(self.nor[addr:addr+n]))
        self.stub("ReadBufferRaw", read_nor)
        for name in ("WaitWIP", "SYSTICK_DelayUs", "UART_Send", "BK4819_WriteRegister", "BK1080_WriteRegister",
                     "BK4819_ReadRegister", "ST7565_WriteByte", "SectorProgram", "SectorErase"):
            self.stub(name, lambda *_: 0)
        self.stub("KEYBOARD_Poll", lambda *_: 19)
        def battery(v, i, _):
            c.mem_write(v, struct.pack("<H", 2000))
            c.mem_write(i, bytes(2))
        self.stub("BOARD_ADC_GetBatteryInfo", battery)
        self.outcome = None

    def put(self, addr, value):
        self.cpu.mem_write(addr, struct.pack("<I", value))

    def word(self, addr):
        return int.from_bytes(self.cpu.mem_read(addr, 4), "little")

    def hook(self, name, callback):
        for symbol, value in self.sym.items():
            if symbol.split(".")[0] == name:
                pc = value & ~1
                self.cpu.hook_add(UC_HOOK_CODE, callback, begin=pc, end=pc)

    def stub(self, name, callback):
        def intercept(cpu, *unused):
            result = callback(*(cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
            if isinstance(result, int):
                cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        self.hook(name, intercept)

    def stop(self, outcome):
        self.outcome = outcome
        self.cpu.emu_stop()

    def home(self, masked=False, rtc=None, resume=None):
        c = self.cpu
        c.reg_write(UC_ARM_REG_PRIMASK, int(masked))
        ticks = self.sym["boot_counter_10ms"]
        def tick(cpu, *args):
            if not c.reg_read(UC_ARM_REG_PRIMASK):
                c.mem_write(ticks, bytes(2))
        c.hook_add(UC_HOOK_MEM_READ, tick, begin=ticks, end=ticks)
        # Deliver the scheduler tick at the volatile flag read. The optimizer
        # can inline APP_Update into main in an otherwise identical release.
        ready = self.sym["gNextTimeslice"]
        def scheduler_tick(cpu, *args):
            if not c.reg_read(UC_ARM_REG_PRIMASK):
                c.mem_write(ready, bytes([1]))
        c.hook_add(UC_HOOK_MEM_READ, scheduler_tick, begin=ready, end=ready)
        if rtc:
            # Start with a ready crystal and a disabled RTC, so clock setup runs.
            self.put(0x4002105c, 3)
            if rtc == "before":
                self.put(0x40002804, 0)
            else:
                c.hook_add(UC_HOOK_MEM_WRITE, lambda *_: self.put(0x40002804, 0),
                           begin=0x4000281c, end=0x4000281c)
        journal = bytearray(b"\xff"*1024)
        if resume:
            # The valid last-run journal and slot header survive a DFU upgrade.
            journal[:8] = b"RSJ1\0\0"+struct.pack("<H",zlib.crc32(bytes(2))&65535)
            self.nor[0x1a2000:0x1a2040] = resume[:64]
            self.hook("APP_MenuOpen", lambda *_: self.stop("resume"))
            self.stub("SPI_WriteByte", lambda *_: 0)  # NOR status register is unlocked
        def security(cmd, addr, dst):
            off, n = addr-0x1000, c.reg_read(UC_ARM_REG_R3)
            if cmd==0x48:
                c.mem_write(dst, bytes(journal[off:off+n]))
            elif cmd==0x42:
                journal[off:off+n]=c.mem_read(dst,n)
        self.stub("PY25Q16_Security", security)
        seen = []
        self.hook("UI_DisplayMain", lambda *_: seen.append("home"))
        self.hook("ST7565_BlitFullScreen", lambda *_: self.stop("home LCD") if seen else None)
        self.hook("HardFault_Handler", lambda *_: self.stop("hard fault"))
        c.emu_start(self.reset, 0, count=2_000_000)
        if resume:
            assert journal[8]==0xfe, journal[:16]
        return self.outcome or "stalled"

    def wake(self, timing):
        c = self.cpu
        event = False
        def rise():
            nonlocal event
            self.put(SWITCH, 0x80)
            event = True
        self.put(SWITCH, 0x80 if timing == "already on" else 0)
        def arm(cpu, kind, addr, n, value, data):
            if value & 4 and timing == "before WFE":
                rise()
        c.hook_add(UC_HOOK_MEM_WRITE, arm, begin=SCR, end=SCR)
        def instruction(cpu, addr, size, data):
            nonlocal event
            op = bytes(c.mem_read(addr, 2))
            if op == b'\x40\xbf':  # SEV sets the Cortex-M event register.
                event = True
            elif op == b'\x20\xbf':  # WFE consumes an event or sleeps.
                if not event and timing == "asleep":
                    rise()
                if not event:
                    self.stop("asleep with switch on" if self.word(SWITCH) else "asleep with switch off")
                    return
                event = False
            else:
                return
            c.reg_write(UC_ARM_REG_PC, (addr+2) | 1)
        c.hook_add(UC_HOOK_CODE, instruction)
        c.hook_add(UC_HOOK_MEM_WRITE, lambda cpu,k,a,n,v,d: self.stop("reset") if v & 4 else None,
                   begin=0xE000ED0C, end=0xE000ED0C)
        for name in ("ST7565_FillScreen", "ST7565_ShutDown", "BK4819_Sleep"):
            self.stub(name, lambda *_: 0)
        c.emu_start(self.sym["BOARD_K10_PowerOff"] | 1, 0, count=100_000)
        return self.outcome or "stalled"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--compare-old", action="store_true")
    args = parser.parse_args()
    pack = (args.build / "OlafiLCD.bin").read_bytes()
    for timing in ("off", "already on", "before WFE", "asleep"):
        result = Boot(args.build).wake(timing)
        print(timing, result, flush=True)
        expected = "asleep with switch off" if timing == "off" else "reset"
        if args.compare_old and timing == "before WFE":
            expected = "asleep with switch on"
        assert result == expected
    for masked, rtc, font in [(False,None,None), (False,None,pack), (True,None,pack),
                              (False,"before",pack), (False,"after",pack)]:
        board = Boot(args.build, font)
        result = board.home(masked, rtc)
        print("inherited IRQ mask", masked, "RTC stall", rtc, "font", bool(font), result, flush=True)
        assert result == ("stalled" if args.compare_old and (masked or rtc) else "home LCD")
        if not args.compare_old:
            # The bootloader supplies a 48 MHz HCLK with undivided APB.
            assert board.word(board.sym["SystemCoreClock"]) == 48_000_000
            assert not board.word(0x40021008) & (1 << 14)  # RCC_CFGR.PPRE < 4
            for name, addr in (("LCD SPI1", 0x40013000), ("NOR SPI2", 0x40003800)):
                cr1 = board.word(addr)
                divider = 2 << ((cr1 >> 3) & 7)  # SPI_CR1.BR
                assert cr1 & (1 << 6) and divider == 2, (name, hex(cr1), divider)

    if not args.compare_old:
        for name in ("aprsrx","geonav","aprstx"):
            app=(args.build/"apps"/(name+".app")).read_bytes()
            result=Boot(args.build,pack).home(resume=app)
            print("last app",name,result)
            assert result==("resume" if name=="aprstx" else "home LCD")
