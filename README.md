# Hardware Tooltip

An Omarchy bar widget that names the silicon in the machine, then stays out of the way.

Click the chip for a Power-style panel: CPU model, temperature, and per-core bars, a Fans block with each tachometer on its own row, RAM type/speed and temp, GPU name, temperature, and load, disk model, fill, and temp. It follows the active Omarchy theme. Right-click opens `btop` if you want the full TUI.

<p align="center">
  <img src="preview.gif" alt="Left-click opens the Hardware Tooltip panel; click again to close" width="360">
</p>

<p align="center">
  <img src="preview.png" alt="Hardware Tooltip click panel" width="240">
  <img src="docs/theme-night.png" alt="Hardware Tooltip after switching to a dark pink theme" width="240">
</p>

| Left click | Right click |
| --- | --- |
| CPU name, temp, per-core bars, fans, RAM type/speed/temp, GPU name/temp, storage model, fill, and temp | Launch or focus `btop` |

Load-aware status lines rotate the same way the Power panel does — idle machines loaf, busy GPUs push pixels, a local model run starts chewing context.

## Why this exists

Omarchy Quattro's bar no longer ships a glance for *what this computer is*. Other listed plugins cover adjacent jobs:

- **btop Activity** — a btop companion: launch, window mode, process sort, compact meters
- **System Stats / Vitals / Activity Monitor** — full monitors with tabs, graphs, or process control

Hardware Tooltip is the other thing: a themed click panel you can read in one look, with hardware identity on the labels, not just percentages. It is not a btop frontend.

## ASRock BC-250

Tuned for the BC-250 / Cyan Skillfish board (`1002:13fe`). Linux binds the GPU as `amdgpu`, but SMU telemetry on this cut-down Oberon part is empty, so generic AMD tools report a stuck `0%`:

| Signal | What Linux does on a BC-250 |
| --- | --- |
| `gpu_busy_percent` | node exists, `read()` returns `ENOTSUPP` |
| `gpu_metrics` `average_gfx_activity` | stays `0xFFFF` |
| `radeontop` | unknown card, stuck `0%` |
| DIMM / SPD | none — 16 GB soldered GDDR6, `dmidecode` / `inxi` show type `N/A` and a `1750 MT/s` command clock |

This widget:

- samples GPU load from `/proc/*/fdinfo` `drm-engine-*` time (Render/3D) instead of the broken busy node
- labels memory as **GDDR6 14000 MT/s** from the published 14 Gbps-per-pin spec, not the command clock

Ordinary Radeons still use `gpu_busy_percent`. Intel uses DRM fdinfo / RC6. NVIDIA uses `nvidia-smi` only while some process already has the device open, so an idle hybrid card can stay suspended.

The 16 GB of unified memory is soldered GDDR6, not DIMMs, so `dmidecode` / `inxi` report `type: N/A` (the panel used to show a lone **N**) and a single `1750 MT/s` command clock. There is no SPD to read. On PCI `1002:13fe` / DMI `BC-250` the widget uses the published 14 Gbps-per-pin spec as **GDDR6 14000 MT/s**.

## Install

Plugins run as unsandboxed code inside `omarchy-shell`. Only add repos you trust. No sudo or pkexec is required.

```bash
omarchy plugin add https://github.com/IM0001GT/omarchy-hw-tooltip --enable
```

That clones into `~/.config/omarchy/plugins/im0001gt.hw-tooltip/`, validates the manifest, and can drop the widget on the right side of the bar, next to Power.

Intel and AMD need no extra packages. NVIDIA GPU load uses `nvidia-smi` from `nvidia-utils`, which Omarchy already ships with the NVIDIA driver stack. If that tool is missing on NVIDIA hardware, the widget shows it on the GPU line and sends one desktop notice. The widget still works without it; GPU load just reads `n/a`.

## Use

- **Left click** the chip — panel with CPU, fans, memory, GPU, and storage
- **Right click** — launch or focus `btop`
- Click the chip again, or anywhere outside, to close

The panel sizes itself to the hardware in the machine: more CPU threads add columns and height, extra disks grow the storage block, and the card still stops at the screen edge. On a 16-core / 32-thread desktop the thread grid uses four columns so Memory, GPU, and Storage stay on screen.

Move it with `omarchy bar move im0001gt.hw-tooltip`.

## Settings

Fans are their own block, under the CPU cores, in the same style as Memory, GPU, and Storage. Each tachometer is a compact row: a name on the left, RPM on the right. An NVIDIA fan shows the card's percent instead, because the driver reports fan speed that way. Several fans share the block and, from six up, sit in two columns so the card stays the same width.

Every fan the kernel publishes is listed, including one sitting at 0 RPM.

- **Rename** — click the name on a fan row, or on a name in the picker. Enter keeps the new label, Escape leaves it. An empty name restores the kernel label (`CPU Fan`, `fan2`, …). Names are stored in `fanNames`. Paste is read outside the shell and kept to 32 characters.
- **Show / hide** — click the fan icon on the Fans heading. Each discovered input gets a toggle. Off writes that fan into `ignoreFans`; on takes it out. Click a name in that list to rename it. The CLI still works if you would rather edit the list by hand.

### See the fan names

The panel shows speeds. The setting wants a name like `it8613/fan3`. Print every name on the machine:

```bash
for hw in /sys/class/hwmon/hwmon*; do
  name=$(<"$hw/name") || continue
  for input in "$hw"/fan*_input; do
    [ -r "$input" ] || continue
    n=${input##*/fan}
    n=${n%_input}
    rpm=$(<"$input")
    label=""
    [ -r "${input%_input}_label" ] && label=$(<"${input%_input}_label")
    printf '%s/fan%s\t%s RPM\t%s\n' "$name" "$n" "$rpm" "$label"
  done
done
```

