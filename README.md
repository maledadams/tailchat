# tailchat

**A hub for every computer you own and the AI chats running on them.** One
command shows every Claude Code (or Codex, or any herdr agent) chat on every
machine. Send any of them a message and get the answer back. Wake the machine
first if it's asleep.

**One account or several, it doesn't matter.** Use the same Claude login
everywhere, or your work account on the laptop and your personal one on the
desktop, or several accounts on one machine. The chats still talk to each
other.

tailchat is a mod for [herdr](https://herdr.dev), the terminal workspace
manager built for AI coding agents, and a plain command line tool that works
without it (tmux, a bare terminal, a script). It's three things:

1. **Hub:** links your machines with plain SSH keys, over Tailscale or any
   other network (ZeroTier, WireGuard, your home Wi-Fi). No server, no
   account, no open ports.
2. **Message sender:** `tailchat chats` lists every chat on every
   machine; `tailchat tell mac api "run the tests"` sends one a message
   and prints its answer. Your agents can use it too, so a chat on one
   machine can ask a chat on another.
3. **PC wake-up:** right-click a machine to wake it, keep it running
   with the lid closed, sleep, restart or shut it down.

```
$ tailchat chats
local        w1:p1     working   Refactor auth
mac          api       idle      Migrate to Postgres
mac          w8:p4     idle      Calendar sync
studio       -         asleep / offline

$ tailchat tell mac api "Are the tests green? One line."
Yes: 214 passed, 0 failed.
```

The power popup (`prefix+m`):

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

- **Any mix of accounts:** every chat runs under whatever Claude login it
  already has, one shared account or many. tailchat carries the message and
  reads the answer from that chat's own transcript, in any `~/.claude*`
  config folder.
- **One key:** `prefix+m` in herdr opens the popup. Right-click (two-finger
  tap on a trackpad) a machine, or select it and press Enter.
- **Any machine to any machine:** macOS, Linux and Windows (through WSL).
- **Wake from anywhere:** on the same Wi-Fi it sends the Wake-on-LAN packet
  itself. From another network (Tailscale, WireGuard, ...), it asks an
  always-on machine on the sleeping one's network to send it for you.
- **Keep awake, lid closed:** the Mac keeps running with its screen off, so
  its agents, chats and SSH stay reachable. Undo it with Sleep.
- **Nothing to run in the background:** one Python file, standard library
  only, Python 3.9+. It runs only when you call it.
- **Any terminal, any herdr setup:** the popup works the same in Ghostty,
  iTerm2, Alacritty, Kitty, WezTerm, Windows Terminal, Terminal.app or
  anything else herdr runs in. No Machines sidebar needed: every command
  works from a shell, with or without herdr.
- **Off switch:** `herdr plugin disable tailchat`.

## Set it up with your coding agent

Paste this into Claude Code, Codex, or whatever agent you run, on each
machine. It works with any herdr setup, with herdr's Machines sidebar or
without, and with no herdr at all. After installing, the agent explains how
to use tailchat from your own setup.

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
6. On macOS: tell me to run `tailchat setup` myself (it needs my password).
   To wake sleeping machines, get each one's MAC address and run
   `tailchat add <name> <ssh-target> --wol <mac>`; add `--via <name>` when
   that machine is on a different network than this one.
7. Finish by running `tailchat help`, then tell me, in plain words and with
   my real machine names, how to: see who is awake, wake / sleep / restart /
   shut down a machine, list the chats on every machine, and message one.
   Save the commands you will need in your own memory or instructions file,
   so you can wake a machine yourself before you ssh into it.

Do not change anything else in my herdr or terminal config.
```

## Install by hand

You need herdr 0.9+ and Python 3.9+ on each machine.

### Connect the machines

Once per machine:

1. Put the machines on one network. Any of these works, and you can mix them:
   - **Tailscale** (the easy default): install
     [Tailscale](https://tailscale.com/download) and sign in to the same
     tailnet. The target is the machine's Tailscale name.
   - **Another VPN** (ZeroTier, WireGuard, Nebula): the target is the
     machine's address on it.
   - **Just the same Wi-Fi or Ethernet:** no setup. The target is its LAN
     address (`192.168.1.20`) or its `.local` name (`studio.local`). Waking
     works here too, with no relay.
   Each machine can use a different Claude account; only the network is shared.
2. Turn on SSH (macOS: System Settings > General > Sharing > Remote Login;
   Linux/WSL: `sudo apt install openssh-server`).
3. From every machine, copy your key to every other one:
   `ssh-copy-id <user>@<target>`. Then turn off SSH password login
   on each (`PasswordAuthentication no` in `/etc/ssh/sshd_config`), so
   only your keys get in.
4. Tell tailchat about each machine, on every machine. Pick either way:
   - **With the herdr sidebar:** `herdr machine add <user>@<target> --label mac`.
     herdr's sidebar then shows its chats, and tailchat reads the same list.
   - **Without it** (plain terminal, tmux, no herdr): `tailchat add mac <user>@<target>`.
     Power commands work; chats need the herdr link.

`tailchat list` shows every machine from both ways and whether it answers.

### Install tailchat

Do this on **every** machine you want to reach or reach from:

1. Clone and install:
   ```sh
   git clone https://github.com/maledadams/tailchat.git ~/tailchat
   ~/tailchat/install.sh
   ```
   This puts `tailchat` in `~/.local/bin` and links the mod into herdr.
2. Add the key to `~/.config/herdr/config.toml`, then run
   `herdr server reload-config`:
   ```toml
   [[keys.command]]
   key = "prefix+m"
   type = "plugin_action"
   command = "tailchat.machines"
   description = "machines: wake / sleep / restart"
   ```
3. **Macs and Linux, once, with your password:**
   ```sh
   tailchat setup
   ```
   On a Mac it lets your user run exactly four commands without a password
   (`pmset -a disablesleep 0|1`, `shutdown -r now`, `shutdown -h now`), turns
   on wake-on-network, and prints the Mac's wake address. Nothing else gets
   passwordless sudo.
4. **To wake machines that are asleep**, give tailchat each one's MAC
   address and turn Wake-on-LAN on:
   - **Find the MAC:** Mac and Linux: `tailchat setup` prints it (or System Settings >
     Network > Details > Hardware). Windows: `ipconfig /all`, "Physical
     Address". Linux: `ip link`. Use the Ethernet MAC for a desktop; the
     Wi-Fi MAC only works on some laptops.
   - **Turn it on:** Windows: Device Manager > your network adapter >
     Power Management > "Allow this device to wake the computer", and
     "Wake on Magic Packet" in Advanced; also the BIOS "Wake on LAN" option.
     Linux: `sudo ethtool -s <iface> wol g`. Mac: `tailchat setup` does it.
   - **Save it:**
     ```sh
     tailchat add studio studio.local --wol 02:00:5e:10:00:02
     ```
     On the same Wi-Fi or LAN that is all. From another network, add
     `--via home-pc`: an always-on machine on the sleeping one's network that
     has tailchat installed and sends the packet for you.
   - **Several networks on this machine** (a VPN plus Wi-Fi) can send the
     packet down the wrong one. Aim it at the right LAN with
     `--broadcast 192.168.1.255`.

   The same settings live in `~/.config/tailchat/machines.json`, which you
   can edit by hand: `{"studio": {"ssh": "studio.local", "wol": "02:00:5e:10:00:02", "via": "home-pc"}}`.
   Keys are machine names; `ssh` is only needed for machines herdr does not
   list. `tailchat remove studio` forgets one.

Already awake machines need no config at all: Sleep, Keep awake, Restart and
Shut down work out of the box.

**Linux:** Sleep, Restart and Shut down use `systemctl`. If tailchat says one
"needs a password on this machine (polkit)", run `tailchat setup` once with
your password. It installs `/etc/polkit-1/rules.d/50-tailchat.rules`, which
lets your user do exactly suspend, reboot and power-off, and prints the wake
address. Remove it with `sudo rm /etc/polkit-1/rules.d/50-tailchat.rules`.

**Windows:** the best way is WSL (Windows PC as a target: power goes through
Windows). Windows Python without WSL can *run* tailchat (`python tailchat.py list`,
`add`, `wake`, `sleep`, `shutdown`, with the OpenSSH client Windows ships) but
has no popup, and other machines can't power it over ssh yet. See
[issue: native Windows as a target](https://github.com/maledadams/tailchat/issues).

Keep awake is macOS only for now.

## Use

### Chats

| You want | Shell |
|---|---|
| Every chat on every machine | `tailchat chats` |
| Send a chat a message and get its answer | `tailchat tell mac api "run the tests"` |
| Read a chat's latest answer, sending nothing | `tailchat last mac api` |

A chat is named by its herdr name, or by its pane id (`w9:p8`) until you
give it one with `herdr agent rename w9:p8 api`. `tell` waits up to
10 minutes; a longer job keeps running, and `tailchat last` gets the answer
when it's done. A chat waiting for a permission prompt has to be answered
on its own machine; `tell` says so instead of waiting. Chats need herdr on
both ends and the machine linked in herdr; a machine added only with
`tailchat add` is power-only, and says so.

To let your agents use it, tell them in their instructions: "To ask the
chat on another machine, run `tailchat chats`, then `tailchat tell`."

### Power

| You want | Popup | Shell |
|---|---|---|
| See who's up | `prefix+m` | `tailchat list` (add `--json` for scripts and agents) |
| Wake a machine | right-click › Wake up | `tailchat wake studio` |
| Keep it running, lid closed | right-click › Keep awake | `tailchat rest studio` |
| Let it sleep again | right-click › Sleep | `tailchat sleep studio` |
| Restart / shut down | right-click › Restart / Shut down, then `y` | `tailchat restart studio` |
| Add / forget a machine | | `tailchat add studio <ssh-target> [--wol MAC] [--via NAME] [--broadcast IP]`, `tailchat remove studio` |

`tailchat power studio wake` is the long form of the same commands. Every
command exits 0 on success and 1 with a one-line reason on failure, so an
agent can wake what it needs and check the result before it uses ssh.
`tailchat list --json` gives `label`, `target`, `state`, `wol`, `via`,
`broadcast` and `herdr` for each machine. A shut-down machine can't be woken
by anything; only a sleeping one can.

Keyboard only in the popup: arrows to pick, Enter for the menu, `r`
refreshes, `q` or Esc closes. If right-click does nothing in your terminal,
it isn't passing mouse clicks through; the keyboard works everywhere.

## How wake works

1. tailchat checks the machine over SSH. If it answers, it's awake: tailchat
   lights its screen and is done.
2. If not, it sends a Wake-on-LAN magic packet to the machine's wake address:
   from this machine when you share its Wi-Fi or LAN, or from the `via`
   machine when you don't. On WSL it sends through Windows, because
   the WSL VM can't broadcast on your LAN.
3. It waits up to 90 seconds for SSH to answer.

**MacBooks on Wi-Fi often ignore wake packets with the lid closed.** That's a
macOS hardware limit, not a tailchat one. For those, use **Keep awake**
before you walk away: the Mac never sleeps, so it never drops off the
network. Keep awake runs on battery too, so plug in for long stretches.

## When a machine isn't "awake"

| State | Meaning | Fix |
|---|---|---|
| `asleep / offline` | ssh got no answer | Wake it, or check its network (Tailscale, VPN, Wi-Fi) is up |
| `ssh login refused` | it answered, but your key isn't accepted | Add your key to its `~/.ssh/authorized_keys` |
| `unknown host key: ssh to it once by hand` | first connection from this machine | `ssh <target>` once and accept the key |
| `unknown host name` | the target doesn't resolve | Fix it: `tailchat add <name> <right target>`, or in herdr. A `.local` name only resolves on the same Wi-Fi |
| `tailchat is not installed there` | the machine is up, tailchat isn't | Run `install.sh` on it |

## Security

- Every command goes over the SSH access you already gave herdr. tailchat
  opens no ports and runs no daemon.
- Anyone who can SSH into a machine as you can message its chats, and those
  chats act with your permissions there. Keep SSH key-only, and don't share
  your network with people you wouldn't hand a terminal.
- A message travels as a single argument to herdr, never through a shell,
  and session ids are checked before a transcript is read.
- Machine names, SSH targets and wake addresses are checked against a strict
  allowlist before anything runs, so a hostile `machines.json` or herdr label
  can't inject SSH options or shell.
- On macOS, `tailchat setup` writes `/etc/sudoers.d/tailchat`, validated with
  `visudo -c`, covering only the four power commands above. Remove it with
  `sudo rm /etc/sudoers.d/tailchat`.

## Turn it off or remove it

- Off for now: `herdr plugin disable tailchat` (back on: `enable`).
- Gone: `herdr plugin unlink tailchat`, `rm ~/.local/bin/tailchat`, and on
  Macs `sudo rm /etc/sudoers.d/tailchat`.

## Contributing

Issues labelled
[`good first issue`](https://github.com/maledadams/tailchat/labels/good%20first%20issue)
are scoped so you can finish one in an evening. Each issue names the file to
change and the test that proves it.

```sh
python3 -m unittest discover -s tests
```

The tests drive the real popup in a pseudo-terminal, so they need nothing
installed beyond Python.

## License

MIT
