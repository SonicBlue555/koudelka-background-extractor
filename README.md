# Koudelka (PSX) Background Extractor

Extracts the pre-rendered field backgrounds from the Koudelka PSX discs (4 discs)
to PNG.

No game data is included: you need your own copy of Koudelka (PSX, Japan or Italy)
to use the extractor.

```
python extract_backgrounds.py          # file dialogs: pick the disc image(s) + output folder
python extract_backgrounds.py "Koudelka (Japan) (Disc 1).bin"        # -> backgrounds/ next to the disc
python extract_backgrounds.py disc1.bin disc2.bin disc3.bin disc4.bin backgrounds
python extract_backgrounds.py <disc.bin|.img|.cue|.ccd|.iso> backgrounds --only OMO01000,AZU
python test_extract.py                                               # synthetic self-check
```

Needs Python 3 with `numpy` and `Pillow`. Accepts `.bin` / `.img` (2352-byte raw
sectors), `.cue`, `.ccd` or `.iso` disc images. Output: `backgrounds/<ROOM>.png`
(e.g. `OMO01000.png`), 320x240 RGBA — palette index 0 is transparent, so unpainted
pixels are transparent. `--only` takes room names or prefixes (`OMO01000,AZU`).

Run with no arguments for a small GUI: file dialogs pick the disc image(s) — you
can select all four discs at once — and the output folder, a progress bar shows the
extraction, and skipped rooms are written to `extract_log.txt` in the output folder
instead of the console.

## The 4 discs

Koudelka ships on four CDs, and all four JP discs carry the same 288 rooms (the MDT
files are byte-identical), so extracting any one disc gives every background. Each
disc image is scanned for `MDT\...\*.MDT` rooms and every room found is saved to the
same output folder. If a room name appears on more than one disc with different
pixels, the extra copy is saved as `<ROOM>_d<disc number>.png` and noted in
`extract_log.txt`; identical copies are not duplicated. A disc without MDT rooms is
skipped with a note in the log.

## Quick start

Get the files (clone the repo or download the zip from the Releases page) and keep the
launchers next to `extract_backgrounds.py`.

### Windows

1. Install Python 3 from [python.org](https://www.python.org/downloads/) (tick **Add
   python.exe to PATH**), then install the two packages it needs:
   ```
   pip install numpy pillow
   ```
2. Double-click **`Extract Koudelka Backgrounds.bat`** (or run `python extract_backgrounds.py`).
3. Pick your Koudelka disc image(s) (`.bin`, `.img`, `.cue`, `.ccd` or `.iso`), then
   the output folder.
4. Wait for the progress bar. The rooms are saved as `<ROOM>.png`; any skipped rooms
   are listed in `extract_log.txt` in the output folder.

You can also drag disc image(s) onto the `.bat`: with one disc it extracts straight to
a `backgrounds` folder next to the disc. The `.bat` starts the script with `pythonw`
so no console window stays open; if Python is not found it prints a message instead.

### macOS

