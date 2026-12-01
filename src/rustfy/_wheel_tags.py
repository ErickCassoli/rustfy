"""Wheel platform tags that never promise more CPU architectures than the compiled binaries hold."""

from pathlib import Path

_ELF_MACHINES = {0x3E: "x86_64", 0xB7: "arm64"}
_PE_MACHINES = {0x8664: "x86_64", 0xAA64: "arm64"}
_MACHO_CPUS = {0x01000007: "x86_64", 0x0100000C: "arm64"}
_HEADER_BYTES = 65536


def architectures(data):
    """CPU architectures named in the header of an ELF, PE or Mach-O file (empty when unknown)."""
    names = []
    if data[:4] == b"\x7fELF" and len(data) >= 20:
        names = [_ELF_MACHINES.get(int.from_bytes(data[18:20], "big" if data[5] == 2 else "little"))]
    elif data[:2] == b"MZ" and len(data) >= 0x40:
        offset = int.from_bytes(data[0x3C:0x40], "little")
        if data[offset:offset + 4] == b"PE\0\0":
            names = [_PE_MACHINES.get(int.from_bytes(data[offset + 4:offset + 6], "little"))]
    elif data[:4] == b"\xcf\xfa\xed\xfe" and len(data) >= 8:
        names = [_MACHO_CPUS.get(int.from_bytes(data[4:8], "little"))]
    elif data[:4] == b"\xca\xfe\xba\xbe" and len(data) >= 8:
        count = min(int.from_bytes(data[4:8], "big"), 8)
        names = [_MACHO_CPUS.get(int.from_bytes(data[8 + 20 * i:12 + 20 * i], "big")) for i in range(count)]
    return frozenset(name for name in names if name)


def file_architectures(path):
    with Path(path).open("rb") as file:
        return architectures(file.read(_HEADER_BYTES))


def claimed(platform_tag):
    """Architectures that a wheel platform tag promises (empty when it names none that Rustfy reads)."""
    names = set()
    for part in platform_tag.split("."):
        if part.endswith("universal2"):
            names |= {"x86_64", "arm64"}
        elif part.endswith(("x86_64", "amd64")):
            names.add("x86_64")
        elif part.endswith(("arm64", "aarch64")):
            names.add("arm64")
    return frozenset(names)


def platform_tag(computed, held, narrow=True):
    """Return the platform tag of a wheel whose binaries hold the architectures in `held`.

    A universal2 tag that setuptools derived from the interpreter becomes the architecture of a
    thin binary (`narrow=True`). A tag that someone asked for explicitly is never changed
    silently, and any tag that promises an architecture the binaries lack is an error, because
    a wheel must never promise more than it contains.
    """
    promised = claimed(computed)
    if promised <= held:
        return computed
    if narrow and computed.endswith("_universal2") and len(held) == 1:
        return computed[: -len("universal2")] + next(iter(held))
    raise ValueError(
        f"the wheel tag {computed} promises {', '.join(sorted(promised))} but the compiled binaries hold "
        f"{', '.join(sorted(held)) or 'no architecture that Rustfy can read'}"
    )
