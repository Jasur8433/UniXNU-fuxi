#!/usr/bin/env python3
"""Patch EFI/UniXNU/unixnu.toml inside an existing fuxi boot artifact from board.toml."""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib


def main() -> None:
    art_dir, out_dir, tool, shim = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
    board = tomllib.load(open("board.toml", "rb"))
    spec = board["payload"]
    line = " ".join(spec["kernel_args"])
    inst = spec["install"]
    cfg = (
        f'version = 1\n[boot]\ntimeout = {spec.get("timeout", 3)}\ndefault = "xnu"\n[kits]\nautoload = false\n'
        f'[[entry]]\nid = "xnu"\ntitle = "{spec.get("title", "UniXNU")}"\ntype = "xnu"\n'
        f'path = "Payloads/kernel.macho"\ninitrd = "Payloads/scratch-data.img"\nargs = "{line}"\n'
        f'[[entry]]\nid = "install"\ntitle = {json.dumps(inst["title"])}\n'
        f'confirm = {json.dumps(inst["confirm"])}\nconfirm_titles = {json.dumps(inst["confirm_titles"])}\n'
        f'confirm_args = {json.dumps(inst["confirm_args"])}\ntype = "xnu"\n'
        f'path = "Payloads/kernel.macho"\ninitrd = "Payloads/scratch-data.img"\nargs = "{line}"\n'
        f'[[entry]]\nid = "reset"\ntitle = "Restart"\ntype = "action"\naction = "reset"\n'
        f'[[entry]]\nid = "shutdown"\ntitle = "Power off"\ntype = "action"\naction = "shutdown"\n'
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        toml_p = tdp / "unixnu.toml"
        toml_p.write_text(cfg)
        pay = tdp / "payload.img"
        shutil.copyfile(art_dir / "payload/payload.img", pay)
        subprocess.run(["mdel", "-i", str(pay), "::/EFI/UniXNU/unixnu.toml"], check=True)
        subprocess.run(["mcopy", "-i", str(pay), str(toml_p), "::/EFI/UniXNU/unixnu.toml"], check=True)

        chunk_sz = 1048576
        hdr_s = struct.Struct("<8sQII")
        ent_s = struct.Struct("<II")
        sz = pay.stat().st_size
        cnt = (sz + chunk_sz - 1) // chunk_sz
        pk = tdp / "ramdisk.packed"
        ents = []
        with pay.open("rb") as f_in, pk.open("wb") as f_out:
            f_out.write(hdr_s.pack(b"UNXNFAT1", sz, chunk_sz, cnt))
            f_out.write(bytes(ent_s.size * cnt))
            while d := f_in.read(chunk_sz):
                (tdp / "c").write_bytes(d)
                subprocess.run([tool, "-e", "--uefi", "-q", "-o", str(tdp / "z"), str(tdp / "c")], check=True)
                z = (tdp / "z").read_bytes()
                ents.append((f_out.tell(), len(z)))
                f_out.write(z)
                f_out.write(bytes(-f_out.tell() % 8))
            f_out.seek(hdr_s.size)
            for e in ents:
                f_out.write(ent_s.pack(*e))
        pb = pk.read_bytes()
        if (-len(pb)) & 0xFFF:
            pb += b"\x00" * ((-len(pb)) & 0xFFF)
        for nm in ("boot-8gb.img", "boot-12gb.img"):
            src = (art_dir / "boot" / nm).read_bytes()
            hdr = bytearray(src[:4096])
            sig = struct.unpack_from("<I", src, 1580)[0]
            kt = src[4096 : 4096 + 4096 + 0x300000] + pb
            struct.pack_into("<I", hdr, 8, len(kt))
            rt = tdp / f"raw-{nm}"
            rt.write_bytes(bytes(hdr) + kt + b"\x00" * sig)
            subprocess.run(
                ["python3", "scripts/repack-fuxi-inplace-boot.py", str(rt), "--shim", shim, "--output", str(out_dir / nm)],
                check=True,
            )


if __name__ == "__main__":
    main()
