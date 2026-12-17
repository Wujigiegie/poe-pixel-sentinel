# PoePixelSentinel · User Guide

> Capture a small on-screen region on a timer, judge it by the selected detection mode, and press a key automatically on a hit (e.g. drink a potion with `1`).
> Up to 6 regions run in parallel, each configured independently; a group can hold several samples and triggers when **any one** matches.

- Repo home: [`README.md`](README.md) (English) · [`README.zh-CN.md`](README.zh-CN.md) (中文)
- 中文使用说明: [`使用说明.md`](使用说明.md)

---

## 1. Launch

Three ways to run; config, samples, and logs live next to the program and are shared across them.

- **Packaged build (daily use)**: `dist\流放之路·像素哨兵.exe`, a single file with no Python dependency, portable to another machine.
- **Source**: `python poe_pixel_sentinel.py`, or double-click `启动.bat` (background, no console).
- **Debug**: double-click `调试启动.bat` to keep the console; errors show there and are written to the log. **Closing that black window kills the program directly.**

On start the window stays on top for about 2.5 s so you can confirm it launched; after that it follows the "Always on top" setting. A tray icon also appears; on Win11 it may sit in the `^` overflow area.

> If the program is already running, launching again does not open a second instance — it calls the existing window forward.

---

## 2. Layout

The interface is organized top to bottom:

1. **① Capture Region**: live preview, select / clear area, sample library, `Test`, save shot; in OCR mode the pre-processing box sits to the right.
2. **② Detection**: Template / OCR / HP Level.
3. **Parameter row**: target, threshold, interval, cooldown, trigger key, press-on-change, etc., shown per mode.
4. **Group tabs** at the top: `Group 1` / `Group 2` / `＋` / `－` to switch, add, or remove groups.
5. **Top-right**: `中` / `EN` language switch, `Log` button.

Default hotkeys: `F7` start / `F10` stop / `F6` show-hide; all recordable.

---

## 3. Four steps

### 1. Select the region

Click **Select Area**, drag a box on the dimmed screen over the number or icon you want to watch; release to apply, `Esc` cancels.

- Keep it tight: frame only the target, leave out background glow and surrounding effects, or the similarity gets diluted.
- The region is remembered and restored next launch. **Changing the region clears old samples** automatically (size mismatch makes them useless).

### 2. Capture samples (Template / HP Level)

When the screen shows the target state, click **＋ Sample** to add the frame to the library.

- Up to **6 samples** per group; thumbnails are numbered.
- **Click a thumbnail to delete** it (confirmed by a dialog); **Clear** empties the library.
- Capture more samples when the target has different looks (different base icons, outlines, bright/dark states) or slightly different font sizes.

Rule: each sample gets a similarity score; the highest score above threshold triggers. More samples do not interfere with each other.

### 3. Set the trigger key

Click **Record Key** and press the key to trigger; combos such as `ctrl+1` are supported. A conflict with a start/stop hotkey or another group's key prompts for confirmation.

### 4. Start / stop

- Click **START** or press `F7`. The window hides after start; press `F10` to bring it back.
- `F10` = **stop monitoring only**; the program keeps running, no window pops up, no focus steal.
- To see the UI or change settings: press `F6` (toggle), double-click the tray icon, or relaunch the starter script to call the old window forward.
- To fully exit: tray right-click **Quit**, or close the window.

---

## 4. Detection modes

### Template (default)

Matches by appearance, not by reading text. Any sample reaching the threshold triggers.

- **Threshold**: 0.70–0.95, score ≥ threshold triggers; default 0.80. Lower to 0.75 for jitter / outline differences; raise to 0.85 if false triggers are frequent.
- **No-match direction** (triggers when unlike every sample): scores bottom out at 0.70, so set the threshold above 0.70; keep one "normal" sample. Enable **Press on change** in no-match mode, otherwise it repeats on cooldown.

**Why Template is the default:** both Windows OCR and RapidOCR fail on **single digit characters** — `1`, `7`, `12` come back empty; only longer strings like `12345` read normally. This is a model limitation, not a tuning issue.

### OCR (optional)

For a region holding a string of digits, e.g. a timer like `0:47` or `1:10`. The OCR component loads only when you switch to OCR mode; it stays unloaded in Template mode.

- **Target**: the value to recognize.
- **Direction**:
  - **Target present**: triggers when the target is read;
  - **Target absent**: triggers when the target is **not** read (e.g. drink when not full).
- **Match mode**:
  - **Exact**: a segment equals the target exactly (letters ignore case);
  - **Contains**: the target is a substring of a segment. Note: a single digit + Contains counts `64` / `16` as present; use cautiously in absent mode.
- The threshold is **not** used in OCR mode; the result decides.
- Single characters remain unreliable; do not use OCR to watch a single `1`.

#### Pre-processing (OCR mode only)

To the right of the OCR region is the pre-processing box with a master toggle **Advanced pre-processing**, **off by default**:

