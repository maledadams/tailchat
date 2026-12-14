# tailchat

**Right-click a machine in your terminal and wake it up.** Or put it to sleep,
keep it running with the lid closed, restart it or shut it down, from any
other machine you own.

tailchat is a mod for [herdr](https://herdr.dev), the terminal workspace
manager built for AI coding agents. herdr already links your laptops and
desktops over SSH (Tailscale, LAN, anything). tailchat adds the missing
piece: power control. Your agents keep running on the MacBook in your bag,
and you can wake it from the desktop at home, or from anywhere you can SSH into one of your machines.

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

- **One key:** `prefix+m` in herdr opens the popup. Right-click (two-finger
  tap on a trackpad) a machine, or select it and press Enter.
- **Any machine to any machine:** macOS, Linux and Windows (through WSL).
- **Wake from anywhere:** if the target is asleep, tailchat asks an
  always-on machine on its home network to send the Wake-on-LAN packet for
  you. Works across Tailscale, where wake packets can't travel on their own.
- **Keep awake, lid closed:** the Mac keeps running with its screen off, so
  its agents, chats and SSH stay reachable. Undo it with Sleep.
- **Nothing to run in the background:** one Python file, standard library
  only, Python 3.9+. It runs only when you call it.
- **Off switch:** `herdr plugin disable tailchat`.

## Install

You need herdr 0.9+ with your machines already linked
(`herdr machine list` shows them), and Python 3 on each machine.

Do this on **every** machine you want to control or control from:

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
3. **Macs only, once, with your password:**
   ```sh
   tailchat setup
   ```
   It lets your user run exactly four commands without a password
   (`pmset -a disablesleep 0|1`, `shutdown -r now`, `shutdown -h now`), turns
   on wake-on-network, and prints the Mac's wake address. Nothing else gets
   passwordless sudo.
4. **To wake machines that are asleep**, tell the other machines their wake
   addresses in `~/.config/tailchat/machines.json`. Keys are herdr machine
   labels or SSH targets:
   ```json
   {
     "studio": {"wol": "02:00:5e:10:00:02", "via": "home-pc"}
   }
   ```
   `via` is an always-on machine on the sleeping one's network that sends the
   packet for you (any herdr machine with tailchat installed). Leave it out
   when the machine running tailchat is on that network itself.

Already awake machines need no config at all: Sleep, Keep awake, Restart and
Shut down work out of the box.

## Use

| You want | Popup | Shell |
|---|---|---|
| See who's up | `prefix+m` | `tailchat list` |
| Wake a machine | right-click › Wake up | `tailchat power studio wake` |
| Keep it running, lid closed | right-click › Keep awake | `tailchat power studio rest` |
| Let it sleep again | right-click › Sleep | `tailchat power studio sleep` |
| Restart / shut down | right-click › Restart / Shut down, then `y` | `tailchat power studio restart` |

Keyboard only: arrows to pick, Enter for the menu, `r` refreshes, `q` or Esc
closes. AI agents use the shell form, so your coding agent can wake the
machine it needs before it SSHes in.

## How wake works

1. tailchat checks the machine over SSH. If it answers, it's awake: tailchat
   lights its screen and is done.
2. If not, it sends a Wake-on-LAN magic packet to the machine's wake address,
   from the `via` machine when set. On WSL it sends through Windows, because
   the WSL VM can't broadcast on your LAN.
3. It waits up to 90 seconds for SSH to answer.

**MacBooks on Wi-Fi often ignore wake packets with the lid closed.** That's a
macOS hardware limit, not a tailchat one. For those, use **Keep awake**
before you walk away: the Mac never sleeps, so it never drops off the
network. Keep awake runs on battery too, so plug in for long stretches.

## Security

- Every command goes over the SSH access you already gave herdr. tailchat
  opens no ports and runs no daemon.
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
