#!/usr/bin/env python3
"""
PCE VRAM tile decoder and contact sheet generator.
Reads 65536 bytes = 2048 8x8 4bpp tiles (32 bytes each).
"""
import argparse
import struct
import zlib
import sys
import os


def read_vram(path):
    with open(path, 'rb') as f:
        data = f.read()
    if len(data) != 65536:
        print(f"Warning: expected 65536 bytes, got {len(data)}", file=sys.stderr)
    return data


def decode_tile(vram, tile_index):
    """Decode one 8x8 4bpp tile from VRAM. Returns list of 8 rows, each 8 pixel values 0-15."""
    base = tile_index * 32
    if base + 32 > len(vram):
        return [[0]*8 for _ in range(8)]
    rows = []
    for y in range(8):
        # PCE 4bpp tile layout: bytes 0-15 = bitplanes 0/1 (2 bytes per row),
        # bytes 16-31 = bitplanes 2/3 (2 bytes per row). MSB-first: bit 7 = leftmost pixel.
        p0, p1 = vram[base + 2 * y], vram[base + 2 * y + 1]
        p2, p3 = vram[base + 16 + 2 * y], vram[base + 16 + 2 * y + 1]
        row = []
        for x in range(8):
            bit = 7 - x
            val = ((p0 >> bit) & 1) | (((p1 >> bit) & 1) << 1) | (((p2 >> bit) & 1) << 2) | (((p3 >> bit) & 1) << 3)
            row.append(val)
        rows.append(row)
    return rows


def tile_has_ink(tile):
    """Return True if any pixel != 0."""
    return any(any(p != 0 for p in row) for row in tile)


def tile_to_ascii(tile):
    """Convert tile to 8 lines of '#' and '.' for --decode."""
    lines = []
    for row in tile:
        line = ''.join('#' if p != 0 else '.' for p in row)
        lines.append(line)
    return '\n'.join(lines)


def write_png(path, pixels, width, height, palette=None):
    """Write a PNG using stdlib only (zlib + struct). pixels = list of rows of palette indices."""
    if palette is None:
        # Default: dark ink on light background. 0=white, 1=black, 2-15=grays
        palette = []
        for i in range(16):
            if i == 0:
                palette.append((255, 255, 255))  # background
            elif i == 1:
                palette.append((0, 0, 0))  # ink
            else:
                v = int(255 * (1 - (i-1) / 14 * 0.8))
                palette.append((v, v, v))
    
    # Build raw image data (RGB, 3 bytes per pixel)
    raw = bytearray()
    for row in pixels:
        for idx in row:
            r, g, b = palette[idx]
            raw.extend([r, g, b])
    
    # PNG structure
    def chunk(type_, data):
        return struct.pack('>I', len(data)) + type_ + data + struct.pack('>I', zlib.crc32(type_ + data) & 0xffffffff)
    
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    plte_data = bytearray()
    for r, g, b in palette:
        plte_data.extend([r, g, b])
    
    # Compress image data with filter type 0 (none) per row
    idat_data = bytearray()
    for y in range(height):
        idat_data.append(0)  # filter type
        row_start = y * width * 3
        idat_data.extend(raw[row_start:row_start + width * 3])
    idat_compressed = zlib.compress(bytes(idat_data))
    
    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', ihdr)
    png += chunk(b'PLTE', plte_data)
    png += chunk(b'IDAT', idat_compressed)
    png += chunk(b'IEND', b'')
    
    with open(path, 'wb') as f:
        f.write(png)


