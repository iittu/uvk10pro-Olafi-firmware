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
    ("INSERT", "MENU 插入短语", "MENU insert"),
    ("EMPTY", "输入传呼内容", "Enter message"),
    ("CHECK", "再按 PTT 发送", "PTT to confirm"),
    ("DENIED", "发射受限", "TX blocked"),
    ("GUARD", "保护频段禁发", "Band blocked"),
    ("PERMIT", "有授权按MENU", "Licensed? MENU"),
    ("ONCE", "按PTT单发", "Once: press PTT"),
    ("UPDATE", "请更新固件", "Update radio"),
    ("TIMEOUT", "发射超时", "TX timeout"),
    ("SENT", "已发射", "Transmitted"),
    ("SENDING", "发射中", "Sending..."),
    ("FULL", "内容已满", "Message full"),
    ("HELP", "M号码 #删 PTT预览", "M ID # DEL PTT VIEW"),
    ("M0", "数字", "NUM"),
    ("M1", "英文", "ABC"),
    ("M2", "中文", "CN"),
    ("M3", "响铃", "BELL"),
]
rx = [
    ("IDLE", "  POCSAG     512 / 1200", "  POCSAG     512 / 1200"),
    ("FONT", "CN - install font", "CN - install font"),
    ("WAIT", "等待传呼", "On call"),
    ("SETUP", "M号码   *铃声", "M ID   * ALERT"),
    ("SILENT", "静音", "Mute"),
    ("SOUND", "响铃", "Ring"),
    ("NEW", "新传呼", "NEW"),
    ("READ", "已读", "READ"),
    ("NAV", "<>翻阅 M已读 *铃声", "<> READ M OK * BELL"),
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
    for s in phrases[: len(phrases) if sys.argv[1] == "PagerTX" else 8]:
        v = s.encode("gb2312")
        assert len(v) < 12
        data += v.ljust(12, b"\0")
Path("pager_assets.bin").write_bytes(data)
