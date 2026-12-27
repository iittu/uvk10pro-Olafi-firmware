"""Check the real Olafi display-menu, timers and EEPROM image using ARM emulation."""
import struct
import sys
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE

from k10_panel_elf import REGS, SCRATCH, layout
from olafi_boot_upload import BootRadio
from olafi_lcd import RESOURCE, png
from olafi_startup import Boot

RECORD = 0xca210
DEFAULTS = bytes([70, 10, 3, 1, 100, 2, 100, 0xb1])
TIM1, TIM2, TIM3 = 0x40012c00, 0x40000000, 0x40000400
CCR = (TIM1+0x3c, TIM2+0x34, TIM3+0x38)


def pwm(level):
    return round(1200 + (level - 10) * 1200 / 90) if level else 0


def check(build):
    pack = (build/'OlafiLCD.bin').read_bytes()
    boot = Boot(build, pack)
    assert boot.home() == 'home LCD'
    for timer, enable, ccmr, mode in [(TIM1, 256, 28, 0x68), (TIM2, 1, 24, 0x68), (TIM3, 16, 24, 0x6800)]:
        assert boot.word(timer) == 1 and boot.word(timer+0x2c) == 2399
        assert boot.word(timer+0x20) == enable and boot.word(timer+ccmr) == mode
        assert not boot.word(timer+0x0c)  # no timer IRQs
    assert boot.word(TIM1+0x44) == 0x8000
    for base, pin, af in [(0x50000400, 6, 11), (0x50000000, 15, 2), (0x50000400, 5, 1)]:
        assert (boot.word(base) >> (pin*2)) & 3 == 2
        assert (boot.word(base+32+4*(pin//8)) >> ((pin%8)*4)) & 15 == af
    assert (boot.word(0x50000000) >> 26) & 3 == 1  # PA13 is still a GPIO
    assert [boot.word(addr) for addr in CCR] == [2000]*3

    names = ['ABR_MAX', 'ABR_MIN', 'DIM_TIME', 'TX_COLOR', 'TX_LEVEL', 'RX_COLOR', 'RX_LEVEL', 'K10_RGB']
    cat, *ids = layout(build, ['CAT_DISPLAY']
                                + ['MENU_'+k for k in names])
    nor = bytearray(b'\xff'*0x200000)
    nor[RESOURCE:RESOURCE+len(pack)] = pack
    timeout, = layout(build, ['offsetof(__typeof__(gEeprom), BACKLIGHT_TIME)'])

    def cold():
        r = BootRadio(build/'f4hwn.k10.elf')
        r.nor = nor
        for sym in ('SYSTICK_DelayUs', 'SYSTEM_DelayMs', 'BK4819_WriteRegister',
                    'BOARD_ADC_GetBatteryInfo'):
            r.hook(sym, lambda *_: None)
        r.hook('BK4819_ReadRegister', lambda *_: r.cpu.reg_write(REGS[0], 0))
        r.call('SETTINGS_InitEEPROM')
        r.cpu.mem_write(r.sym["gTzSaved"], bytes([r.byte("gK10TzIdx")]))
        r.call('RADIO_SelectVfos')
        r.call('ZH_RefreshLanguage')
        assert not r.byte('gK10English')
        r.cpu.mem_write(r.sym['gK5startup'], b'\0')
        r.cpu.mem_write(r.sym['gMenuLevel'], b'\1')
        r.cpu.mem_write(r.sym['gMenuCategory'], bytes([cat]))
        r.call('UI_MENU_BuildView')
        return r

    def value(sym, n=1):
        return int.from_bytes(r.cpu.mem_read(r.sym[sym], n), 'little')

    def set_byte(sym, x):
        r.cpu.mem_write(r.sym[sym], bytes([x]))

    def duty(*levels):
        got = [int.from_bytes(r.cpu.mem_read(addr, 4), 'little') for addr in CCR]
        assert got == [pwm(i) for i in levels], (levels, got)

    def select(i, x):
        cursor = r.call('UI_MENU_GetViewPos', ids[i])
        set_byte('gMenuCursor', cursor)
        assert r.call('UI_MENU_GetCurrentMenuId') == ids[i]
        r.cpu.mem_write(r.sym['gSubMenuSelection'], struct.pack('<i', x))

    def timer():
        return value('gBacklightCountdown_500ms', 2)

    def light():
        return bytes(r.cpu.mem_read(r.sym['gOlafiLight'], 8))

    def abr():
        return r.cpu.mem_read(r.sym['gEeprom']+timeout, 1)[0]

    def tick(n):
        for _ in range(n):
            set_byte('gNextTimeslice_500ms', 1)
            r.call(handler, 0)

    previous = bytes([100, 0, 61, 1, 100, 2, 100, 0xb1])
    for stored, interval in [(b'\xff'*8, 255), (b'\xff'*8, 12), (previous, 12)]:
        nor[RECORD:RECORD+8], nor[0xca00d] = stored, interval
        r = cold()
        assert light() == DEFAULTS and abr() == 2
        assert nor[RECORD:RECORD+8] == stored and nor[0xca00d] == interval
    modal = next(k for k in r.sym if k.split('.')[0] == 'APP_ModalBacklightTick')
    for handler in (modal, 'APP_TimeSlice500ms'):
        r.call('BACKLIGHT_TurnOn')
        duty(70,70,70)
        assert timer() == 21  # includes the partial tick at wake-up
        tick(20)
        duty(70,70,70)
        tick(1)
        assert value('gDimmed') and timer() == 30
        duty(10,10,10)
        tick(29)
        duty(10,10,10)
        tick(1)
        assert not value('gDimmed') and not timer()
        duty(0,0,0)
    r.call('BACKLIGHT_TurnOn')
    duty(70,70,70)
    r.call('SETTINGS_SaveSettings')
    r = cold()
    assert light() == DEFAULTS and abr() == 2
    assert nor[RECORD:RECORD+8] == DEFAULTS and nor[0xca00d] == 2

    # Re-selecting the old values must survive the next boot.
    r.cpu.mem_write(r.sym['gOlafiLight'], previous)
    r.cpu.mem_write(r.sym['gEeprom']+timeout, bytes([12]))
    r.call('SETTINGS_SaveSettings')
    r = cold()
    assert light()[:7] == previous[:7] and abr() == 12
    for stored, interval in [(previous, 0), (previous, 61), (previous, 4),
                             (bytes([90])+previous[1:], 12),
                             (previous[:6]+bytes([55,0xb1]), 12)]:
        nor[RECORD:RECORD+8], nor[0xca00d] = stored, interval
        r = cold()
        assert light() == stored and abr() == interval
        r.call('SETTINGS_SaveSettings')
        assert nor[RECORD:RECORD+8] == stored and nor[0xca00d] == interval

    nor[0xca00d] = 1
    nor[RECORD:RECORD+8] = b'\xff'*8
    r = cold()
    assert light() == DEFAULTS and abr() == 1
    assert nor[RECORD:RECORD+8] == b'\xff'*8
    # Final CCR values alone miss a pulse of the normal backlight before
    # the preview. Check every timer write, including repeats and RX updates.
    up, down, exit_key, menu_key = layout(build, ['KEY_UP', 'KEY_DOWN', 'KEY_EXIT', 'KEY_MENU'])
    writes = []

    def capture(cpu, access, addr, size, x, user):
        if addr in CCR:
            writes.append((addr, x))

    def single_update(levels, function='UI_DisplayMenu', *args):
        writes.clear()
        r.call(function, *args)
        assert writes == list(zip(CCR, map(pwm, levels))), (function, levels, writes)

    def step(key, held):
        writes.clear()
        r.call('ProcessKey', key, 1, held)
        assert not writes, (key, writes)  # no wake pulse on key-down

    r.hook('AUDIO_PlayBeep', lambda *_: None)
    r.call('GUI_SelectNextDisplay', 1)  # DISPLAY_MENU
    r.cpu.hook_add(UC_HOOK_MEM_WRITE, capture, begin=min(CCR), end=max(CCR)+3)
    set_byte('gIsInSubMenu', 1)
    for i, x, levels in [(0, 48, (48,48,48)), (1, 10, (10,10,10)),
                         (3, 6, (0,100,100)), (4, 10, (10,0,0)),
                         (5, 5, (100,0,100)), (6, 10, (0,10,0)),
                         (7, 4, (0,0,70)), (7, 7, (0,0,0)), (1, 0, (0,0,0))]:
        select(i, x)
        single_update(levels)
        single_update(levels)
        single_update(levels, 'BACKLIGHT_TurnOn')
        single_update(levels, 'K10_RgbState', 1, 1)
        single_update((100,0,0), 'K10_RgbState', 2, 1)
        single_update(levels, 'K10_RgbState', 2, 0)
        single_update(levels, 'K10_RgbState', 1, 0)
    select(1, 9)
    single_update((9,9,9))
    for key, held, target in [(up,0,10),(up,1,11),(up,1,12),(down,0,11)]:
        step(key, held)
        assert value('gSubMenuSelection', 4) == target
        single_update((target,)*3)
    select(7, 0)
    for code in range(1,8):
        step(up, int(code > 1))
        assert value('gSubMenuSelection', 4) == code
        single_update(tuple(70 if code != 7 and code & bit else 0 for bit in [1,2,4]))
    r.call('ProcessKey', exit_key, 1, 0)
    assert not value('gIsInSubMenu')
    duty(70,70,70)
    select(4, 10)
    set_byte('gIsInSubMenu', 1)
    single_update((10,0,0))
    single_update((10,0,0), 'K10_RgbState', 1, 1)
    r.cpu.mem_write(r.sym['gMenuCountdown'], struct.pack('<H', 1))
    r.call('APP_TimeSlice500ms')
    assert not value('gIsInSubMenu') and not value('gScreenToDisplay')
    duty(0,100,0)
    r.call('K10_RgbState', 1, 0)
    duty(70,70,70)
    assert light() == DEFAULTS and nor[RECORD:RECORD+8] == bytes([255])*8

    # Confirm a live edit through the real key handler. Save percentages,
    # not PWM ticks, so the menu, cold boot and Studio all read the same value.
    r.call('GUI_SelectNextDisplay', 1)
    select(0, 10)
    set_byte('gIsInSubMenu', 1)
    single_update((10,10,10))
    r.call('ProcessKey', menu_key, 1, 0)
    assert not value('gIsInSubMenu') and nor[RECORD] == 10
    duty(10,10,10)
    r = cold()
    r.call('BACKLIGHT_TurnOn')
    duty(10,10,10)
    assert light()[0] == 10

    nor[RECORD:RECORD+8] = bytes([255])*8
    r = cold()
    params = [72, 15, 2, 5, 42, 6, 27]
    previews = [(72,72,72), (15,15,15), (72,72,72), (100,0,100),
                (42,0,42), (0,100,100), (0,27,27)]
    for i, x in enumerate(params):
        select(i, x)
        assert r.call('MENU_GetLimits', ids[i], SCRATCH, SCRATCH+4) == 0
        assert struct.unpack('<ii', r.cpu.mem_read(SCRATCH, 8)) == (
            int(i == 0), [100, 72, 61, 6, 100, 6, 100][i])
        set_byte('gIsInSubMenu', 1)
        r.call('UI_DisplayMenu')
        duty(*previews[i])
        assert not value('k10_rgb_flags') & 3
        if (build/'screens').exists():
            frame = bytes(r.cpu.mem_read(r.sym['gStatusLine'], 128) +
                          r.cpu.mem_read(r.sym['gFrameBuffer'], 896))
            png(build/'screens'/('light-'+names[i]+'.png'), frame)
        set_byte('gK10English', 1)
        r.call('UI_DisplayMenu')
        duty(*previews[i])
        set_byte('gK10English', 0)
        set_byte('gIsInSubMenu', 0)
        r.call('UI_DisplayMenu')
        duty(*([70 if i == 0 else 72]*3))
        r.call('MENU_AcceptSetting')
        assert value('gRequestSaveSettings')
        r.call('SETTINGS_SaveSettings')
        r = cold()
        select(i, 0)
        r.call('MENU_ShowCurrentSetting')
        assert value('gSubMenuSelection', 4) == x
    assert nor[RECORD:RECORD+8] == bytes(params+[0xb1])
    assert nor[RECORD-4:RECORD] == nor[RECORD+8:RECORD+12] == b'\xff'*4
    for handler in (modal, 'APP_TimeSlice500ms'):
        r.call('BACKLIGHT_TurnOn')
        duty(72,72,72)
        tick(10)
        assert timer() == 1
        tick(1)
        assert value('gDimmed') and not value('backlightOn') and timer() == 20
        duty(15,15,15)
        r.call('K10_RgbState', 1, 1)
        duty(0,27,27)
        r.call('K10_RgbState', 2, 1)
        duty(42,0,42)
        r.call('K10_RgbState', 4, 1)
        duty(15,15,15)
        r.call('K10_RgbState', 4, 0)
        r.call('K10_RgbState', 2, 0)
        duty(0,27,27)
        r.call('K10_RgbState', 1, 0)
        tick(19)
        duty(15,15,15)
        tick(1)
        duty(0,0,0)
        assert not value('gDimmed') and not timer()
    for t in (0, 61):
        select(2, t)
        r.call('MENU_AcceptSetting')
        r.call('BACKLIGHT_TurnOn')
        tick(11)
        assert timer() == 0
        duty(*([15 if t else 0]*3))
    r.call('BACKLIGHT_TurnOn')
    duty(72,72,72)
    select(0, 5)
    r.call('MENU_AcceptSetting')
    assert r.cpu.mem_read(r.sym['gOlafiLight'], 2) == bytes([5,5])
    for code in range(7):
        for level in range(101):
            r.call('BACKLIGHT_RGB', code, level)
            duty(*(level if (code or 7) & (1 << i) else 0 for i in range(3)))
    for i, bad in enumerate([0,73,62,7,101,7,101,0]):
        nor[RECORD:RECORD+8] = bytes(params+[0xb1])
        nor[RECORD+i] = bad
        r = cold()
        assert r.cpu.mem_read(r.sym['gOlafiLight'], 8) == DEFAULTS
    print('K10 LCD PWM: pin mux, timers, bilingual controls, preview, persistence,',
          'single-write redraws, RGB mapping, 70%/10s + 10%/15s, RX/TX,',
          'broadcast, v1.3.11 migration and malformed records passed')


if __name__ == '__main__':
    check(Path(sys.argv[1]))
