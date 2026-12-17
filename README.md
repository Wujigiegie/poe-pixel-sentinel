# PoePixelSentinel · Pixel Sentinel

**English** | [简体中文](README.zh-CN.md)

> Watch any on-screen region on a timer, compare it against your samples (or read it with local OCR), and press a key automatically when the state you care about appears.

It does **not** depend on any particular game or app. The name carries "POE" because it started there, but detection only looks at screen pixels: it does **not** read game memory, inject into a process, or hook anything. If a state is visible on screen, you can trigger a keypress for it — switch to another scenario and just re-pick the region and re-capture samples; the program itself does not need to change.

- Detailed guide (English): [`使用说明_EN.md`](使用说明_EN.md)
- 详细使用说明（中文）: [`使用说明.md`](使用说明.md)

---

## What it can do

| Scenario | What to watch | On hit |
| --- | --- | --- |
| Buff ready, auto re-cast | The frame where a CD icon / number returns | Press the buff key |
| Flask / timer reaches `1` | The pixel shape of that number | Press the flask key |
| HP / mana drops low | The color exposed at the bar's end | Press the potion key |
| A buff falls off | The change at that icon slot | Press the skill key |
| A popup / prompt appears | A fixed pattern in the prompt box | Press confirm / close |
| An app outside the game | A status icon in some software | Press a shortcut |

The most typical use in PoE1 / PoE2: drink when a counter reaches `1`, or press a skill when an icon lights up — you do not have to keep staring. In another game it becomes "re-buff when a cooldown ends" or "continue when a status ends".

