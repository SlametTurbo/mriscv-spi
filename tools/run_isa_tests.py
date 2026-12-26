#!/usr/bin/env python3
"""Runner riscv-tests (rv32ui / rv32um) untuk SoC mriscv di simulasi iverilog.

Tiap test resmi dari riscv-software-src/riscv-tests dikompilasi dengan env
pengganti (firmware/isa/riscv_test.h), dimuat ke SRAM SoC penuh
(basys3_top_isa_tb.v), lalu hasilnya dibaca dari word tohost.

Dipanggil lewat Makefile:  make isa-test [SUITE="rv32ui rv32um"] [ONLY="add lw"]
Langsung:  tools/run_isa_tests.py --suite rv32ui <semua .v RTL non-tb>
"""

import argparse
import datetime
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS_URL = "https://github.com/riscv-software-src/riscv-tests.git"
TESTS_SHA = "d11abcf43810c3f3abcb3e033d4b7de165cd07e7"   # dipin supaya hasil bisa diulang
TESTS_DIR = ROOT / "third_party" / "riscv-tests"
ENV_DIR = ROOT / "firmware" / "isa"
LDS = ROOT / "firmware" / "startup" / "link_c.ld"
TB = ROOT / "rtl" / "mriscv" / "mriscv_axi" / "impl_axi" / "basys3_top_isa_tb.v"
BUILD = ROOT / "build" / "isa"
TOHOST = 0xFFF0
PREFIX = os.environ.get("RISCV_PREFIX", "riscv64-unknown-elf")

# zifencei hanya supaya fence_i.S bisa di-assemble; instruksinya tetap di-trap core
MARCH = {"rv32ui": "rv32i_zifencei", "rv32um": "rv32im"}

# Test yang memang tidak bisa lulus di core ini, beserta alasannya. Selain
# daftar ini, semua test di suite dianggap WAJIB lulus (exit code 1 kalau tidak).
NOT_REQUIRED = {
    "rv32ui/fence_i": "Zifencei, bukan bagian RV32I dasar",
    "rv32ui/ma_data": "akses misaligned; spesifikasi membolehkan trap, tapi test butuh trap handler (CSR mtvec)",
    "rv32um/div": "pembagian tidak ada di core (hanya Zmmul)",
    "rv32um/divu": "pembagian tidak ada di core (hanya Zmmul)",
    "rv32um/rem": "pembagian tidak ada di core (hanya Zmmul)",
    "rv32um/remu": "pembagian tidak ada di core (hanya Zmmul)",
}


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw)


def fetch_tests():
    if (TESTS_DIR / "isa" / "rv32ui").is_dir():
        return
    print(f"[isa] mengambil riscv-tests {TESTS_SHA[:12]} ...")
    TESTS_DIR.mkdir(parents=True, exist_ok=True)
    run(["git", "init", "-q"], cwd=TESTS_DIR)
    run(["git", "fetch", "-q", "--depth", "1", TESTS_URL, TESTS_SHA], cwd=TESTS_DIR)
    run(["git", "checkout", "-q", "FETCH_HEAD"], cwd=TESTS_DIR)


def tests_sha():
    try:
        return run(["git", "rev-parse", "HEAD"], cwd=TESTS_DIR).stdout.strip()
    except subprocess.CalledProcessError:
        return "?"


def build_test(suite, name):
    """Compile satu test -> hex word (little-endian). Return (hex, jumlah word)."""
    out = BUILD / suite
    out.mkdir(parents=True, exist_ok=True)
    src = TESTS_DIR / "isa" / suite / f"{name}.S"
    elf, binf, hexf = out / f"{name}.elf", out / f"{name}.bin", out / f"{name}.hex"
    run([f"{PREFIX}-gcc", f"-march={MARCH[suite]}", "-mabi=ilp32",
         "-nostdlib", "-nostartfiles", "-static",
         f"-I{ENV_DIR}", f"-I{TESTS_DIR / 'isa' / 'macros' / 'scalar'}",
         "-T", str(LDS), str(src), "-o", str(elf)])
    run([f"{PREFIX}-objcopy", "-O", "binary", str(elf), str(binf)])
    with open(out / f"{name}.dump", "w") as f:
        f.write(run([f"{PREFIX}-objdump", "-d", str(elf)]).stdout)
    data = binf.read_bytes()
    data += b"\0" * (-len(data) % 4)
    if len(data) > TOHOST:
        raise RuntimeError(f"{name}: image {len(data)} byte menimpa tohost 0x{TOHOST:X}")
    words = [int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data), 4)]
    hexf.write_text("".join(f"{w:08x}\n" for w in words))
    return hexf, len(words)


