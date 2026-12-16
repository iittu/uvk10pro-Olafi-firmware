"""Optional 15 second PB1-to-USB replay. Input is mono 8 kHz s16le PCM."""
from pathlib import Path
import sys,struct
from unicorn.arm_const import UC_ARM_REG_LR,UC_ARM_REG_PC,UC_ARM_REG_SP
from olafi_geo import setup,sample_battery,REGS,RETURN

build=Path(sys.argv[1])
buf=Path(sys.argv[2]).read_bytes()
pcm=struct.unpack('<%dh'%(len(buf)//2),buf)
peak=max(1,max(abs(n) for n in pcm))
class ADC:
    # Continuous audio is indexed by the hardware clock, not by the number
    # of software reads. Time keeps passing during the USB interrupt.
    def popleft(self):
        idx=clock//6000-1
        return 2048+int(pcm[idx]/peak*1900) if 0<=idx<len(pcm) else 2048
audio=ADC()
r,c,word,stub,dest=setup(build,('ft8link',),audio)
sample_battery(r)
clock=0
packets=[]
def ticks():
    global clock
    clock+=2000
    return clock&0xffffffff
def send(port,buf,n,_):
    global clock
    assert n==648 and port==0
    packets.append(bytes(c.mem_read(buf,n)))
    clock+=48000   # simulate a 1 ms USB service after each 40 ms burst
    c.reg_write(REGS[0],1)
key=iter([19,10]+[19]*375+[13])
stub('key',lambda:next(key))
stub('app_serial_ctl',lambda:3)
stub('app_cycles_48mhz',ticks)
r.hook('app_serial_write',send)
c.reg_write(REGS[0],0)
c.reg_write(UC_ARM_REG_SP,0x20004000-768)
c.reg_write(UC_ARM_REG_LR,RETURN|1)
c.emu_start(r.sym['APP_LaunchOverlay']|1,RETURN,count=50000000)
assert c.reg_read(UC_ARM_REG_PC)==RETURN and len(packets)==375
(build/'capture.of81').write_bytes(b''.join(packets))
print('ARM FT8 Link: 375 USB blocks, simulated 1 ms USB latency')
