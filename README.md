# tailchat

A herdr mod that powers your linked machines from any of them: wake a sleeping
Mac, keep it running with the lid closed, put it to sleep, restart or shut it
down. Works over the same SSH links herdr already uses (Tailscale or LAN).

## Use

- `prefix+m` in herdr opens the Machines popup. Right-click a machine (or
  select it and press Enter) for: Wake up, Keep awake (screen off), Sleep,
  Restart, Shut down. Restart and Shut down ask y / n first.
- From any shell: `tailchat list`, `tailchat power mac2 sleep`.

## Install (each machine)

1. `./install.sh` puts `tailchat` in `~/.local/bin` and links the plugin.
2. Add the key to `~/.config/herdr/config.toml`:
   ```toml
   [[keys.command]]
   key = "prefix+m"
   type = "plugin_action"
   command = "tailchat.machines"
   description = "machines: wake / sleep / restart"
   ```
3. Macs only, once, with your password: `tailchat setup`. It allows exactly
   four commands without a password (`pmset -a disablesleep 0|1`,
   `shutdown -r|-h now`) and turns on wake-on-network. It prints the Mac's wake
   address.
4. Wake addresses go in `~/.config/tailchat/machines.json` on the machines that
   send the wake, keyed by herdr machine label or ssh target:
   ```json
   {"mac2": {"wol": "02:00:5e:10:00:02", "via": "home-pc"}}
   ```
   `via` is an always-on machine on the sleeping one's network that sends the
   packet for you. Leave it out when this machine is on that network itself.

Turn the mod off or on: `herdr plugin disable tailchat` / `herdr plugin enable tailchat`.

## How wake works

If the machine answers on SSH it is already awake, and tailchat lights its
screen. Otherwise it sends a Wake-on-LAN packet (from `via` when set) and waits
up to 90 s for SSH to answer. MacBooks on Wi-Fi often ignore wake packets with
the lid closed. For those, use **Keep awake** before you leave: the Mac keeps
running with the screen off and never drops off the network.

## Test

`python3 -m unittest discover -s tests` (stdlib only, Python 3.9+).
