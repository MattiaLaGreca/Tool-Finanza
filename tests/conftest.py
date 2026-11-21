import sys
from pathlib import Path

# Ensure CecioClaw root is in sys.path for test execution
cecioclaw_root = Path(__file__).resolve().parent.parent.parent.parent
if str(cecioclaw_root) not in sys.path:
    sys.path.insert(0, str(cecioclaw_root))
