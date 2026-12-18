# CAUFASYSTEM backup scheduler on/off switch
# On = 1 -> backups ON  (midnight DB backup + weekly media/config run)
# On = 0 -> backups OFF (scheduler disabled, no nightly backup)
On = 0

import sys
from pathlib import Path

ENV_NAME = "DISABLE_BACKGROUND_SCHEDULER"
env_path = Path(__file__).resolve().parent / ".env"

if len(sys.argv) > 1:
    try:
        On = int(sys.argv[1])
    except ValueError:
        print(f"Invalid On value: {sys.argv[1]} (use 1 or 0)")
        raise SystemExit(1)

if On not in (0, 1):
    print(f"On must be 1 (enable) or 0 (disable), got {On}")
    raise SystemExit(1)

# True = disable the scheduler. On=0 (off) -> True ; On=1 (on) -> False
value = "True" if On == 0 else "False"

lines = []
if env_path.exists():
    lines = env_path.read_text(encoding="utf-8").splitlines()

kept = [ln for ln in lines if not ln.strip().startswith(ENV_NAME + "=")]
kept.append(f"{ENV_NAME}={value}")
env_path.write_text("\n".join(kept) + "\n", encoding="utf-8")

state = "OFF (disabled)" if On == 0 else "ON (enabled)"
print(f"Backup scheduler: {state}")
print(f"Wrote {ENV_NAME}={value} to {env_path}")
print("Restart the Django server (runserver) for the change to take effect.")
