#!/usr/bin/env python3
"""
checkport - Port management tool for checking and killing processes on specific ports
Automatically re-executes under sudo for privileged operations.
"""

import argparse
import os
import re
import signal
import subprocess
import sys

# ANSI color codes
class Colors:
    RESET = "\033[0m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"

USE_COLOR = True
VERBOSE = False

def c(color, text):
    if not USE_COLOR:
        return text
    return f"{color}{text}{Colors.RESET}"

def is_root():
    return os.geteuid() == 0

def run(cmd):
    """Run a shell command and return (stdout, returncode)."""
    if VERBOSE:
        print(c(Colors.CYAN, f"[*] Running: {cmd}"))
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=15
        )
        if VERBOSE and result.stderr.strip():
            print(c(Colors.YELLOW, f"[!] stderr: {result.stderr.strip()}"))
        return result.stdout, result.returncode
    except Exception as e:
        if VERBOSE:
            print(c(Colors.RED, f"[!] Command failed: {e}"))
        return "", 1

def get_listening_ports():
    """
    Parse listening TCP ports.
    Assumes we're running as root (re-exec ensures this for privileged cmds).
    Returns list of dicts: {port, pid, user, command}
    """
    entries = []

    out, _ = run("ss -tulnp 2>/dev/null")
    if out.strip():
        for line in out.splitlines():
            m = re.search(r"LISTEN\s+\d+\s+\d+\s+\S+:(\d+)\s+\S+\s+(.*)", line)
            if not m:
                continue
            port = int(m.group(1))
            rest = m.group(2)
            pid = None
            user = None
            command = None
            pm = re.search(r'pid=(\d+)', rest)
            if pm:
                pid = pm.group(1)
            cm = re.search(r'\(\("([^"]+)"', rest)
            if cm:
                command = cm.group(1)
            if pid:
                user = get_user_for_pid(pid)
            entries.append({
                "port": port,
                "pid": pid,
                "user": user,
                "command": command,
            })
    else:
        out, _ = run("netstat -tulnp 2>/dev/null")
        for line in out.splitlines():
            if "LISTEN" not in line:
                continue
            parts = line.split()
            if len(parts) < 7:
                continue
            local = parts[3]
            port = int(local.rsplit(":", 1)[-1])
            pid_part = parts[6]
            pid = None
            command = None
            if "/" in pid_part:
                pid, command = pid_part.split("/", 1)
                if pid == "-":
                    pid = None
            user = get_user_for_pid(pid) if pid else None
            entries.append({
                "port": port,
                "pid": pid,
                "user": user,
                "command": command,
            })
    return entries

def get_user_for_pid(pid):
    out, _ = run(f"ps -o user= -p {pid} 2>/dev/null")
    out = out.strip()
    return out if out else None

def get_process_on_port(port):
    entries = get_listening_ports()
    for e in entries:
        if e["port"] == port:
            return e
    return None

def cmd_check(port, verbose=False):
    print(c(Colors.BLUE, f"[*] Checking port {port}..."))
    entry = get_process_on_port(port)
    if entry:
        print(c(Colors.GREEN, f"[+] Port {port} is open"))
        print(f"    PID:     {entry['pid'] or 'N/A'}")
        print(f"    User:    {entry['user'] or 'N/A'}")
        print(f"    Command: {entry['command'] or 'N/A'}")
        if verbose:
            out, _ = run(f"ss -tulnp 2>/dev/null | grep ':{port} '")
            if out.strip():
                print(c(Colors.CYAN, "[*] Raw ss output:"))
                print(out.rstrip())
    else:
        print(c(Colors.YELLOW, f"[!] Port {port} is not open"))

def kill_process(pid, force=False):
    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.kill(int(pid), sig)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        print(c(Colors.RED, f"[!] Permission denied killing PID {pid}"))
        return False
    except Exception as e:
        print(c(Colors.RED, f"[!] Error killing PID {pid}: {e}"))
        return False

def cmd_kill(port, force=False, verbose=False):
    print(c(Colors.BLUE, f"[*] Killing process on port {port}..."))
    entry = get_process_on_port(port)
    if not entry:
        print(c(Colors.YELLOW, f"[✓] No process found on port {port}"))
        return
    pid = entry["pid"]
    if not pid or pid == "N/A":
        print(c(Colors.YELLOW, f"[✓] No process found on port {port}"))
        return
    if verbose:
        print(f"[*] Target: PID={pid} USER={entry['user']} CMD={entry['command']}")
    if kill_process(pid, force=force):
        mode = "SIGKILL" if force else "SIGTERM"
        print(c(Colors.GREEN, f"[✓] Killed process {pid} on port {port} ({mode})"))
    else:
        print(c(Colors.RED, f"[!] Failed to kill process {pid} on port {port}"))

