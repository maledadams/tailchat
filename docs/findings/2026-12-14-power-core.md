---
area: personal
created: 2026-12-14
description: Hostile QA findings for tailchat's power core and herdr popup, as instructions for the next fix round
status: open
title: Power Core QA Findings
type: reference
author: lucia
---

# Power core + herdr popup: QA findings

Already fixed in `1fbe4b4`, each with a test: remote replies now name the
machine; a typo'd wake address, an unsafe relay or an unsafe herdr target
returns a message instead of killing the popup worker (it used to hang on
"busy" forever); a `machines.json` that is not an object of objects stops
with its path instead of a traceback.

## Errors

None open.

## Latent risks and holes

1. **Wake-on-LAN on a lid-closed Mac is unproven.** Run `tailchat setup` on
   mac2, close its lid on the charger, let it sleep, then from the PC run
   `tailchat power mac2 wake`. If it does not come back within 90 s, the
   answer for that Mac is Keep awake; write that into the README's
   "How wake works" section. Proof: the live run's output.
2. **The PC is the only wake relay.** If the PC is off or asleep, neither
   Mac can wake the other. Make `wake` say "relay home-pc is offline"
   when the relay's ssh fails, not the generic "could not send"
   (`tailchat.py:121`). Test: relay `run` returning 255 gives that message.
3. **Private Wi-Fi address can rotate the Mac's wake address.** If macOS
   changes en0's address for the home network, `machines.json` goes stale
   and wakes silently fail. Turn "Private Wi-Fi address" off for the home
   network on both Macs, and have `tailchat setup` say to.
4. **Keep awake has no way back on its own.** A Mac left in Keep awake in a
   bag runs until the battery dies. See missing feature 2.

## Polish

1. **The popup does not scroll.** Past about 10 machines, rows fall off the
   bottom of the 14-row popup and the selection goes off screen
   (`tailchat.py:293`). Keep the selected row in view. Test: 20 machines in
   the pty popup, arrow down 15 times, the 15th label is on screen.

## Missing features

1. **Back up tailchat.** It has no GitHub remote; it lives only on the three
   machines. Create a private `maledadams/tailchat` repo and push `main`.
2. **Show and limit Keep awake.** `tailchat list` and the popup show
   "kept awake" when `pmset -g` reports `SleepDisabled 1`, and a launchd
   check turns it off below 20% battery on battery power. Tests: `local_plan`
   for the status read, and the battery rule as a pure function with the
   percentage injected.
