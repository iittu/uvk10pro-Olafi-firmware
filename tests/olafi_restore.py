"""Replay field writes through the linked UART parser and physical flash cache."""
from pathlib import Path
import struct
import sys
from olafi_boot_upload import BootRadio

def check(build):
    elf = build / 'f4hwn.k10.elf'
    r = BootRadio(elf)
    ts = 123456
    r.command(0x0514, struct.pack('<I',ts))
    r.nor[0xca178] = 0x51
    r.call('SETTINGS_InitEEPROM')
    assert r.nor[0xca17f] == 0x51
    assert r.nor[0xc0000:0xc0080] == r.command(0x051b,struct.pack('<HBBI',0,128,0,ts))[8:]
    for addr in (0x0f30,0x0ff8,0x7ff8,0x8868,0x90d8,0xa178,0xa1a0,0xa1a8,0xa208,0xa210,0xc408):
        phys = addr + (0xc0000 if addr < 0xc000 else 0xc5000)
        size = 6 if addr == 0x8868 else 8
        payload = struct.pack('<HBBI',addr,8,0,ts)
        for val in (0,0xaa):
            expected = r.nor[:]
            data = bytes([val])*size
            if addr == 0xa178:
                data = data[:2] + expected[phys+2:phys+8]
            expected[phys:phys+size] = data
            data = data.ljust(8,b'\xff')
            assert r.command(0x051d,payload+data)[:2] == b'\x1e\x05'
            assert r.command(0x051b,payload)[8:] == data
            assert r.nor == expected,hex(addr)
    cold = BootRadio(elf)
    cold.nor = r.nor
    cold.call('SETTINGS_InitEEPROM')
    assert cold.nor[0xca178:0xca17a] == b'\xaa\xaa'
    print('ARM: boundary writes, 128-byte reads, untouched NOR, import migration and cold MDC passed')

if __name__ == '__main__':
    check(Path(sys.argv[1]))
