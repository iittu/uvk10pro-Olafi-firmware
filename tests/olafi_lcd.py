"""Replay real Olafi Thumb LCD code against the imported losehu glyph data."""
import argparse
from collections import defaultdict
from pathlib import Path
import struct
import zlib

from k10_panel_elf import Radio, SCRATCH, layout

ROOT = Path(__file__).resolve().parents[1]
RESOURCE = 0x102000


class OlafiDisplay(Radio):
    def __init__(self, build):
        super().__init__(build / "f4hwn.k10.elf")
        self.nor.extend(b"\xff" * (0x200000 - len(self.nor)))
        raw = next(name for name in self.sym if name.split(".")[0] == "ReadBufferRaw")
        self.hook(raw, self.read)
        idle = next(name for name in self.sym if name.split(".")[0] == "WaitWIP")
        self.hook(idle, lambda *_: None)
        for name in ("ST7565_BlitFullScreen", "ST7565_BlitStatusLine",
                     "RADIO_ConfigureSquelchAndOutputPower", "BACKLIGHT_TurnOn", "ST7565_ContrastAndInv"):
            if name in self.sym:
                self.hook(name, lambda *_: None)

    def frame(self):
        return (bytes(self.cpu.mem_read(self.sym["gStatusLine"], 128)) +
                bytes(self.cpu.mem_read(self.sym["gFrameBuffer"], 896)))

    def set_byte(self, name, value):
        self.cpu.mem_write(self.sym[name], bytes([value]))

    def put(self, text):
        self.cpu.mem_write(SCRATCH, text.encode("gb2312") + b"\0")
        return SCRATCH


