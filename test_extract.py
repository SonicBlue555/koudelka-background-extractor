"""Self-check for extract_backgrounds.compose_mdt on a synthetic MDT container."""
import struct

import numpy as np

import extract_backgrounds as eb


def pal(entries):
    words = [0] * 256
    for i, w in entries.items():
        words[i] = w
    return b"".join(struct.pack("<H", w) for w in words)


def build():
    # frame: 128x256 8bpp.
    #  tile (u=0,v=0)  = index 1 (red) except pixel (2,2) = index 0 (transparent)
    #  tile (u=16,v=0) = index 2 (green)
    #  tile (u=32,v=0) = index 2 (green), 2x2 block at the top-left = index 3 (black,
    #                    STP bit set), pixel (8,8) = index 0
    fr = bytearray(32768)
    for y in range(16):
        for x in range(16):
            fr[y * 128 + x] = 1
            fr[y * 128 + 16 + x] = 2
            fr[y * 128 + 32 + x] = 2
    fr[2 * 128 + 2] = 0
    for y in range(2):
        for x in range(2):
            fr[y * 128 + 32 + x] = 3
    fr[8 * 128 + 32 + 8] = 0
    body = bytearray(0xa8)
    body[0:4] = b"KM\x00\x01"
    body[4] = 1
    body[6:8] = b"\xab\xab"
    # node 0: idx=0, B=1, C=0 (palette 0, opaque), 2 records
    tables = struct.pack("<IIIHH", 0, 1, 0, 2, 0xABAB)
    tables += (struct.pack("<BBBBHH", 0, 0, 0, 0xAB, 0, 0)
               + struct.pack("<BBBBHH", 0, 16, 0, 0xAB, 16, 0))
    # node 1: idx=1, B=1, C=0x200 (additive semi-transparent overlay), 2 records
    tables += struct.pack("<IIIHH", 1, 1, 0x200, 2, 0xABAB)
    tables += (struct.pack("<BBBBHH", 0, 32, 0, 0xAB, 0, 0)
               + struct.pack("<BBBBHH", 0, 32, 0, 0xAB, 48, 0))
    mask = (b"\x01\x00MK" + struct.pack("<HH", 320, 240) + b"\x00\xab\xab\xab"
            + bytes(body) + tables)
    pal0 = b"KMC" + bytes([0]) + pal({1: 0x001F, 2: 0x03E0, 3: 0x8000})
    frame = (struct.pack("<II", 128, 256) + bytes([8, 0xAB, 0xAB, 0xAB])
             + struct.pack("<I", 32768) + bytes(fr))
    block0 = (b"\x01\x00MK" + struct.pack("<I", len(pal0) + len(frame) + len(mask))
              + bytes([1, 1]) + b"\xab\xab" + pal0 + frame + mask)
    return (b"mdt0" + struct.pack("<I", 8 + len(block0)) + bytes([1]) + b"\x5a\x5a\x5a"
            + struct.pack("<II", 20, len(block0)) + block0)


def main():
    rgba, err = eb.compose_mdt(build())
    assert err is None, err
    a = np.asarray(rgba)
    assert a.shape == (240, 320, 4), a.shape
    # node 0 (opaque): red tile at (0, 0) with index-0 hole at (2,2); green at (16, 0)
    assert tuple(a[1, 1]) == (248, 0, 0, 255), a[1, 1]
    assert tuple(a[0, 16]) == (0, 248, 0, 255), a[0, 16]
    # node 1 (additive, C=0x200) over the red tile at (0, 0):
    #   green texel -> red + green = yellow; black texel -> red unchanged;
    #   index 0 -> skipped; over the transparent hole -> green becomes opaque
    assert tuple(a[1, 1]) == (248, 0, 0, 255), a[1, 1]
    assert tuple(a[10, 10]) == (248, 248, 0, 255), a[10, 10]
    assert tuple(a[2, 2]) == (0, 248, 0, 255), a[2, 2]
    assert tuple(a[8, 8]) == (248, 0, 0, 255), a[8, 8]
    # node 1 over unpainted canvas at (48, 0): green appears, black/index-0 stay clear
    assert tuple(a[10, 58]) == (0, 248, 0, 255), a[10, 58]
    assert tuple(a[1, 49]) == (0, 0, 0, 0), a[1, 49]
    assert tuple(a[8, 56]) == (0, 0, 0, 0), a[8, 56]
    # unpainted canvas stays transparent
    assert tuple(a[100, 100]) == (0, 0, 0, 0), a[100, 100]
    # bad container -> error, not a crash
    rgba2, err2 = eb.compose_mdt(b"not an mdt")
    assert rgba2 is None and err2
    print("test_extract OK")


if __name__ == "__main__":
    main()
