#!/usr/bin/env python3
"""Guard the MAP R3 Enrollee-to-Controller DPP role transition."""
from pathlib import Path
import re
import sys


def require(condition, message):
    if not condition:
        raise SystemExit("FAIL: " + message)


if len(sys.argv) != 2:
    raise SystemExit("usage: test-dpp-controller-role-contract.py <easymesh-build-dir>")

source = Path(sys.argv[1]) / "wappd/map/map_1905.c"
require(source.is_file(), f"required WAPP MAP source is missing: {source}")
text = source.read_text(encoding="utf-8")
start = text.find("case WAPP_UPDATE_MAP_DEVICE_ROLE:")
end = text.find("case WAPP_USER_SET_AVOID_SCAN_CAC:", start)
require(start >= 0 and end > start, "MAP device-role event handler is missing or incomplete")
handler = text[start:end]

# Match the complete semantic guard while allowing the vendor source's
# existing line wrapping and indentation.
controller_guard = re.search(
    r"if\s*\(\s*wapp->dpp\s*&&\s*\(\s*"
    r"wapp->map->my_map_dev_role\s*==\s*DEVICE_ROLE_CONTROLLER\s*&&\s*"
    r"wapp->dpp->dpp_allowed_roles\s*==\s*DPP_CAPAB_ENROLLEE\s*\)\s*\)",
    handler,
)
require(controller_guard is not None,
        "Enrollee-to-Controller transition guard changed unexpectedly")

chirp = handler.find("if(wapp->dpp->chirp_ongoing)")
onboard = handler.find("if(wapp->dpp->dpp_onboard_ongoing)")
# The comment is a semantic marker, but its indentation must not be ABI-like:
# vendor formatting changes must not turn a correct state transition into a
# false-negative build failure.
reset = re.search(
    r"/\*\s*A Controller role change must not depend on an active\s*"
    r"\*\s*Enrollee chirp or onboarding session\.\s*\*/\s*"
    r"wapp->dpp->dpp_allowed_roles\s*=\s*0\s*;",
    handler,
)
next_stage = handler.find(
    "if(wapp->dpp && (wapp->dpp->dpp_allowed_roles == 0))")
require(chirp > controller_guard.start() and onboard > chirp and
        reset is not None and reset.start() > onboard and
        next_stage > reset.start(),
        "Controller transition must clear Enrollee role after optional chirp/onboarding cleanup")
require(handler.count("wapp->dpp->dpp_allowed_roles = 0;") == 3,
        "existing conditional cleanup and unconditional role reset must all remain present")
require("wapp_dpp_presence_announce_stop(wapp);" in handler and
        "wapp_dpp_cancel_timeouts(wapp,auth);" in handler and
        "dpp_auth_deinit(auth);" in handler,
        "active Enrollee chirp/authentication cleanup was removed")
require('dpp_save_config(wapp, "allowed_role", "2", NULL);' in handler and
        "wapp_dpp_config_init(wapp);" in handler,
        "Controller role transition no longer persists Configurator role and reinitializes DPP")

print("PASS: MAP R3 Enrollee-to-Controller DPP role transition contract")
