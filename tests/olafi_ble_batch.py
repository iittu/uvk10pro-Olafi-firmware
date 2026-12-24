"""Exercise UV CPS fixed-size channel writes all the way to USART3 output."""
import struct
import sys
from pathlib import Path
from k10_panel_elf import Radio, REGS


class Link(Radio):
    def hook(self, symbol, handler):
        if symbol != 'K10_BLE_SendFrame':
            super().hook(symbol, handler)

    def __init__(self, elf):
        super().__init__(elf)
        self.nor.extend(b"\xff" * (0x200000-len(self.nor)))
        self.cpu.mem_map(0x40000000, 0x30000)
        self.cpu.mem_map(0x50000000, 0x3000)
        self.cpu.mem_map(0x48000000, 0x3000)
        self.cpu.mem_write(0x50000410,b"\xff"*4)
        for name in ('gOn', 'gSetting_k10_ble'):
            self.cpu.mem_write(self.sym[name], b'\1')
        self.output = bytearray()
        self.hook('K10_BLE_Send', lambda a,n,*_: self.output.extend(self.cpu.mem_read(a,n)))
        self.pos = self.clock = 0
        self.interruptions = []
        # Trace the blocking receiver's entry point without simulating RF.
        # Preserve the order in APP_TimeSlice10ms, including the TX queue.
        self.hook('watch_packet',lambda *_: self.interruptions.append(
            (self.clock, self.byte('gPendLen') != 0)))
        self.hook('beacon_due',lambda *_: self.cpu.reg_write(REGS[0],0))
        self.call('RADIO_SelectVfos')
        vfo=struct.unpack('<I',self.cpu.mem_read(self.sym['gRxVfo'],4))[0]
        self.call('RADIO_InitInfo',vfo,1000,43880000)
        self.cpu.mem_write(self.sym['aprs_log'],struct.pack('<I',43880000))
        self.cpu.mem_write(self.sym['g_SquelchLost'],b'\x01')

    def tick(self):
        self.clock += 1
        self.call('SysTick_Handler')
        self.call('K10_APRS_Service')
        self.call('K10_BLE_Service10ms')
        if self.call('UART_IsCommandAvailable', 2):
            self.call('UART_HandleCommand', 2)

    def send(self, data):
        for byte in data:
            self.cpu.mem_write(self.sym['BLE_DMA_Buffer']+self.pos,bytes([byte]))
            self.pos=(self.pos+1)%256
        self.cpu.mem_write(0x40020070,struct.pack('<I',256-self.pos))
        self.tick()

    def exchange(self, frame, split=0):
        self.output.clear()
        if split:
            self.send(frame[:split])
        self.send(frame[split:])
        for _ in range(12):
            if self.output:
                break
            self.tick()
        return bytes(self.output)


def encode(cmd, data):
    raw=struct.pack('<HH',cmd,len(data))+data
    crc=65535
    for value in raw:
        crc ^= value
        for _ in range(8):
            crc=(crc>>1)^(0x8408 if crc&1 else 0)
    return b'\xab\xcd'+struct.pack('<H',len(raw))+raw+struct.pack('<H',crc^65535)+b'\xdc\xba'


