---
name: windows-pc-troubleshooting
description: Diagnose and fix Windows PC problems - slow PC, no sound, Wi-Fi/Bluetooth issues, app not opening, disk full, high GPU/CPU, drivers, game lag. Use for "PC slow hai", "awaz nahi aa rahi", "wifi nahi chal raha", "app open nahi ho rahi", "disk full", "lag".
---
# Windows troubleshooting

## Method (safe steps first, explain each)
1. Look before guessing: `win_look`/`look_at_screen` for error messages; ask nothing the screen can show.
2. Open the right settings page instantly (skills): "sound settings", "wifi settings", "bluetooth settings", "display settings",
   "storage settings" (ms-settings pages) - in the background.
3. Common fixes in order:
   - No sound: right output device selected? volume/mute (media keys)? app volume in Volume mixer? restart the app.
   - Wi-Fi/Bluetooth: toggle off/on, forget + reconnect, airplane mode off, restart the adapter.
   - Slow/lag: what uses CPU/GPU/RAM (Task Manager), close heavy apps, free disk space (>10% free), power mode "Best performance".
   - Disk full: Storage settings > Temporary files, Downloads, old installers; tell the user what is big before deleting.
   - App won't open: restart it, run once as admin, reinstall; check for an error dialog with win_look.
4. After each fix, check it worked (look again) before moving on.

## Never
Delete user files, change BIOS, or edit the registry without telling the user exactly what and why first.
