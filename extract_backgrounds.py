#!/usr/bin/env python3
"""Extract Koudelka (PSX) room backgrounds to PNG.

Usage:
    python extract_backgrounds.py <disc1> [<disc2> ...] [<output_folder>] [--only OMO01000,AZU]
    python extract_backgrounds.py          (no arguments: file dialogs pick the disc image(s) + output folder)
                                           (one disc argument: extracts to backgrounds/ next to the disc)

Accepts .bin / .img (raw 2352-byte sectors), .cue, .ccd and .iso disc images.
Each disc is scanned for MDT/.../*.MDT rooms; every room is composited from its
MDT container alone (frames + KMC palettes + the tile placement table in the
mask block) and saved as <ROOM>.png (320x240 RGBA, index-0 texels transparent).
With several discs (Koudelka has 4), rooms from all discs go to the same output
folder; a room that appears on more than one disc with different pixels gets a
_d<disc number> suffix. Skipped rooms are written to extract_log.txt.

Format notes (validated on Disc 1, JP and IT; all 288 rooms compose):
  Container: 'mdt0' | u32(len-12) | u8 toc_n | 5a 5a 5a | toc_n x {u32 off, u32 size}.
  Block 0 (toc[0]):
    12-byte header: 01 00 4d 4b | u32 size-12 | u8 n_img | u8 n_pal | ab ab
    n_pal x 516-byte KMC palettes: 'KMC' | u8 palette id | 256 x u16 BGR555
    n_img x (16-byte prefix + 32768 bytes): 128x256 8bpp, index 0 = transparent
    mask block: 12-byte header (01 00 4d 4b | u16 320 | u16 240 | 00 ab ab ab) + body:
      +0x00  'KM\\x00\\x01' | u8 | ab ab
      +0x04  fixed fields up to +0xa4
      +0xa4  u16 A, u16 N
      +0xa8  N x { u16 a, u16 cnt, u8 c, ab ab ab + cnt x 8 bytes }
      then   node headers [u32 idx][u32 B][u32 C][u16 count][u16 abab]
             + count x 8-byte tile records [u8 page][u8 u][u8 v][u8 0xab][u16 x][u16 y]
  Tile: 16x16 from frame[page] at (u, v) -> screen (x, y); palette = KMC palette
  whose id == (node C & 0xff); index-0 texels transparent; opaque last-writer-wins,
  nodes in file order. Colour: BGR555 -> 8-bit via << 3 per channel.
"""
import os
import struct
import sys

import numpy as np
from PIL import Image

RAW_SECTOR = 2352
RAW_DATA_OFF = 24
SECTOR = 2048
W, H = 320, 240
FRAME_SIZE = 32784
PX = 32768
DISC_EXTS = (".bin", ".img", ".iso", ".cue", ".ccd")