1. Install Python 3 from [python.org](https://www.python.org/downloads/) (includes Tk),
   then run `python3 -m pip install numpy pillow`.
2. Double-click **`Extract Koudelka Backgrounds.command`** (or run
   `python3 extract_backgrounds.py`). If macOS blocks the unsigned script the first
   time, right-click it and choose **Open**.
3. Pick the disc image(s) and output folder. Dragging one disc onto the `.command`
   extracts straight to `backgrounds/` next to the disc.

### Linux

```
python3 -m pip install numpy pillow      # once
./"Extract Koudelka Backgrounds.sh"      # or: python3 extract_backgrounds.py
python3 extract_backgrounds.py disc1.bin disc2.bin disc3.bin disc4.bin backgrounds
```

The `.sh` launcher opens the same file dialogs + progress window; make it executable
if needed (`chmod +x`). Dragging a disc image onto it (or passing it as an argument)
extracts to `backgrounds/` next to the disc.

The dialog/progress mode uses Tk. On Linux it is usually a separate package (e.g.
`sudo apt install python3-tk` or `sudo dnf install python3-tkinter`); on macOS,
python.org's Python includes Tk (with Homebrew: `brew install python-tk`). Without Tk,
pass the disc(s) and output folder as arguments.

## Disc layout

- `MDT\<AREA>\<ROOM>.MDT` (288 rooms on Disc 1: AZU, BTI, DNA, DNB, GAI, HAB, HAI,
  HOU, KAI, KMA, NAI, NAK, OMO, OMO2, PAT, PAT2, SEN, SGU, SIN, SYU, SYU2, TOS, WTA,
  YKL). Each MDT is a container with 8 blocks; block 0 holds the frames, the KMC
  palettes and the mask block (tile placement table). Blocks 1-7 are walk mesh /
  sound / event data and are not needed for the backgrounds.

## Formats (reverse-engineered from the JP and IT discs)

**Container**: `mdt0` | `u32(len-12)` | `u8 toc_n` | `5a 5a 5a` | `toc_n` ×
`{u32 off, u32 size}`.

**Block 0** (`toc[0]`):

| region | contents |
|---|---|
| header | 12 bytes: `01 00 4d 4b` | `u32 size-12` | `u8 n_img` | `u8 n_pal` | `ab ab` |
| palettes | `n_pal` × 516 bytes: `KMC` | `u8 palette id` | 256 × `u16` BGR555 |
| frames | `n_img` × (16-byte prefix + 32768 bytes): 128×256, 8 bpp, index 0 = transparent |
| mask block | 12-byte header: `01 00 4d 4b` | `u16 320` | `u16 240` | `00 ab ab ab`, then body: |

Mask block body:

| offset | contents |
|---|---|
| +0x00 | `4b 4d 00 01` ("KM") | `u8` | `ab ab` |
| +0x04..+0xa4 | fixed fields |
| +0xa4 | `u16 A`, `u16 N` |
| +0xa8 | `N` × { `u16 a`, `u16 cnt`, `u8 c`, `ab ab ab` + `cnt` × 8 bytes } |
| then | node headers `[u32 idx][u32 B][u32 C][u16 count][u16 0xabab]` + `count` × 8-byte tile records |

Tile record: `[u8 page][u8 u][u8 v][u8 0xab][u16 x][u16 y]`.

- `page` = frame index (0..n_img-1); `(u, v)` = 16×16 tile position inside the
  128×256 frame; `(x, y)` = screen position (320×240).
- Palette = the KMC palette whose id equals `node C & 0xff` (not the record's page).
  `C` bit `0x10000` marks overlay nodes, bit `0x200` marks semi-transparent overlay
  nodes (flames, light glows, light shafts).
- Index-0 texels are transparent; opaque texels are last-writer-wins, nodes in file
  order. Colour: BGR555 → 8-bit via `<< 3` per channel.
- Semi-transparent nodes (`C & 0x200`) are drawn **additively** (`dst + texel`, clamped):
  the game draws those tiles with additive blending (GP0 `7E`, texpage ABR 1 = B+F), so
  their black/dark texels add nothing instead of covering the background.
- The node list starts after the KM preamble (`N` entries); `B` is not a marker.

## Known limits

- **Static frame only**: torch flames are drawn as the frame stored in the MDT; the
  runtime animation is not emulated.
- **`OMO01030`** is a blank placeholder in the game data (all-zero frame and palette):
  it extracts as a fully transparent 320x240 PNG.
- **No cameras**: the pre-rendered rooms carry the tile placement table, not an
  in-game 3D camera (the KM block holds room lighting records).
- **MDT rooms only** (320×240). The `BDT` 384×256 battle canvases are not extracted.
- No 3D characters, models, sprites or sound.
- Output PNGs are RGBA: unpainted pixels (palette index 0) stay transparent.

## License

GPL-3.0 — see LICENSE.

Koudelka was developed by Sacnoth and published by SNK (Japan) and Infogrames (Europe).
Koudelka and its characters are trademarks of their respective owners. This project is
not affiliated with or endorsed by SNK, Sacnoth or Infogrames and ships no game data.
