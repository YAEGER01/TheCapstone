import argparse
import ctypes
import sys
from datetime import datetime, time, timedelta
import subprocess


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def elevate():
    params = " ".join(f'"{a}"' for a in sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{__file__}" {params}', None, 1)
    sys.exit(0)


def parse_t(s):
    return datetime.strptime(s, "%H:%M").time()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--service-name", default="CAUFASystem")
    ap.add_argument("--start-time", default="22:00")
    ap.add_argument("--end-time", default="06:00")
    args = ap.parse_args()

    if not is_admin():
        elevate()

    start = datetime.combine(datetime.today(), parse_t(args.start_time))
    end = datetime.combine(datetime.today(), parse_t(args.end_time))
    if end <= start:
        end += timedelta(days=1)
    now = datetime.now()

    if now < start or now > end:
        print(f"Outside service stop window ({args.start_time}-{args.end_time}). Current: {now}. Exiting.")
        return 0

    try:
        subprocess.check_output(["sc", "query", args.service_name], stderr=subprocess.STDOUT, text=True)
    except subprocess.CalledProcessError:
        print(f"Service '{args.service_name}' not found.")
        return 1

    out = subprocess.check_output(["sc", "query", args.service_name], stderr=subprocess.STDOUT, text=True)
    if "STOPPED" in out:
        print(f"Service '{args.service_name}' is already stopped.")
        return 0

    subprocess.run(["sc", "stop", args.service_name], check=True)
    print(f"Service '{args.service_name}' stopped at {now}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
