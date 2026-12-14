#!/usr/bin/env python3
"""tailchat: your machines, their AI chats and their power, from any of them. Any network, with or without herdr.

  tailchat list [--json]          every machine and whether it answers (exit 0)
  tailchat wake|rest|sleep|restart|shutdown <name>
                                  power one machine; exit 0 = done, 1 = reason printed
  tailchat add <name> <ssh target> [--wol MAC] [--via NAME] [--broadcast IP]
                                  declare a machine without herdr; any address ssh reaches
  tailchat remove <name>          forget a machine added with `add`
  tailchat chats                  every agent chat on every herdr machine, whatever account it runs on
  tailchat tell <name> <chat> <message>
                                  send a chat a message, wait, print its answer
  tailchat last <name> <chat>     print a chat's latest answer without sending anything
  tailchat                        popup (herdr prefix+m): right-click or Enter on a machine
  tailchat power <name> <act>     same as `tailchat <act> <name>`
  tailchat local <act>            act on this machine (what ssh runs on the target)
  tailchat wol <mac> [broadcast]  send a Wake-on-LAN packet from this machine
  tailchat check <name>           why a machine will not wake (run while it is awake)
  tailchat setup                  once per Mac or Linux box: passwordless power commands + wake address

<name> is a machine name from `tailchat list`, its ssh target, or `local`. <chat> is a herdr agent name or
pane id (see `tailchat chats`; name one with `herdr agent rename <pane> <name>`).
Wake a sleeping machine: `tailchat add <name> <target> --wol <mac>`; add `--via <name>` when it is on another
network than this machine, `--broadcast <lan>.255` when a VPN owns this machine's default route.
Settings live in ~/.config/tailchat/machines.json. Only a sleeping machine can be woken, not a shut-down one.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time

ACTIONS = ("wake", "rest", "sleep", "restart", "shutdown")
DETACHED = {"wake", "sleep", "restart", "shutdown"}  # last step outlives ssh, so the reply gets back first
WIN = "/mnt/c/Windows/System32"
CONFIG = os.path.expanduser("~/.config/tailchat/machines.json")
REMOTE_PATH = 'PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"'
_SAFE = re.compile(r"^[A-Za-z0-9_.:@-]+$")
_MAC = re.compile(r"^[0-9a-fA-F]{2}([:-][0-9a-fA-F]{2}){5}$")
PMSET, SHUTDOWN, CAFFEINATE = "/usr/bin/pmset", "/sbin/shutdown", "/usr/bin/caffeinate"


def magic_packet(mac: str) -> bytes:
    if not _MAC.match(mac or ""):
        raise ValueError(f"not a MAC address: {mac!r}")
    return b"\xff" * 6 + bytes.fromhex(re.sub(r"[:-]", "", mac)) * 16


def system() -> str:
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform == "win32":  # Windows itself, no WSL
        return "windows"
    try:
        with open("/proc/version") as f:
            return "wsl" if "microsoft" in f.read().lower() else "linux"
    except OSError:
        return "linux"


def local_plan(action: str, os_name: str) -> list:
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}; use one of {', '.join(ACTIONS)}")
    if os_name == "darwin":
        return {
            "wake": [[CAFFEINATE, "-u", "-t", "2"], [CAFFEINATE, "-i", "-t", "600"]],
            "rest": [["sudo", "-n", PMSET, "-a", "disablesleep", "1"], [PMSET, "displaysleepnow"]],
            "sleep": [["sudo", "-n", PMSET, "-a", "disablesleep", "0"], [PMSET, "sleepnow"]],
            "restart": [["sudo", "-n", SHUTDOWN, "-r", "now"]],
            "shutdown": [["sudo", "-n", SHUTDOWN, "-h", "now"]],
        }[action]
    if os_name == "wsl":
        ps = WIN + "/WindowsPowerShell/v1.0/powershell.exe"
        return {
            "wake": [], "rest": [],  # the PC never sleeps on its own
            "sleep": [[ps, "-NoProfile", "-Command", "Add-Type -AssemblyName System.Windows.Forms; "
                       "[System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"]],
            "restart": [[WIN + "/shutdown.exe", "/r", "/t", "0"]],
            "shutdown": [[WIN + "/shutdown.exe", "/s", "/t", "0"]],
        }[action]
    if os_name == "windows":
        return {"wake": [], "rest": [],
                "sleep": [["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]],
                "restart": [["shutdown.exe", "/r", "/t", "0"]],
                "shutdown": [["shutdown.exe", "/s", "/t", "0"]]}[action]
    return {"wake": [], "rest": [], "sleep": [["systemctl", "suspend"]],
            "restart": [["systemctl", "reboot"]], "shutdown": [["systemctl", "poweroff"]]}[action]


def machines(herdr_list: list, config: dict) -> list:
    """herdr's linked machines plus any declared by hand ({"ssh": target}); config adds wake settings to either."""
    out = []
    for m in herdr_list:
        if m.get("target") and m.get("enabled", True):
            out.append({"label": m.get("label") or m["target"], "target": m["target"],
                        "herdr": m.get("label") or m.get("id")})
    known = {x for m in out for x in (m["label"], m["target"])}
    for name, extra in config.items():  # no herdr needed: any ssh-reachable address on any network
        if extra.get("ssh") and name not in known and extra["ssh"] not in known:
            out.append({"label": name, "target": extra["ssh"], "herdr": None})
    by_label = {m["label"]: m["target"] for m in out}
    for m in out:
        extra = config.get(m["label"]) or config.get(m["target"]) or {}
        m["wol"], m["broadcast"] = extra.get("wol"), extra.get("broadcast")
        m["via"] = by_label.get(extra.get("via"), extra.get("via"))  # a relay may be named by its label
    return out


