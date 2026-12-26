"""读取用户在本机指定的 ZemaxData 或原始 ZIP。只开放数据目录中的登记项。"""

import os
import re
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import numpy as np


def decode(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if raw[1:2] == b"\x00":
        return raw.decode("utf-16-le")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _allowed(name):
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or len(path.parts) < 2:
        return False
    return ((path.parts[0].casefold() == "samples" and path.suffix.lower() == ".zmx")
            or (len(path.parts) == 2 and path.parts[0].lower() == "glasscat"
                and path.suffix.lower() == ".agf")
            or name.lower() == "coatings/coating.dat")


@lru_cache(maxsize=4)
def _archive(path, size, mtime):
    result = {}
    try:
        with ZipFile(path) as z:
            for info in z.infolist():
                name = info.filename
                if not name.startswith("ZemaxData/") or info.is_dir():
                    continue
                local = name.removeprefix("ZemaxData/")
                if _allowed(local):
                    if local in result:
                        raise ValueError(f"压缩包里存在重名条目 {local}。")
                    result[local] = (path, size, mtime, name)
    except BadZipFile as exc:
        raise ValueError("未找到有效 ZIP，请确认已下载 Git LFS 实体文件。") from exc
    return result


def files(group):
    location = os.environ.get("OPTICCOPILOT_ZEMAX_DATA")
    if not location:
        sibling = Path.cwd().parent / "zemax-assets" / "Zemax OpticStudio.zip"
        if not sibling.is_file():
            return {}
        location = sibling
    root = Path(location).expanduser().resolve()
    if root.is_file():
        st = root.stat()
        items = _archive(root, st.st_size, st.st_mtime_ns)
        return {k: v for k, v in items.items() if k.startswith(group + "/")}
    if not root.is_dir():
        raise ValueError("OPTICCOPILOT_ZEMAX_DATA 未指向有效 ZIP 或目录。")
    if (root / "ZemaxData").is_dir():
        root = root / "ZemaxData"
    result = {}
    for item in (root / group).rglob("*"):
        key = item.relative_to(root).as_posix()
        if _allowed(key) and item.is_file() and item.resolve().is_relative_to(root):
            st = item.stat()
            result[key] = (item, st.st_size, st.st_mtime_ns, None)
    return result


def read(source):
    path, size, mtime, member = source
    if path.stat().st_mtime_ns != mtime:
        raise ValueError("数据文件已变化，请重新选择。")
    if member is not None:
        with ZipFile(path) as z:
            info = z.getinfo(member)
            if info.file_size > 64*1024*1024:
                raise ValueError(f"{member} 超过 64 MiB。")
            return z.read(info)
    if size > 64*1024*1024:
        raise ValueError(f"{path.name} 超过 64 MiB。")
    return path.read_bytes()


@lru_cache(maxsize=2)
def _coatings(source):
    return parse_coatings(read(source))


def parse_coatings(raw):
    materials, stacks = {}, {}
    section = None
    for line in decode(raw).splitlines():
        words = line.partition("!")[0].split()
        if not words:
            continue
        tag = words[0].upper()
        if tag in ("MATE", "COAT"):
            if len(words) < 2:
                raise ValueError(f"COATING.DAT 的 {tag} 记录缺少名称。")
            section = []
            mapping = materials if tag == "MATE" else stacks
            key = words[1].upper()
            if key in mapping or len(words) > 2:
                mapping[key] = None
                section = None
            else:
                mapping[key] = section
        elif tag in ("TAPR", "IDEAL", "TABLE", "USER", "BSDF", "ABG", "SCAT"):
            section = None
        elif section is not None:
            section.append(words)
    return materials, stacks


def archive_dir():
    configured = os.environ.get("OPTICCOPILOT_ARCHIVE_DIR")
    return (Path(configured).expanduser() if configured else
            Path.home() / ".opticcopilot" / "Archives").resolve()


def archive_coating_path(archive_id):
    if not re.fullmatch(r"[a-f0-9]{64}", archive_id):
        raise ValueError("存档标识无效。")
    return archive_dir() / archive_id / "coating.dat"


BUILTIN_COATING = Path(__file__).with_name("builtin_coating.dat")


def coating_source(archive_id=None):
    if archive_id == "builtin":
        st = BUILTIN_COATING.stat()
        return BUILTIN_COATING, st.st_size, st.st_mtime_ns, None
    if archive_id:
        path = archive_coating_path(archive_id)
        if not path.is_file():
            raise ValueError(f"缺少存档 {archive_id[:12]} 的原始膜系数据，请重新导入存档。")
        stat = path.stat()
        return path, stat.st_size, stat.st_mtime_ns, None
    sources = files("Coatings")
    if not sources:
        return coating_source("builtin")
    first = next(iter(sources.values()))
    if len(sources) > 1:
        data = read(first)
        if any(read(source) != data for source in sources.values()):
            raise ValueError("本机有多份内容不同的 COATING.DAT，请将原工程的 DAT 与 ZMX 一起导入。")
    return first


def coatings(archive_id=None):
    return _coatings(coating_source(archive_id))


def film_table(material):
    archive_id = None
    if material.startswith("builtin:"):
        archive_id, material = material.split(":", 1)
    elif material.startswith("zar:"):
        _, archive_id, material = material.split(":", 2)
    rows = coatings(archive_id)[0].get(material.upper())
    return film_material_table(material, rows)


def film_material_table(material, rows):
    """The same optical-constant validation used for actual film traces and packaging."""
    if not rows:
        raise ValueError(f"缺少膜材 {material} 的光学常数表，或使用了不支持的定义。")
    try:
        table = np.array(rows, dtype=float)
    except ValueError as exc:
        raise ValueError(f"膜材 {material} 数据无效。") from exc
    if (table.ndim != 2 or table.shape[1] != 3 or not np.isfinite(table).all()
            or (table[:, 1] <= 0).any() or not (np.diff(table[:, 0]) > 0).all()):
        raise ValueError(f"膜材 {material} 需要按波长递增的 λ、n、k 数据。")
    return table


def film_index(material, wavelength_nm):
    table = film_table(material)
    # 手册的 MATE 规则：区间内线性插值，超出表格时保持最近端点。
    n, k = [float(np.interp(wavelength_nm/1000, table[:, 0], table[:, i])) for i in (1, 2)]
    return n, abs(k)


def film_stack(name, wave_nm, reverse=False, archive_id=None):
    rows = coatings(archive_id)[1].get(name.upper())
    if not rows:
        raise ValueError(f"膜系 {name} 不存在或未使用可读的材料层定义。")
    layers = []
    for row in rows:
        if not 2 <= len(row) <= 4 or (len(row) == 4 and float(row[3]) != 0):
            raise ValueError(f"膜系 {name} 含循环、渐变或特殊层，无法转换。")
        material, thickness = row[0], float(row[1])
        if thickness == 0:
            continue
        if archive_id == "builtin":
            material = f"builtin:{material}"
        elif archive_id:
            material = f"zar:{archive_id}:{material}"
        n, _ = film_index(material, wave_nm)
        absolute = len(row) >= 3 and int(row[2]) != 0
        layers.append({"material": material, "thickness_nm": (
            thickness*1000 if absolute else thickness*wave_nm/n
        )})
    return layers[::-1] if reverse else layers