def cmd_list():
    print()
    print(c(Colors.BLUE, "[🔄] Listing all listening ports..."))
    print("=" * 60)
    entries = get_listening_ports()
    print(c(Colors.GREEN, f"[+] Found {len(entries)} listening ports:"))
    print("=" * 60)
    print(c(Colors.BOLD, f"{'PORT':<9}{'PID':<9}{'USER':<13}{'COMMAND':<10}"))
    print("=" * 60)
    for e in entries:
        print(f"{e['port']:<9}{(e['pid'] or 'N/A'):<9}{(e['user'] or 'N/A'):<13}{(e['command'] or 'N/A'):<10}")
    print("=" * 60)
    print()

def parse_range(spec):
    if "-" in spec:
        a, b = spec.split("-", 1)
        return int(a), int(b)
    p = int(spec)
    return p, p

def cmd_scan(spec):
    try:
        start, end = parse_range(spec)
    except ValueError:
        print(c(Colors.RED, f"[!] Invalid range: {spec}"))
        sys.exit(1)
    print(c(Colors.BLUE, f"[*] Scanning ports {start}-{end}..."))
    entries = get_listening_ports()
    port_map = {}
    for e in entries:
        port_map.setdefault(e["port"], e)
    open_ports = sorted(p for p in port_map if start <= p <= end)
    for p in open_ports:
        print(c(Colors.GREEN, f"[+] Port {p} is open"))
    print()
    print(c(Colors.GREEN, f"[+] Found {len(open_ports)} open ports: {open_ports}"))

def print_help():
    print("""usage: checkport [OPTIONS]

Port management tool for checking and killing processes on specific ports

options:
  -h                show this help message
  -c, --check PORT  Check if a port is open and show process info
  -k, --kill PORT   Kill the process running on the specified port
  -v, --verbose     Enable verbose output
  --force           Force kill process (SIGKILL immediately)
  --list            List all listening ports
  --scan RANGE      Scan port range (e.g., 8000-8100)
  --no-color        Disable colored output

Examples:
  checkport -c 8080                  # Check if port 8080 is in use
  checkport -k 8080                  # Kill process on port 8080
  checkport -c 80 -v                 # Check port 80 with verbose output
  checkport -k 443 --force           # Force kill process on port 443
  checkport --list                   # List all listening ports
  checkport --scan 8000-8100         # Scan port range""")

def needs_sudo(argv):
    """
    Determine if this invocation needs root privileges.
    We need root for anything that inspects or kills processes:
    -k/--kill, -c/--check, --list, --scan
    Help and no-args do not need sudo.
    """
    if len(argv) <= 1:
        return False
    # Strip the script name
    args = argv[1:]
    if any(a in ("-h", "--help") for a in args):
        return False
    privileged_flags = ("-k", "--kill", "-c", "--check", "--list", "--scan")
    for a in args:
        if a in privileged_flags:
            return True
        # Handle --flag=value forms
        if a.startswith("--") and "=" in a:
            if a.split("=", 1)[0] in privileged_flags:
                return True
    return False

def reexec_with_sudo():
    """Re-exec the current script under sudo, preserving arguments."""
    script = os.path.abspath(sys.argv[0])
    args = sys.argv[1:]
    # Use execvp so sudo prompts interactively on the same TTY
    print(c(Colors.YELLOW, "[*] Root privileges required — requesting sudo..."))
    os.execvp("sudo", ["sudo", sys.executable, script] + args)

def main():
    global USE_COLOR, VERBOSE
    parser = argparse.ArgumentParser(
        prog="checkport",
        description="Port management tool for checking and killing processes on specific ports",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true", help="show this help message")
    parser.add_argument("-c", "--check", metavar="PORT", type=int, help="Check if a port is open and show process info")
    parser.add_argument("-k", "--kill", metavar="PORT", type=int, help="Kill the process running on the specified port")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose output")
    parser.add_argument("--force", action="store_true", help="Force kill process (SIGKILL immediately)")
    parser.add_argument("--list", action="store_true", help="List all listening ports")
    parser.add_argument("--scan", metavar="RANGE", help="Scan port range (e.g., 8000-8100)")
    parser.add_argument("--no-color", action="store_true", help="Disable colored output")

    args = parser.parse_args()

    if args.no_color:
        USE_COLOR = False
    VERBOSE = args.verbose

    # If we need root and don't have it, re-exec under sudo *before* doing work.
    if needs_sudo(sys.argv) and not is_root():
        reexec_with_sudo()
        # execvp replaces the process; code below won't run.

    if args.help or len(sys.argv) == 1:
        print_help()
        return

    if args.list:
        cmd_list()
    elif args.check is not None:
        cmd_check(args.check, verbose=args.verbose)
    elif args.kill is not None:
        cmd_kill(args.kill, force=args.force, verbose=args.verbose)
    elif args.scan:
        cmd_scan(args.scan)
    else:
        print_help()

if __name__ == "__main__":
    main()