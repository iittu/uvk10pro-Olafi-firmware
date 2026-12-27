"""Exercise the linked binary. Optional second argument is a v1.3.10 build.

Counts are Thumb instructions and SPI writes with mocked NOR and radio I/O,
not elapsed time, RF sensitivity or test results from a physical panel.
"""
import struct
import sys
from pathlib import Path
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP
from k10_panel_elf import layout, REGS, RETURN
from olafi_lcd import OlafiDisplay, RESOURCE
from olafi_boot_upload import BootRadio


def display(build):
    r = OlafiDisplay(build)
    pack = (build / 'OlafiLCD.bin').read_bytes()
    r.nor[RESOURCE:RESOURCE+len(pack)] = pack
    r.call('ZH_RefreshLanguage')
    assert not r.byte('gK10English')
    frames = []
    counts = {}

    def measure(title, name, *args):
        def count(*_):
            counts[title] += 1
        counts.setdefault(title, 0)
        hook = r.cpu.hook_add(UC_HOOK_CODE, count)
        r.call(name, *args)
        r.cpu.hook_del(hook)

    for name in ('ZH_Draw', 'ZH_DrawSmall'):
        for y in range(8):
            r.call('UI_DisplayClear')
            measure(name, name, r.put('下花园中继'), 0, 0, y, 6)
            frames.append(r.frame())
    han = ''.join(bytes([h, l]).decode('gb2312') for h in range(0xb0, 0xf8)
                  for l in range(0xa1, 0xff) if h != 0xd7 or l <= 0xf9)
    assert len(han) == 6763
    for i in range(0, len(han), 10):
        r.call('UI_DisplayClear')
        r.call('ZH_Draw', r.put(han[i:i+10]), 0, 0, i//10 % 8, 6)
        frames.append(r.frame())
    cat, all_items = layout(build, ['CAT_DISPLAY', 'CAT_ALL'])
    for category, label in ((cat, 'Display'), (all_items, 'All')):
        r.set_byte('gMenuCategory', category)
        measure(label, 'UI_MENU_BuildView')
    measure('CRC32/1KiB', 'MB_Crc32Bytes', r.sym['gFrameBuffer'], 1024)
    measure('BLE/128', 'K10_BLE_Crc8408', r.sym['gFrameBuffer'], 128)
    print(build, counts)
    return frames, counts


def sweep(build, count, legacy=False, carrier=False, escape=False):
    r = BootRadio(build / 'f4hwn.k10.elf')
    cpu = r.cpu
    vfo, size, invalid, back = layout(build, [
        'offsetof(__typeof__(gEeprom), VfoInfo)', 'sizeof(VFO_Info_t)', 'KEY_INVALID', 'KEY_EXIT'])
    center = 43850000
    step = 1250
    ranged = count not in (16, 32, 64, 128)
    start = center if ranged else center - (count//2)*step
    regs = {}
    samples = []
    stats = dict(steps=0, reads=0, lcd=0, polls=0, instructions=0)
    limit = count if carrier or legacy else 2*count
    if escape:
        limit = 8
    target = start + (count//2)*step

    def store(addr, value):
        cpu.mem_write(r.sym[addr], struct.pack('<I', value))

    def read(reg, *_):
        value = regs.get(reg, 0)
        if reg == 0x67:
            f = regs[0x38] + (regs[0x39] << 16)
            if not stats['reads'] % 2:
                samples.append(f)
            stats['reads'] += 1
            value = 175 if carrier and f == target else 85
        cpu.reg_write(REGS[0], value)

    def write(reg, value, *_):
        regs[reg] = value

    first_bytes = 0

    def tick(*_):
        nonlocal first_bytes
        if stats['steps'] == count:
            first_bytes = stats['lcd']
        if stats['steps'] == limit:
            cpu.emu_stop()
            return
        stats['steps'] += 1
        if escape:
            cpu.mem_write(r.sym['gNextTimeslice'], bytes([1]))

    def keyboard(*_):
        stats['polls'] += 1
        cpu.reg_write(REGS[0], back if escape else invalid)

    def spi(*_):
        stats['lcd'] += 1

    def instructions(*_):
        if 0 < stats['steps'] <= count:
            stats['instructions'] += 1

    for symbol, fn in [('BK4819_ReadRegister', read), ('BK4819_WriteRegister', write),
                       ('UART_ServiceCommands', tick), ('KEYBOARD_GetKey', keyboard),
                       ('SYSTICK_DelayUs', lambda *_: None), ('SYSTEM_DelayMs', lambda *_: None),
                       ('BOARD_ADC_GetBatteryInfo', lambda *_: None),
                       ('SETTINGS_WriteCurrentState', lambda *_: None)]:
        r.hook(symbol, fn)
    r.nor[0xca148:0xca150] = bytes([0x90 + 4*{16:3, 32:2, 64:1}.get(count, 0), 0]+[255]*6)
    r.call('SETTINGS_InitEEPROM')
    for i in range(2):
        r.call('RADIO_InitInfo', r.sym['gEeprom'] + vfo + size*i, i, center)
    r.call('RADIO_SelectVfos')
    if ranged:
        store('gScanRangeStart', start)
        store('gScanRangeStop', start + (count-1)*step)
    cpu.mem_write(r.sym['gBatteryCalibration'] + 6, struct.pack('<H', 2000))
    cpu.hook_add(UC_HOOK_MEM_WRITE, spi, begin=0x4001300c, end=0x4001300c)
    cpu.hook_add(UC_HOOK_CODE, instructions)
    cpu.reg_write(UC_ARM_REG_SP, 0x20004000)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    cpu.emu_start(r.sym['APP_RunSpectrum'] | 1, RETURN, count=12_000_000)
    if not carrier and not escape:
        stats['first_sweep_spi_bytes'] = first_bytes
    print(build, count, 'peak' if carrier else 'exit' if escape else 'quiet', stats)
    if escape:
        assert stats['polls'] == 3 and len(samples) == 2
        return stats
    expected = list(range(start, start+count*step, step))
    assert stats['steps'] == limit and stats['reads'] == 2*limit
    assert sorted(samples[:count]) == expected, samples[:4]
    assert bool(r.byte('isListening')) == carrier
    if carrier:
        assert regs[0x38] + (regs[0x39] << 16) == target
    elif not legacy:
        assert sorted(samples[count:]) == expected
        if count <= 128:
            assert samples[count:] == expected[::-1]
        assert stats['polls'] == 0  # No artificial scheduler ticks on quiet sweeps.
        assert stats['lcd'] <= 3200
    return stats


if __name__ == '__main__':
    build = Path(sys.argv[1])
    frames, profile = display(build)
    for bins in (1, 16, 32, 64, 127, 128, 129, 259):
        latest = sweep(build, bins)
        if bins == 128:
            speed = latest
    sweep(build, 128, carrier=True)
    sweep(build, 128, escape=True)
    if len(sys.argv) > 2:
        old = Path(sys.argv[2])
        old_frames, old_profile = display(old)
        assert old_frames == frames
        assert all(profile[k] < old_profile[k] for k in profile)
        before = sweep(old, 128, legacy=True)
        assert speed['instructions'] < before['instructions']
        assert speed['first_sweep_spi_bytes'] < before['first_sweep_spi_bytes']
        print('128 bins, first sweep including initial redraw, Thumb instructions:',
              before['instructions'], '->', speed['instructions'])