def main():
    parser = argparse.ArgumentParser(description='PCE VRAM tile viewer')
    parser.add_argument('--vram', required=True, help='Path to 65536-byte VRAM binary')
    parser.add_argument('--sheet', help='Output contact sheet PNG path')
    parser.add_argument('--tile-base', type=int, default=0, help='Starting tile index')
    parser.add_argument('--count', type=int, default=2048, help='Number of tiles to render')
    parser.add_argument('--scale', type=int, default=3, help='Pixel scale factor')
    parser.add_argument('--decode', type=int, help='Decode single tile to ASCII and exit')
    args = parser.parse_args()
    
    vram = read_vram(args.vram)
    
    if args.decode is not None:
        tile = decode_tile(vram, args.decode)
        print(tile_to_ascii(tile))
        return
    
    if not args.sheet:
        parser.error('--sheet required unless --decode used')
    
    # Render contact sheet
    tiles_per_row = 64
    tile_size = 8 * args.scale
    gap = 1
    label_height = 8  # pixels for tile index label every 8 tiles
    
    total_tiles = min(args.count, 2048 - args.tile_base)
    rows_needed = (total_tiles + tiles_per_row - 1) // tiles_per_row
    
    # Calculate sheet dimensions
    sheet_width = tiles_per_row * (tile_size + gap) - gap
    # Add label rows every 8 tile rows
    label_rows = (rows_needed + 7) // 8
    sheet_height = rows_needed * (tile_size + gap) - gap + label_rows * (label_height + gap)
    
    # Create blank sheet (palette index 0 = white)
    sheet_pixels = [[0] * sheet_width for _ in range(sheet_height)]
    
    # Palette: 0=white, 1=black, 2-15=grayscale
    palette = []
    for i in range(16):
        if i == 0:
            palette.append((255, 255, 255))
        elif i == 1:
            palette.append((0, 0, 0))
        else:
            v = int(255 * (1 - (i-1) / 14 * 0.8))
            palette.append((v, v, v))
    
    # Draw tiles
    for i in range(total_tiles):
        tile_idx = args.tile_base + i
        tile = decode_tile(vram, tile_idx)
        
        row = i // tiles_per_row
        col = i % tiles_per_row
        
        # Account for label rows inserted every 8 tile rows
        label_rows_before = row // 8
        y_base = row * (tile_size + gap) + label_rows_before * (label_height + gap)
        x_base = col * (tile_size + gap)
        
        # Draw tile pixels
        for ty in range(8):
            for tx in range(8):
                val = tile[ty][tx]
                if val != 0:
                    for sy in range(args.scale):
                        for sx in range(args.scale):
                            py = y_base + ty * args.scale + sy
                            px = x_base + tx * args.scale + sx
                            if 0 <= py < sheet_height and 0 <= px < sheet_width:
                                sheet_pixels[py][px] = val
        
        # Draw tile index label every 8 tiles (at column 0 of each tile row group)
        if col == 0 and row % 8 == 0:
            label_row = row // 8
            label_y = label_row * (label_height + gap) + rows_needed * (tile_size + gap) - gap
            # Simple 5x7 font for digits 0-9
            font_5x7 = {
                '0': [0b11110, 0b10001, 0b10011, 0b10101, 0b11001, 0b10001, 0b11110],
                '1': [0b00010, 0b00110, 0b00010, 0b00010, 0b00010, 0b00010, 0b00111],
                '2': [0b11110, 0b00001, 0b00001, 0b11110, 0b10000, 0b10000, 0b11111],
                '3': [0b11110, 0b00001, 0b00001, 0b01110, 0b00001, 0b00001, 0b11110],
                '4': [0b10010, 0b10010, 0b10010, 0b11111, 0b00010, 0b00010, 0b00010],
                '5': [0b11111, 0b10000, 0b10000, 0b11110, 0b00001, 0b00001, 0b11110],
                '6': [0b01110, 0b10000, 0b10000, 0b11110, 0b10001, 0b10001, 0b01110],
                '7': [0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000],
                '8': [0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110],
                '9': [0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00010, 0b11100],
            }
            idx_str = str(tile_idx)
            lx = x_base
            for ch in idx_str:
                if ch in font_5x7:
                    glyph = font_5x7[ch]
                    for gy, bits in enumerate(glyph):
                        for gx in range(5):
                            if bits & (1 << (4 - gx)):
                                py = label_y + gy
                                px = lx + gx
                                if 0 <= py < sheet_height and 0 <= px < sheet_width:
                                    sheet_pixels[py][px] = 1
                    lx += 6
    
    write_png(args.sheet, sheet_pixels, sheet_width, sheet_height, palette)
    print(f"Wrote {args.sheet} ({sheet_width}x{sheet_height})")


if __name__ == '__main__':
    main()