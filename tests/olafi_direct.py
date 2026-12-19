"""Run the side-key dispatcher and radio registers against synthetic NOR."""
from pathlib import Path
import struct
import sys

from k10_panel_elf import REGS, layout
from olafi_boot_upload import BootRadio
from olafi_lcd import png, RESOURCE


def check(build):
    fields = ["TX_VFO", "DUAL_WATCH", "ScreenChannel", "VfoInfo", "CHANNEL_DISPLAY_MODE",
              "KEY_1_SHORT_PRESS_ACTION", "KEY_2_SHORT_PRESS_ACTION", "KEY_3_SHORT_PRESS_ACTION",
              "CROSS_BAND_RX_TX"]
    (tx, dw, screen, vfo, mdf, key1, key2, key3, cross, size, rx, up, pr, pt, ty, code, rev,
     direction, shift, ab, s1, s2, s3, direct, reload, names, forbid) = layout(build, [
         *[f"offsetof(__typeof__(gEeprom), {f})" for f in fields],
         "sizeof(VFO_Info_t)", "offsetof(VFO_Info_t,freq_config_RX)", "offsetof(VFO_Info_t,freq_config_TX)",
         "offsetof(VFO_Info_t,pRX)", "offsetof(VFO_Info_t,pTX)", "offsetof(FREQ_Config_t,CodeType)",
         "offsetof(FREQ_Config_t,Code)", "offsetof(VFO_Info_t,FrequencyReverse)",
         "offsetof(VFO_Info_t,TX_OFFSET_FREQUENCY_DIRECTION)", "offsetof(VFO_Info_t,TX_OFFSET_FREQUENCY)",
         "KEY_K10_AB", "KEY_SIDE1", "KEY_SIDE2", "KEY_K10_SIDE3", "ACTION_OPT_DIRECT",
         "VFO_CONFIGURE_RELOAD", "MDF_NAME_FREQ", "F_LOCK_ALL"])
    assert direct == 29
    regs, writes = {}, []

    def log(reg, value, *_):
        regs[reg] = value
        writes.append((reg,value))

    def cold(nor):
        radio = BootRadio(build/"f4hwn.k10.elf")
        radio.nor = nor
        for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "GUI_DisplayScreen", "AUDIO_PlayBeep"):
            radio.hook(name, lambda *_: None)
        radio.hook("BK4819_WriteRegister", log)
        radio.hook("BK4819_ReadRegister", lambda reg, *_: radio.cpu.reg_write(REGS[0], regs.get(reg,0)))
        radio.call("SETTINGS_InitEEPROM")
        radio.call("RADIO_SelectVfos")
        radio.cpu.mem_write(radio.sym["gBatteryDisplayLevel"], b"\x04")
        return radio

    def byte(addr, value):
        r.cpu.mem_write(addr, bytes([value]))

    def word(addr):
        return int.from_bytes(r.cpu.mem_read(addr,4), "little")

    def tap(key, held=False):
        writes.clear()
        r.call("ProcessKey", key, 1, 0)
        if held:
            r.call("ProcessKey", key, 1, 1)
        r.call("ProcessKey", key, 0, int(held))

    def dial():
        return (regs[0x39]<<16) | regs[0x38]

    def assert_tone(kind, index):
        if kind == 1:
            tone = (670, 1000)[index == 12]
            assert (7, (tone*206488+50000)//100000) in writes, writes[-18:]
        elif kind:
            bits = r.call("DCS_GetGolayCodeWord",kind,index)
            assert [v for reg,v in writes if reg==8][-2:] == [bits & 4095, 32768 | (bits>>12 & 4095)]

    def mark(label):
        r.call("UI_DisplayMain")
        fb = bytes(r.cpu.mem_read(r.sym["gFrameBuffer"],896))
        for i,ch in enumerate(label):
            glyph = r.cpu.mem_read(r.sym["gOlafiTiny"]+3*(ord(ch)-32),3)
            assert fb[2*128+2+4*i:2*128+5+4*i] == bytes(x<<1 for x in glyph)
        png(build/"screens"/("direct-"+label[0]+".png"), bytes(128)+fb)

    nor = bytearray(b"\xff"*0x200000)
    lcd = (build/"OlafiLCD.bin").read_bytes()
    nor[RESOURCE:RESOURCE+len(lcd)] = lcd
    r = cold(nor)
    ee = r.sym["gEeprom"]
    a = ee+vfo
    b = a+size
    down, uplink, other = 43880000, 43380000, 14550000
    byte(ee+tx,0)
    byte(ee+dw,1)
    byte(ee+mdf,names)
    r.cpu.mem_write(ee+screen,struct.pack("<HH",0,1))
    r.call("RADIO_InitInfo",b,1,other)
    r.call("SETTINGS_SaveChannel",1,1,b,2)
    for i,(key,action) in enumerate(zip((s1,s2,s3),(key1,key2,key3))):
        r.call("RADIO_InitInfo",a,0,down)
        byte(a+direction,2)
        r.cpu.mem_write(a+shift,struct.pack("<I",down-uplink))
        tones = [((1,12),(3,0)), ((0,0),(1,0)), ((2,0),(0,0))][i]
        for cfg,(kind,index) in zip((rx,up),tones):
            byte(a+cfg+ty,kind)
            byte(a+cfg+code,index)
        r.call("SETTINGS_SaveChannel",0,0,a,2)
        r.call("RADIO_ConfigureChannel",0,reload)
        r.call("RADIO_SelectVfos")
        r.call("RADIO_SetupRegisters",1)
        assert word(a+pr)==a+rx and word(a+pt)==a+up and word(a+up)==uplink
        assert r.call("ACTION_IsAvailable",direct)
        before = bytes(nor)
        old_other = bytes(r.cpu.mem_read(b,size))
        for held in (False, True):
            byte(ee+action,0 if held else direct)
            byte(ee+action+1,direct if held else 0)
            for pair, label in (((up,up),"R DIR"), ((rx,rx),"T DIR"), ((rx,up),None)):
                tap(key,held)
                assert (word(a+pr),word(a+pt)) == (a+pair[0],a+pair[1]), (key,held,label)
                assert dial()==word(a+pair[0])
                assert_tone(*tones[pair[0]==up])
                if label and not i and not held:
                    mark(label)
                writes.clear()
                r.call("RADIO_PrepareTX")
                assert r.byte("gCurrentFunction")==1 and dial()==word(a+pair[1])
                tone = tones[pair[1]==up]
                assert_tone(*tone)
                if not tone[0]:
                    assert regs[0x51]==0
                r.call("GENERIC_Key_PTT",0)
                byte(r.sym["gPttOnB"],1)
                r.call("RADIO_PrepareTX")
                assert r.byte("gCurrentFunction")==1 and dial()==other
                r.call("GENERIC_Key_PTT",0)
                byte(r.sym["gPttOnB"],0)
            assert bytes(nor)==before and bytes(r.cpu.mem_read(b,size))==old_other
    # Binding survives a restart. The temporary direction must not.
    r.call("SETTINGS_SaveSettings")
    # Cross-band with no dual watch would listen on a different VFO.
    byte(ee+cross,1)
    byte(ee+dw,0)
    tap(s3,True)
    assert word(a+pr)==a+rx and word(a+pt)==a+up
    # MAIN TX / DUAL RX uses both flags but still tunes the selected VFO.
    byte(ee+dw,1)
    tap(s3,True)
    assert word(a+pr)==a+up and dial()==uplink
    restart = cold(nor)
    restart.cpu.mem_write(ee+screen,struct.pack("<H",0))
    restart.call("RADIO_ConfigureChannel",0,reload)
    assert int.from_bytes(restart.cpu.mem_read(a+pr,4),"little")==a+rx
    assert int.from_bytes(restart.cpu.mem_read(a+pt,4),"little")==a+up
    byte(ee+cross,0)
    tap(ab)
    assert word(a+pr)==a+rx and word(a+pt)==a+up and dial()==other
    tap(ab)
    assert dial()==down
    byte(a+rev,1)
    r.call("RADIO_ConfigureChannel",0,1)
    for _ in range(3):
        tap(s3,True)
    assert word(a+pr)==a+up and word(a+pt)==a+rx
    tap(s3,True)
    byte(r.sym["gSetting_F_LOCK"],forbid)
    r.call("RADIO_PrepareTX")
    assert r.byte("gCurrentFunction")!=1
    r.cpu.mem_write(ee+screen,struct.pack("<H",1))
    r.call("RADIO_ConfigureChannel",0,reload)
    assert word(a+pr)!=word(a+pt) and word(a+rx)==other
    r = cold(nor)
    assert r.cpu.mem_read(ee+key3+1,1)[0]==direct
    r.cpu.mem_write(ee+screen,struct.pack("<H",0))
    r.call("RADIO_ConfigureChannel",0,reload)
    assert word(a+pr)==a+rx and word(a+pt)==a+up and word(a+up)==uplink
    print("All six bindings, RX/TX synth and tones, B PTT, A/B, reverse, veto, channel reload and reboot passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