def _check(value: str, what: str) -> str:
    if not _SAFE.match(value or "") or value.startswith("-"):
        raise ValueError(f"unsafe {what}: {value!r}")
    return value


def remote_argv(target: str, args: list) -> list:
    _check(target, "ssh target")
    cmd = " ".join(_check(a, "argument") for a in args)
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target, f"{REMOTE_PATH} tailchat {cmd}"]


def probe_argv(target: str) -> list:
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", _check(target, "ssh target"), "true"]


def probe_state(rc: int, stderr: str) -> str:
    """What a failed ssh probe means; an ssh setup problem is not a sleeping machine."""
    if rc == 0:
        return "awake"
    if "Permission denied" in stderr:
        return "ssh login refused"
    if "Host key verification failed" in stderr:
        return "unknown host key: ssh to it once by hand"
    if "Could not resolve hostname" in stderr:
        return "unknown host name"
    return "asleep / offline"


def probe(target: str) -> str:
    try:
        r = subprocess.run(probe_argv(target), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except ValueError as e:
        return str(e)
    return probe_state(r.returncode, r.stderr)


def sudoers(user: str) -> str:
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$", user or ""):
        raise ValueError(f"unsafe user name: {user!r}")
    cmds = [f"{PMSET} -a disablesleep 0", f"{PMSET} -a disablesleep 1",
            f"{SHUTDOWN} -r now", f"{SHUTDOWN} -h now"]
    return ("# tailchat: power actions over ssh without a password prompt (written by `tailchat setup`)\n"
            f"{user} ALL=(root) NOPASSWD: {', '.join(cmds)}\n")


def wake(m: dict, run, sleep=time.sleep, now=time.monotonic, timeout=90):
    """Returns (ok, message). run(argv) -> exit code."""
    if run(probe_argv(m["target"])) == 0:
        run(remote_argv(m["target"], ["local", "wake"]))
        return True, f"{m['label']} is awake"
    if not m.get("wol"):
        return False, (f"{m['label']} is asleep and has no wake address; "
                       f"add one: tailchat add {m['label']} {m['target']} --wol <mac address>")
    bcast = m.get("broadcast")

    def send() -> int:
        return run(remote_argv(m["via"], ["wol", m["wol"], *([bcast] if bcast else [])])) if m.get("via") \
            else send_wol(m["wol"], bcast)

    if send() != 0:
        return False, f"could not send the wake packet via {m.get('via') or 'this machine'}"
    last = now()
    deadline = last + timeout
    while now() < deadline:
        sleep(5)
        if run(probe_argv(m["target"])) == 0:
            run(remote_argv(m["target"], ["local", "wake"]))
            return True, f"{m['label']} woke up"
        if now() - last >= 15 and now() < deadline:  # one packet is easily lost, and a Mac only listens for a moment
            send()
            last = now()
    return False, (f"{m['label']} did not wake within {timeout}s. Next time it is awake run "
                   f"`tailchat check {m['label']}` to find out why (Wi-Fi Macs often ignore wake packets; "
                   "use Keep awake)")


def local_info() -> dict:
    """What `tailchat check` needs to know about this machine's wake readiness."""
    os_name = system()
    info = {"os": os_name, "wake_on_network": None, "mac": None}
    if os_name == "darwin":
        pm = subprocess.run([PMSET, "-g"], capture_output=True, text=True).stdout
        hit = re.search(r"\bwomp\s+(\d)", pm)
        info["wake_on_network"] = (hit.group(1) == "1") if hit else None
        eth = subprocess.run(["ifconfig", "en0"], capture_output=True, text=True).stdout
        ns = subprocess.run(["networksetup", "-getmacaddress", "en0"], capture_output=True, text=True).stdout
        info["mac"] = pick_mac(eth, ns)
    elif os_name == "linux":
        hit = re.match(r"[0-9a-f:]{17}", _lan_mac())
        info["mac"] = hit.group(0) if hit else None
        iface = re.search(r"\((.+)\)", _lan_mac())
        try:  # `Wake-on: g` means magic packets switch it on; needs no root to read on most drivers
            et = subprocess.run(["ethtool", iface.group(1)], capture_output=True, text=True).stdout if iface else ""
        except OSError:
            et = ""
        wo = re.search(r"Wake-on:\s*(\w+)", et)
        info["wake_on_network"] = ("g" in wo.group(1)) if wo else None
    return info


def wake_advice(info: dict, m: dict) -> list:
    tips = []
    if info.get("wake_on_network") is False:
        tips.append(f"wake on network is OFF on {m['label']}: run `tailchat setup` on it once (it asks for its password)")
    mac, wol = info.get("mac"), m.get("wol")
    if mac and m.get("target") is None:  # this machine: give the address to put on the others
        tips.append(f"this machine's wake address is {mac}: on another machine run "
                    f"tailchat add <name> <ssh target> --wol {mac}")
    elif mac and not wol:
        tips.append(f"{m['label']} has no wake address yet: tailchat add {m['label']} {m['target']} --wol {mac}")
    elif mac and wol and mac.lower() != wol.lower():
        tips.append(f"its main network card is {mac} but tailchat sends to {wol}: "
                    f"tailchat add {m['label']} {m['target']} --wol {mac}  (ignore this if you wake it on another adapter)")
    if not tips:
        tips.append("settings look right. If it still will not wake, a MacBook on Wi-Fi ignores wake packets "
                    f"with the lid closed: use Keep awake (`tailchat rest {m['label']}`) before you leave"
                    if info.get("os") == "darwin" else
                    "settings look right. Check Wake-on-LAN in the BIOS and the network adapter's power settings")
    return tips


def check(m: dict) -> tuple:
    if m["target"] is None:
        info = local_info()
    else:
        try:
            r = subprocess.run(remote_argv(m["target"], ["local", "check"]), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True)
        except ValueError as e:
            return False, f"{m['label']}: {e}"
        try:
            info = json.loads(r.stdout)
        except ValueError:
            state = probe(m["target"])
            return False, (f"{m['label']}: cannot check while it is {state}; wake it first" if state != "awake"
                           else f"{m['label']}: update tailchat there (git pull), it is too old for check")
    return True, "\n".join(f"{m['label']}: {t}" for t in wake_advice(info, m))


def send_wol(mac: str, addr=None, port: int = 9) -> int:
    """Broadcast a magic packet. addr aims it at one LAN (e.g. 192.168.1.255) when a VPN owns the default route."""
    packet = magic_packet(mac)
    addr = str(ipaddress.IPv4Address(addr)) if addr else "255.255.255.255"  # ValueError on a name or typo
    if system() == "wsl":  # the WSL VM sits behind NAT; Windows owns the LAN
        hexed = ",".join(f"0x{b:02x}" for b in packet)
        # send from every real adapter, to the target and to its own LAN broadcast: Windows with a VPN or
        # virtual switches otherwise sends a lone 255.255.255.255 out of whichever adapter it likes
        ps = (f"[byte[]]$p={hexed}; $t='{addr}'; $n=0\n"
              "foreach ($a in Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '169.254*' "
              "-and $_.IPAddress -notlike '127.*' -and $_.PrefixLength -lt 32 }) {\n"
              "  $b=[Net.IPAddress]::Parse($a.IPAddress).GetAddressBytes(); $d=@()\n"
              "  for ($i=0; $i -lt 4; $i++) { $k=[Math]::Min(8,[Math]::Max(0,$a.PrefixLength-8*$i)); "
              "$d+=[byte]($b[$i] -bor (255 -bxor ((255 -shl (8-$k)) -band 255))) }\n"
              "  try { $u=New-Object Net.Sockets.UdpClient (New-Object Net.IPEndPoint ([Net.IPAddress]::Parse($a.IPAddress)),0)\n"
              "    $u.EnableBroadcast=$true\n"
              f"    foreach ($to in @($t,($d -join '.'))) {{ [void]$u.Send($p,$p.Length,$to,{port}) }}\n"
              "    $u.Close(); $n++ } catch {}\n}\n"
              "if ($n -eq 0) { exit 1 }")
        try:
            return subprocess.call([WIN + "/WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-Command", ps])
        except OSError:  # Windows interop turned off
            return 1
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.sendto(packet, (addr, port))
    except OSError:  # no network
        return 1
    return 0


LOGIND = {"sleep": "CanSuspend", "restart": "CanReboot", "shutdown": "CanPowerOff"}


def _polkit_refuses(action: str) -> bool:
    """systemctl over ssh is often refused after we detach; ask logind first. No busctl: let it try."""
    try:
        r = subprocess.run(["busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                            "org.freedesktop.login1.Manager", LOGIND[action]], capture_output=True, text=True)
    except OSError:
        return False
    return r.returncode == 0 and '"yes"' not in r.stdout


def _sleep_disabled() -> bool:
    r = subprocess.run([PMSET, "-g"], capture_output=True, text=True)
    return bool(re.search(r"SleepDisabled\s+1", r.stdout))


def run_local(action: str) -> tuple:
    try:
        return _run_local(action, system())
    except OSError as e:  # a power command missing here (e.g. Windows interop off in WSL)
        return False, f"cannot run {e.filename or 'the power command'}: {e.strerror}"


def _run_local(action: str, os_name: str) -> tuple:
    steps = local_plan(action, os_name)
    if not steps:
        if action == "wake":
            return True, "this machine is awake"
        return False, f"keep awake is not supported on {os_name} yet; only on macOS"
    *now_steps, last = steps
    for step in now_steps:
        r = subprocess.run(step, capture_output=True, text=True)
        # sleep before `tailchat setup`: lifting keep-awake can only be skipped if it was never on
        if r.returncode and not (action == "sleep" and step[0] == "sudo" and not _sleep_disabled()):
            return False, _sudo_hint(step) or (r.stderr.strip() or f"{step[-1]} failed")
    if action in DETACHED:
        exe = last[2] if last[0] == "sudo" else last[0]
        if not shutil.which(exe):  # the detached shell would fail out of sight
            return False, f"cannot run {exe}: not found"
        if last[0] == "sudo" and subprocess.run(["sudo", "-n", "-l", *last[2:]], capture_output=True).returncode:
            return False, _sudo_hint(last)
        if last[0] == "systemctl" and _polkit_refuses(action):
            return False, f"{action} needs a password on this machine (polkit); see the README, Linux section"
        quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os_name == "windows":  # no sh here; shutdown.exe has its own delay, rundll32 runs at once
            subprocess.Popen(last, creationflags=0x00000008, **quiet)  # DETACHED_PROCESS
        else:
            subprocess.Popen(["sh", "-c", "sleep 1; exec " + " ".join(shlex.quote(a) for a in last)],
                             start_new_session=True, **quiet)
        return True, f"{action}: done"
    r = subprocess.run(last, capture_output=True, text=True)
    return (r.returncode == 0), (f"{action}: done" if r.returncode == 0 else r.stderr.strip())


def _sudo_hint(step):
    return "run `tailchat setup` once on this machine (needs your password)" if step[0] == "sudo" else None


def _shell(argv) -> int:
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True).returncode


def _remote(target, action) -> tuple:
    r = subprocess.run(remote_argv(target, ["local", action]), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode == 255:
        return False, probe_state(255, r.stderr) if "Permission denied" in r.stderr or "Host key" in r.stderr \
            else f"{target} is asleep or offline"
    if r.returncode == 127:
        return False, "tailchat is not installed there (run install.sh on it)"
    lines = (r.stdout + r.stderr).strip().splitlines()
    return r.returncode == 0, lines[-1] if lines else f"{action}: done"


def act(m: dict, action: str) -> tuple:
    if action not in ACTIONS:
        return False, f"unknown action {action!r}"
    if m["target"] is None:
        return run_local(action)
    try:
        if action == "wake":
            return wake(m, run=_shell)
        ok, msg = _remote(m["target"], action)
    except ValueError as e:  # a bad target, wake address or relay must not kill the popup worker
        return False, f"{m['label']}: {e}"
    return ok, f"{m['label']}: {msg}"  # the reply says "this machine"; name which one


# ssh runs commands with a bare PATH, so look where herdr's installers put it too
HERDR_DIRS = ["~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "~/.cargo/bin"]


def herdr_bin():
    if os.environ.get("HERDR_BIN_PATH"):
        return os.environ["HERDR_BIN_PATH"]
    path = os.pathsep.join([os.environ.get("PATH", "")] + [os.path.expanduser(d) for d in HERDR_DIRS])
    return shutil.which("herdr", path=path)


def load(warn=lambda msg: print(f"tailchat: {msg}", file=sys.stderr)) -> list:
    herdr = herdr_bin()
    herdr_list = []
    if herdr is None:
        warn("herdr not found: only this machine listed")
    else:
        try:
            herdr_list = json.loads(subprocess.run([herdr, "machine", "list", "--json"], capture_output=True,
                                                   text=True, check=True).stdout or "[]")
        except (OSError, subprocess.CalledProcessError, ValueError):
            warn("herdr failed: only this machine listed")
    try:
        with open(CONFIG) as f:
            config = json.load(f)
    except FileNotFoundError:
        config = {}
    except ValueError as e:
        sys.exit(f"{CONFIG}: {e}")
    if not isinstance(config, dict) or not all(
            isinstance(v, dict) and all(isinstance(x, str) for x in v.values()) for v in config.values()):
        sys.exit(f'{CONFIG}: expected {{"<machine>": {{"ssh": "<target>", "wol": "<mac>", "via": "<machine>"}}}}; '
                 "fix it, or add machines with `tailchat add`")
    return [{"label": "this machine", "target": None, "herdr": None, "wol": None, "via": None,
             "broadcast": None}] + \
        machines(herdr_list, config)


def _save(config: dict):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        json.dump(config, f, indent=2, sort_keys=True)
    os.replace(tmp, CONFIG)  # never a half-written file


def _config() -> dict:
    try:
        with open(CONFIG) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        sys.exit(f"{CONFIG}: {e}")


def add(args: list):
    """tailchat add <name> <ssh target> [--wol MAC] [--via MACHINE] [--broadcast IP]: no herdr needed."""
    opts = {"--wol": None, "--via": None, "--broadcast": None}
    try:  # by hand: argparse exits 2 on a value like -oProxyCommand, and its exit code differs by Python version
        if len(args) < 2 or any(a in opts for a in args[:2]) or len(args) % 2:
            raise ValueError("usage: tailchat add <name> <ssh target> [--wol MAC] [--via NAME] [--broadcast IP]")
        for flag, value in zip(args[2::2], args[3::2]):
            if flag not in opts:
                raise ValueError(f"unknown option {flag!r}")
            opts[flag] = value
        name, target = args[:2]
        for what, v in (("name", name), ("ssh target", target), ("--via", opts["--via"])):
            if v is not None:
                _check(v, what)
        if name in ("this machine", "local"):
            raise ValueError(f"{name!r} is reserved")
        if opts["--wol"]:
            magic_packet(opts["--wol"])
        if opts["--broadcast"]:
            ipaddress.IPv4Address(opts["--broadcast"])
    except ValueError as e:
        sys.exit(f"tailchat add: {e}")
    config = _config()
    config[name] = {k: v for k, v in (("ssh", target), ("wol", opts["--wol"]), ("via", opts["--via"]),
                                      ("broadcast", opts["--broadcast"])) if v}
    _save(config)
    print(f"added {name} ({target}); try: tailchat list")


def remove(name: str) -> tuple:
    config = _config()
    if name not in config:
        return False, f"{name} is not in {CONFIG} (machines linked in herdr are removed in herdr)"
    del config[name]
    _save(config)
    return True, f"removed {name}"


def find(name: str) -> dict:
    for m in load():
        if name in (m["label"], m["target"]) or (name == "local" and m["target"] is None):
            return m
    sys.exit(f"no machine called {name!r}; see `tailchat list`, or add it: tailchat add {name} <ssh target>")


# ---------- chats: every agent chat on every machine, each signed in to its own account ----------

TELL_TIMEOUT = 600  # seconds a message may run before `tell` hands back and points to `last`
_SID = re.compile(r"^[A-Za-z0-9-]+$")
_INJECTED = re.compile(r"^\s*<(task-notification|local-command-|system-reminder|bash-)")  # harness text, not typed
_OFFLINE = ("ssh:", "Connection timed out", "Connection refused", "No route to host",
            "Could not resolve hostname", "Operation timed out", "Network is unreachable")


def herdr_argv(m: dict, *args) -> list:
    herdr = herdr_bin()
    if herdr is None:
        raise FileNotFoundError("herdr not found on this machine; install it from https://herdr.dev")
    if m["target"] is not None and not m["herdr"]:
        raise FileNotFoundError(f"{m['label']} is not linked in herdr (power only); link it: herdr machine add")
    return [herdr, *(["--machine", m["herdr"]] if m["target"] is not None else []), *args]


def _herdr(m: dict, *args):
    """(json or None, combined text) for one herdr call; herdr carries it to the machine itself."""
    r = subprocess.run(herdr_argv(m, *args), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    for out in (r.stdout, r.stderr):  # herdr writes errors as JSON on stderr
        try:
            return json.loads(out), out
        except ValueError:
            pass
    return None, (r.stdout + r.stderr).strip()


def _failure(m: dict, data, text: str, chat: str = "") -> str:
    if data and data.get("error"):
        err = data["error"]
        if err.get("code") == "timeout":
            return (f"{chat} on {m['label']} is still working; read its answer later with: "
                    f"tailchat last {m['herdr'] or 'local'} {chat}")
        return f"{m['label']}: {err.get('message') or err.get('code')}"
    if any(s in text for s in _OFFLINE):
        return f"{m['label']} is asleep or offline"
    return f"{m['label']}: {(text.splitlines() or ['herdr gave no answer'])[0][:200]}"


def last_reply(lines) -> str:
    """The chat's answer to its latest prompt, from Claude Code transcript lines (JSONL)."""
    texts = []
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:  # the chat may be mid-write on the last line
            continue
        if not isinstance(d, dict) or d.get("isSidechain") or d.get("isMeta"):
            continue
        content = (d.get("message") or {}).get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
        said = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        if d.get("type") == "user" and said and not _INJECTED.match(said[0]):  # tool results carry no text block
            texts = []
        elif d.get("type") == "assistant":
            texts += [t for t in said if t.strip()]
    return "\n\n".join(texts)


def transcript_reply(sid: str, root=None):
    if not _SID.match(sid or ""):
        raise ValueError(f"unsafe session id: {sid!r}")
    import glob
    roots = [root] if root else [os.environ.get("CLAUDE_CONFIG_DIR", "")] + \
        glob.glob(os.path.join(os.path.expanduser("~"), ".claude*"))  # every account's config dir
    for r in roots:
        for path in glob.glob(os.path.join(r, "projects", "*", sid + ".jsonl")):
            with open(path, encoding="utf-8", errors="replace") as f:
                return last_reply(f)
    return None


def _reply(m: dict, chat: str, agent: dict) -> str:
    session = agent.get("agent_session") or {}
    if agent.get("agent") == "claude" and session.get("kind") == "id":
        sid = session.get("value") or ""
        if m["target"] is None:
            text = transcript_reply(sid)
        else:  # the transcript lives on the machine that runs the chat
            r = subprocess.run(remote_argv(m["target"], ["_reply", sid]), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True)
            text = r.stdout.strip() if r.returncode == 0 else None
        if text:
            return text
    _, screen = _herdr(m, "agent", "read", chat, "--source", "recent-unwrapped", "--lines", "40")
    return screen  # not Claude, or no transcript to read: show what the chat shows


def _answer(m: dict, chat: str, data, text: str) -> tuple:
    if not data or data.get("error"):
        return False, _failure(m, data, text, chat)
    agent = (data.get("result") or {}).get("agent") or {}
    if agent.get("agent_status") == "blocked":
        return False, f"{chat} on {m['label']} is waiting for approval; answer it in that chat"
    return True, _reply(m, chat, agent)


def tell(m: dict, chat: str, message: str) -> tuple:
    if not message.strip():
        return False, "nothing to send"
    try:
        data, text = _herdr(m, "agent", "prompt", chat, message, "--wait", "--timeout", str(TELL_TIMEOUT * 1000))
        return _answer(m, chat, data, text)
    except (OSError, ValueError) as e:
        return False, str(e)


def last(m: dict, chat: str) -> tuple:
    try:
        return _answer(m, chat, *_herdr(m, "agent", "get", chat))
    except (OSError, ValueError) as e:
        return False, str(e)


def chat_rows(label: str, out: str) -> list:
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if not data or data.get("error"):
        why = "asleep / offline" if any(s in out for s in _OFFLINE) else \
            ((data or {}).get("error") or {}).get("message") or (out.splitlines() or ["no answer"])[0][:60]
        return [(label, "-", why, "")]
    return [(label, a.get("name") or a.get("pane_id", "?"), a.get("agent_status", "?"),
             a.get("terminal_title_stripped") or a.get("cwd") or "")
            for a in (data.get("result") or {}).get("agents", [])]


def chats() -> list:
    from concurrent.futures import ThreadPoolExecutor

    def one(m):
        try:
            return chat_rows(m["herdr"] or "local", _herdr(m, "agent", "list")[1])
        except OSError as e:
            return [(m["herdr"] or "local", "-", str(e), "")]
    with ThreadPoolExecutor(max_workers=16) as pool:  # a sleeping machine costs one ssh timeout, not one each
        return [row for rows in pool.map(one, load()) for row in rows]


def polkit_rule(user: str) -> str:
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$", user or ""):
        raise ValueError(f"unsafe user name: {user!r}")
    acts = ",".join(f'"org.freedesktop.login1.{a}{m}"' for a in ("suspend", "reboot", "power-off")
                    for m in ("", "-multiple-sessions"))
    return ("// tailchat: power actions over ssh without a password prompt (written by `tailchat setup`)\n"
            "polkit.addRule(function (action, subject) {\n"
            f'  if (subject.user == "{user}" && [{acts}].indexOf(action.id) >= 0)\n'
            "    return polkit.Result.YES;\n});\n")


def pick_mac(ifconfig_out: str, networksetup_out: str):
    """en0's address. macOS hands privacy-limited apps (Terminal without Location access) the placeholder
    02:00:00:00:00:00; then fall back to the hardware address networksetup reports."""
    for text, pat in ((ifconfig_out, r"ether ([0-9a-f:]{17})"), (networksetup_out, r"Ethernet Address: ([0-9a-f:]{17})")):
        hit = re.search(pat, text)
        if hit and hit.group(1) != "02:00:00:00:00:00":
            return hit.group(1)
    return None


def setup_report(info: dict) -> list:
    """What `tailchat setup` tells you when it is done, for the OS it ran on."""
    os_name, mac, won = info.get("os"), info.get("mac"), info.get("wake_on_network")
    addr = [f"wake address of this machine: {mac}", f"  on your other machines run: tailchat add <name> <ssh target> --wol {mac}"] if mac else \
        ["could not read this machine's wake address; "
         + ("find it in System Settings > Network > Details > Hardware" if os_name == "darwin" else "find it with `ip link`")]
    if mac and os_name == "darwin" and int(mac[:2], 16) & 2:  # locally administered: Private Wi-Fi Address
        addr.append("this is a Private Wi-Fi Address, and macOS can change it, which breaks wake. For a steady "
                    "one: System Settings > Wi-Fi > your network > Details > Private Wi-Fi Address: Fixed or Off")
    if os_name == "darwin":
        return (["power commands without a password: ready",
                 "wake on network: on" if won else "wake on network is still OFF: run `sudo pmset -a womp 1` and check the output"]
                + addr + ["MacBooks on Wi-Fi often ignore wake packets with the lid closed. Before you leave, "
                          "use Keep awake: tailchat rest <name>"])
    if os_name == "linux":
        state = {True: "wake on LAN: on", False: "wake on LAN: OFF"}.get(won, "wake on LAN: unknown")
        return (["power commands without a password: ready (polkit rule installed)", state,
                 "  to turn it on: sudo ethtool -s <iface> wol g  (resets on reboot unless your network manager keeps it)",
                 "  and enable Wake on LAN in the BIOS"] + addr)
    return ["nothing to install here: power goes through Windows. To wake this PC:",
            "  1. Device Manager > your network adapter > Power Management: allow it to wake the computer,",
            "     and Advanced > Wake on Magic Packet: Enabled",
            "  2. enable Wake on LAN in the BIOS",
            "  3. ipconfig /all, 'Physical Address' is the wake address: tailchat add <name> <ssh target> --wol <it>"]


def _lan_mac() -> str:
    import glob
    for path in sorted(glob.glob("/sys/class/net/*/address")):
        iface = path.split("/")[-2]
        if iface != "lo" and not iface.startswith(("docker", "veth", "br-", "tailscale", "wg", "zt")):
            try:
                with open(path) as f:
                    return f"{f.read().strip()} ({iface})"
            except OSError:
                pass
    return "unknown"


def setup():
    os_name = system()
    if os_name in ("wsl", "windows"):
        print("\n".join(setup_report({"os": os_name})))
        return
    import getpass
    import tempfile
    if os_name == "linux":
        suffix, text = ".rules", polkit_rule(getpass.getuser())
        steps = lambda f: [["sudo", "install", "-m", "0644", "-o", "root", "-g", "root", f,
                            "/etc/polkit-1/rules.d/50-tailchat.rules"]]
    else:
        suffix, text = ".sudoers", sudoers(getpass.getuser())
        steps = lambda f: [["sudo", "visudo", "-cf", f],
                           ["sudo", "install", "-m", "0440", "-o", "root", "-g", "wheel", f, "/etc/sudoers.d/tailchat"],
                           ["sudo", PMSET, "-a", "womp", "1"]]
    with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False) as f:
        f.write(text)
    try:
        for step in steps(f.name):
            if subprocess.call(step):
                sys.exit(f"setup stopped at: {' '.join(step)}")
    finally:
        os.unlink(f.name)
    print("tailchat setup done on this machine:")
    print("\n".join(setup_report(local_info())))


# ---------- popup ----------

MENU = [("wake", "Wake up"), ("rest", "Keep awake (screen off)"), ("sleep", "Sleep"),
        ("restart", "Restart"), ("shutdown", "Shut down")]
CONFIRM = {"restart", "shutdown"}


def ui():
    os.environ.setdefault("ESCDELAY", "25")
    try:
        import curses
    except ImportError:  # e.g. native Windows Python
        sys.exit("the popup needs curses (not on this Python). Everything else works: `tailchat list`, `tailchat help`")
    curses.wrapper(_ui, curses)


def _ui(scr, curses):
    for setup_call in (lambda: curses.curs_set(0), curses.use_default_colors):
        try:  # not every terminal can hide the cursor or has colours
            setup_call()
        except curses.error:
            pass
    curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
    warnings = []
    items = load(warnings.append)  # stderr would scribble over the curses screen
    state = {i: ("awake" if m["target"] is None else "checking") for i, m in enumerate(items)}
    st = {"sel": 0, "menu": None, "msg": warnings[0] if warnings else "right-click or Enter: actions · q: close",
          "busy": False, "confirm": None}
    lock = threading.Lock()

    def check(i):
        result = probe(items[i]["target"])
        with lock:
            state[i] = result

    def refresh():
        for i, m in enumerate(items):
            if m["target"] is not None:
                threading.Thread(target=check, args=(i,), daemon=True).start()

    def run_action(i, action):
        st["busy"] = True
        st["msg"] = f"{dict(MENU)[action].lower()}: {items[i]['label']}…"
        def work():
            ok, msg = act(items[i], action)
            with lock:
                st["msg"], st["busy"] = ("✓ " if ok else "✗ ") + msg, False
            if items[i]["target"] is not None:
                check(i)
        threading.Thread(target=work, daemon=True).start()

    def choose(action):
        i = st["sel"]
        st["menu"] = None
        if action in CONFIRM:
            st["confirm"] = (i, action)
            off = "  (can't wake it from off, only from sleep)" if action == "shutdown" else ""
            st["msg"] = f"{dict(MENU)[action]} {items[i]['label']}?  y / n{off}"  # y / n first: survives a narrow popup
        else:
            run_action(i, action)

    refresh()
    scr.timeout(250)
    while True:
        try:
            scr.erase()
            h, w = scr.getmaxyx()
            scr.addnstr(0, 1, "Machines", w - 2, curses.A_BOLD)
            with lock:
                for i, m in enumerate(items):
                    y = 2 + i
                    if y >= h - 2:
                        break
                    dot = "●" if state[i] == "awake" else ("…" if state[i] == "checking" else "○")
                    line = f" {dot} {m['label']:<14} {state[i]}"
                    scr.addnstr(y, 1, line.ljust(w - 2), w - 2, curses.A_REVERSE if i == st["sel"] else 0)
                scr.addnstr(h - 1, 1, st["msg"], w - 2, curses.A_DIM)
            menu = st["menu"]
            if menu:
                my, mx, hi = menu
                width = max(len(t) for _, t in MENU) + 4
                mx = min(mx, max(0, w - width - 1))
                my = min(my, max(0, h - len(MENU) - 2))
                for k, (_, title) in enumerate(MENU):
                    scr.addnstr(my + k, mx, f"  {title}".ljust(width), w - mx - 1,
                                curses.A_REVERSE if k == hi else curses.A_STANDOUT)
                st["menu"] = (my, mx, hi)
            scr.refresh()
        except curses.error:  # window smaller than the frame: skip drawing, keep running
            pass
        key = scr.getch()
        if key == -1:
            continue
        if st["confirm"]:
            if key == curses.KEY_MOUSE:  # the release of the click that asked must not answer
                try:
                    curses.getmouse()
                except curses.error:
                    pass
                continue
            i, action = st["confirm"]
            st["confirm"] = None
            if key in (ord("y"), ord("Y")):
                run_action(i, action)
            else:
                st["msg"] = "cancelled"
            continue
        if key == curses.KEY_MOUSE:
            try:
                _, x, y, _, b = curses.getmouse()
            except curses.error:
                continue
            if st["menu"]:
                my, mx, _ = st["menu"]
                k = y - my
                if b & (curses.BUTTON1_PRESSED | curses.BUTTON1_CLICKED | curses.BUTTON1_RELEASED):
                    if 0 <= k < len(MENU) and x >= mx:
                        choose(MENU[k][0])
                    else:
                        st["menu"] = None
                continue
            row = y - 2
            if 0 <= row < len(items) and not st["busy"]:
                st["sel"] = row
                if b & (curses.BUTTON3_PRESSED | curses.BUTTON3_CLICKED):
                    st["menu"] = (y, x, 0)
            continue
        if key in (ord("q"), 27):
            if st["menu"]:
                st["menu"] = None
                continue
            return
        if st["menu"]:
            my, mx, hi = st["menu"]
            if key == curses.KEY_UP:
                st["menu"] = (my, mx, (hi - 1) % len(MENU))
            elif key == curses.KEY_DOWN:
                st["menu"] = (my, mx, (hi + 1) % len(MENU))
            elif key in (10, 13, curses.KEY_ENTER):
                choose(MENU[hi][0])
            continue
        if key == curses.KEY_UP:
            st["sel"] = (st["sel"] - 1) % len(items)
        elif key == curses.KEY_DOWN:
            st["sel"] = (st["sel"] + 1) % len(items)
        elif key in (10, 13, curses.KEY_ENTER, ord("m")) and not st["busy"]:
            st["menu"] = (2 + st["sel"], 20, 0)
        elif key == ord("r"):
            refresh()


def main(argv):
    cmd, rest = (argv[0], argv[1:]) if argv else ("ui", [])
    if cmd == "ui":
        return ui()
    if cmd in ("-h", "--help", "help"):
        print(__doc__)
        sys.exit(0)
    if cmd == "list":
        from concurrent.futures import ThreadPoolExecutor
        ms = load()
        with ThreadPoolExecutor(max_workers=16) as pool:  # each probe can take its whole ssh timeout
            states = list(pool.map(lambda m: "awake" if m["target"] is None else probe(m["target"]), ms))
        if rest == ["--json"]:
            print(json.dumps([{**m, "state": st} for m, st in zip(ms, states)], indent=2))
            return
        for m, state in zip(ms, states):
            print(f"{m['label']:<14} {m['target'] or '-':<22} {state}")
        return
    if cmd == "add":
        return add(rest)
    if cmd == "remove" and len(rest) == 1:
        ok, msg = remove(rest[0])
        print(msg)
        sys.exit(0 if ok else 1)
    if cmd == "chats":
        for row in chats():
            print("{:<12} {:<18} {:<18} {}".format(*row))
        return
    if cmd == "tell" and len(rest) >= 3:
        ok, msg = tell(find(rest[0]), rest[1], " ".join(rest[2:]))
    elif cmd == "last" and len(rest) == 2:
        ok, msg = last(find(rest[0]), rest[1])
    elif cmd == "_reply" and len(rest) == 1:  # run over ssh by `tell` on another machine
        try:
            text = transcript_reply(rest[0])
        except ValueError as e:
            sys.exit(str(e))
        ok, msg = bool(text), text or ""
    elif cmd == "power" and len(rest) == 2:
        ok, msg = act(find(rest[0]), rest[1])
    elif cmd in ACTIONS and len(rest) == 1:  # `tailchat wake lab`
        ok, msg = act(find(rest[0]), cmd)
    elif cmd == "check" and len(rest) == 1:
        ok, msg = check(find(rest[0]))
    elif cmd == "local" and rest == ["check"]:
        print(json.dumps(local_info()))
        return
    elif cmd == "local" and len(rest) == 1:
        ok, msg = run_local(rest[0]) if rest[0] in ACTIONS else (False, f"unknown action {rest[0]!r}")
    elif cmd == "wol" and len(rest) in (1, 2):
        try:
            ok, msg = send_wol(*rest) == 0, f"wake packet sent to {rest[0]}"
        except ValueError as e:
            ok, msg = False, str(e)
    elif cmd == "setup":
        return setup()
    else:
        sys.exit(__doc__)
    print(msg)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
