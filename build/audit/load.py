"""Load an image + regions into a 64 KB CPU address space (AUDIT-1 M1).

Read-only. Nothing here knows a project address: every Monbit fact is in the
TOML config (see monbit.toml), so a second title needs a new config, not code.

Region kinds
  disc   - bytes read from a 2352-byte-sector CD image at a de-framed user-data
           offset (user-flat: sector*2048 + byte, 0 <= byte < 2048), so a
           region never depends on a raw file offset drifting with EDC/ECC.
  file   - bytes read straight out of a flat file (e.g. an installed bank blob).
"""
from __future__ import annotations

import pathlib
import tomllib

SECTOR = 2352
USER_OFF = 16
USER_SIZE = 2048


class Region:
    def __init__(self, name, cpu_base, data, bank=None, source=None):
        self.name = name
        self.cpu_base = cpu_base
        self.data = data
        self.bank = bank
        self.source = source

    @property
    def end(self):
        return self.cpu_base + len(self.data)

    def __repr__(self):
        return f"Region({self.name}, ${self.cpu_base:04X}-${self.end - 1:04X}, {len(self.data)}B)"


class CpuSpace:
    """One 64 KB view: byte + validity + owning region per CPU address."""

    def __init__(self):
        self.mem = bytearray(0x10000)
        self.valid = bytearray(0x10000)
        self.owner = [None] * 0x10000
        self.regions = []

    def add(self, region: Region):
        for k, b in enumerate(region.data):
            a = region.cpu_base + k
            if a > 0xFFFF:
                raise ValueError(f"{region.name} runs past $FFFF")
            if self.valid[a]:
                raise ValueError(
                    f"{region.name} overlaps {self.owner[a]} at ${a:04X}")
            self.mem[a] = b
            self.valid[a] = 1
            self.owner[a] = region.name
        self.regions.append(region)

    def span_ok(self, addr, n):
        if addr < 0 or addr + n > 0x10000:
            return False
        return all(self.valid[addr:addr + n])

    def region_at(self, addr):
        return self.owner[addr] if 0 <= addr <= 0xFFFF else None


def read_user(img: bytes, uoff: int, size: int) -> bytes:
    """Read `size` bytes of de-framed user data starting at user-flat `uoff`."""
    out = bytearray()
    i = uoff
    while len(out) < size:
        sec, rem = divmod(i, USER_SIZE)
        n = min(USER_SIZE - rem, size - len(out))
        base = sec * SECTOR + USER_OFF + rem
        if base + n > len(img):
            raise ValueError(f"read past end of image at user offset {i:#x}")
        out += img[base:base + n]
        i += n
    return bytes(out)


def load_config(path):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def build_space(cfg, image_key: str = "built") -> CpuSpace:
    """Materialise every configured region into one CPU space."""
    proj = cfg["project"]
    base_dir = pathlib.Path(proj.get("root", "."))
    img_path = proj["built_image" if image_key == "built" else "pristine_image"]
    img = (base_dir / img_path).read_bytes()

    space = CpuSpace()
    for name, rc in cfg.get("regions", {}).items():
        if rc["kind"] == "disc":
            data = read_user(img, int(rc["disc_user_base"]), int(rc["size"]))
            src = f"{img_path}:user {int(rc['disc_user_base']):#x}"
        elif rc["kind"] == "file":
            data = (base_dir / rc["path"]).read_bytes()
            src = rc["path"]
        else:
            raise ValueError(f"region {name}: unknown kind {rc['kind']!r}")
        space.add(Region(name, int(rc["cpu_base"]), data, rc.get("bank"), src))
    return space


def parse_addr(s):
    """'$4000' / '0x4000' / '4000' -> int. TOML addresses are written the repo's way."""
    s = str(s).strip().lower().replace("$", "0x")
    return int(s, 0)


def parse_range(s):
    a, _, b = s.partition("-")
    return parse_addr(a), parse_addr(b)


def load_symbols(path):
    """Optional BANK:ADDR LABEL file -> {addr: label} for report readability."""
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split(None, 1)
        if len(parts) != 2 or ":" not in parts[0]:
            continue
        try:
            bank_s, addr_s = parts[0].split(":", 1)
            out[int(addr_s, 16)] = parts[1].strip()
        except ValueError:
            continue
    return out