- **Off (lightweight path, default)**: upscale → grayscale → contrast stretch; no denoise, sharpen, or binarize. This is the verified low-latency legacy path. The Denoise / Contrast / Sharpen / B/W controls stay visible but disabled.
- **On (enhanced path)**: denoise → contrast → sharpen → (optional) Otsu B/W.
  - **Denoise**: Gaussian radius 0–2.0, step 0.1, 0 off;
  - **Contrast**: autocontrast end-cut percent 0–5.0, step 0.5;
  - **Sharpen**: UnsharpMask strength 0–200%, step 10, 0 off;
  - **B/W (Otsu)**: hard binarize toggle, off by default (it can eat thin strokes / the last digit).
- Sliders recompute the preview live; parameters persist to the `ocr_prep` config and survive restart.
- Real-machine benchmark: lightweight pre-processing ~0.3 ms, enhanced ~0.9 ms; neither is the bottleneck. The cost is dominated by the screenshot (~48 ms) and engine recognition (~15 ms).

### HP Level

Judges HP by the ratio of red pixels. Capture one full-HP sample; it triggers when the red ratio drops below the line (suggested 85–95% of full HP).

---

## 5. Parameters

| Parameter | Description |
| --- | --- |
| Target | Used only in OCR mode; recorded only in Template / HP modes |
| Threshold | 0.3–1.0. Similar: 0.70–0.95, score ≥ triggers; no-match needs threshold ≥ 0.70, score < triggers |
| Interval | 50–10000 ms, 300–800 suggested, default 500. Faster reaction ~300; idle 1000–3000 to save CPU |
| Cooldown | 0–60000 ms, minimum gap between keypresses, default 1000 ms, anti-repeat |
| Trigger | Key pressed on hit, default `1`; recordable, combos like `ctrl+1` |
| Press on change | On: press once when state changes from miss to hit; sustained hit does not repeat. Recommended in absent / no-match modes |
| Save hit shots | Save one screenshot per hit to `shots\` (last 40 kept); off by default |
| Stay hidden | On by default: F10 stops without popping the window or stealing focus |
| Always on top | On: window stays above; off: after the 2.5 s flash it returns to normal level |
| Log every hit | Off by default. On: writes each hit, a detection line every 30 rounds, and per-stage timing; uncheck after debugging |

The start / stop / show-hide hotkeys are recorded next to their fields; a conflict prompts for confirmation.

---

## 6. Multi-group monitoring

- Up to 6 groups; each group's region, sample library, mode, threshold, interval, cooldown, trigger key, and enable state are saved independently.
- `＋` adds a group, `－` removes the current one (confirmed; its samples are deleted, other groups are unaffected).
- A group without a region is marked "none" and skipped at start, no error.
- Unchecking **enable group** keeps all config but excludes it from monitoring; the tab shows "disabled".
- You cannot switch / add / delete groups while monitoring — stop first.
- Triggers are independent: group 1 presses its own key on its own hit, group 2 its own; if both hit together, the two keys are pressed in sequence ~100 ms apart.

### Capture scheduling

All groups share one background thread that grabs in order: group 1 → judge → press → group 2 → judge → press; only one screenshot runs at a time. The UI preview / Test path queues on the same mutex. The more groups, the longer a round takes; keep the interval at or above 300 ms.

---

## 7. Logs and config

### Log

`logs\ocr_trigger.log`, opened directly from the top-right **Log** button.

- Rotating: one file 512 KB, 4 kept, capped around 2 MB.
- Lean by default: start, stop, add/remove group, errors only; hits are not logged.
- With **Log every hit** on: each hit, a detection line every 30 rounds, and per-stage timing (capture / pre-process / recognize) are written.
- If the log stops abruptly with neither a stop entry nor an error, the process was ended externally (console closed, task manager, sleep), not a code crash.

### Config

`ocr_trigger_config.json` sits next to the program and stores region, samples, hotkeys, parameters. It **contains absolute screen coordinates and must not be committed to a public repo** (excluded in `.gitignore`).

---

## 8. Known pitfalls

1. **The game must be windowed / borderless.** Exclusive full-screen blocks the Windows capture API, and the overlay cannot float above it.
2. **After hiding, only the show-hide hotkey (default F6) brings the window back** — there is no taskbar icon, only a background process. Do not set all three hotkeys to something you cannot remember.
3. **Regions use absolute screen coordinates.** Re-pick after moving the window, changing resolution, or switching monitors (old samples become invalid).
4. 125% display scaling has coordinate conversion built in; re-pick the region after changing the scaling ratio.
5. **Do not let the trigger key collide with the three hotkeys**; they interfere during monitoring.
6. Keep the interval above 300 ms; lower gives little gain and wastes CPU.
7. If the target's **outer frame / background glow** enters the box, icon flicker causes similarity swings; narrow the box to the target itself.

---

## 9. Directory

```
PoePixelSentinel\
├─ 启动.bat                  Normal launch (no console)
├─ 调试启动.bat              Debug launch (console + visible errors)
├─ poe_pixel_sentinel.py     Main program
├─ app.ico                   Window icon
├─ ocr_trigger_config.json    Config (hotkeys, region, params; generated, not committed)
├─ samples\                  Sample library (several; filenames are order)
├─ shots\                    Hit screenshots (last 40 kept)
└─ logs\ocr_trigger.log      Run log
```

## 10. Disclaimer

The tool only captures the screen locally, compares pixels, and simulates keypresses. It does not read game memory or modify game files. Some games have their own automation rules; judge the usage scope yourself.
