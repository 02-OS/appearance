# 02 appearance

Desktop look and native **02 Appearance** desktop settings app for 02_OS. The 02-OS icon pack, glassmorphic dock, wallpaper, and extension set form the shared base. All three presets are shipped on the system and switchable live from the **02 Appearance** app (`02os-appearance`). They are named strictly `01`, `02`, and `03`, and all default to right-side window controls (`minimize,maximize,close`) with a live Right/Left switch inside the app.

| Theme | Chrome and layout |
| --- | --- |
| `01` | Buttons on the right, fixed bottom dock (`48px`), sharp corners (`2px`), dot indicators |
| `02` | Buttons on the right, centered floating auto-hide dock (`56px`), round corners (`12px`), dot indicators |
| `03` | Buttons on the right, full-height left dock (`40px`), balanced corners (`6px`), dash indicators |

## Desktop app (`02os-appearance`)

Open **02 Appearance** from the app grid (`Super+A`) or launcher (`Super+/`), or run `02os-appearance` from a terminal to manage:
- Live theme switching (`01`, `02`, `03`)
- Window controls position (**Right** / **Left**), Dark/Light mode, weekday clock, edge snapping, workspaces
- Dock position, auto-hide, full-edge panel mode, icon size, opacity, running indicators, utility buttons
- Interface animations, Pop Shell auto-tiling & gaps, dock hover motion, wobbly effect
- Power & Keep Awake (prevent automatic suspend on AC/battery, prevent screen blank, screen dimming)

CLI flags:
```bash
02os-appearance --apply 02              # apply theme 01, 02, or 03
02os-appearance --buttons right         # move window controls right or left
02os-appearance --keep-awake on         # prevent automatic suspend & screen blank
02os-appearance --status                # print current JSON state
```

## Install into an archiso profile

```bash
./apply.sh 02 /path/to/profile/airootfs
```

`APPEARANCE_VARIANT` is the default when the first argument is omitted. The image records the build default in `/etc/02os/appearance`, installs all three presets into `/usr/share/02os/appearance/{01,02,03}/`, and installs `/usr/local/bin/02os-appearance` plus `/usr/share/applications/02os-appearance.desktop`.

Regenerate the icon pack from `base/icon-generator/` when the mark changes. `base/02-logo.svg` is the same approved mark the boot animation uses.
