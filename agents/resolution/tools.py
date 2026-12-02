from common.tools import TOOLS

ALLOWLIST = frozenset(name for name, tool in TOOLS.items() if tool[0] == "resolution")
