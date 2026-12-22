"""Replay a real timed AX.25 transmission and the next two FM push-to-talk operations."""
import itertools
import struct
import sys
from pathlib import Path

from k10_panel_elf import Radio, REGS, SCRATCH, layout


def check(elf):
    r = Radio(elf)
    r.nor.extend(b"\xff" * (0x200000 - len(r.nor)))
    r.cpu.mem_map(0x40000000, 0x30000)
    r.cpu.mem_map(0x50000000, 0x3000)
    r.cpu.mem_map(0x48000000, 0x3000)
    raw = next(name for name in r.sym if name.split(".")[0] == "ReadBufferRaw")
    r.hook(raw, r.read)
    r.cpu.mem_write(0x40013008, b"\x03")  # LCD SPI TX empty / RX ready
    for name in ("SYSTICK_DelayUs", "SYSTEM_DelayMs", "BATTERY_Sample", "GUI_DisplayScreen"):
        r.hook(name, lambda *_: None)
    def returning(value):
        r.cpu.reg_write(REGS[0], value)

    def release_inputs():
        for addr in (0x50000410,0x50000810):
            r.cpu.mem_write(addr, bytes([255]*4))
    release_inputs()
    interrupt_pin = None
    writes, regs, tones = [], {}, []
    def write(reg, value, *_):
        regs[reg] = value
        writes.append((reg, value))
        if reg == 0x71:
            tones.append((regs.get(0x51), regs.get(0x39,0)<<16 | regs.get(0x38,0)))
        if interrupt_pin and reg == 0x71 and sum(k==0x71 for k,_ in writes)==12:
            gpio, pin = interrupt_pin
            r.cpu.mem_write(gpio, struct.pack("<I", 0xffff ^ (1 << pin)))
    r.hook("BK4819_WriteRegister", write)
    r.hook("BK4819_ReadRegister", lambda reg, *_: returning(regs.get(reg, 0)))
    r.hook("KEYBOARD_GetKey", lambda *_: returning(19))
    cycles = itertools.count(0, 100000)
    r.hook("SCHEDULER_Cycles", lambda *_: returning(next(cycles)))
    def put(name, value, fmt="<I"):
        r.cpu.mem_write(r.sym[name], struct.pack(fmt, value))

    beacon = 14439000
    data = bytearray(36)
    data[:28] = b"\x03\x01TEST01\x003823.12N\x0010454.56W\0"
    struct.pack_into("<BBHI", data, 28, 1, 0, 15, beacon)
    r.nor[0xa180:0xa1a4] = data
    due = next(name for name in r.sym if name.split(".")[0] == "beacon_due")
    put("gBatteryDisplayLevel", 4, "<B")
    r.call("RADIO_SelectVfos")
    vfo = struct.unpack("<I", r.cpu.mem_read(r.sym["gTxVfo"], 4))[0]
    rx, tx, typ, code = layout(elf.parent, [
        "offsetof(VFO_Info_t, freq_config_RX)", "offsetof(VFO_Info_t, freq_config_TX)",
        "offsetof(FREQ_Config_t, CodeType)", "offsetof(FREQ_Config_t, Code)"])
    def channel(voice, uplink, kind):
        r.call("RADIO_InitInfo", vfo, 1000, voice)
        r.cpu.mem_write(vfo+tx, struct.pack("<I", uplink))
        for offset, mode, index in ((rx, 1, 5), (tx, kind, 10)):
            r.cpu.mem_write(vfo+offset+typ, bytes([mode]))
            r.cpu.mem_write(vfo+offset+code, bytes([index]))
    # Compare all sub-audio programming with voice TX, including both DCS words.
    r.cpu.mem_write(SCRATCH, bytes(range(24)))
    for kind in range(4):
        channel(43880000, 43380000, kind)
        writes.clear()
        r.call("RADIO_SetTxParameters")
        reference = [(a,b) for a,b in writes if a in (0x51, 7, 8)]
        expected = regs[0x51]
        assert bool(expected & 0x8000) == bool(kind)
        writes.clear()
        tones.clear()
        assert not r.call("transmit", SCRATCH, 24, 0)
        assert len(tones)>50 and set(tones)=={(expected, 43380000)}, (kind, set(tones))
        assert [(a,b) for a,b in writes if a in (0x51, 7, 8)] == reference
    print("Manual APRS split TX: off, CTCSS, DCS and inverted DCS match voice")
    put("gGlobalSysTickCounter", 100)
    r.call(due, 0)
    for seq, voice in enumerate((beacon, 43880000), 1):
        channel(voice, voice, 1)
        r.call("RADIO_SetupRegisters", 1)
        tones.clear()
        assert regs[0x59] & 0x1000 and regs[0x70] & 0x80
        writes.clear()
        put("gGlobalSysTickCounter", 100 + seq * 1500)
        r.call(due, 0)
        assert set(tones) == {(0, beacon)}, set(tones)
        assert sum(reg == 0x71 for reg, _ in writes) > 50, "AFSK beacon did not run"
        assert (regs[0x39] << 16 | regs[0x38]) == voice
        assert regs[0x59] & 0x1000, "FM packet receiver did not re-arm"

        r.call("GENERIC_Key_PTT", 1)
        assert r.byte("gFlagPrepareTX")
        r.call("RADIO_PrepareTX")  # dispatcher consumes the queued press
        put("gFlagPrepareTX", 0, "<B")
        assert r.byte("gCurrentFunction") == 1
        assert (regs[0x39] << 16 | regs[0x38]) == voice
        assert regs[0x30] & 4 and not regs[0x50] & 0x8000, "microphone ADC or TX mute"
        assert not (regs[0x58] or regs[0x59] & 0x1800 or regs[0x70] & 0x8080), (
            f"voice PTT retained modem/tone at {voice/1e5:g} MHz: "
            f"58={regs[0x58]:04x} 59={regs[0x59]:04x} 70={regs[0x70]:04x}")
        r.call("GENERIC_Key_PTT", 0)
        assert regs[0x59] & 0x1000 and regs[0x70] & 0x80, "PTT release did not restore RX"
    # Interrupt the AFSK loop with an active-low input. The failed attempt
    # leaves the deadline pending and returns to the voice channel.
    for i, interrupt_pin in enumerate(((0x50000810,13), (0x50000410,15),
                                       (0x50000410,14), (0x50000410,13))):
        writes.clear()
        put("gGlobalSysTickCounter", 4600+i*500)
        r.call(due, 0)
        assert sum(reg==0x71 for reg,_ in writes)==12, interrupt_pin
        assert struct.unpack("<I",r.cpu.mem_read(r.sym["last_beacon"],4))[0]==3100
        assert (regs[0x39]<<16|regs[0x38])==43880000 and not regs[0x70]&0x8000
        release_inputs()
        r.call("GENERIC_Key_PTT", 1)
        r.call("RADIO_PrepareTX")
        put("gFlagPrepareTX", 0, "<B")
        assert r.byte("gCurrentFunction")==1 and regs[0x30]&4 and not regs[0x50]&0x8000
        r.call("GENERIC_Key_PTT", 0)
    interrupt_pin = None
    writes.clear()
    put("gGlobalSysTickCounter", 6600)
    r.call(due,0)
    assert sum(reg==0x71 for reg,_ in writes)>50
    assert bytes(r.cpu.mem_read(r.sym["profile"],36))==data
    print("Interrupted packet at tone 12 on PTT and all three sides, restored voice and retried")
    # Drive the actual panel debounce and dispatch on three physical inputs.
    # Only the matrix scan and PTT GPIO are simulated.
    fields = ["offsetof(__typeof__(gEeprom), " + f + ")" for f in
              ("KEY_1_SHORT_PRESS_ACTION", "KEY_2_SHORT_PRESS_ACTION",
               "KEY_3_SHORT_PRESS_ACTION", "TX_VFO", "DUAL_WATCH", "RX_VFO")]
    k1, k2, k3, tx_sel, dw, rx_sel, size, bcl, mode = layout(elf.parent, fields + [
        "sizeof(VFO_Info_t)", "offsetof(VFO_Info_t, BUSY_CHANNEL_LOCK)", "offsetof(VFO_Info_t, Modulation)"])
    menu_ids = layout(elf.parent, ["MENU_F1SHRT", "MENU_F2SHRT", "MENU_F3SHRT",
                                   "MENU_F1LONG", "MENU_F2LONG", "MENU_F3LONG", "MENU_MLONG"])
    for i, menu in enumerate(menu_ids):
        assert r.call("MENU_GetLimits", menu, 0x20005000, 0x20005004) == 0
        assert struct.unpack("<i", r.cpu.mem_read(0x20005004, 4))[0] == (29 if i < 6 else 27)
    assert r.call("ACTION_IsAvailable", 28)
    ee = r.sym["gEeprom"]
    def store(addr, value):
        r.cpu.mem_write(addr, bytes([value]))
    def pointer(name):
        return struct.unpack("<I", r.cpu.mem_read(r.sym[name], 4))[0]
    def ticks(side=0, main=False, count=4):
        nonlocal side_down, main_down
        side_down, main_down = side, main
        for _ in range(count):
            r.call(scan)
    def frequency():
        return regs[0x39] << 16 | regs[0x38]

    scan = next(n for n in r.sym if n.split(".")[0] == "CheckKeys")
    ptt = next(n for n in r.sym if n.split(".")[0] == "GPIO_IsPttPressed")
    side_down, main_down = 0, False
    def matrix(*_):
        put("gK10BeaconDown", int(side_down == 3), "<B")
        returning({1: 18, 2: 17}.get(side_down, 19))
    r.hook("KEYBOARD_Poll", matrix)
    r.hook(ptt, lambda *_: returning(int(main_down)))
    for addr in (k1, k2, k3):
        store(ee + addr, 28)
    store(ee + tx_sel, 0)
    r.call("RADIO_SelectVfos")
    a, b = pointer("gTxVfo"), pointer("gTxVfo") + size
    r.call("RADIO_InitInfo", a, 1000, 14550000)
    r.call("RADIO_InitInfo", b, 1000, 43880000)
    # Unique synthetic PA drive values per band and L/M/H row. Check the
    # transmitted register at normal PTT and side-B PTT, without assuming watts.
    power_offset, drive_offset, tx_freq = layout(elf.parent, [
        "offsetof(VFO_Info_t, OUTPUT_POWER)", "offsetof(VFO_Info_t, TXP_CalculatedSetting)",
        "offsetof(VFO_Info_t, freq_config_TX.Frequency)"])
    bands = list(struct.iter_unpack("<II", r.cpu.mem_read(r.sym["frequencyBandTable"], 7 * 8)))
    def expected(points, bounds, freq):
        low, high = bounds
        mid = (low + high) // 2
        if freq <= low: return points[0]
        if freq >= high: return points[2]
        start, end, left, right = ((points[0], points[1], low, mid) if freq <= mid
                                   else (points[1], points[2], mid, high))
        change = abs(end - start) * (freq - left) // (right - left)
        return start + (change if end >= start else -change)

    # Keep RX fixed on A. Sweep the independent TX frequency and read the
    # computed PA byte from the release image for each actual band boundary.
    for band, bounds in enumerate(bands):
        low, high = bounds
        mid = (low + high) // 2
        freqs = [low, low+1, (low+mid)//2, mid-1, mid, mid+1, (mid+high)//2, high-1]
        if band == 0: freqs.append(low-1)
        if band == len(bands)-1: freqs.extend((high, high+1))
        for power, setting in enumerate((1, 6, 7)):
            offset = 0x200a8 + band*16 + power*3
            for points in ((60, 80, 100), (130, 90, 50), (72, 72, 72), (0, 255, 0), (255, 0, 255)):
                r.nor[offset:offset+3] = bytes(points)
                store(a + power_offset, setting)
                for freq in freqs:
                    r.cpu.mem_write(a + tx_freq, struct.pack("<I", freq))
                    r.call("RADIO_ConfigureSquelchAndOutputPower", a)
                    actual = r.cpu.mem_read(a + drive_offset, 1)[0]
                    assert actual == expected(points, bounds, freq), (band, power, freq, points, actual)

    def row(band, power):
        base = 20 + band * 10 + power * 30
        return (base, base+16, base+8)
    for band in range(len(bands)):
        for power in range(3):
            offset = 0x200a8 + band*16 + power*3
            r.nor[offset:offset+3] = bytes(row(band, power))
    r.cpu.mem_write(a + tx_freq, struct.pack("<I", 14550000))
    store(a + power_offset, 6)  # A fixed medium
    store(b + power_offset, 0)  # B follows the shared user preset
    r.call("RADIO_ConfigureSquelchAndOutputPower", a)
    r.call("RADIO_SetupRegisters", 1)
    for side, one_push in ((1,0), (2,1), (3,1)):
        put("gSetting_set_pwr", side-1, "<B")
        r.call("RADIO_ConfigureSquelchAndOutputPower", b)
        put("gSetting_set_ptt_session", one_push, "<B")
        store(ee + dw, int(side == 3))
        ticks(side, count=2)
        assert frequency() == 14550000
        ticks(side)
        assert r.byte("gCurrentFunction") == 1 and frequency() == 43880000, side
        assert regs[0x36] >> 8 == expected(row(5, side-1), bands[5], 43880000)
        assert pointer("gCurrentVfo") == b and r.cpu.mem_read(ee + tx_sel, 1)[0] == 0
        assert regs[0x30] & 4 and not regs[0x50] & 0x8000
        ticks(side, main=True)  # overlapping main press cannot take over
        ticks(main=True)
        assert r.byte("gCurrentFunction") != 1 and frequency() == 14550000
        ticks(main=True)
        assert not r.byte("gPttIsPressed") and pointer("gCurrentVfo") == a
        assert r.cpu.mem_read(ee + rx_sel, 1)[0] == 0
        ticks()

    store(ee + dw, 0)
    put("gSetting_set_ptt_session", 0, "<B")
    ticks(main=True)
    assert r.byte("gCurrentFunction") == 1 and frequency() == 14550000
    assert regs[0x36] >> 8 == expected(row(2, 1), bands[2], 14550000)
    ticks(2, main=True)
    ticks(2)
    assert r.byte("gCurrentFunction") != 1
    ticks(2)
    assert not r.byte("gPttIsPressed")
    ticks()

    for i, short in enumerate((k1, k2, k3), 1):
        for action, expected in ((14,14550000), (28,43880000)):
            store(ee + short, 0)
            store(ee + short + 1, action)
            put("gSetting_set_ptt_session", 1, "<B")
            ticks(i, count=10)
            ticks()
            assert r.byte("gCurrentFunction") != 1
            ticks(i, count=90)
            assert r.byte("gCurrentFunction") == 1 and frequency() == expected
            if action == 28:
                put("gPttWasPressed", 1, "<B")  # UI consumes the next release
            ticks(i, main=True)
            ticks(main=True)
            assert not r.byte("gPttIsPressed") and frequency() == 14550000
            ticks()
            assert r.byte("gSetting_set_ptt_session") == 1
            put("gSetting_set_ptt_session", 0, "<B")
            ticks(main=True)
            assert r.byte("gCurrentFunction") == 1 and frequency() == 14550000
            ticks()
            assert r.byte("gCurrentFunction") != 1
        store(ee + short, 28)
        store(ee + short + 1, 0)

    for addr, blocked in ((b + mode, 1), (b + bcl, 1)):
        store(addr, blocked)
        regs[0x0c] = 2
        ticks(1)
        assert r.byte("gCurrentFunction") != 1 and frequency() == 14550000
        ticks()
        store(addr, 0)
        regs[0x0c] = 0
    # Run the panel PTT and 10 ms scheduler from the release ELF. A previous
    # RX hold must not survive a transmission, including the fixed B side key.
    cross, = layout(elf.parent, ["offsetof(__typeof__(gEeprom), CROSS_BAND_RX_TX)"])
    def remaining():
        return struct.unpack("<H", r.cpu.mem_read(r.sym["gDualWatchCountdown_10ms"], 2))[0]

    delays = []
    for pair in ((43850000, 43880000), (14550000, 43880000)):
        for selected, fixed, side in ((0, False, 0), (1, False, 0), (0, True, 0),
                                      (1, True, 0), (1, False, 3), (1, True, 3), (0, False, 1)):
            store(ee + tx_sel, selected)
            store(ee + dw, selected + 1)
            store(ee + cross, selected + 1 if fixed else 0)
            r.call("RADIO_SelectVfos")
            for addr, freq in zip((a, b), pair):
                r.call("RADIO_InitInfo", addr, 1000, freq)
            r.call("RADIO_SetupRegisters", 1)
            put("gRxVfoIsActive", 0, "<B")
            put("gScheduleDualWatch", 0, "<B")
            put("gDualWatchCountdown_10ms", 300, "<H")
            ticks(side, main=not side)
            assert r.byte("gCurrentFunction") == 1 and frequency() == pair[selected ^ bool(side)]
            delay = remaining()
            for _ in range(15):
                r.call("SysTick_Handler")
            assert remaining() == delay and not r.byte("gScheduleDualWatch")
            ticks()
            assert r.byte("gCurrentFunction") == 0 and frequency() == pair[selected]
            assert not r.byte("gPttIsPressed") and remaining() == delay
            for _ in range(delay - 1):
                r.call("SysTick_Handler")
                assert not r.byte("gScheduleDualWatch")
            r.call("SysTick_Handler")
            assert r.byte("gScheduleDualWatch") and remaining() == 0
            # Dispatch the scheduled event as the inlined main loop does.
            r.call("DualwatchAlternate")
            assert frequency() == pair[1 - selected] and remaining() == 10
            assert r.cpu.mem_read(ee + tx_sel, 1)[0] == selected
            delays.append(delay)
        print("Post-TX dual watch", pair, "A/B, fixed A/B, side B (ms)", [n * 10 for n in delays[-7:]])
    assert all(n == 10 for n in delays), delays

    # Last toggle put RX on B with A selected. B PTT must return there.
    assert pointer("gRxVfo") == b
    put("gRxVfoIsActive", 0, "<B")
    ticks(1)
    assert r.byte("gCurrentFunction") == 1
    ticks()
    assert pointer("gRxVfo") == b and frequency() == pair[1]
    assert pointer("gTxVfo") == a and remaining() == 10

    store(ee + dw, 0)
    r.call("RADIO_SelectVfos")
    put("gDualWatchCountdown_10ms", 0, "<H")
    put("gScheduleDualWatch", 0, "<B")
    for side in (0, 1):
        ticks(side, main=not side)
        assert r.byte("gCurrentFunction") == 1
        ticks()
        for _ in range(12):
            r.call("SysTick_Handler")
        assert not remaining() and not r.byte("gScheduleDualWatch")
        assert frequency() == pair[0]

    print("PA interpolation passed on all seven bands, three levels, both slopes, flat and byte extrema")
    print("Three B PTT bindings, one-push, competing PTT, dual watch, RX restoration and TX restrictions passed")
    print("Real timed AFSK -> FM standby -> voice PTT -> packet RX passed on VHF and UHF")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
