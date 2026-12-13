# OTA Update Procedure – ESP32-S3 Relay 6CH

Repo: `C:\Projects\cosymate-iot-firmware`
Device folder: `devices/esp32-s3-relay-6ch`
GitHub: `narin057/cosymate-iot-firmware`

## How OTA works

- At every boot, `main.py` calls the GitHub API (`releases/latest`).
- If the release **tag** differs from the board's `version.json`, it downloads the release asset named exactly **`app.py`**, replaces the old one, saves the new version and reboots.
- Only `app.py` is updated by OTA. `main.py`, `boot.py`, `status_led.py`, `config.json` and `ca.pem` stay as they are on the board (change those over USB).

## Update checklist

1. Edit `app.py` on the PC.
2. **Test over USB in Thonny first** (a bad OTA can leave the board crash-looping).
3. Bump the version (new tag must differ from the old one).
4. Commit and push.
5. Create the GitHub release with `app.py` attached.
6. Power cycle the board and verify.

## Step 1 – Edit and test

Edit `devices\esp32-s3-relay-6ch\app.py`, then run it on the board from Thonny and check relays and MQTT.

## Step 2 – Bump the version

Use the same format as the tag, with the `v` prefix. Example for v1.0.2:

```powershell
cd C:\Projects\cosymate-iot-firmware\devices\esp32-s3-relay-6ch
Set-Content version.json '{"version": "v1.0.2", "build_date": "2026-12-13"}'
Get-Content version.json
```

## Step 3 – Commit and push

```powershell
cd C:\Projects\cosymate-iot-firmware
git status
git add devices/esp32-s3-relay-6ch
git status
git commit -m "v1.0.2: short description of the change"
git push
```

Before committing, check the staged list. `config.json` and `*.pem` must **not** appear (they are in `.gitignore`). Only `config.example.json` should be committed.

## Step 4 – Create the GitHub release

### Option A: GitHub website

1. Repo → **Releases** → **Draft a new release**
2. **Choose a tag** → type `v1.0.2` → **Create new tag on publish**
3. Title: `v1.0.2`, add a short note
4. Attach `C:\Projects\cosymate-iot-firmware\devices\esp32-s3-relay-6ch\app.py`
   (the file name must be exactly `app.py`)
5. **Publish release**

### Option B: GitHub CLI (optional, requires `gh` installed and logged in)

```powershell
cd C:\Projects\cosymate-iot-firmware
gh release create v1.0.2 devices/esp32-s3-relay-6ch/app.py --title "v1.0.2" --notes "Short description of the change"
```

## Step 5 – Update the board

Power cycle the board (or press reset). Wait about 15 seconds. The board updates itself and reboots.

Expected output if Thonny is connected:

```
Checking OTA...
Update found: v1.0.1 -> v1.0.2
Downloading...
Update OK! Rebooting...
```

Thonny may show `ConnectionError: EOF` after the reboot. This is harmless (the USB port resets). Press the reset button or replug the power.

## Verify the update

In the Thonny shell (press Stop first):

```python
print(open('version.json').read())
import os
print(os.stat('app.py')[6])
```

The version must show the new tag, and the `app.py` size must match the release asset.

## LED status colours

| Colour | Meaning |
|--------|---------|
| Purple | Starting up |
| Blue | Connecting to WiFi |
| Yellow | Syncing time (NTP) |
| Cyan | Connecting to MQTT broker |
| White | Online and ready |
| Red blinks | WiFi timeout |

## Troubleshooting

| Symptom | Likely cause / fix |
|---------|--------------------|
| `Firmware up to date.` after a new release | The tag was not changed, or the board has not rebooted since publishing |
| `Failed to check OTA, HTTP: 403` | GitHub API rate limit (60/hour per IP). Wait and retry |
| `Download failed: ...` | Network or memory problem. The old `app.py` is kept. Reboot and retry |
| `OTA Error: ...` | Check WiFi/internet. Run `import gc; gc.collect()` and reboot |
| Release has no `app.py` asset | The asset name must be exactly `app.py` |
| Stuck on yellow after power up | NTP blocked (UDP port 123) or no internet |
| Stuck on cyan after power up | TLS/MQTT error. Read `error.log` (see below) |
| Board crash-loops after an update | Reflash `app.py` over USB, then fix and release a new version |

## Reading logs from the board

`print()` output is lost when Thonny is not connected. Errors are saved to `error.log` (capped at about 8 KB). Press Stop in Thonny, then:

```python
print(open('error.log').read())
```

To clear it:

```python
import os
os.remove('error.log')
```

## Rollback

Publish a **new** release with a higher tag (for example `v1.0.3`) that contains the last good `app.py`. Do not reuse an old tag: the board only updates when the tag differs from its saved version, and it saves the tag it last installed.

## Notes

- The board clock resets to year 2000 after a power cycle. `app.py` syncs time via NTP before the TLS connection. Do not remove this.
- Keep `config.json` and `ca.pem` out of Git (already in `.gitignore`). If secrets were ever pushed, change the passwords.
- GitHub release download links redirect to another host. This works with the current `urequests` on MicroPython v1.25.0.