def pixel(frame, x, y):
    return bool(frame[y // 8 * 128 + x] & (1 << (y % 8)))


def glyph_pixel(raw, character, x, y):
    high, low = character.encode("gb2312")
    ordinal = (high - 0xb0) * 94 + low - 0xa1 - (5 if high >= 0xd8 else 0)
    bit = ordinal * 132 + y * 11 + x
    return bool(raw[bit // 8] & (1 << (bit % 8)))


def png(path, frame):
    scale = 3
    pixels = bytearray()
    for y in range(64 * scale):
        pixels.append(0)
        for x in range(128 * scale):
            pixels.extend((29, 51, 35) if pixel(frame, x // scale, y // scale) else (213, 230, 186))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" +
                     chunk(b"IHDR", struct.pack(">IIBBBBB", 128 * scale, 64 * scale, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def check(build, out):
    screen = OlafiDisplay(build)
    pack = (build / "OlafiLCD.bin").read_bytes()
    screen.call("ZH_RefreshLanguage")
    assert screen.byte("gK10English") == 1
    screen.nor[RESOURCE:RESOURCE + len(pack)] = pack
    screen.nor[RESOURCE + 12] ^= 1
    screen.call("ZH_RefreshLanguage")
    assert screen.byte("gK10English") == 1
    screen.nor[RESOURCE + 12] ^= 1
    screen.call("ZH_RefreshLanguage")
    assert screen.byte("gK10English") == 0
    raw = (ROOT / "App/ui/fonts/losehu/gb2312.dat").read_bytes()

    for char in ("中", "巅", "频", "验"):
        screen.call("UI_DisplayClear")
        screen.call("ZH_Draw", screen.put(char), 0, 0, 4)
        frame = screen.frame()
        assert any(frame)
        for x in range(11):
            for y in range(12):
                assert pixel(frame, x, y + 12) == glyph_pixel(raw, char, x, y), (char, x, y)

    # Check every printable glyph through the mixed-text renderer and the App
    # small-text API. Even the widest pairs need one clear LCD column.
    for ch in map(chr, range(33, 127)):
        glyph = bytes(screen.cpu.mem_read(screen.sym["gOlafiAscii"] + (ord(ch)-33)*5, 5))
        assert any(glyph)
        screen.call("UI_DisplayClear")
        screen.call("ZH_DrawSmall", screen.put(ch*2), 0, 0, 0, 6)
        assert screen.frame()[128:140] == (glyph + bytes(1))*2, ch
        screen.call("UI_DisplayClear")
        screen.call("UI_PrintStringSmallNormal", screen.put(ch*2), 0, 0, 0)
        assert screen.frame()[128:142] == (bytes(1) + glyph + bytes(1))*2, ch
    screen.call("UI_DisplayClear")
    # Check both buffers at the final drawable column, partial bottom row
    # and across an LCD page boundary, for drawing and clearing glyphs.
    for status, height in ((True, 8), (False, 56)):
        for x, y in ((0, 5), (125, height-1), (126, 0), (0, height)):
            for fill in (False, True):
                background = 0 if fill else 255
                expected = bytearray([background])*1024
                screen.cpu.mem_write(screen.sym["gStatusLine"], bytes(expected[:128]))
                screen.cpu.mem_write(screen.sym["gFrameBuffer"], bytes(expected[128:]))
                screen.call("GUI_DisplaySmallest", screen.put("A?"), x, y, status, fill)
                for n, ch in enumerate("A?"):
                    left = x + 4*n
                    if left + 3 > 128: break
                    cols = screen.cpu.mem_read(screen.sym["gOlafiTiny"] + 3*(ord(ch)-32), 3)
                    for dx, col in enumerate(cols):
                        for dy in range(min(6, height-y)):
                            if col & (1 << dy):
                                py = y + dy + (0 if status else 8)
                                expected[py//8*128 + left+dx] ^= 1 << (py%8)
                assert screen.frame() == expected, (status, x, y, fill)
    screen.call("UI_DisplayClear")
    # Replay all valid prefixes against the source dictionary. Inspect the text
    # and first candidate page after each digit, before entering the MENU mode.
    keypad = str.maketrans("abcdefghijklmnopqrstuvwxyz", "22233344455566677778889999")
    words = sorted((word.translate(keypad), word, chars) for word, chars in
                   (line.split() for line in (ROOT / "App/ui/fonts/losehu/pinyin.txt").read_text().splitlines()))
    prefixes = defaultdict(list)
    for code, word, chars in words:
        for end in range(1, len(code) + 1):
            prefixes[code[:end]].append((code, word, chars))
    def ime(key):
        return screen.call("Olafi_IME_Key", SCRATCH, key)
    def preview():
        state = bytes(screen.cpu.mem_read(SCRATCH, 30))
        return (state[7:14].split(b"\0")[0].decode(),
                state[18:18+2*state[17]].decode("gb2312"))
    for prefix, matches in prefixes.items():
        screen.cpu.mem_write(SCRATCH, bytes(30))
        for key in prefix:
            ime(int(key))
        choices = [m for m in matches if m[0] == prefix] or matches
        assert preview() == (choices[0][1], choices[0][2][:6]), prefix
        ime(10); ime(12)  # MENU then left wraps to the last reading
        for _, word, chars in choices:
            ime(11)  # right wraps back to the first, then visits the rest
            assert preview() == (word, chars[:6]), (prefix, word)

    # Confirm both editor layouts at native resolution, including the second
    # row, the transition between groups of six and wrap to the first group.
    out.mkdir(parents=True, exist_ok=True)
    for code, y in (("7426",16), ("7",24), ("94664",24)):
        screen.cpu.mem_write(SCRATCH, bytes(30))
        for key in code: ime(int(key))
        matches = prefixes[code]
        choices = [m for m in matches if m[0] == code] or matches
        for selected in range(len(choices)):
            screen.call("UI_DisplayClear")
            screen.call("Olafi_IME_Draw", SCRATCH, y)
            frame = screen.frame()
            x, row = 6 * len(code) + 8, y
            for i in range(selected // 6 * 6, min(len(choices), selected // 6 * 6 + 6)):
                word = choices[i][1]
                width = len(word) * 6 + 2
                if x + width > 128: x, row = 2, row+8
                assert row <= y+8
                ascii_at = screen.sym["gOlafiAscii"]
                glyphs = b"".join(bytes(screen.cpu.mem_read(ascii_at + (ord(ch)-33)*5, 5)) + bytes(1) for ch in word)
                ink = bytes([0]) + glyphs + bytes([0])
                if i == selected: ink = bytes(b ^ 255 for b in ink)
                at = (row // 8 + 1)*128+x
                assert frame[at:at+width] == ink, (code, selected, word)
                x += width+2
            if code == "7426" and selected == 0: png(out / "olafi-ime-readings.png", frame)
            if selected == 0: ime(10)
            ime(11)

    screen.cpu.mem_write(SCRATCH, bytes(30))
    ime(2); ime(6)
    assert preview() == ("an", "按安暗岸俺案")
    assert ime(1).to_bytes(2, "big").decode("gb2312") == "按"  # no MENU
    for key in (9,4,6,6): ime(key)
    assert preview()[0] == "xiong"  # partial code already has candidates
    ime(4); ime(9)  # invalid continuation leaves the preview and code intact
    assert bytes(screen.cpu.mem_read(SCRATCH, 6)) == b"94664\0"
    ime(10); ime(11)
    zhong = next(chars for _, word, chars in words if word == "zhong")
    assert preview() == ("zhong", zhong[:6])
    ime(10); ime(11)  # return to typing, page the selected reading
    assert preview() == ("zhong", zhong[6:12])
    for _ in range(20): ime(11)
    assert preview() == ("zhong", zhong[(len(zhong)-1)//6*6:])
    ime(10); ime(15)  # # backspaces even in the reading picker
    assert bytes(screen.cpu.mem_read(SCRATCH, 5)) == b"9466\0" and preview()[0] == "xiong"
    for _ in range(4): ime(13)
    assert preview() == ("", "")

    offset, vfo_size, channel, dual, display_mode, name_freq = layout(build, [
        "offsetof(__typeof__(gEeprom),VfoInfo)", "sizeof(VFO_Info_t)",
        "offsetof(__typeof__(gEeprom),ScreenChannel)", "offsetof(__typeof__(gEeprom),DUAL_WATCH)",
        "offsetof(__typeof__(gEeprom),CHANNEL_DISPLAY_MODE)", "MDF_NAME_FREQ",
    ])
    ee = screen.sym["gEeprom"]
    screen.cpu.mem_write(ee + dual, b"\x01")
    screen.cpu.mem_write(ee + display_mode, bytes([name_freq]))
    for v, name, freq in ((0, "中国无线电", 43880000), (1, "应急中继", 14550000)):
        screen.nor[v * 16:(v + 1) * 16] = struct.pack("<I", freq) + bytes(12)
        screen.nor[0x8000 + v * 2:0x8002 + v * 2] = bytes(2)
        screen.nor[0x4000 + v * 16:0x4010 + v * 16] = name.encode("gb2312").ljust(16, b"\0")
        screen.call("RADIO_InitInfo", ee + offset + v * vfo_size, v, freq)
        screen.cpu.mem_write(ee + channel + v * 2, struct.pack("<H", v))
    screen.call("RADIO_SelectVfos")
    screen.call("UI_DisplayMain")
    status_symbol = next((name for name in screen.sym if name == "UI_DisplayStatus.part.0"), None)
    if status_symbol:
        screen.set_byte("gBatteryDisplayLevel", 4)
        screen.call(status_symbol)
    frame = screen.frame()
    for start, label, dial in [(8, "中国无线电", "438.80000"), (40, "应急中继", "145.50000")]:
        # Every stroke of the original 11x12 glyph inside the 12x12 cell.
        for i, char in enumerate(label):
            left = 28 + (60 - 12*len(label))//2 + 12*i
            for dx in range(11):
                for dy in range(12):
                    assert pixel(frame,left+dx,start+1+dy) == glyph_pixel(raw,char,dx,dy), (char,dx,dy)
        for i, char in enumerate(dial):
            glyph = screen.cpu.mem_read(screen.sym["gOlafiTiny"]+3*(ord(char)-32),3)
            for dx, col in enumerate(glyph):
                for dy in range(5):
                    assert pixel(frame,90+4*i+dx,start+5+dy) == bool(col & (1<<dy))
        assert any(pixel(frame,x,y) for x in range(44,76) for y in range(start+16,start+24))
        assert not any(pixel(frame,x,y) for x in range(76,128) for y in range(start+16,start+24))
    out.mkdir(parents=True, exist_ok=True)
    png(out / "olafi-screen.png", frame)

    screen.call("MAIN_ProcessKeys", 10, 0, 0)
    assert screen.byte("gMenuLevel") == 0
    screen.call("UI_DisplayMenu")
    frame = screen.frame()
    for x in range(11):
        for y in range(12):
            assert pixel(frame, 91 + x, 44 + y) == glyph_pixel(raw, "项", x, y)
    png(out / "olafi-categories.png", frame)
    # Physical PB3/PB4 column keys, including the legacy orientation bit and
    # skipping empty memories in both directions on the home screen.
    nav, = layout(build, ["offsetof(__typeof__(gEeprom),SET_NAV)"])
    matrix = screen.sym["keyboard"]
    right, left = [screen.cpu.mem_read(matrix + col*5, 1)[0] for col in (3, 2)]
    screen.nor[0x8006:0x8008] = bytes(2)  # CH4 valid, CH3 empty
    for orientation in (0,1):
        screen.cpu.mem_write(ee + nav, bytes([orientation]))
        for key, held, expected in ((right,0,1), (right,1,3), (left,0,1), (left,1,0)):
            screen.call("MAIN_ProcessKeys",key,1,held)
            assert struct.unpack("<H",screen.cpu.mem_read(ee+channel,2))[0] == expected
    menu = layout(build, ["MENU_R_DCS", "MENU_STEP", "CAT_ALL"])
    screen.set_byte("gMenuCategory", menu[2])
    screen.set_byte("gMenuLevel", 1)
    screen.call("UI_MENU_BuildView")
    screen.set_byte("gMenuCursor", 0)
    assert screen.call("UI_MENU_GetCurrentMenuId") == menu[1]
    screen.set_byte("gMenuCursor", 1)
    assert screen.call("UI_MENU_GetCurrentMenuId") == menu[0]
    screen.call("MENU_ShowCurrentSetting")
    screen.call("UI_DisplayMenu")
    frame = screen.frame()
    assert any(pixel(frame,x,y) for x in range(48) for y in range(8,20))
    assert any(pixel(frame,x,y) for x in range(48) for y in range(22,34))
    assert not any(pixel(frame,x,y) for x in range(48) for y in (20,21))
    png(out / "olafi-menu.png", frame)

    mode, image = layout(build, ["offsetof(__typeof__(gEeprom),POWER_ON_DISPLAY_MODE)",
                                 "POWER_ON_DISPLAY_MODE_LOGO"])
    screen.cpu.mem_write(ee + mode, bytes([image]))
    bitmap = bytes([0x15, 0x80, 0x00, 0x7e]) * 256
    screen.nor[0x11000:0x11408] = struct.pack("<4sI", b"OLG1", zlib.crc32(bitmap)) + bitmap
    screen.call("UI_DisplayWelcome")
    assert screen.frame() == bitmap
    screen.nor[0x11408:0x11410] = struct.pack("<4sI", b"OFT2", zlib.crc32(bitmap))
    screen.call("UI_DisplayWelcome")
    assert screen.frame() == bitmap
    screen.nor[0x1140c] ^= 1   # trailer left over from a different upload
    screen.call("UI_DisplayWelcome")
    assert screen.frame() == bitmap
    screen.nor[0x11004] ^= 1
    screen.call("UI_DisplayWelcome")
    assert screen.frame() != bitmap
    # Work through the channel editor, confirm the save and reread the GB name.
    rename = OlafiDisplay(build)
    rename.nor[RESOURCE:RESOURCE+len(pack)] = pack
    rename.call("ZH_RefreshLanguage")
    rename.call("RADIO_SelectVfos")
    rename.nor[:16] = struct.pack("<I",43880000) + bytes(12)
    rename.nor[0x8000:0x8002] = bytes(2)
    menu, category = layout(build, ["MENU_MEM_NAME", "CAT_CHANNELS"])
    rename.set_byte("gMenuLevel",1)
    rename.set_byte("gMenuCategory",category)
    rename.call("UI_MENU_BuildView")
    for i in range(rename.byte("gMenuListCount")):
        rename.set_byte("gMenuCursor",i)
        if rename.call("UI_MENU_GetCurrentMenuId") == menu: break
    else: raise AssertionError("Channel rename absent")
    def press(key, held=False):
        rename.call("MENU_ProcessKeys",key,1,0)
        if held: rename.call("MENU_ProcessKeys",key,1,1)
        rename.call("MENU_ProcessKeys",key,0,int(held))
    for key in (10,10,9,4,6,6,4): press(key)
    def check_candidate(char, picture):
        rename.call("UI_DisplayMenu")
        frame = rename.frame()
        for x in range(11):
            for y in range(12):
                assert pixel(frame, 8+x, 42+y) == glyph_pixel(raw, char, x, y)
        png(out / picture, frame)
    check_candidate("胸", "olafi-ime-xiong.png")
    press(10); press(right)
    check_candidate("中", "olafi-ime-zhong.png")
    for key in (1,4,8,6,10,right,2): press(key)
    assert bytes(rename.cpu.mem_read(rename.sym["edit"],4)) == "中国".encode("gb2312")
    press(10,True); press(10)
    assert rename.byte("gFlagAcceptSetting")
    rename.call("MENU_AcceptSetting")
    rename.call("SETTINGS_FetchChannelName", SCRATCH, 0)
    assert bytes(rename.cpu.mem_read(SCRATCH,5)) == "中国".encode("gb2312")+b"\0"
    print("LCD font, all live prefixes, reading selection, candidate paging, channel rename via keypad/save/readback, dual VFO, menu and logo CRC passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--frames", type=Path, required=True)
    args = parser.parse_args()
    check(args.build, args.frames)