> A sibling of the crafting tool [poe-craft-tool](https://github.com/Wujigiegie/poe-craft-tool); the two are independent and do not depend on each other.

---

## Features

- **Up to 6 monitored groups in parallel**: each group has its own region, sample library, threshold, interval, cooldown, trigger key, and enable switch.
- **Per-group enable/disable**: keep all settings and samples, uncheck to pause that group instead of deleting it.
- **Add / remove groups**: `＋` adds a group, `－` removes the current one; removing also clears that group's samples after confirmation.
- **Screen region picker**: full-screen overlay, drag a box and release to apply; the region is remembered.
- **Multi-sample matching**: up to 6 samples per group; matching **any one** triggers, so you do not need to re-tune for several looks of the same target.
- **Three detection modes**:
  - **Template** (default): pixel similarity against your samples; OCR stays unloaded.
  - **OCR**: local Windows OCR for multi-digit values / timers; target present or absent, exact or contains match.
  - **HP Level**: red-pixel ratio against a full-HP sample; triggers when HP drops below a line.
- **Customizable hotkeys**: start, stop, show/hide can all be recorded, including combos like `ctrl+shift+1`.
- **Customizable trigger key**: combos supported.
- **Runs in the background**: the window hides after start; stopping does not pop a window or steal focus, so the game is not interrupted.
- **Recoverable window**: tray icon, `F6` show/hide, or relaunching the executable calls the existing instance forward.
- **Optional hit screenshots**: keeps the most recent 40 for reviewing false triggers.
- **Rotating log**: default startup/stop/errors only; one file 512 KB × 4, capped around 2 MB. Enable "Log every hit" to record each detection.
- **In-app language switch**: Chinese / English, applied immediately, settings preserved.

---

## Requirements

- Windows 10 / 11
- Python 3.10+ (developed on 3.13)

```bash
pip install -r requirements.txt
```

The `winrt-*` packages are optional: they are imported only when you switch to the **OCR** mode and actually recognize text. Template and HP modes work without them.

## Run

```bash
python poe_pixel_sentinel.py
```

Or double-click `启动.bat` (no console). For troubleshooting use `调试启动.bat`, which keeps the console visible.

## Four steps

1. **Select region** — click **Select Area**, drag a box over the number/icon you want to watch (frame only the target, avoid background glow and effects).
2. **Capture sample** — when the screen shows the target state, click **＋ Sample**; capture several if the target has different looks.
3. **Set trigger key** — click **Record Key** and press the key to trigger.
4. **Start** — press `F7` or click **START**; the window hides automatically.

Default hotkeys: `F7` start / `F10` stop / `F6` show-hide. All can be changed.

---

## Detection modes in detail

### Template (default)

Matches by appearance, not by reading text. Any captured sample that reaches the threshold triggers.

**Why this is the default:** both Windows OCR and RapidOCR fail on **single digit characters** — `1`, `7`, `12` come back empty; only longer strings like `12345` read normally. This is a model limitation, not a tuning issue.

Trade-off: the font, size, and position of the number must be stable. If it changes position/font, capture a few more samples to cover the looks.

### OCR (optional)

For a region that holds a string of digits, e.g. a timer like `0:47` or `1:10`. It triggers when the target text is read (or, in absent mode, when it is **not** read).

- **Direction**: target present / target absent.
- **Match mode**: **Exact** (a segment equals the target; letters ignore case) or **Contains** (target is a substring of a segment).
- **Pre-processing**: an optional advanced pre-processing chain (denoise / contrast / sharpen / Otsu binarize), off by default. When off, the lightweight path (upscale → grayscale → contrast stretch) is used; sliders stay visible but disabled.
- Single characters are still unreliable; do not use OCR to watch a single `1`.

### HP Level

Judges HP by the ratio of red pixels. Capture one full-HP sample; it triggers when the red ratio drops below the line (suggested 85–95% of full HP).

---

## Multi-group monitoring

The top bar has group tabs: `Group 1` / `Group 2` / `＋` / `－`. Each group's region, sample library, detection mode, threshold, interval, cooldown, trigger key, and enable state are saved independently.

- Up to 6 groups; tabs narrow automatically beyond 3, so `＋` / `－` stay visible.
- A group without a region is marked "none" and skipped at start, no error.
- The **enable** checkbox per group keeps all config but excludes that group from monitoring; the tab shows "disabled".
- You cannot switch / add / delete groups while monitoring — stop first to avoid corrupting state.

**Triggers are independent per group:** group 1 presses its own key on its own hit, group 2 presses its own; they do not have to match together. If two regions hit at the same time, the two keys are pressed in sequence, ~100 ms apart.

### Why screenshots do not race each other

On Windows, `ImageGrab` requests a desktop DC each time; multiple threads requesting it at once contend for GDI, and one group may get a fully black image and never hit again. All groups share **one background thread that grabs in order**: group 1 → judge → press → group 2 → judge → press. Only one screenshot runs at any moment. The UI thread's "Test" / preview also grabs, so an extra mutex queues every capture path and prevents collisions.

The cost: the more groups, the longer one round takes. A region grab is roughly 15–30 ms; six groups at the same interval take about 100–180 ms per round. **Keep the interval at or above 300 ms**; different groups can use different intervals, scheduled by the next due one, so a slow group does not drag down a fast one.

---

## Logs

The log is `logs\ocr_trigger.log`; the top-right **Log** button opens it directly.

- **Rotating**: one file 512 KB, 4 kept (including the active one), capped around 2 MB.
- **Lean by default**: only start, stop, add/remove group, errors. Every hit is not logged (an old build could write tens of thousands of lines in one session).
- **Enable to troubleshoot**: check **Log every hit** to write each hit and a detection line every 30 rounds; uncheck after debugging.

## Configuration

`ocr_trigger_config.json` is created next to the program and stores region, samples, hotkeys, thresholds, etc. It **contains absolute screen coordinates and must not be committed to a public repo** (already excluded in `.gitignore`).

## Known limits

- **The game must be windowed / borderless.** Exclusive full-screen prevents the Windows capture API from reading the frame, and the overlay cannot float above it.
- **Regions use absolute screen coordinates.** Move the window or change resolution and re-pick the region (old samples are cleared automatically when the size no longer matches).
- **One shared capture thread**: many groups with too-small intervals crowd each other; per-round cost grows roughly linearly with group count.
- **Single-character OCR is unreliable** — see above.
- Display scaling other than 100% has coordinate conversion built in, but re-pick the region after changing the scaling ratio.

## Build

Double-click `打包.bat`, or:

```bash
pyinstaller --noconfirm --clean --onefile --windowed \
  --name "PoePixelSentinel" --icon app.ico --add-data "app.ico;." \
  --collect-all customtkinter --collect-all pystray poe_pixel_sentinel.py
```

The output is a single-file `dist\` executable that does not depend on Python.

> `app.ico` must be bundled: CustomTkinter swaps the window icon to its own blue square 200 ms after creation; only calling `iconbitmap()` skips that, so a missing ico falls back to the default icon.

## Disclaimer

The tool only captures the screen locally, compares pixels, and simulates keypresses. It does not read game memory or modify game files. Some games have their own rules about automation; judge the usage scope yourself.
