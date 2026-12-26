"""Zemax archive import via an optional external unzar CLI and existing ZMX/AGF conversion."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from base64 import b64decode
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile, ZipInfo

from . import zmx
from .catalogs import _parse_records, import_agf
from .zemax_data import archive_coating_path, decode

MAX_UPLOAD = 64 * 1024 * 1024
MAX_EXPANDED = 256 * 1024 * 1024


def _unzar_executable():
    configured = os.environ.get("OPTICCOPILOT_UNZAR")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_file():
            raise ValueError("OPTICCOPILOT_UNZAR 未指向可用的 unzar 程序。")
        return str(path.resolve())
    sibling = Path(sys.executable).with_name(
        "unzar.exe" if os.name == "nt" else "unzar"
    )
    executable = str(sibling) if sibling.is_file() else shutil.which("unzar")
    if not executable:
        raise ValueError(
            "ZAR 解包需要独立 unzar（ZmxTools）。可安装 zmxtools==0.1.5，"
            "或使用外部解包后的 ZIP 存档。无需安装 Zemax。"
        )
    return executable


def _repack(raw):
    """The official external CLI repacks ZAR into ZIP; never extract to project folders."""
    executable = _unzar_executable()
    with tempfile.TemporaryDirectory(prefix="opticcopilot-zar-") as directory:
        path = Path(directory)
        source = path / "archive.zar"
        source.write_bytes(raw)
        try:
            proc = subprocess.run(
                [executable, "-z", str(source)],
                cwd=path,
                capture_output=True,
                timeout=90,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"unzar 解包未完成：{exc}") from exc
        output = path / "archive.zip"
        if proc.returncode != 0 or not output.is_file():
            raise ValueError("unzar 无法解包该 ZAR 文件；可能损坏或属于不支持的版本。")
        if output.stat().st_size > MAX_EXPANDED:
            raise ValueError("ZAR 解包后的 ZIP 超过 256 MiB。")
        return output.read_bytes()


def _member_path(name):
    return PurePosixPath(name.replace("\\", "/"))


def _inventory(z):
    members = {}
    seen = set()
    total = 0
    for info in z.infolist():
        if info.is_dir():
            continue
        path = _member_path(info.filename)
        if (
            path.is_absolute()
            or ".." in path.parts
            or any(":" in p for p in path.parts)
        ):
            raise ValueError("存档中存在绝对或越界路径，拒绝解析。")
        key = str(path)
        if key.casefold() in seen:
            raise ValueError(f"存档内存在重复文件名 {key}。")
        seen.add(key.casefold())
        total += info.file_size
        if total > MAX_EXPANDED or len(members) >= 5000:
            raise ValueError("存档解包内容超过 256 MiB 或 5000 个文件。")
        members[key] = info
    if not members:
        raise ValueError("存档没有可读取的文件。")
    return members


def _read(z, info, limit=MAX_UPLOAD):
    if info.file_size > limit:
        raise ValueError(f"{info.filename} 超过允许的解包文件大小。")
    if info.flag_bits & 1:
        raise ValueError(f"{info.filename} 为加密 ZIP 条目，不能读取。")
    return z.read(info)


def _match_by_basename(members, filename):
    matches = [
        key
        for key in members
        if _member_path(key).name.casefold() == filename.casefold()
    ]
    if len(matches) > 1:
        raise ValueError(f"存档中存在多个同名附件 {filename}，无法确定原工程引用。")
    return matches[0] if matches else None


def _scoped_glasses(z, members, header, rows, archive_hash):
    """Persist only referenced AGF catalogs, under an archive-specific name."""
    aliases, attachments = {}, []
    requested = {row["GLAS"][0].casefold() for row in rows if row.get("GLAS")}
    for original in dict.fromkeys(name.casefold() for name in header.get("GCAT", [])):
        key = _match_by_basename(members, original + ".agf")
        if key is None:
            continue
        raw = _read(z, members[key])
        digest = hashlib.sha256(raw).hexdigest()
        records = _parse_records(raw, _member_path(key).name)
        if not requested.intersection(records):
            # Original included catalog is authoritative even if it has none
            # of the requested glass names; do not fall back to another edition.
            aliases[original] = None
            attachments.append(
                {
                    "file": key,
                    "catalog": original,
                    "sha256": digest,
                    "status": "not_used",
                }
            )
            continue
        stem = re.sub(r"[^\w.-]", "_", original)[:40]
        name = f"ZAR_{archive_hash[:12]}_{stem}_{digest[:8]}.AGF"
        result = import_agf(name, raw)
        aliases[original] = result["catalog"].casefold()
        attachments.append(
            {
                "file": key,
                "catalog": original,
                "sha256": digest,
                "status": result["status"],
                "resolved": result["id"],
                "count": result["count"],
                "usable_count": result["usable_count"],
                "unavailable_count": result["unavailable_count"],
            }
        )
    return aliases, attachments


def _scoped_coating(z, members, header, rows):
    if not any(row.get("COAT") for row in rows):
        return None, None
    filename = _member_path(header.get("COFN", ["COATING.DAT"])[0].strip('"')).name
    key = _match_by_basename(members, filename)
    if key is None:
        raise ValueError(
            f"存档缺少原工程指定的膜系文件 {filename}；不能以其他膜系代替。"
        )
    raw = _read(z, members[key])
    digest = persist_coating(raw)
    return digest, {"file": key, "sha256": digest}


def persist_coating(raw):
    """Store exact coating bytes under their content digest without replacing an existing file."""
    digest = hashlib.sha256(raw).hexdigest()
    path = archive_coating_path(digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A content-addressed source permits multiple ZMX designs with different
    # original coating files in one archive, without overwriting active data.
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("存档膜系校验值与已保存的文件不一致。")
    else:
        temp = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, suffix=".tmp", delete=False
            ) as handle:
                temp = Path(handle.name)
                handle.write(raw)
            if path.exists():
                if path.read_bytes() != raw:
                    raise ValueError("存档膜系校验值与已保存的文件不一致。")
            else:
                try:
                    os.link(temp, path)
                except FileExistsError:
                    if path.read_bytes() != raw:
                        raise ValueError("存档膜系校验值与已保存的文件不一致。")
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return digest


def convert_selection(files):
    """复用存档的目录隔离与附件核对逻辑，不把上传名称用作本地路径。"""
    stream = BytesIO()
    seen = set()
    with ZipFile(stream, "w") as z:
        for name, content in sorted(files.items()):
            key = _member_path(name)
            if (key.name != name or key.suffix.lower() not in (".zmx", ".agf", ".dat")
                    or name.casefold() in seen):
                raise ValueError(f"附件名无效或重复，{name}")
            seen.add(name.casefold())
            # 附件顺序和本机时间不参与存档身份，同一组选件重复转换可复用原目录。
            z.writestr(ZipInfo(name), b64decode(content, validate=True))
            if stream.tell() > MAX_UPLOAD:
                raise ValueError("镜头和附件合计超过 64 MiB。")
    if sum(name.endswith(".zmx") for name in seen) != 1:
        raise ValueError("请选择一个 ZMX 及所需的 AGF、DAT 文件。")
    return convert_archive(stream.getvalue(), "zip", loose=True)


def convert_archive(raw, extension, entry=None, *, loose=False):
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError("工程存档须非空且不超过 64 MiB。")
    extension = extension.lower().lstrip(".")
    if extension not in {"zar", "zip"}:
        raise ValueError("只支持 .zar 或解包后 .zip 存档。")
    digest = hashlib.sha256(raw).hexdigest()
    zip_bytes = _repack(raw) if extension == "zar" else raw
    try:
        with ZipFile(BytesIO(zip_bytes)) as z:
            members = _inventory(z)
            designs = [
                name
                for name in members
                if _member_path(name).suffix.lower() in {".zmx", ".zos"}
            ]
            metadata = {
                "format": extension,
                "sha256": digest,
                "files": [
                    {"name": name, "bytes": info.file_size}
                    for name, info in members.items()
                ],
                "designs": [
                    {
                        "name": name,
                        "supported": _member_path(name).suffix.lower() == ".zmx",
                    }
                    for name in designs
                ],
            }
            if not any(d["supported"] for d in metadata["designs"]):
                return {
                    "status": "unsupported",
                    "archive": metadata,
                    "message": "存档不含可独立解析的文本 ZMX；二进制 ZOS 须经获授权的 OpticStudio 转换。",
                }
            if entry is None and len(designs) > 1:
                return {"status": "select", "archive": metadata}
            chosen = entry if entry is not None else designs[0]
            if chosen not in designs or _member_path(chosen).suffix.lower() != ".zmx":
                raise ValueError("请选择存档内列出的文本 ZMX 处方。")
            raw_zmx = _read(z, members[chosen], 16 * 1024 * 1024)
            try:
                header, rows, _, _ = zmx._parse(decode(raw_zmx))
            except (IndexError, KeyError, OverflowError) as exc:
                raise ValueError(f"存档 ZMX 记录缺失或格式错误：{exc}") from exc
            if header.get("MODE", [None])[0] != "SEQ":
                raise ValueError("存档中的非序列处方不属于当前独立顺序引擎支持范围。")
            catalog_aliases, agfs = _scoped_glasses(z, members, header, rows, digest)
            default_dat = header.get("COFN", ["COATING.DAT"])[0].casefold() == "coating.dat"
            if loose and default_dat and not _match_by_basename(members, "COATING.DAT"):
                coating_id, coating = None, None
            else:
                coating_id, coating = _scoped_coating(z, members, header, rows)
            try:
                result = zmx.convert(
                    raw_zmx,
                    fallback=_member_path(chosen).stem,
                    catalog_aliases=catalog_aliases,
                    archive_id=coating_id,
                )
            except ValueError as exc:
                if coating and any(
                    _member_path(name).suffix.lower() == ".zec" for name in members
                ):
                    raise ValueError(
                        f"{exc}；存档含加密 ZEC 膜系文件，当前不能独立解析其内容。"
                    ) from exc
                raise
            metadata.update(
                selected=chosen, glass_attachments=agfs, coating_attachment=coating
            )
            result["notes"].insert(
                0,
                "已从原工程存档解包，引用的 AGF 与膜系附件独立保存，不覆盖同名系统目录；"
                "未执行宏、DLL 或机械/CAD 文件。",
            )
            return {"status": "converted", "archive": metadata, **result}
    except (BadZipFile, RuntimeError) as exc:
        raise ValueError(f"存档内容不能读取：{exc}") from exc
