"""Paired, equal-offset GB2312 / ASCII string banks in the app asset sector."""

import sys
from pathlib import Path

common = [
    ("RECALL", "< > RECENT     EXIT CANCEL", "< > RECENT     EXIT CANCEL"),
    ("SET_RIC", "设置传呼号", "Set pager ID"),
    ("EDIT_RIC", "0-9输入 #删 M存", "0-9 ID  # DEL  M OK"),
    ("INVALID", "号码无效", "Bad pager ID"),
    ("BEEP", "只响铃", "Tone only"),
]
tx = [
    ("INSERT", "M插入短语", "M insert"),
    ("EMPTY", "输入传呼内容", "Enter message"),
    ("CHECK", "再按 PTT 发送", "PTT again"),
    ("DENIED", "发射受限", "TX blocked"),
    ("GUARD", "保护频段禁发", "Band blocked"),
    ("PERMIT", "有授权按MENU", "Licensed? MENU"),
    ("ONCE", "按PTT单发", "PTT once"),
    ("UPDATE", "请更新固件", "Update radio"),
    ("TIMEOUT", "发射超时", "TX timeout"),
    ("SENT", "已发射", "Transmitted"),
    ("SENDING", "发射中", "Sending..."),
    ("FULL", "内容已满", "Message full"),
    ("HELP", "M号码 #删 PTT预览", "M ID #DEL PTT VIEW"),
    ("M0", "数字", "NUM"),
    ("M1", "英文", "ABC"),
    ("M2", "BP机", "BP"),
    ("K5", "K5", "K5"),
    ("PAIR", "配对", "PAIR"),
    ("M3", "响铃", "BELL"),
]
rx = [
    ("TITLE", "BB  RX", "BB  RX"),
    ("FAST", "1200", "1200"),
    ("SLOW", "512", "512"),
    ("FIRST", "1/2", "1/2"),
    ("SECOND", "2/2", "2/2"),
    ("IDLE", "  POCSAG     512 / 1200", "  POCSAG     512 / 1200"),
    ("FONT", "CN - install font", "CN - install font"),
    ("WAIT", "等待传呼", "On call"),
    ("SETUP", "M号码   *铃声", "M ID   * ALERT"),
    ("SILENT", "静音", "Mute"),
    ("SOUND", "响铃", "Ring"),
    ("NEW", "新传呼", "NEW"),
    ("READ", "已读", "READ"),
    ("NAV", "1中英 <>翻阅 M已读", "1 CN/ABC <> M READ"),
    ("CLEAR", "清空全部传呼?", "Clear all?"),
    ("YES", "M清空  EXIT取消", "M YES   EXIT NO"),
    ("LOST", "内容损坏", "Damaged"),
]
# The first eight are the short messages available on the reference transmitter.
phrases = [
    "请回电",
    "收到",
    "速回",
    "开会",
    "急诊",
    "晚点回",
    "已出发",
    "到家了",
    "原地等待",
    "报个平安",
    "到达集合点",
    "保持联系",
]
zh, en = bytearray(), bytearray()
with Path("pager_assets.h").open("w") as h:
    for key, a, b in common + (tx if sys.argv[1] == "PagerTX" else rx):
        print(f"#define T_{key} {len(zh)}", file=h)
        a, b = a.encode("gb2312"), b.encode("ascii")
        width = max(len(a), len(b)) + 1
        zh += a.ljust(width, b"\0")
        en += b.ljust(width, b"\0")
    print(f"#define BANK {len(zh)}", file=h)
    print(f"#define PHRASES {len(phrases)}", file=h)
    print("#define STRIDE 12", file=h)
    data = zh + en
    if sys.argv[1] == "PagerRX":
        # One bit per pair of septets. Only guess unmarked Chinese when
        # every pair belongs to a common paging vocabulary.
        vocabulary = (
            "你好您好我们大家早晚上下午安再见谢谢不客气祝平快乐新年节日周末幸福健康顺利"
            "世界中华人民共和国北京上海广州深圳天津山东西南北门口路边车站机场地铁停车场"
            "通联信号很好差强弱声音清楚正常收到传呼机手台对讲无线电测试中文汉字消息短发"
            "内容码可以吗明白知道了在这里那里什么时候到哪里有没问题方便请回答回复注意安全"
            "一二三四五六七八九十百千零个点分秒前后左右大小队友等马上来去出回家吃饭下班"
            "开会工作集合联系紧急求助支援医院需要帮助定位坐标频率确认稍后稍等成功感谢哈哈"
            "爱你啊的这是和我他她它们正在用能行已现在今天明天昨天时间天气雨风雪公园入口"
        ) + "".join(phrases)
        mask = bytearray(2048)
        for ch in vocabulary:
            hi, lo = ch.encode("gb2312")
            index = ((hi & 127) << 7) | (lo & 127)
            mask[index >> 3] |= 1 << (index & 7)
        data += mask
    else:
        for s in phrases:
            v = s.encode("gb2312")
            assert len(v) < 12
            data += v.ljust(12, b"\0")
Path("pager_assets.bin").write_bytes(data)