A line looks like `it8613/fan3    0 RPM`. The word before the slash is the chip name, the same prefix `sensors` prints. That name still matches after Linux renumbers `hwmon0` and `hwmon1` on the next boot.

### Hide fans

Click the fan icon on the Fans heading and flip the toggle off. `ignoreFans` is the list of fans to leave out. You can also set the whole list:

```bash
omarchy bar set im0001gt.hw-tooltip ignoreFans '["it8613/fan3"]' --json
```

The widget entry in `~/.config/omarchy/shell.json` then reads:

```json
{ "id": "im0001gt.hw-tooltip", "ignoreFans": ["it8613/fan3"] }
```

To hide more than one, list every fan that should stay hidden. The command replaces the whole list:

```bash
omarchy bar set im0001gt.hw-tooltip ignoreFans '["it8613/fan3", "nct6798/fan5"]' --json
```

A name can be a shell glob. `*/fan3` hides fan3 on every chip. `nct6798/fan[5-7]` hides a range. Matching ignores case.

See the saved list:

```bash
omarchy bar get im0001gt.hw-tooltip ignoreFans
```

The panel follows the file when `shell.json` is saved.

### Show fans again

Click the fan icon and flip the toggle on, or leave in the list only the fans that should stay hidden. To show every fan:

```bash
omarchy bar set im0001gt.hw-tooltip ignoreFans '[]' --json
```

A fan that has spun down to 0 RPM stays in the Fans block until its name is in `ignoreFans`.

### Rename fans

Click the name on a row, or on a name in the picker, type, and press Enter. Clear the field and press Enter to restore the kernel label. The widget entry then includes a map:

```json
{ "id": "im0001gt.hw-tooltip", "fanNames": { "dell_ddv/fan1": "CPU", "dell_ddv/fan2": "GPU" } }
```

Same from the CLI:

```bash
omarchy bar set im0001gt.hw-tooltip fanNames '{"dell_ddv/fan1":"CPU","dell_ddv/fan2":"GPU"}' --json
```

On a hybrid laptop, `nvidia-smi` is queried only while some process already has `/dev/nvidia0` open. An idle discrete NVIDIA card can stay in runtime suspend. The one-time name lookup still calls `nvidia-smi` when the hardware cache is first built.

## Update

```bash
omarchy plugin update im0001gt.hw-tooltip --yes
omarchy restart shell
```

`omarchy plugin update` only fast-forwards the git checkout. Quickshell can keep the previous QML in memory until the shell restarts.

## Uninstall

```bash
omarchy plugin remove im0001gt.hw-tooltip
```

## Requirements

- [Omarchy](https://omarchy.org/) with the shell plugin CLI (`omarchy plugin add`)
- `btop` and `jq` (already on Omarchy)
- Optional `nvidia-utils`, only if `nvidia-smi` is missing (Omarchy usually already has it)

| GPU | Extra package | How load is read |
| --- | --- | --- |
| Intel | none | DRM fdinfo engine busy (`drm-engine-*` on i915, `drm-cycles-*` on xe), then RC6 / GT idle residency. No `kernel.perf_event_paranoid` change |
| NVIDIA | `nvidia-utils` | `nvidia-smi`, and only while some process has the NVIDIA device open |
| AMD | none | `gpu_busy_percent`. If that node is missing or `ENOTSUPP` (BC-250), DRM fdinfo engine time |

Hybrid laptops and multi-GPU desktops list each card the same way storage lists each mount: name, load, and one headline temperature.

## Temperatures

Each device in the panel shows one headline temperature when the kernel exposes it: CPU package / Tctl, GPU junction (AMD) or GPU die, a DIMM/SODIMM reading, and NVMe Composite (or the drive's primary sensor). Extra per-core, per-junction, and ambient/wifi/battery sensors stay out of the tooltip.

`k10temp` and `coretemp` win when the kernel has bound them. Newer AMD CPUs that the running kernel has not taught `k10temp` about leave Tctl missing, so the older package readouts never appear. Ryzen AI 400 (Gorgon Point, PCI `1022:114b`) is one of those. The firmware still publishes the package as an `acpitz` zone whose critical trip sits on the CPU limit (105°C on the Ryzen AI 7 445). The tooltip uses that zone, and an embedded-controller sensor labeled CPU when the zone is absent. A chassis or skin zone, whose trip is much lower, stays out.

## Layout

```text
manifest.json          Omarchy plugin manifest (must live at repo root)
HardwareTooltip.qml    Bar icon + click panel
preview.gif            README demo
preview.png            Marketplace still (teal theme)
docs/theme-night.png   Same panel after a theme change
scripts/system-usage   CPU / RAM / GPU / disk sampler
scripts/hw_tooltip.py  Intel xe load + headline temperatures
tests/test_hw_tooltip.py
```

The repo root **is** the plugin. That is what `omarchy plugin add` and `omarchy plugin validate` expect.

## Credits

- [pisolutions-es](https://github.com/pisolutions-es) — Intel xe GPU load from fdinfo cycles and GT idle residency
- [hlasensky](https://github.com/hlasensky) — CPU and GPU temperature display
- [jotapesse](https://github.com/jotapesse) — memory and storage temperatures
- [wszaq](https://github.com/wszaq) — live stats when the panel is embedded on the wallpaper
- [ssamartzis](https://github.com/ssamartzis) — fan speeds and `ignoreFans`
- [zednaked](https://github.com/zednaked) — leave a suspended NVIDIA card asleep

## License

MIT. See [LICENSE](LICENSE).