def check(elf):
    r=Link(elf)
    r.hook("PY25Q16_ReadBufferPhysical", r.read)
    token=0x12345678
    hello=encode(0x02bc,struct.pack('<II',token,0)+bytes(16))
    assert r.exchange(hello)[4:8] == struct.pack('<HH',0x2bd,52), r.output.hex()
    # At least 30 ms from the last observed RX byte, not the previous tick.
    assert r.clock >= 4
    r.cpu.mem_write(r.sym['gCurrentFunction'],b'\x04')  # FM squelch open
    def request(addr, data):
        return encode(0x2c5,struct.pack('<IHHI',addr,len(data),1,token)+data.ljust(128,b'\0'))
    def write(addr,data,split):
        got=r.exchange(request(addr,data),split)
        assert got == encode(0x2c6,struct.pack('<I',addr)), (addr,got.hex())
    def read(addr,n):
        got=r.exchange(encode(0x2c3,struct.pack('<IHHI',addr,n,0,token)))
        assert len(got)==20+n and got==encode(0x2c4,struct.pack('<IHH',addr,n,0)+got[16:-4])
        return got[16:-4]
    records=[]
    for i in range(100):
        data=bytearray(64)
        struct.pack_into('<I',data,0,43800000+i*1250)
        data[23]=4
        label = ("中继" if i==0 else "TEST0").encode("gb2312")
        data[24:24+len(label)]=label
        write(i*64,data,1+(i*19)%151)
        data[14]=9  # 12.5 kHz mirror for K8 readers
        records.append(data)
    print('100 ACKs, elapsed ticks',r.clock,'serial hold',r.byte('gSerialConfigCountDown_500ms'))
    attrs=b'\x05'*100+b'\xff'*924
    for offset in range(0,1024,128):
        addr=0x11000+offset
        page=attrs[offset:offset+128]
        write(addr,page,20)
        write(addr,page,0)
        assert read(addr,128)==page
    # Reproduce a list shorter than a page. Empty-page verification must
    # not touch the name or data area. Active slots remain authoritative.
    before=bytes(r.nor)
    for pad in (0x07,0x0f,0x00):
        write(0x11000,attrs[:100]+bytes([pad])*28,20)
        write(0x11080,bytes([pad])*128,1)
    assert read(0x11000,128)==attrs[:128]
    assert bytes(r.nor)==before
    assert not r.exchange(request(0x11000,bytes(128)))
    assert not r.exchange(request(0x11080,b'\x00'))
    assert not r.exchange(request(0x11080,b'\x05'*128))
    assert r.byte('gCpsResult') == ord('!')
    write(0x11380,attrs[896:],64)
    assert r.byte('gCpsResult') == ord('+')
    assert struct.unpack('<I', r.cpu.mem_read(r.sym['gCpsAddress'],4))[0] == 0x11380
    # A stale attribute page alone must not erase even one valid record.
    stale=bytearray(attrs[:128])
    stale[13]=0xff
    assert not r.exchange(request(0x11000,stale))
    assert r.byte('gCpsResult')==ord('D')
    assert struct.unpack('<I',r.cpu.mem_read(r.sym['gCpsAddress'],4))[0]==0x1100d
    assert bytes(r.nor)==before and read(13*64,64)==records[13]
    # A20481 ! is 0x11000 + 20480 = 0x16000, outside attributes.
    # The first stock scan-list page must roundtrip with *zero* NOR writes.
    scan = bytes(range(128))
    r.nor[0x16000:0x16080] = scan
    before = bytes(r.nor)
    writes = len(r.writes)
    assert read(0x16000,128)==scan
    write(0x16000,scan,20)
    write(0x16000,scan,0)
    write(0x19f80,b'\xff'*128,1)
    for addr, data in ((0x16000,scan[:-1]+b'\xff'), (0x15fff,b'\xff'),
                       (0x19fff,b'\xff'*2), (0x1a000,b'\xff'*128)):
        assert not r.exchange(request(addr,data))
        if addr==0x16000:
            assert r.byte('gCpsResult')==ord('S')
            assert struct.unpack('<I',r.cpu.mem_read(r.sym['gCpsAddress'],4))[0]==0x1607f
        else:
            assert r.byte('gCpsResult')==ord('!')
    assert bytes(r.nor) == before and len(r.writes)==writes
    for i,data in enumerate(records):
        assert read(i*64,64)==data
    print('Background entries during transfer / with a reply queued:',
          len(r.interruptions), sum(queued for _,queued in r.interruptions))
    assert not r.interruptions
    for _ in range(16):
        r.tick()
    assert r.interruptions, 'Background reception did not resume'
    # UV CPS shape, 0x0e=3 and 0x17=4. A retry must not revert to 12.5.
    for k8,native in enumerate([0,1,2,6,14,3,4,15,16,5],3):
        record=bytearray(records[0])
        record[14]=k8
        write(0,record,20)
        nwrites=len(r.writes)
        write(0,record,1)
        assert len(r.writes)==nwrites
        record[23]=native
        assert r.nor[14]==native and read(0,64)==record
    # Legacy editor changes +0x17 and preserves the previous K8 mirror.
    record[23]=0
    legacy=encode(0x2c5,struct.pack('<IHHI',0,64,0,token)+record)
    assert r.exchange(legacy)==encode(0x2c6,bytes(4))
    record[14]=3
    assert r.nor[14]==0 and read(0,64)==record
    for name,expected in (("总队885中继","总队885中"), ("中文三四五","中文三四五"),
                          ("123456789A","123456789A")):
        record[24:40]=name.encode('gb2312').ljust(16,b'\0')
        write(0,record,20)
        assert read(0,64)[24:40]==expected.encode('gb2312').ljust(16,b'\0')
    record[24:40]="总队885中继".encode("gb2312")[:10].ljust(16,b'\0')
    write(0,record,20)
    assert read(0,64)[24:40]=="总队885中".encode('gb2312').ljust(16,b'\0')
    print("Step, retries, legacy writer, GB2312 boundaries and protected table diagnostics passed")
    # The earlier read cancelled this same channel. Ordinary writes should
    # still work, but a fresh prompt must wait until its refusal expires.
    assert not r.exchange(request(0x11000, stale))
    assert not r.byte('gCpsDelete') and r.byte('gCpsResult') == ord('X')
    for _ in range(3000):
        r.tick()
    # Disconnect and reconnect cannot reuse the old programming handshake.
    before=bytes(r.nor)
    assert not r.exchange(request(0x11000, stale)) and r.byte('gCpsDelete') == 14
    r.send(encode(0x0323,b'\0'))
    assert not r.byte('gCpsDelete') and r.byte('gCpsResult') == ord('X')
    r.interruptions.clear()
    assert not r.exchange(request(0,bytes(64)))
    assert r.interruptions, 'A disconnected peer must not keep APRS paused'
    assert bytes(r.nor)==before
    assert r.exchange(hello)[4:8]==struct.pack('<HH',0x2bd,52)
    assert not r.exchange(request(0x11000, stale), 33)
    assert not r.byte('gCpsDelete') and r.byte('gCpsResult') == ord('X')
    assert bytes(r.nor)==before
    for _ in range(1500):
        r.tick()
    assert not r.exchange(request(0x11000, stale), 64)
    assert not r.byte('gCpsDelete') and r.byte('gCpsResult') == ord('X')
    assert bytes(r.nor)==before
    for _ in range(3000):
        r.tick()
    # A mismatched table still must not receive a success reply.
    assert not r.exchange(request(0x11000,b'\x02'+attrs[1:128]))
    assert not r.exchange(request(0x20000,bytes(64)))
    assert bytes(r.nor)==before
    # Exercise real delayed 02C6 framing through the BLE queue, not just
    # the direct command handler. The receipt must echo the page base.
    r.hook("ST7565_BlitFullScreen", lambda *_: None)
    r.cpu.mem_write(r.sym["gK10English"], b"\1")
    assert not r.exchange(request(0x11000, stale), 33)
    r.call("UI_DisplayMain")
    assert not r.exchange(request(0x11000, stale), 60)
    r.call("ProcessKey", 10, 1, 0)
    assert not r.output and bytes(r.nor) == before
    r.call("ProcessKey", 10, 0, 0)
    for _ in range(12):
        r.tick()
    assert r.output == encode(0x2c6, struct.pack("<I",0x11000)), r.output.hex()
    count = len(r.writes)
    write(0x11000, stale, 31)
    assert len(r.writes) == count and read(13*64,64) == bytes([255])*64
    assert read(0x11000,128) == bytes(stale)
    assert all(a+n<=0x8800 for a,n in r.writes)
    print('All 8 attribute pages, repeats and 100 channel readbacks passed')


if __name__=='__main__':
    check(Path(sys.argv[1]))
