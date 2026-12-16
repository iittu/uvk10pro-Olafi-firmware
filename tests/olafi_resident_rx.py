"""Feed real ADC samples through the resident page, including repeated messages."""
from pathlib import Path
import sys
import struct
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
from olafi_geo import setup, afsk, sample_battery, REGS, RETURN, png


def check(build, jitter):
    r, cpu, word, stub, _ = setup(build, ("aprsrx", "geonav"))
    sample_battery(r)
    cpu.mem_map(0x48000000, 0x3000)
    cpu.mem_write(0x40012400, b'\x02')
    pack = (build/'OlafiLCD.bin').read_bytes()
    r.nor[0x102000:0x102000+len(pack)] = pack
    r.call('ZH_RefreshLanguage')
    def addr(call, last):
        return bytes(c << 1 for c in call.ljust(6)) + bytes([96 + last])
    frame = addr(b'APRS', 0) + addr(b'TEAM', 1) + b'\x03\xf0!3115.10N/12131.10E>'
    samples, bodies = [], []
    for i in range(12):
        samples.extend([2048]*(320+17*i))
        start = len(samples)
        samples.extend(afsk(frame + (b'A'*72 if i % 3 == 2 else b''), i == 6))
        bodies.append((start+1300,len(samples)-360))
    index = 0
    def adc(c, access, a, *args):
        nonlocal index
        value = samples[index] if index < len(samples) else 2048
        index += 1
        cpu.mem_write(a, struct.pack('<I', value))
        cpu.mem_write(r.sym['gGlobalSysTickCounter'],struct.pack('<I',index//80))
    cpu.hook_add(UC_HOOK_MEM_READ, adc, begin=0x40012450,end=0x40012450)
    interruptions, accepted, counts = [], [], []
    def observe(name, fn):
        addr = r.sym[name] & ~1
        cpu.hook_add(UC_HOOK_CODE, lambda *_: fn(), begin=addr,end=addr)
    def check_gap():
        if any(a < index < b for a,b in bodies):
            interruptions.append(index)
    # Model a 1 ms synchronous service once per second. This is an
    # injected timing fault, not a measurement of the hardware.
    next_service = 8000
    def service():
        nonlocal index, next_service
        check_gap()
        if jitter and index >= next_service:
            index += 8
            next_service += 8000
    observe('K10_GPS_ServiceRX',service)
    observe('aprs_push',lambda: accepted.append(index))
    def status():
        s = bytes(cpu.mem_read(cpu.reg_read(REGS[0]),10)).split(b'\0')[0]
        if s.startswith(b'RX '): counts.append(int(s[3:]))
    observe('ZH_Draw',status)
    exited = False
    def panel():
        nonlocal exited
        check_gap()
        if not exited and len(samples) <= index:
            png(build/'screens'/'resident-rx.png', r.frame())
            exited = True
            return 13
        return 19
    stub('KEYBOARD_GetKey',panel)
    cpu.reg_write(UC_ARM_REG_SP,0x20004000-768)
    cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
    cpu.emu_start(r.sym['K10_APRS_Page']|1,RETURN,count=100000000)
    print('samples',index,'frames',len(accepted),'mid-frame services',len(interruptions),'RX',counts)
    assert cpu.reg_read(UC_ARM_REG_PC)==RETURN
    assert not interruptions and len(accepted)==11 and counts==list(range(1,12))


if __name__=='__main__':
    check(Path(sys.argv[1]), True)
    check(Path(sys.argv[1]), False)