def build_tb(rtl):
    BUILD.mkdir(parents=True, exist_ok=True)
    vvp = BUILD / "tb.vvp"
    srcs = [str(TB)] + [str(ROOT / r) for r in rtl]
    r = subprocess.run(["iverilog", "-g2012", "-s", "tb", "-o", str(vvp)] + srcs,
                       text=True, capture_output=True)
    if r.returncode:
        sys.exit("[isa] iverilog gagal:\n" + r.stderr)
    return vvp


def sim(vvp, hexf, words):
    r = subprocess.run(["vvp", "-n", str(vvp), f"+hex={hexf}", f"+words={words}"],
                       text=True, capture_output=True, timeout=1800)
    m = re.search(r"ISA_RESULT (\S+)(.*)", r.stdout)
    if not m:
        return "ERROR", (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
    status, rest = m.group(1), m.group(2).strip()
    return status, rest


def one(vvp, suite, name):
    key = f"{suite}/{name}"
    try:
        hexf, words = build_test(suite, name)
    except subprocess.CalledProcessError as e:
        return key, "BUILD", e.stderr.strip().splitlines()[-1] if e.stderr else str(e)
    except RuntimeError as e:
        return key, "BUILD", str(e)
    status, rest = sim(vvp, hexf, words)
    return key, status, rest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="rv32ui", help="mis. 'rv32ui rv32um'")
    ap.add_argument("--only", default="", help="nama test dipisah spasi")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("rtl", nargs="+", help="sumber RTL non-tb (dari Makefile)")
    a = ap.parse_args()

    fetch_tests()
    suites = a.suite.split()
    for s in suites:
        if s not in MARCH:
            sys.exit(f"[isa] suite '{s}' belum didukung (pilih: {' '.join(MARCH)})")
    only = set(a.only.split())
    jobs = []
    for s in suites:
        for p in sorted((TESTS_DIR / "isa" / s).glob("*.S")):
            if not only or p.stem in only:
                jobs.append((s, p.stem))
    if not jobs:
        sys.exit("[isa] tidak ada test yang cocok")

    print(f"[isa] elaborasi SoC ({len(a.rtl)} file RTL) ...")
    vvp = build_tb(a.rtl)
    print(f"[isa] menjalankan {len(jobs)} test, {a.jobs} paralel ...")
    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(lambda j: one(vvp, *j), jobs))

    rows, bad = [], []
    for key, status, rest in res:
        why = NOT_REQUIRED.get(key)
        kat = "tidak wajib" if why else "wajib"
        if not why and status != "PASS":
            bad.append(key)
        cyc = re.search(r"cycles=(\d+)", rest)
        detail = re.sub(r"\s*cycles=\d+", "", rest)
        if why:
            detail = (detail + "; " if detail else "") + why
        rows.append((key, status, cyc.group(1) if cyc else "-", kat, detail))
        print(f"  {status:8} {key:16} {detail}")

    wajib = [r for r in rows if r[3] == "wajib"]
    lulus = sum(r[1] == "PASS" for r in wajib)
    total_pass = sum(r[1] == "PASS" for r in rows)
    print(f"[isa] wajib: {lulus}/{len(wajib)} lulus, semua: {total_pass}/{len(rows)}")

    try:
        proj = run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT).stdout.strip()
        dirty = run(["git", "status", "--porcelain", "rtl"], cwd=ROOT).stdout.strip()
        proj += " + perubahan lokal rtl/" if dirty else ""
    except subprocess.CalledProcessError:
        proj = "?"
    log = ROOT / "results" / "logs" / f"isa_{'_'.join(suites)}.md"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as f:
        f.write(f"# Hasil riscv-tests {' + '.join(suites)}\n\n")
        f.write(f"- Tanggal: {datetime.date.today().isoformat()}\n")
        f.write(f"- riscv-tests: `{tests_sha()}`\n")
        f.write(f"- RTL proyek: `{proj}`\n")
        f.write("- Simulasi: iverilog, SoC penuh `basys3_top` (core 50 MHz), image dimuat langsung ke SRAM, "
                "CPU dilepas lewat frame SPI NOP\n")
        f.write(f"- Wajib: **{lulus}/{len(wajib)} lulus**; semua test: {total_pass}/{len(rows)}\n\n")
        f.write("| Test | Status | Siklus core | Kategori | Keterangan |\n|---|---|---|---|---|\n")
        for r in rows:
            f.write(f"| `{r[0]}` | {r[1]} | {r[2]} | {r[3]} | {r[4]} |\n")
    print(f"[isa] ringkasan: {log.relative_to(ROOT)}")
    if bad:
        print("[isa] GAGAL (wajib): " + " ".join(bad))
        sys.exit(1)


if __name__ == "__main__":
    main()
