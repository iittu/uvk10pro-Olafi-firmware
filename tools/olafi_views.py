"""Precompute the Olafi menu views using the host's actual feature set."""
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

output = Path(sys.argv[1])
commands = json.loads((output.parent / "compile_commands.json").read_text())
entry = next(e for e in commands if e["file"].endswith("/App/ui/menu.c"))
args = shlex.split(entry["command"])
source = subprocess.check_output(
    args[:args.index("-o")] + ["-DOLAFI_GENERATE_VIEWS", "-E", "-P", entry["file"]],
    cwd=entry["directory"], text=True)


def items(name):
    body = re.search(r"const uint8_t " + name + r"\[\]\s*=\s*\{([^}]*)\}", source)[1]
    return re.findall(r"\bMENU_\w+", body)


slots = items("MenuListId")
assert len(slots) == len(set(slots))
hidden = items("CatService")
assert slots[slots.index("MENU_F_LOCK"):] == hidden
visible = [m for m in slots if m not in hidden]
preferred = [m for m in items("olafi_menu") if m in visible]
all_items = preferred + [m for m in visible if m not in preferred] + hidden
assert len(set(all_items)) == len(all_items) == len(slots)

groups = re.findall(r"\[(CAT_\w+)\]\s*=\s*(Cat\w+),", source)
groups.append(("CAT_ALL", None))
lines = ["/* Generated from the same menu definitions as the installed NOR labels. */",
         f"_Static_assert(CAT_COUNT == {len(groups)}, \"missing category\");",
         f"_Static_assert(ARRAY_SIZE(MenuListId) == {len(slots)+1}, \"bad slots\");",
         f"enum {{ SERVICE_COUNT = {len(hidden)} }};"]
starts = [0]
contents = []
for n, (category, name) in enumerate(groups):
    lines.append(f'_Static_assert({category} == {n}, "category order");')
    group = [m for m in items(name) if m in slots] if name else all_items
    assert len(set(group)) == len(group)
    if category not in ("CAT_SERVICE", "CAT_ALL"):
        assert not set(group).intersection(hidden)
    contents.extend(slots.index(m) for m in group)
    starts.append(len(contents))
assert len(contents) < 256
for name, values in (("viewStart", starts), ("viewSlots", contents)):
    lines.append(f"static const uint8_t {name}[] = {{" + ", ".join(map(str, values)) + "};")
output.write_text("\n".join(lines) + "\n")
