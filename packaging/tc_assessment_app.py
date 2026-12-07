"""Entry point for the packaged TC-Assessment.exe (see packaging/build_exe.ps1)."""

import sys
import traceback

from tc_assessment.dashboard.server import main

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # A double-clicked console window would otherwise vanish before the error can be read.
        traceback.print_exc()
        input("\nTC Assessment could not start. Press Enter to close this window.")
        sys.exit(1)
