"""Offline ARM replay. Synthetic NOR and intercepted BK4829 writes only."""
import random
import struct
import sys
from pathlib import Path
from k10_panel_elf import layout, REGS
from olafi_boot_upload import BootRadio

build = Path(sys.argv[1])
vfo, size, power, service, enable, chan, txp, ptt, seven, off, prefix, screen = layout(build, [
    "offsetof(__typeof__(gEeprom), VfoInfo)", "sizeof(VFO_Info_t)", "offsetof(VFO_Info_t, OUTPUT_POWER)",
    "CAT_SERVICE", "MENU_TURBO", "CAT_CHANNELS", "MENU_TXP", "KEY_PTT", "KEY_7", "F_LOCK_ALL", "KEY_F", "offsetof(__typeof__(gEeprom), ScreenChannel)"])
nor = bytearray(b"\xff"*0x200000)
for index in (0xCA004,0xCA00A,0xCA00C,0xCA0C3):
    nor[index] = 0
regs = {}

def put(name,n):
    r.cpu.mem_write(r.sym[name],bytes([n]))

def cold():
    global r, addr
    r = BootRadio(build/'f4hwn.k10.elf')
    r.nor = nor
    for name in ('SYSTICK_DelayUs','SYSTEM_DelayMs','GUI_DisplayScreen','AUDIO_PlayBeep'):
        r.hook(name,lambda *_:None)
    r.hook('BK4819_WriteRegister',lambda reg,value,*_:regs.update({reg:value}))
    r.hook('BK4819_ReadRegister',lambda reg,*_:r.cpu.reg_write(REGS[0],regs.get(reg,0)))
    r.call('SETTINGS_InitEEPROM')
    addr = r.sym['gEeprom'] + vfo
    for i in range(2):
        r.call('RADIO_InitInfo',addr+i*size,i,43850000)
    r.call('RADIO_SelectVfos')
    put('gBatteryDisplayLevel',4)

def select(group,item,n):
    put('gMenuLevel',1)
    put('gMenuCategory',group)
    r.call('UI_MENU_BuildView')
    put('gMenuCursor',r.call('UI_MENU_GetViewPos',item))
    assert r.call('UI_MENU_GetCurrentMenuId') == item
    r.cpu.mem_write(r.sym['gSubMenuSelection'],struct.pack('<I',n))
    r.call('MENU_AcceptSetting')

up, = layout(build, ["KEY_UP"])

def power_menu(levels):
    # Navigate the actual power submenu after reboot, not just the setter.
    put("gMenuLevel", 1)
    put("gMenuCategory", chan)
    r.call("UI_MENU_BuildView")
    put("gMenuCursor", r.call("UI_MENU_GetViewPos", txp))
    put("gIsInSubMenu", 1)
    r.call("MENU_ShowCurrentSetting")
    choices = set()
    for _ in range(6):
        choices.add(r.byte("gSubMenuSelection"))
        r.call("MENU_ProcessKeys", up, 1, 0)
        r.call("MENU_ProcessKeys", up, 0, 0)
    put("gIsInSubMenu", 0)
    assert choices == set(range(levels)), choices

def active():
    return bool(int.from_bytes(r.cpu.mem_read(r.sym['gTurboVfo'],4),'little'))

def key(k,down):
    if k==ptt: put('gPttIsPressed',down)
    r.call('ProcessKey',k,down,0)

cold()
assert not r.byte('gTurboEnabled')
rng = random.Random(127)
for x,y in [(0,1),(2**32-1,1),(2**32-1,2**31),(1,2**32-1)]+[(rng.getrandbits(32),rng.getrandbits(32) or 1) for _ in range(4096)]:
    q = r.call('__aeabi_uidivmod',x,y)
    assert (q,r.cpu.reg_read(REGS[1])) == divmod(x,y)
print('ARM division passed')
nor[0xca15f] = 0x20
cold()
assert not r.byte('gTurboEnabled')
put('gF_LOCK',1)
select(service,enable,1)
assert r.byte('gTurboEnabled')
r.call('SETTINGS_SaveSettings')
cold()
assert r.byte('gTurboEnabled') and not active() and r.byte('gSetting_set_pwr') == 2
assert nor[0xca15f] == 0x28
for f in [14399999,14800001,42999999,45000001]:
    r.call('RADIO_InitInfo',addr,0,f)
    for row in (2,5):
        nor[0x200ae+16*row:0x200b2+16*row] = bytes([150]*3+[22])
    assert not r.call("RADIO_TurboAvailable",addr)
    power_menu(4)
for f,band,gain,legacy in [(14550000,2,0,8),(43850000,5,63,34)]:
    at = 0x200a8 + 16*band
    nor[at:at+10] = bytes([75]*3+[110]*3+[155]*3+[gain])
    r.call('RADIO_InitInfo',addr,0,f)
    power_menu(5)
    r.call('SETTINGS_SaveChannel',0,0,addr,2)
    put('gScreenToDisplay',0)
    r.call('RADIO_SetupRegisters',1)
    select(chan,txp,4)
    assert active() and r.cpu.mem_read(addr+power,1)[0] == 1
    r.call('RADIO_PrepareTX')
    assert regs[54] == 0x4b80|legacy,hex(regs[54])
    r.call('GENERIC_Key_PTT',0)
    key(ptt,1)
    assert r.byte('gCurrentFunction')==1 and regs[54] == 0x9b80|gain,hex(regs[54])
    key(ptt,0)
    for name,val in [('gBatteryDisplayLevel',0),('gSetting_F_LOCK',off)]:
        prev = r.byte(name)
        put(name,val)
        key(ptt,1)
        assert r.byte('gCurrentFunction')!=1
        key(ptt,0)
        put(name,prev)
        r.call("RADIO_InitInfo",addr,0,f)
        select(chan,txp,4)
    nor[at+9] = 255
    key(ptt,1)
    assert r.byte('gCurrentFunction')!=1
    key(ptt,0)
    r.call("RADIO_InitInfo",addr,0,f)
    power_menu(4)
    nor[at+9] = gain
    r.call("RADIO_InitInfo",addr,0,f)
    select(chan,txp,4)
    assert active()
    nor[at+6:at+9] = bytes([120,140,200])
    key(ptt,1)
    expected_bias = 139 if band==2 else 146
    assert regs[54] == (expected_bias<<8)|0x80|gain,hex(regs[54])
    key(ptt,0)
    r.cpu.mem_write(r.sym["gEeprom"]+screen,bytes(4))
    for i,expected in enumerate((1,6,7,7,1)):
        for button in (prefix,seven):
            key(button,1)
            key(button,0)
        assert active() == (i==3), (i,active())
        assert r.cpu.mem_read(addr+power,1)[0] == expected,(expected,r.cpu.mem_read(addr+power,1),active())
    assert not active()
    print(f,'manual, ordinary TX, low battery, global lock, invalid gain, power cycle passed')
put('gF_LOCK',1)
select(service,enable,0)
r.call('SETTINGS_SaveSettings')
cold()
assert not r.byte('gTurboEnabled') and nor[0xca15f]==0x20
print('Turbo opt-in and disable survive restart')
