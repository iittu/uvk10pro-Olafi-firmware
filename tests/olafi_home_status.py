"""Check menu previews and active RX/TX pixels in the release ARM image."""
from pathlib import Path
import struct
import sys

from unicorn import UC_HOOK_CODE
from k10_panel_elf import REGS, SCRATCH, layout
from olafi_lcd import OlafiDisplay, RESOURCE, png


def check(build):
    r = OlafiDisplay(build)
    pack = (build / "OlafiLCD.bin").read_bytes()
    r.nor[RESOURCE:RESOURCE+len(pack)] = pack
    r.call("ZH_RefreshLanguage")
    cpu, ee = r.cpu, r.sym["gEeprom"]
    reads = []
    bus = r.sym["PY25Q16_ReadBufferPhysical"] & ~1
    hook = cpu.hook_add(UC_HOOK_CODE, lambda *_: reads.append(cpu.reg_read(REGS[0])), begin=bus,end=bus)
    def label(size):
        reads.clear()
        r.call("ZH_Label", SCRATCH+64, size, r.put("RGB"), 8)
        return bytes(cpu.mem_read(SCRATCH+64, size)).split(b"\0",1)[0].decode("gb2312")
    first = label(16)
    cold = len(reads)
    assert cold > 1 and first != "RGB", (first,cold)
    assert label(16) == first and len(reads) == 1
    assert label(4) == first[:1] and len(reads) == 1
    r.call("ZH_RefreshLanguage")
    assert label(16) == first and len(reads) == cold
    cpu.hook_del(hook)
    print("Chinese label", first, "NOR reads cold/warm:", cold, 1)
    cpu.mem_map(0x50000000, 0x3000)  # Keypad lamp and GPIO
    cpu.mem_map(0x40000000, 4096)  # Green and blue PWM
    cpu.mem_map(0x40012000, 4096)  # Red PWM
    vfo, size, channel, rx, dw, apps, position, cat_apps, cat_gps = layout(build, [
        "offsetof(__typeof__(gEeprom), VfoInfo)", "sizeof(VFO_Info_t)",
        "offsetof(__typeof__(gEeprom), ScreenChannel)", "offsetof(__typeof__(gEeprom), RX_VFO)",
        "offsetof(__typeof__(gEeprom), DUAL_WATCH)", "MENU_OLAFI_APPS", "MENU_K10_POSITION",
        "CAT_APPS", "CAT_K10",
    ])
    for v, freq in enumerate([14550000, 43880000]):
        chan_name = "应急中继" if v else "中国无线电"
        r.nor[0x8000+v*2:0x8002+v*2] = bytes(2)
        r.nor[0x4000+v*16:0x4010+v*16] = chan_name.encode("gb2312").ljust(16, bytes(1))
        r.call("RADIO_InitInfo", ee + vfo + v*size, v, freq)
        cpu.mem_write(ee + channel + v*2, struct.pack("<H", v))
    cpu.mem_write(ee + dw, bytes([1]))
    r.call("RADIO_SelectVfos")
    r.set_byte("gSetting_mic_bar", 1)
    r.call("UI_DisplayMain")
    r.set_byte("gBatteryDisplayLevel", 4)
    cpu.mem_write(r.sym["gBatteryVoltageAverage"], struct.pack("<H", 785))
    r.call("UI_DisplayStatus")
    idle = r.frame()
    assert any(idle[:128])

    def active_check(frame, v, marker, baseline, frequency_pages):
        # Compare every pixel of both VFOs. Use the idle glyph bounds so the
        # check also covers leading spaces, centered text and small decimals.
        top = (1 + 4*v)*128
        other = (1 + 4*(1-v))*128
        assert frame[other:other+384] == baseline[other:other+384]
        expected = bytearray(baseline[top:top+384])
        expected[14:27] = cpu.mem_read(r.sym[marker], 13)
        if frequency_pages == (1,):
            # Invert just the 40x9 dial. The name and parameter line are immutable.
            for x in range(88,128):
                expected[x] ^= 0xf8
                expected[x+128] ^= 0x0f
        elif frequency_pages:
            first = frequency_pages[0]
            height = len(frequency_pages)*8
            silhouette = set()
            for x in range(32,128):
                ink = [y for y in range(height)
                       if expected[(first + y//8)*128 + x] & (1 << (y%8))]
                if ink:
                    silhouette.update((x, y) for y in range(min(ink), max(ink)+1))
            assert silhouette
            # Name and parameters own all their pixels, even during RX/TX.
            ymin = 0
            radius = 2
            if first == 0:
                assert min(y for x, y in silhouette) >= 1
                assert max(y for x, y in silhouette) < height-1
            outline = {(x+dx, y+dy) for x,y in silhouette
                       for dy in range(-1, 2) for dx in range(-radius+abs(dy), radius-abs(dy)+1)
                       if 0 <= x+dx < 128 and ymin <= y+dy < height}
            for x, y in outline:
                expected[(first + y//8)*128+x] ^= 1 << (y%8)
            # Preserve background inside the text bounds, including above dots.
            width = max(x for x,y in outline) - min(x for x,y in outline) + 1
            assert len(outline) < width * height
        assert frame[top:top+384] == expected, (v, marker, frequency_pages)

    middle = 4*128
    figures = build / "screens"
    figures.mkdir(exist_ok=True)
    beacon_labels = []
    def capture(cpu, address, size, data):
        if cpu.reg_read(REGS[2]) in (25, 49):
            beacon_labels.append(bytes(cpu.mem_read(cpu.reg_read(REGS[0]),22)).split(bytes(1))[0])
    addr = r.sym["GUI_DisplaySmallest"] & ~1
    watch = cpu.hook_add(UC_HOOK_CODE, capture, begin=addr, end=addr)
    ab, tx = layout(build, ["KEY_K10_AB", "offsetof(__typeof__(gEeprom), TX_VFO)"])
    cpu.mem_write(r.sym["gK10VfoRssi"], struct.pack("<hh", -99, -117))
    cpu.mem_write(r.sym["profile"]+30, struct.pack("<HI", 5, 43880000))

    def home(name, labels):
        beacon_labels.clear()
        r.call("UI_DisplayMain")
        r.call("UI_DisplayStatus")
        assert beacon_labels[-len(labels):] == labels, beacon_labels
        frame = r.frame()
        png(figures / (name + ".png"), frame)
        return frame[128:512], frame[640:]

    def switch(selected):
        for down in (1, 0):
            r.call("MAIN_ProcessKeys", ab, down, 0)
        assert cpu.mem_read(ee + tx, 1)[0] == selected
        r.call("RADIO_SelectVfos")

    first = [b"A-99", b"B-117", b"APRS B 438.80000"]
    a, b = home("dual-before", first)
    switch(1)
    upper, lower = home("dual-after", [b"A-117", b"B-99", b"APRS A 438.80000"])
    assert upper[14:] == b[14:] and lower[14:] == a[14:] and a[14:] != b[14:]
    cpu.mem_write(ee + dw, bytes(1))
    labels = [b"-117 dBm", b"APRS A 438.80000"]
    home("single", labels)
    solo = r.frame()
    dial = slice(384, 640)
    assert all(any(solo[i:i+128]) for i in range(128, 1024, 128))
    assert solo[dial] != upper[:256]
    cpu.mem_write(r.sym["gCurrentVfo"], struct.pack("<I", ee+vfo))
    r.set_byte("gCurrentFunction", 1)
    r.call("UI_DisplayMain")
    png(figures / "single-tx.png", r.frame())
    assert r.frame()[dial] != solo[dial]
    r.set_byte("gCurrentFunction", 0)
    home("single", labels)
    assert r.frame()[128:] == solo[128:]
    switch(0)
    home("single-switched", [b"-99 dBm", b"APRS 438.80000"])
    assert r.frame()[dial] != solo[dial]
    r.set_byte("gCurrentFunction", 3)
    r.call("UI_DisplayMain")
    png(figures / "single-rx.png", r.frame())
    r.set_byte("gCurrentFunction", 0)
    cpu.mem_write(ee + dw, bytes([1]))
    assert home("dual-before", first) == (a, b)

    for freq, label in [(14550000,b"APRS A 145.50000"), (43880000,b"APRS B 438.80000"),
                        (14464375,b"APRS 144.64375")]:
        cpu.mem_write(r.sym["profile"]+30, struct.pack("<HI", 5, freq))
        beacon_labels.clear()
        r.call("UI_DisplayMain")
        assert label in beacon_labels, beacon_labels
        if freq==43880000:
            png(figures/"olafi-beacon.png",r.frame())
    r.call("RADIO_InitInfo",ee+vfo+size,1,14550000)
    cpu.mem_write(r.sym["profile"]+30, struct.pack("<HI", 5, 14550000))
    beacon_labels.clear()
    r.call("UI_DisplayMain")
    assert b"APRS AB 145.50000" in beacon_labels
    r.call("RADIO_InitInfo",ee+vfo+size,1,43880000)
    cpu.mem_write(r.sym["profile"]+30, bytes(6))
    cpu.hook_del(watch)
    cpu.mem_write(ee + dw, bytes(1))
    r.call("UI_DisplayMain")
    png(figures / "single-idle.png", r.frame())
    cpu.mem_write(ee + dw, bytes([1]))
    # S0, S1..S9, then +10..+40. Include thresholds on both sides and saturation.
    for v in (0, 1):
        cpu.mem_write(ee+rx, bytes([v]))
        cpu.mem_write(r.sym["gRxVfo"], struct.pack("<I", ee+vfo+v*size))
        r.set_byte("gCurrentFunction", 3)
        for dbm in [-200, -142, *range(-141, -92, 6), -84, -83, -73, -63, -54, -53, -30]:
            cpu.mem_write(r.sym["gK10VfoRssi"]+v*2, struct.pack("<h", dbm))
            r.call("UI_DisplayMain")
            frame = r.frame()
            active_check(frame, v, "olafi_RECV", idle, (0, 1))
            segment_count = max(0, min(9, (dbm+147)//6)) + max(0, min(4, (dbm+93)//10))
            for i in range(13):
                start = middle+62+5*i
                if i >= segment_count: expected = bytes(4)
                elif i < 9: expected = bytes([(0x7f ^ (0x7f >> (i+1)))])*4
                else: expected = bytes([0x7f,0x41,0x41,0x7f])
                assert frame[start:start+4] == expected, (dbm, i)
                assert not frame[start+4]

    # Full redraws interleave with 150 ms voice samples. The line must never
    # revert to idle or disappear between equal samples, including side-B PTT.
    level = 800
    r.hook("BK4819_ReadRegister", lambda reg,*_: cpu.reg_write(REGS[0], level if reg == 0x64 else 0))
    r.hook("BK4819_WriteRegister", lambda *_: None)
    flushed = []
    r.hook("ST7565_BlitScreen", lambda page,*_: flushed.append(page))
    for v in (0, 1):
        r.set_byte("gCurrentFunction", 1)
        cpu.mem_write(r.sym["gCurrentVfo"], struct.pack("<I", ee+vfo+v*size))
        r.call("UI_DisplayMain")
        r.call("UI_DisplayAudioBar")
        full = r.frame()
        active_check(full, v, "olafi_SEND", idle, (0, 1))
        previous = full[middle:middle+128]
        assert any(previous[88:])
        for _ in range(4):
            r.call("UI_DisplayMain")
            assert r.frame()[middle:middle+128] == previous
            r.call("UI_DisplayAudioBar")
            assert r.frame() == full
        level = 0
        for _ in range(26): r.call("UI_DisplayAudioBar")
        assert r.frame()[middle:middle+88] == previous[:88]
        assert not any(r.frame()[middle+88:middle+128])
        level = 800
        r.set_byte("gCurrentFunction", 0)
        r.call("UI_DisplayMain")
        assert r.frame()[:middle] == idle[:middle] and r.frame()[middle+128:] == idle[middle+128:]
    assert flushed == [4]*62  # panel page 0 is the status line

    cpu.mem_write(ee + dw, bytes(1))
    r.set_byte("gCurrentFunction", 1)
    r.call("UI_DisplayMain")
    before_mic = r.frame()
    r.call("UI_DisplayAudioBar")
    assert flushed[-1] == 7 and r.frame()[:-40] == before_mic[:-40]
    r.set_byte("gCurrentFunction", 0)
    cpu.mem_write(ee + dw, bytes([1]))
    power_offset, bandwidth_offset = layout(build, ["offsetof(VFO_Info_t, OUTPUT_POWER)",
                                                    "offsetof(VFO_Info_t, CHANNEL_BANDWIDTH)"])
    for v in (0, 1):
        addr = ee + vfo + size*v
        cpu.mem_write(r.sym["gCurrentVfo"], struct.pack("<I", addr))
        r.set_byte("gCurrentFunction", 1)
        for setting, preset, bars in ((1,2,3), (5,1,3), (6,0,6), (7,0,9),
                                     (0,0,3), (0,1,6), (0,2,9), (0,15,3)):
            cpu.mem_write(addr+power_offset, bytes([setting]))
            r.set_byte("gSetting_set_pwr", preset)
            for mic in (0, 1):
                r.set_byte("gSetting_mic_bar", mic)
                r.call("UI_DisplayMain")
                r.call("UI_DisplayAudioBar")
                line = r.frame()[middle:middle+128]
                for i in range(9):
                    assert line[24+5*i:29+5*i] == (bytes([0x3e])*4 + bytes(1) if i < bars else bytes(5))
                assert bool(any(line[72:])) == bool(mic)
        cpu.mem_write(addr+power_offset, bytes([1]))
    r.set_byte("gSetting_set_pwr", 1)

    mode_offset, freq, channel_only, name, name_freq = layout(build, [
        "offsetof(__typeof__(gEeprom), CHANNEL_DISPLAY_MODE)",
        "MDF_FREQUENCY", "MDF_CHANNEL", "MDF_NAME", "MDF_NAME_FREQ",
    ])
    # Channel-number and name-only views have no numeric RX frequency. Check
    # that their RX icon works and the name, number and metadata stay legible.
    for v in (0, 1):
        cpu.mem_write(ee+rx, bytes([v]))
        cpu.mem_write(r.sym["gRxVfo"], struct.pack("<I", ee+vfo+v*size))
        for mode, tuning, pages in (
            (name_freq, 14550000, (1,)), (name_freq, 43886725, (1,)),
            (name_freq, 2950000, (1,)), (name_freq, 120050000, (1,)),
            (name, 14550000, ()),
            (channel_only, 14550000, ()), (freq, 2950000, (0,1)),
            (freq, 16795234, (0,1)), (freq, 11111111, (0,1)),
            (freq, 120050000, (0,1)),
        ):
            r.call("RADIO_InitInfo", ee+vfo+v*size, v, tuning)
            cpu.mem_write(ee+mode_offset, bytes([mode]))
            r.set_byte("gCurrentFunction", 0)
            r.call("UI_DisplayMain")
            baseline = r.frame()
            r.set_byte("gCurrentFunction", 3)
            r.call("UI_DisplayMain")
            active_check(r.frame(), v, "olafi_RECV", baseline, pages)

    # Use a known idle rendering of the uplink as the pixel reference. Exercise
    # both pointers, including reverse, and keep the other row byte-identical.
    tx_frequency, rx_frequency, p_rx, p_tx, rev = layout(build, [
        "offsetof(VFO_Info_t, freq_config_TX.Frequency)", "offsetof(VFO_Info_t, freq_config_RX.Frequency)",
        "offsetof(VFO_Info_t, pRX)", "offsetof(VFO_Info_t, pTX)", "offsetof(VFO_Info_t, FrequencyReverse)"])
    def draw(function):
        r.set_byte("gCurrentFunction", function)
        r.call("UI_DisplayMain")
        return r.frame()

    cpu.mem_write(ee+mode_offset, bytes([name_freq]))
    for v in (0, 1):
        r.call("RADIO_InitInfo", ee+vfo+v*size, v, 14550000)
    for v in (0, 1):
        addr = ee + vfo + v*size
        start = (1 + 4*v)*128
        for ptr in ("gRxVfo", "gCurrentVfo"):
            cpu.mem_write(r.sym[ptr], struct.pack("<I", addr))
        cpu.mem_write(ee+rx, bytes([v]))
        cpu.mem_write(r.sym["gK10VfoRssi"]+v*2, struct.pack("<h", -73))
        for down, up, reverse in ((14550000,14550000,False), (43500000,14500000,False),
                                  (43880000,43820000,True), (43880000,43820000,False)):
            r.call("RADIO_InitInfo", addr, v, up)
            uplink = draw(0)
            r.call("RADIO_InitInfo", addr, v, up if reverse else down)
            cpu.mem_write(addr+tx_frequency, struct.pack("<I", down if reverse else up))
            if reverse:
                cpu.mem_write(addr+rev, bytes([1]))
                cpu.mem_write(addr+p_rx, struct.pack("<I", addr+tx_frequency))
                cpu.mem_write(addr+p_tx, struct.pack("<I", addr+rx_frequency))
            resting = draw(0)
            for page in (start,start+128):
                assert resting[page:page+88] == uplink[page:page+88]
            down_pixels = resting[start+88:start+128] + resting[start+216:start+256]
            up_pixels = uplink[start+88:start+128] + uplink[start+216:start+256]
            assert (down_pixels == up_pixels) == (down == up)
            receiving = draw(3)
            active_check(receiving, v, "olafi_RECV", resting, (1,))
            sending = draw(1)
            expected = bytearray(uplink)
            expected[start+256:start+384] = resting[start+256:start+384]
            active_check(sending, v, "olafi_SEND", expected, (1,))
            r.call("UI_DisplayAudioBar")
            assert r.frame()[start:start+384] == sending[start:start+384]
            assert draw(0) == resting
            if v and down == 43880000 and not reverse:
                png(figures/"olafi-name-rx.png", receiving)
                png(figures/"olafi-name-tx.png", sending)
        r.call("RADIO_InitInfo", addr, v, 14550000)

    # An unnamed memory keeps the fallback label. Name-only and channel-only
    # retain their full-size transmit view.
    r.nor[0x4010:0x4020] = bytes(16)
    fallback = draw(0)
    assert any(fallback[5*128+32:6*128])
    active_check(draw(1), 1, "olafi_SEND", fallback, (1,))
    cpu.mem_write(ee+mode_offset, bytes([freq]))
    numeric = draw(0)
    for mode in (name, channel_only):
        cpu.mem_write(ee+mode_offset, bytes([mode]))
        expected = bytearray(draw(0))
        expected[5*128:] = numeric[5*128:]
        active_check(draw(1), 1, "olafi_SEND", expected, (0, 1))
    cpu.mem_write(ee+mode_offset, bytes([name_freq]))

    # Compare the actual tiny-font pixels, including the blank spacing and the
    # complete right edge, with both VFOs visible. Drive RX and TX separately.
    rx_cfg, tx_cfg, typ, idx, vfo_first = layout(build, [
        "offsetof(VFO_Info_t, freq_config_RX)", "offsetof(VFO_Info_t, freq_config_TX)",
        "offsetof(FREQ_Config_t, CodeType)", "offsetof(FREQ_Config_t, Code)",
        "FREQ_CHANNEL_FIRST"])
    font = r.sym["gOlafiTiny"]
    def row_pixels(v, offset, mode, rx_tone="", tx_tone=""):
        expected = bytearray(128)
        for x, text, limit in ((0, offset, 44), (44, mode, 76), (76, rx_tone, 104), (104, tx_tone, 128)):
            assert x + 4*len(text) <= limit, (x, text)
            for c in text:
                expected[x:x+3] = bytes(b << 1 for b in cpu.mem_read(font + (ord(c)-32)*3, 3))
                x += 4
        start = (3+v*4)*128
        assert r.frame()[start:start+128] == expected, (v, offset, mode, rx_tone, tx_tone)
    def tone(addr, kind, number):
        cpu.mem_write(addr+typ, bytes([kind]))
        cpu.mem_write(addr+idx, bytes([number]))
    r.set_byte("gCurrentFunction", 0)
    for v, tuning in enumerate((14550000, 43880000)):
        addr = ee+vfo+size*v
        r.call("RADIO_InitInfo", addr, vfo_first+2, tuning)
        cpu.mem_write(ee+channel+2*v, struct.pack("<H", vfo_first + 2))
    cpu.mem_write(ee+vfo+size+power_offset, bytes([7]))
    cpu.mem_write(ee + dw, bytes(1))
    r.call("UI_DisplayStatus")
    normal = draw(0)
    png(figures / "single-vfo.png", normal)
    cpu.mem_write(ee + vfo + rx_cfg, struct.pack("<I", 123456789))
    cpu.mem_write(ee + vfo + tx_cfg, struct.pack("<I", 123456789))
    wide = draw(0)
    assert wide[dial] != normal[dial] and wide[640:] == normal[640:]
    assert not any(wide[i] for i in (384, 511, 512, 639))
    png(figures / "single-wide.png", wide)
    cpu.mem_write(ee + vfo + rx_cfg, struct.pack("<I", 14550000))
    cpu.mem_write(ee + vfo + tx_cfg, struct.pack("<I", 14550000))
    cpu.mem_write(r.sym["gScanRangeStart"], struct.pack("<I", 14500000))
    cpu.mem_write(r.sym["gScanRangeStop"], struct.pack("<I", 14600000))
    assert draw(0)[640:] != normal[640:]
    cpu.mem_write(r.sym["gScanRangeStart"], bytes(4))
    cpu.mem_write(r.sym["gScanRangeStop"], bytes(4))
    assert draw(0) == normal
    cpu.mem_write(ee + dw, bytes([1]))
    r.call("UI_DisplayStatus")
    vfo_idle = draw(0)
    for v in (0, 1):
        cpu.mem_write(ee+rx, bytes([v]))
        for ptr in ("gRxVfo", "gCurrentVfo"):
            cpu.mem_write(r.sym[ptr], struct.pack("<I", ee+vfo+v*size))
        receiving = draw(3)
        sending = draw(1)
        active_check(receiving, v, "olafi_RECV", vfo_idle, (0, 1))
        active_check(sending, v, "olafi_SEND", vfo_idle, (0, 1))
        if v:
            r.call("UI_DisplayAudioBar")
            png(figures/"olafi-receive.png", receiving)
            png(figures/"olafi-transmit.png", r.frame())
    r.set_byte("gCurrentFunction", 0)
    a, b = ee+vfo, ee+vfo+size
    cpu.mem_write(a+tx_cfg, struct.pack("<I", 15050000))
    tone(a+tx_cfg, 1, 12)
    tone(b+rx_cfg, 2, 0)
    tone(b+tx_cfg, 3, 0)
    cpu.mem_write(b+tx_cfg, struct.pack("<I", 43820000))
    cpu.mem_write(b+power_offset, bytes([6]))
    cpu.mem_write(b+bandwidth_offset, bytes([1]))
    r.call("UI_DisplayMain")
    row_pixels(0, "+5.000", "FM L W", tx_tone="T100.0")
    row_pixels(1, "-0.600", "FM M N", "R023N", "T023I")
    png(figures/"olafi-vfo-indicators.png", r.frame())
    tx_select, = layout(build, ["offsetof(__typeof__(gEeprom), TX_VFO)"])
    for v in (0, 1):
        cpu.mem_write(ee+channel+2*v,struct.pack("<H",v))
    for display in (name, channel_only, freq, name_freq):
        cpu.mem_write(ee+mode_offset,bytes([display]))
        draw(0)
        row_pixels(0, "+5.000", "FM L W", tx_tone="T100.0")
        row_pixels(1, "-0.600", "FM M N", "R023N", "T023I")
    r.nor[0x4010:0x4020]="应急中继".encode("gb2312").ljust(16,bytes(1))
    cpu.mem_write(r.sym["gLastHeard"],struct.pack("<I",(43880000<<1)|1))
    normal=draw(0)
    marker=normal[652:667]
    assert any(marker) and not any(normal[140:155])
    png(figures/"olafi-channel-last.png",normal)
    cpu.mem_write(r.sym["gCpsAddress"], struct.pack("<I",0x11080))
    r.set_byte("gCpsResult",ord("!"))
    r.set_byte("gCpsDisplay_500ms",24)
    status = draw(0)
    png(figures/"olafi-channel-ble.png",status)
    assert status[:middle] == normal[:middle] and status[middle+128:] == normal[middle+128:]
    r.set_byte("gCpsResult",ord("+"))
    assert draw(0) != status != normal
    r.set_byte("gCpsDisplay_500ms",0)
    assert draw(0) == normal
    cpu.mem_write(ee+tx_select,b"\1")
    swapped=draw(0)
    assert swapped[140:155]==marker and not any(swapped[652:667])
    cpu.mem_write(b+rx_cfg,struct.pack("<I",43881250))
    assert not any(draw(0)[140:155])
    cpu.mem_write(b+rx_cfg,struct.pack("<I",43880000))
    cpu.mem_write(ee+tx_select,b"\0")
    cpu.mem_write(r.sym["gLastHeard"],bytes(4))
    for v in (0, 1):
        cpu.mem_write(ee+channel+2*v,struct.pack("<H",vfo_first+2))
    cpu.mem_write(b+rev, bytes([1]))
    cpu.mem_write(b+p_rx, struct.pack("<I", b+tx_cfg))
    cpu.mem_write(b+p_tx, struct.pack("<I", b+rx_cfg))
    r.call("UI_DisplayMain")
    row_pixels(1, "+0.600", "FM M NR", "R023I", "T023N")
    # Longest CTCSS values and removal of both settings on a simplex VFO.
    tone(a+rx_cfg, 1, 49)
    tone(a+tx_cfg, 1, 49)
    r.call("UI_DisplayMain")
    row_pixels(0, "+5.000", "FM L W", "R254.1", "T254.1")
    # Full-width split at 10 Hz precision, both longest tones and reverse
    # on the other VFO. Neither receiving nor keying B can overwrite A.
    cpu.mem_write(a+rx_cfg, struct.pack("<I", 1800000))
    cpu.mem_write(a+tx_cfg, struct.pack("<I", 129999999))
    for current_function in (0, 1, 3):
        r.set_byte("gCurrentFunction", current_function)
        for ptr in ("gRxVfo", "gCurrentVfo"):
            cpu.mem_write(r.sym[ptr], struct.pack("<I", b))
        r.call("UI_DisplayMain")
        row_pixels(0, "+1281.99999", "FM L W", "R254.1", "T254.1")
        row_pixels(1, "+0.600", "FM M NR", "R023I", "T023N")
    r.set_byte("gCurrentFunction", 0)
    cpu.mem_write(a+rx_cfg, struct.pack("<I", 14550000))
    for delta, label in ((1, "+0.00001"), (-1250, "-0.0125"), (100, "+0.001")):
        cpu.mem_write(a+tx_cfg, struct.pack("<I", 14550000+delta))
        r.call("UI_DisplayMain")
        row_pixels(0, label, "FM L W", "R254.1", "T254.1")
    tone(a+rx_cfg, 0, 0)
    tone(a+tx_cfg, 0, 0)
    cpu.mem_write(a+tx_cfg, struct.pack("<I", 14550000))
    r.call("UI_DisplayMain")
    row_pixels(0, "", "FM L W")
    row_pixels(1, "+0.600", "FM M NR", "R023I", "T023N")

    # T is local to one VFO. Non-PTT transmissions show the base setting.
    cpu.mem_write(r.sym["gTurboVfo"], struct.pack("<I", a))
    cpu.mem_write(r.sym["gCurrentVfo"], struct.pack("<I", a))
    r.call("UI_DisplayMain")
    row_pixels(0, "", "FM T W")
    r.set_byte("gCurrentFunction", 1)
    for held, label in ((0,"L"),(1,"T")):
        r.set_byte("gPttIsPressed",held)
        r.call("UI_DisplayMain")
        glyph = cpu.mem_read(font + (ord(label)-32)*3,3)
        assert r.frame()[middle+13:middle+16] == bytes(b << 1 for b in glyph)
    png(figures/"turbo-tx.png",r.frame())
    cpu.mem_write(r.sym["gTurboVfo"], bytes(4))
    r.set_byte("gCurrentFunction",0)
    r.set_byte("gPttIsPressed",0)

    def menu(cat, item):
        r.set_byte("gMenuLevel", 1)
        r.set_byte("gMenuCategory", cat)
        r.call("UI_MENU_BuildView")
        for n in range(r.byte("gMenuListCount")):
            r.set_byte("gMenuCursor", n)
            if r.call("UI_MENU_GetCurrentMenuId") == item: break
        else: raise AssertionError(item)
        r.call("MENU_ShowCurrentSetting")

    # Observe the visible right panel through its normal renderer.
    labels = []
    def capture(cpu, address, length, _):
        if cpu.reg_read(REGS[1]) >= 48:
            data = bytes(cpu.mem_read(cpu.reg_read(REGS[0]), 40)).split(bytes(1))[0]
            labels.append(data.decode("gb2312"))
    addr = r.sym["ZH_Draw"] & ~1
    cpu.hook_add(UC_HOOK_CODE, capture, begin=addr, end=addr)
    def expect(text):
        labels.clear()
        r.call("UI_DisplayMenu")
        assert text in labels, (text, labels)
    def slot(number, name, committed=True):
        at = 0x1a2000 + number * 8192
        hdr = bytearray((build/"apps/olafi_sms.app").read_bytes()[:64])
        hdr[20:36] = name.encode().ljust(16,bytes(1))
        if not committed: hdr[18] &= 0xfe
        r.nor[at:at+64] = hdr

    cat_channels, tx_power, shared_power = layout(build, ["CAT_CHANNELS", "MENU_TXP", "MENU_SET_PWR"])
    menu(cat_channels, tx_power)
    r.set_byte("gSubMenuSelection", 3)
    expect("高")
    r.set_byte("gSubMenuSelection", 4)
    expect("TURBO")
    png(figures/"turbo-menu.png",r.frame())
    menu(cat_channels, shared_power)
    r.set_byte("gSubMenuSelection", 2)
    expect("高")
    r.set_byte("gK10EnglishPreference", 1)
    r.call("ZH_RefreshLanguage")
    expect("HIGH")
    r.set_byte("gK10EnglishPreference", 0)
    r.call("ZH_RefreshLanguage")
    r.call("MENU_AcceptSetting")
    assert r.byte("gSetting_set_pwr") == 2 and r.byte("gFlagResetVfos") and r.byte("gRequestSaveSettings")

    display, rgb = layout(build, ["CAT_DISPLAY", "MENU_K10_RGB"])
    menu(display, rgb)
    r.set_byte("gSubMenuSelection", 7)
    expect("单色")
    r.call("MENU_AcceptSetting")
    assert r.byte("gSetting_k10_rgb") == 7
    menu(cat_apps, apps)
    header_reads = []
    def count_reads(cpu, address, length, _):
        if 0x1a2000 <= cpu.reg_read(REGS[0]) < 0x1fe000:
            header_reads.append(cpu.reg_read(REGS[0]))
    rd = r.sym["PY25Q16_ReadBuffer"] & ~1
    cpu.hook_add(UC_HOOK_CODE, count_reads, begin=rd, end=rd)
    r.call("APP_NotifySlotChanged")
    expect("0 个")
    assert len(header_reads) == 46, len(header_reads)
    header_reads.clear()
    expect("0 个")
    assert not header_reads, header_reads
    print("Apps menu: 46 header reads on invalidation, 0 on redraw")
    slot(0,"SMS"); slot(13,"MDC"); slot(3,"Pending",False); slot(45,"K10Font")
    r.call("APP_NotifySlotChanged")
    expect("2 个")
    png(figures/"olafi-apps.png", r.frame())
    assert r.call("APP_MenuScanSlots", SCRATCH) == 2 and cpu.mem_read(SCRATCH,2) == bytes([0,13])
    pos = 0x1a2000 + 13*8192
    r.nor[pos:pos+64] = bytes([255])*64
    r.call("APP_NotifySlotChanged")
    expect("1 个")
    slot(44,"SAT"); r.call("APP_NotifySlotChanged")
    expect("2 个")
    menu(cat_gps, position)
    state = 0
    r.hook("K10_GPS_State", lambda *_: cpu.reg_write(REGS[0], state))
    for state, label in enumerate(("已关闭", "启动中", "搜星中")): expect(label)
    print("ARM: installed Apps and GPS previews, active RX/TX dials in all channel display modes, independent RX/TX tones, numeric offsets, simplex and reverse on both VFOs, 13 Mooi segments, L/M/H fixed and inherited TX lengths, independent MIC and interleaved redraws passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
