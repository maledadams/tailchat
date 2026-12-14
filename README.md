# tailchat

**Wake, sleep and message every computer you own, from any of them.** One
command lists your machines and whether each is awake. Another wakes a sleeping
one, keeps it running with the lid closed, sleeps it, restarts it or shuts it
down. If you run AI coding agents (Claude Code, Codex, ...), a third command
shows every agent chat on every machine and lets you message one and read its
answer.

It is one Python file with no dependencies (Python 3.9+, standard library
only). It runs only when you call it: no server, no background service, no
account, no open ports. Machines talk over plain SSH, on **any network**:
Tailscale, ZeroTier, WireGuard, or just the same home Wi-Fi.

**Works with or without [herdr](https://herdr.dev)**, the terminal workspace
for AI agents. Everything is a normal command, so it works in a bare terminal,
tmux, a script, or an AI agent running those commands for you. herdr only adds
two things: a pop-up menu on a key press, and the chat commands.

| | Any terminal | With herdr |
|---|---|---|
| List, wake, sleep, restart, shut down machines | yes | yes |
| Pop-up menu (right-click a machine) | no | yes |
| List chats and message them | needs herdr on both machines | yes |

**One account or several.** Use the same Claude login everywhere, or a work
account on the laptop and a personal one on the desktop. The chats still talk
to each other.

```
$ tailchat list
this machine   -                      awake
home-pc        home-pc.local          awake
studio         studio.local           asleep / offline

$ tailchat wake studio
studio woke up

$ tailchat chats
local        w1:p1     working   Refactor auth
home-pc      api       idle      Migrate to Postgres
studio       -         asleep / offline

$ tailchat tell home-pc api "Are the tests green? One line."
Yes: 214 passed, 0 failed.
```

## Quick start (any terminal, 3 minutes)

1. **Install** on every machine you want to reach or reach from:
   ```sh
   git clone https://github.com/maledadams/tailchat.git ~/tailchat
   ~/tailchat/install.sh
   ```
   This puts the `tailchat` command in `~/.local/bin` (add that to your PATH
   if the installer says so).
2. **Make sure you can ssh to the other machine without a password**:
   `ssh <user>@<address> true` should print nothing and return. If not, see
   [Connect the machines](#connect-the-machines).
3. **Tell tailchat about it**:
   ```sh
   tailchat add studio you@studio.local
   ```
4. **Use it**:
   ```sh
   tailchat list
   tailchat sleep studio
   tailchat wake studio     # needs its wake address, see "Wake a sleeping machine"
   ```

On a Mac or a Linux box, also run `tailchat setup` once on it (it asks for that
machine's password). Without it, Sleep, Restart and Shut down on that machine
ask for a password, and a Mac won't wake on the network. It detects your
operating system, sets up what it can, and ends with a report of what is on, what
is still off, the machine's wake address, and the manual steps it can't do
(on Windows and in the BIOS).

## Or let your AI agent set it up

Paste this into Claude Code, Codex, or whatever agent you run, on each
machine. It works with any setup: with or without herdr, with any network.
Afterwards the agent explains how to use tailchat from your own setup.

```text
Install tailchat (https://github.com/maledadams/tailchat) on this machine.
It connects my machines and their AI chats over SSH and controls their
power. It works with or without herdr, over Tailscale or any other network,
or just my home Wi-Fi. Steps:

1. Look at my setup first, change nothing yet: is herdr installed
   (`herdr --version`, 0.9+ for the popup), what machines does it link
   (`herdr machine list`), do I use tmux or a plain terminal, and which
   network connects my machines (`tailscale status`, ZeroTier, WireGuard,
   or just the same Wi-Fi). Ask me only what you cannot find out.
2. Check `python3` is 3.9 or newer. On a Mac without it, tell me to run
   `xcode-select --install` and stop.
3. Clone the repo to ~/tailchat (or `git pull` if it is already there) and
   run ~/tailchat/install.sh. If ~/.local/bin is not on my PATH, add it in
   my shell's rc file.
4. If herdr is installed, add the [[keys.command]] block install.sh printed
   to my herdr config (~/.config/herdr/config.toml). If prefix+m is taken,
   pick a free key and tell me which. Then `herdr config check` and
   `herdr server reload-config`. If I do not use herdr, skip this.
5. Make sure each of my other machines is reachable with `ssh <target> true`
   using a key and no password. The target can be a Tailscale name, an IP, or
   a `.local` name on my Wi-Fi. Declare every machine herdr does not already
   list: `tailchat add <name> <ssh-target>`. Run `tailchat list` and tell me
   why any machine is not "awake" (the state says it).
6. On a Mac or Linux machine: tell me to run `tailchat setup` myself (it
   needs my password). To wake sleeping machines, get each one's MAC address
   and run `tailchat add <name> <ssh-target> --wol <mac>`; add `--via <name>`
   when that machine is on a different network than this one. When a machine
   is awake, run `tailchat check <name>` and fix what it says.
7. Finish by running `tailchat help`, then tell me, in plain words and with
   my real machine names, how to: see who is awake, wake / sleep / restart /
   shut down a machine, list the chats on every machine, and message one.
   Save the commands you will need in your own memory or instructions file,
   so you can wake a machine yourself before you ssh into it.

Do not change anything else in my herdr or terminal config.
```

## Connect the machines

Once per machine:

1. **Put the machines on one network.** Any of these works, and you can mix them:
   - **Just the same Wi-Fi or Ethernet:** nothing to set up. The target is the
     machine's address (`192.168.1.20`) or its `.local` name (`studio.local`).
   - **Tailscale:** install [Tailscale](https://tailscale.com/download) and
     sign in to the same tailnet. The target is the machine's Tailscale name.
   - **Another VPN** (ZeroTier, WireGuard, Nebula): the target is the
     machine's address on it.
2. **Turn on SSH.** macOS: System Settings > General > Sharing > Remote Login.
   Linux/WSL: `sudo apt install openssh-server`. Windows: Settings > Optional
   features > OpenSSH Server.
3. **Copy your key to every other machine** (from each machine):
   `ssh-copy-id <user>@<target>`. Then turn off SSH password login on each
   (`PasswordAuthentication no` in `/etc/ssh/sshd_config`), so only your keys
   get in.
4. **Tell tailchat about each machine**, on every machine:
   `tailchat add studio <user>@<target>`. It remembers it in
   `~/.config/tailchat/machines.json`. Forget one with `tailchat remove studio`.
   (If you use herdr's Machines sidebar, `herdr machine add` machines show up
   in tailchat by themselves; you don't add them twice.)

`tailchat list` shows every machine and whether it answers.

## Use

### Power: wake, sleep, restart, shut down

| You want | Command |
|---|---|
| See who's up | `tailchat list` (`--json` for scripts and agents) |
| Wake a machine | `tailchat wake studio` |
| Keep it running, lid closed (Mac) | `tailchat rest studio` |
| Let it sleep again | `tailchat sleep studio` |
| Restart / shut down | `tailchat restart studio`, `tailchat shutdown studio` |
| Find out why it won't wake | `tailchat check studio` (while it is awake) |
| Add / forget a machine | `tailchat add studio <ssh-target> [--wol MAC] [--via NAME] [--broadcast IP]`, `tailchat remove studio` |

`tailchat power studio wake` is the long form. Every command exits 0 on success
and 1 with a one-line reason on failure, so a script or an agent can wake what
it needs and check the result before it uses ssh. `list --json` gives `label`,
`target`, `state`, `wol`, `via`, `broadcast` and `herdr` for each machine.

A machine that is **shut down** can't be woken by anything; only a **sleeping**
one can. Restart and Shut down ask `y / n` first in the pop-up.

### Wake a sleeping machine

Waking sends a *Wake-on-LAN* packet: a tiny network message that tells a
sleeping computer's network card to switch the computer on. Three things must
be true:

1. **tailchat knows the machine's wake address** (its MAC address):
   ```sh
   tailchat add studio you@studio.local --wol 02:00:5e:10:00:02
   ```
   Find the MAC: Mac and Linux, `tailchat setup` prints it; Windows,
   `ipconfig /all` ("Physical Address"); Linux, `ip link`. For a desktop use
   the Ethernet MAC. A laptop's Wi-Fi MAC works only on some. A Mac's
   *Private Wi-Fi Address* (starts with 2, 6, a or e in its second digit) can change; set it to Fixed or Off
   for that network in System Settings > Wi-Fi > Details, or wake will use a stale address.
2. **The machine is set to wake on the network:**
   - **Mac:** `tailchat setup` turns it on (`pmset womp 1`). Run it on each Mac.
   - **Linux:** `sudo ethtool -s <iface> wol g`, and the BIOS "Wake on LAN" option.
   - **Windows:** Device Manager > your network adapter > Power Management >
     "Allow this device to wake the computer", "Wake on Magic Packet" in
     Advanced, and the BIOS "Wake on LAN" option.
3. **The packet can reach it.** On the same Wi-Fi or LAN, this machine sends
   it. From another network (Tailscale, WireGuard), add `--via home-pc`: an
   always-on machine on the sleeping one's network, with tailchat installed,
   sends it for you. If this machine has a VPN plus Wi-Fi and the packet goes
   out the wrong one, aim it with `--broadcast 192.168.1.255`.

Any machine can wake any other, not only the one you set up first. Run
`tailchat setup` (or just `tailchat sync`) on each machine while the others are
awake: it asks each awake machine for its real wake address and stores it, fixing
stale ones. Do it again after you change a machine's Wi-Fi or network card.

If a machine won't wake, **run `tailchat check <name>` while it is awake.** It
tells you if wake-on-network is off, or if the wake address tailchat has isn't
the machine's.

**MacBooks on Wi-Fi often ignore wake packets with the lid closed.** That's a
macOS hardware limit, not a tailchat one. For those, run `tailchat rest <name>`
(Keep awake) before you walk away: the Mac never sleeps, so it never drops off
the network. It runs on battery too, so plug in for long stretches.

### Stay awake while work runs

Once `tailchat setup` has run on a Mac or Linux box, a small service (started at
login) keeps that machine awake as long as:

- something is running in any terminal on it, or in an ssh session (a build, a
  script, an AI chat); with herdr, a chat whose status is `working` also counts;
- the last activity ended less than N minutes ago (default **2**). After a
  wake, the same N minutes let you log in.

The screen can still go dark; only sleep is held off. When the time is up, a
Mac that tailchat (or anything else, not a person) woke goes back to sleep.
Someone at the keyboard is never put to sleep, and Keep awake still wins.

Change N any time: `tailchat stay-awake 10`, or `tailchat stay-awake off`. The
running service picks it up within 10 seconds. `tailchat setup` asks the same
question once (Enter keeps 2; scripts pass `--minutes 10`).

Limits: "running" means a terminal process that used at least 10% of a core since the
last look, so a job that waits on the network and uses no CPU is not seen
(AI chats are, through herdr). On a Mac, while it holds, the service also lets
a closed lid keep running (`pmset disablesleep 1`, which `tailchat setup` allows
without a password) and puts it back as soon as the hold ends; if you turned
Keep awake on yourself it leaves that alone. Linux holds the machine awake but does not force
sleep (its own idle timer does). Not on Windows yet.

### Chats (needs herdr)

Chats are the agents running inside [herdr](https://herdr.dev). tailchat reads
the list from herdr, sends a message, and reads the answer from that chat's own
transcript.

| You want | Command |
|---|---|
| Every chat on every machine | `tailchat chats` |
| Send a chat a message and get its answer | `tailchat tell mac api "run the tests"` |
| Read a chat's latest answer, sending nothing | `tailchat last mac api` |

A chat is named by its herdr name, or by its pane id (`w9:p8`) until you give it
one with `herdr agent rename w9:p8 api`. `tell` waits up to 10 minutes; a longer
job keeps running, and `tailchat last` gets the answer when it's done. A chat
waiting for a permission prompt has to be answered on its own machine; `tell`
says so instead of waiting. Both machines need herdr, and the target must be
linked in herdr (`herdr machine add`); a machine added only with `tailchat add`
is power-only, and says so.

To let your agents use it, put this in their instructions: "To ask the chat on
another machine, run `tailchat chats`, then `tailchat tell`. To use a machine
that may be asleep, run `tailchat wake <name>` first."

### The herdr pop-up (optional)

If you use herdr, a pop-up lists your machines and lets you act on them with
the keyboard or the mouse.

**What is a prefix key?** herdr uses *two-step shortcuts* so that its keys don't
clash with the programs running inside it. You first press herdr's **prefix
key**, let go, then press a second key. By default the prefix is
**`Ctrl+b`** (the same idea as tmux). So `prefix+m` means: press `Ctrl+b`,
release, press `m`. The pop-up opens.

```
 Machines

 ● this machine   awake
 ● home-pc        awake
 ○ studio         asleep  ▌ Wake up                  ▐
                          ▌ Keep awake (screen off)  ▐
                          ▌ Sleep                    ▐
                          ▌ Restart                  ▐
                          ▌ Shut down                ▐

 right-click or Enter: actions · q: close
```

Arrows pick a machine, Enter (or right-click, or a two-finger tap on a
trackpad) opens its menu, `r` refreshes, `q` or Esc closes. If right-click does
nothing in your terminal, it isn't passing mouse clicks through; the keyboard
works everywhere.

To turn it on, `install.sh` links the mod into herdr (needs herdr 0.9+). Then
add this to `~/.config/herdr/config.toml` and run `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+m"
type = "plugin_action"
command = "tailchat.machines"
description = "machines: wake / sleep / restart"
```

If you have changed herdr's prefix, `prefix+m` follows it. Don't use herdr? Skip
this; every pop-up action is a command in the tables above.

## Setting up each kind of machine

| Machine | Do this once |
|---|---|
| **Mac** | `tailchat setup`, once, with your password. It lets your user run exactly four commands without a password (`pmset -a disablesleep 0\|1`, `shutdown -r now`, `shutdown -h now`), turns on wake-on-network, starts the stay-awake service (a LaunchAgent), adds `~/.local/bin` to your PATH if it was missing, asks how long to stay up after the last activity, and ends with a report and the Mac's wake address. Nothing else gets passwordless sudo. |
| **Linux** | `tailchat setup`. It installs `/etc/polkit-1/rules.d/50-tailchat.rules`, which lets your user do exactly suspend, reboot and power-off (remove it with `sudo rm` on that file), starts the stay-awake service (a systemd user unit), fixes PATH, and prints the wake address. Wake-on-LAN itself is a BIOS and network-card setting; the report says what to run. |
| **Windows with WSL** | Nothing: power goes through Windows. Turn on Wake-on-LAN in Windows to wake it. |
| **Windows without WSL** | tailchat can run there (`python tailchat.py list`, `add`, `wake`, `sleep`, `shutdown`, over the OpenSSH client Windows ships) but has no pop-up, and other machines can't power it over ssh yet ([issue #10](https://github.com/maledadams/tailchat/issues/10)). |

Already-awake machines need nothing else: Sleep, Keep awake, Restart and Shut
down work out of the box. Keep awake is macOS only for now.

## When a machine isn't "awake"

| State | Meaning | Fix |
|---|---|---|
| `asleep / offline` | ssh got no answer | Wake it, or check its network (Tailscale, VPN, Wi-Fi) is up |
| `ssh login refused` | it answered, but your key isn't accepted | Add your key to its `~/.ssh/authorized_keys` |
| `unknown host key: ssh to it once by hand` | first connection from this machine | `ssh <target>` once and accept the key |
| `unknown host name` | the target doesn't resolve | Fix it: `tailchat add <name> <right target>`. A `.local` name only resolves on the same Wi-Fi |
| `tailchat is not installed there` | the machine is up, tailchat isn't | Run `install.sh` on it |
| `did not wake within 90s` | the packet didn't switch it on | `tailchat check <name>` once it is awake; see "Wake a sleeping machine" |

## Security

- Every command goes over the SSH access you already gave. tailchat opens no
  ports and runs no daemon.
- Anyone who can SSH into a machine as you can message its chats, and those
  chats act with your permissions there. Keep SSH key-only, and don't share
  your network with people you wouldn't hand a terminal.
- A message travels as a single argument to herdr, never through a shell, and
  session ids are checked before a transcript is read.
- Machine names, SSH targets and wake addresses are checked against a strict
  allowlist before anything runs, so a hostile `machines.json` or herdr label
  can't inject SSH options or shell.
- `tailchat setup` on a Mac writes `/etc/sudoers.d/tailchat`, validated with
  `visudo -c`, covering only the four power commands above. Remove it with
  `sudo rm /etc/sudoers.d/tailchat`.

## Turn it off or remove it

- Off for now (herdr pop-up): `herdr plugin disable tailchat` (back on: `enable`).
- Gone: `rm ~/.local/bin/tailchat`, `herdr plugin unlink tailchat` if you use
  herdr, and `sudo rm /etc/sudoers.d/tailchat` on Macs.

## Contributing

Issues labelled
[`good first issue`](https://github.com/maledadams/tailchat/labels/good%20first%20issue)
are scoped so you can finish one in an evening. Each issue names the file to
change and the test that proves it.

```sh
python3 -m unittest discover -s tests
```

The tests use a throwaway home folder with fake `herdr` and `ssh`, so they
touch nothing of yours and need nothing installed beyond Python.

## License

MIT