class Disc:
    """PSX disc image (.bin/.img raw 2352, .cue, .ccd, .iso): ISO9660 walk + de-sectorized reads."""

    def __init__(self, path):
        path = self._resolve(path)
        self.path = path
        self._f = open(path, "rb")
        self._ss, self._off = self._layout()
        self._f.seek(16 * self._ss + self._off)
        pvd = self._f.read(SECTOR)
        root = pvd[156:156 + 34]
        self._root = (struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0])
        self._mdts = None

    @staticmethod
    def _resolve(path):
        low = path.lower()
        base = os.path.dirname(path)
        if low.endswith(".ccd"):
            cand = path[:-4] + ".img"
            if os.path.isfile(cand):
                return cand
            stem = os.path.basename(path)[:-4].lower()
            for fn in os.listdir(base or "."):
                if fn.lower() == stem + ".img":
                    return os.path.join(base, fn)
            raise ValueError("no .img next to %s" % os.path.basename(path))
        if not low.endswith(".cue"):
            return path
        with open(path, "r", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.upper().startswith("FILE "):
                    rest = line[5:].lstrip()
                    name = rest.split('"')[1] if rest.startswith('"') else rest.split()[0]
                    cand = os.path.join(base, name)
                    if not os.path.isfile(cand):
                        # Windows-authored cues may use backslashes or different case
                        alt = os.path.join(base, name.replace("\\", "/"))
                        cand = alt if os.path.isfile(alt) else os.path.join(
                            base, next((fn for fn in os.listdir(base)
                                        if fn.lower() == os.path.basename(alt).lower()), ""))
                    if os.path.isfile(cand):
                        return cand
        raise ValueError("no disc image referenced by %s" % os.path.basename(path))

    def _layout(self):
        for ss, off in ((RAW_SECTOR, RAW_DATA_OFF), (RAW_SECTOR, 16), (SECTOR, 0)):
            self._f.seek(16 * ss + off + 1)
            if self._f.read(5) == b"CD001":
                return ss, off
        raise ValueError("not an ISO9660 disc image")

    def read(self, lba, size):
        out = bytearray()
        for i in range((size + SECTOR - 1) // SECTOR):
            self._f.seek((lba + i) * self._ss + self._off)
            out += self._f.read(min(SECTOR, size - SECTOR * i))
        return bytes(out[:size])

    def _walk(self, lba, size, prefix, out):
        data = self.read(lba, size)
        pos = 0
        while pos + 33 <= len(data):
            rl = data[pos]
            if rl == 0:
                pos = (pos // SECTOR + 1) * SECTOR
                continue
            if pos + rl > len(data) or rl < 33:
                break
            rec = data[pos:pos + rl]
            name = rec[33:33 + rec[32]]
            if name not in (b"\x00", b"\x01"):
                nm = name.decode("latin1").split(";")[0]
                lba2, sz2 = struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0]
                if rec[25] & 2:
                    self._walk(lba2, sz2, prefix + nm + "/", out)
                elif nm.upper().endswith(".MDT"):
                    out.append((prefix + nm, lba2, sz2))
            pos += rl

    def mdts(self):
        """[(relpath, lba, size)] for every .MDT file on the disc, sorted by path."""
        if self._mdts is None:
            out = []
            self._walk(self._root[0], self._root[1], "", out)
            out.sort(key=lambda x: x[0])
            self._mdts = out
        return self._mdts

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass


def toc(buf):
    n = buf[8]
    return [(struct.unpack_from("<I", buf, 12 + 8 * i)[0],
             struct.unpack_from("<I", buf, 16 + 8 * i)[0]) for i in range(n)]


def clut(entries):
    """KMC palette (256 x u16 BGR555) -> (256, 3) uint8 RGB."""
    t = np.frombuffer(entries, dtype="<u2", count=256).astype(np.uint32)
    lut = np.empty((256, 3), dtype=np.uint8)
    lut[:, 0] = ((t & 31) << 3).astype(np.uint8)
    lut[:, 1] = (((t >> 5) & 31) << 3).astype(np.uint8)
    lut[:, 2] = (((t >> 10) & 31) << 3).astype(np.uint8)
    return lut


def parse_mdt(buf):
    """Parse an MDT container -> (n_img, n_pal, pals, frames, nodes); raises ValueError."""
    if len(buf) < 20 or buf[:4] not in (b"mdt0", b"bdt0") \
            or struct.unpack_from("<I", buf, 4)[0] != len(buf) - 12:
        raise ValueError("not an MDT container")
    o0, s0 = toc(buf)[0]
    n_img, n_pal = buf[o0 + 8], buf[o0 + 9]
    if buf[o0:o0 + 4] != b"\x01\x00MK":
        raise ValueError("bad block0 tag")
    pals = []
    for k in range(n_pal):
        rec = buf[o0 + 12 + 516 * k:o0 + 12 + 516 * k + 516]
        if rec[:3] != b"KMC":
            raise ValueError("bad palette %d" % k)
        pals.append((rec[3], rec[4:516]))
    fs = o0 + 12 + 516 * n_pal
    frames = []
    for k in range(n_img):
        rec = buf[fs + k * FRAME_SIZE: fs + (k + 1) * FRAME_SIZE]
        if (len(rec) != FRAME_SIZE or rec[0:4] != b"\x80\x00\x00\x00"
                or rec[4:8] != b"\x00\x01\x00\x00" or rec[8] != 8):
            raise ValueError("bad frame %d prefix" % k)
        frames.append(rec[16:16 + PX])
    mask_off = fs + FRAME_SIZE * n_img
    mask = buf[mask_off:o0 + s0]
    if len(mask) < 12 + 0xa8 or mask[:4] != b"\x01\x00MK":
        raise ValueError("no mask block")
    body = mask[12:]
    if body[:4] != b"KM\x00\x01":
        raise ValueError("no KM block")
    o = 0xa8
    for _ in range(struct.unpack_from("<H", body, 0xa6)[0]):
        if o + 8 > len(body):
            raise ValueError("KM preamble overrun")
        o += 8 + struct.unpack_from("<H", body, o + 2)[0] * 8
    nodes = []
    while o + 16 <= len(body):
        idx, _b, C, cnt = struct.unpack_from("<IIIH", body, o)
        if body[o + 14:o + 16] != b"\xab\xab" or o + 16 + cnt * 8 > len(body):
            break
        nodes.append((idx, C, cnt, mask_off + 12 + o + 16))
        o += 16 + cnt * 8
    if not nodes:
        raise ValueError("no tile nodes")
    return n_img, n_pal, pals, frames, nodes


def compose_mdt(buf):
    """Compose the 320x240 RGBA room background. Returns (rgba uint8 HxWx4, None) or (None, error)."""
    try:
        n_img, _n_pal, pals, frames, nodes = parse_mdt(buf)
    except Exception as e:
        return None, str(e)
    luts = {pid: clut(e) for pid, e in pals}
    first = luts[min(luts)] if luts else None
    fr = [np.frombuffer(f, dtype=np.uint8).reshape(256, 128) for f in frames]
    out = np.zeros((H, W, 4), dtype=np.uint8)
    for _idx, C, cnt, ro in nodes:
        lut = luts.get(C & 0xFF, first)
        if lut is None:
            continue
        additive = bool(C & 0x200)
        for k in range(cnt):
            p = ro + 8 * k
            page, u, v = buf[p], buf[p + 1], buf[p + 2]
            x, y = struct.unpack_from("<HH", buf, p + 4)
            if page >= n_img or u + 16 > 128 or v + 16 > 256 or x >= W or y >= H:
                continue
            tile = fr[page][v:v + 16, u:u + 16]
            h, w = min(16, H - y), min(16, W - x)
            t = tile[:h, :w]
            m = t != 0
            reg = out[y:y + h, x:x + w]
            if additive:
                # C & 0x200: semi-transparent overlay (flames, light glows, light shafts).
                # The game draws these tiles additively (GP0 7E, texpage ABR 1 = B+F), so
                # dark/black texels add nothing instead of covering the background.
                add = lut[t] * m[:, :, None]
                reg[:, :, :3] = np.minimum(255, reg[:, :, :3].astype(np.uint16) + add).astype(np.uint8)
                reg[m & add.any(axis=2), 3] = 255
            else:
                reg[m, :3] = lut[t][m]
                reg[m, 3] = 255
    return out, None


def _ask_paths():
    """File dialogs for the disc image(s) and output folder; (None, None) if cancelled."""
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    try:
        discs = filedialog.askopenfilenames(
            title="Select the Koudelka disc image(s) - Disc 1..4",
            filetypes=[("PSX disc image", "*.bin *.img *.iso *.cue *.ccd"), ("All files", "*.*")])
        if not discs:
            return None, None
        out = filedialog.askdirectory(title="Select the output folder for the backgrounds")
        return list(discs), out or None
    finally:
        root.destroy()


def _message(text, error=False):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        try:
            (messagebox.showerror if error else messagebox.showinfo)(
                "Koudelka Background Extractor", text)
        finally:
            root.destroy()
    except Exception:
        print(text)


def _progress_ui():
    """Progress window for the GUI run; returns (root, progress callback)."""
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title("Koudelka Background Extractor")
    root.resizable(False, False)
    label = ttk.Label(root, text="Extracting...", padding=(14, 10))
    label.pack()
    bar = ttk.Progressbar(root, maximum=1, length=360, mode="determinate")
    bar.pack(padx=14, pady=(0, 14))

    def progress(done, total, name):
        bar["maximum"] = max(total, 1)
        bar["value"] = done
        label.config(text="Extracting %d / %d  (%s)" % (done, total, name))
        try:
            root.update()
        except Exception:
            pass

    return root, progress


def _only_match(stem, only):
    if only is None:
        return True
    q = stem.lower()
    return any(q == o or q.startswith(o) for o in only)


def extract(disc_paths, out_dir, only=None, progress=None, quiet=False):
    """Extract rooms from the given disc images to out_dir; writes extract_log.txt.
    Returns (ok, skipped, log_path)."""
    os.makedirs(out_dir, exist_ok=True)
    log = []
    discs = []
    rooms = []
    for di, dp in enumerate(disc_paths, 1):
        try:
            disc = Disc(dp)
        except Exception as e:
            line = "disc %d (%s) skipped: %s" % (di, os.path.basename(dp), e)
            log.append(line)
            if not quiet:
                print(line)
            continue
        discs.append(disc)
        mdts = disc.mdts()
        if not mdts:
            log.append("disc %d (%s): no MDT rooms" % (di, os.path.basename(dp)))
        for rel, lba, sz in mdts:
            stem = os.path.splitext(os.path.basename(rel))[0]
            if _only_match(stem, only):
                rooms.append((di, disc, stem, rel, lba, sz))
    total = len(rooms)
    ok = skipped = done = 0
    seen = {}  # stem -> (rgba, disc index)
    for di, disc, stem, rel, lba, sz in rooms:
        line = None
        try:
            rgba, err = compose_mdt(disc.read(lba, sz))
        except Exception as e:
            rgba, err = None, repr(e)
        if rgba is None:
            skipped += 1
            line = "%s skipped: %s" % (stem, err)
        elif stem in seen:
            if not np.array_equal(seen[stem][0], rgba):
                name = "%s_d%d.png" % (stem, di)
                Image.fromarray(rgba, "RGBA").save(os.path.join(out_dir, name))
                line = "%s differs from disc %d copy -> %s" % (stem, seen[stem][1], name)
                ok += 1
        else:
            seen[stem] = (rgba, di)
            Image.fromarray(rgba, "RGBA").save(os.path.join(out_dir, stem + ".png"))
            ok += 1
        if line is not None:
            log.append(line)
            if not quiet:
                print(line)
        done += 1
        if progress is not None:
            progress(done, total, stem)
    for d in discs:
        d.close()
    summary = "extracted %d rooms (%d skipped) from %d disc(s) -> %s" % (ok, skipped, len(discs), out_dir)
    log.append(summary)
    log_path = os.path.join(out_dir, "extract_log.txt")
    with open(log_path, "w", encoding="utf-8") as f:
        f.write("\n".join(log) + "\n")
    return ok, skipped, log_path


def main(argv):
    args, only, out_opt = [], None, None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            print(__doc__)
            return 0
        if a in ("-o", "--out") and i + 1 < len(argv):
            out_opt = argv[i + 1]
            i += 2
            continue
        if a.startswith("--out="):
            out_opt = a.split("=", 1)[1]
        elif a == "--only" and i + 1 < len(argv):
            only = [x.strip().lower() for x in argv[i + 1].split(",") if x.strip()]
            i += 2
            continue
        elif a.startswith("--only="):
            only = [x.strip().lower() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif not a.startswith("--"):
            args.append(a)
        i += 1
    discs, out_dir = [], out_opt
    for a in args:
        if os.path.isdir(a):
            out_dir = a
        elif a.lower().endswith(DISC_EXTS) or os.path.splitext(a)[1]:
            discs.append(a)
        else:
            out_dir = a
    gui = False
    if not discs:
        if len(argv) > 1:
            print(__doc__)
            return 1
        try:
            discs, out_dir = _ask_paths()
        except Exception as e:
            print("Cannot open file dialogs (%s); pass <disc> [<disc> ...] [<output_folder>]." % e)
            print(__doc__)
            return 1
        if not discs or not out_dir:
            return 0
        gui = True
    elif out_dir is None:
        out_dir = os.path.join(os.path.dirname(os.path.abspath(discs[0])), "backgrounds")
        gui = True
    if gui:
        try:
            root, progress = _progress_ui()
        except Exception:
            root, progress = None, None
        try:
            ok, skipped, log_path = extract(discs, out_dir, only, progress=progress, quiet=True)
        except Exception as e:
            if root is not None:
                root.destroy()
            _message("Extraction failed:\n%s" % e, error=True)
            return 1
        if root is not None:
            root.destroy()
        _message("Extracted %d rooms (%d skipped)\nLog: %s" % (ok, skipped, log_path))
        return 0
    ok, skipped, log_path = extract(discs, out_dir, only)
    print("extracted %d rooms (%d skipped) -> %s" % (ok, skipped, out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
