"""Portable project package with exact material dependencies, no path extraction."""

import hashlib
import json
import re
from collections import defaultdict
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from . import catalogs as agf
from .archive_import import MAX_EXPANDED, MAX_UPLOAD, _inventory, _read, persist_coating
from .materials_catalog import _builtin
from .zemax_data import archive_coating_path, coating_source, parse_coatings, read, film_material_table


FORMAT = "opticcopilot.project-package/1"


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def _lenses(project):
    """Recognize actual embedded prescriptions, including archival source snapshots."""
    pending = [project]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if (isinstance(value.get("surfaces"), list)
                    and isinstance(value.get("wavelengths"), list)
                    and isinstance(value.get("fields"), list)):
                yield value
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def _key(code, coating=False):
    if coating:
        if code.startswith("zar:"):
            _, digest, material = code.split(":", 2)
            if not material or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError(f"膜材存档引用 {code} 无效。")
            return "coating:" + digest
        return "coating:builtin" if code.startswith("builtin:") else "coating:global"
    if code.startswith("agf:"):
        _, catalog, material = code.split(":", 2)
        if not catalog or not material:
            raise ValueError(f"无效 AGF 玻璃标识 {code}。")
        return "agf:" + catalog.casefold()
    if not re.fullmatch(r"[\w.-]+:[\w+.-]+", code):
        raise ValueError(f"无效 Optiland 材料标识 {code}。")
    return "optiland:" + code


def _references(project):
    grouped = defaultdict(set)
    for lens in _lenses(project):
        for surface in lens["surfaces"]:
            if not isinstance(surface, dict):
                raise ValueError("工程档案中的镜头缺少可识别的逐面数据。")
            if isinstance(surface.get("n"), str):
                code = surface["n"]
                grouped[_key(code)].add(code)
            layers = surface.get("layers", [])
            if not isinstance(layers, list) or any(not isinstance(layer, dict) for layer in layers):
                raise ValueError("工程档案中的膜层列表无效。")
            for layer in layers:
                if isinstance(layer.get("material"), str):
                    code = layer["material"]
                    grouped[_key(code, coating=True)].add(code)
    return {key: sorted(codes) for key, codes in sorted(grouped.items())}


def _coating_source(key):
    if key in ("coating:global", "coating:builtin"):
        return read(coating_source("builtin" if key == "coating:builtin" else None))
    path = archive_coating_path(key.removeprefix("coating:"))
    if not path.is_file() or path.stat().st_size > MAX_UPLOAD:
        raise ValueError(f"缺少原存档膜材或超出大小限制：{key}")
    raw = path.read_bytes()
    if _digest(raw) != key.removeprefix("coating:"):
        raise ValueError(f"原存档膜材字节与标识不一致：{key}")
    return raw


def _check_agf(raw, filename, codes):
    records = agf._parse_records(raw, filename)
    for code in codes:
        name = code.split(":", 2)[2]
        if name.casefold() not in records:
            raise ValueError(f"AGF 中不存在项目引用的 {code}。")
        material = agf._entry(records[name.casefold()], code)
        lo, hi = material.limits_um
        wave = 587.5618 if lo*1000 <= 587.5618 <= hi*1000 else (lo+hi)*500
        agf._indices(material, code, (wave,))


def _check_coating(raw, codes):
    materials, _ = parse_coatings(raw)
    for code in codes:
        name = code.split(":", 2)[2] if code.startswith("zar:") else code.removeprefix("builtin:")
        film_material_table(name, materials.get(name.upper()))


def _attachment(entry):
    if entry["kind"] not in ("agf", "coating"):
        return None
    suffix = "agf" if entry["kind"] == "agf" else "dat"
    return f"materials/{entry['sha256']}.{suffix}"


def _workspace_summary(workspace):
    """Archive-only workspace data does not declare live optical dependencies."""
    if workspace is None:
        return None
    if (not isinstance(workspace, dict) or workspace.get("format") != "opticcopilot.workspace/1"
            or not isinstance(workspace.get("captured_at"), str)):
        raise ValueError("工作会话附件格式无效。")
    groups = ("records", "offline_records", "snapshots", "attachments")
    if "live_analyses" in workspace:
        groups += ("live_analyses",)
    for key in groups:
        rows = workspace.get(key)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"工作会话附件 {key} 不是对象列表。")
    if len(workspace["attachments"]) > 9:
        raise ValueError("固定报告附件最多 9 项。")
    for row in workspace["records"] + workspace["offline_records"]:
        item = row.get("item")
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or "result" not in item:
            raise ValueError("工作会话中存在不完整的计算记录。")
    for row in workspace["snapshots"] + workspace["attachments"]:
        if not isinstance(row.get("title"), str) or not isinstance(row.get("graphs"), list):
            raise ValueError("工作会话中存在缺少标题或图形列表的归档。")
    for row in workspace.get("live_analyses", []):
        if (not isinstance(row.get("view"), str) or not isinstance(row.get("name"), str)
                or not isinstance(row.get("args"), dict) or "archived_result" not in row):
            raise ValueError("独立实时分析窗缺少原工具或参数。")
    return {key: len(workspace[key]) for key in groups}


def build_package(project, workspace=None):
    payload = _json_bytes(project)
    if len(payload) > MAX_UPLOAD:
        raise ValueError("工程数据超过 64 MiB。")
    entries, attachments = [], {}
    references = _references(project)
    vendors = [key[4:] for key in references if key.startswith("agf:")]
    catalogs = agf.catalogs(vendors) if vendors else {}
    for key, codes in references.items():
        entry = {"key": key, "codes": codes}
        if key.startswith("agf:"):
            source = catalogs.get(key[4:])
            if source is None:
                raise ValueError(f"缺少原 AGF 目录 {key}，不能生成完整工程包。")
            filename = Path(source[3] or source[0]).name
            raw = read(source)
            _check_agf(raw, filename, codes)
            kind = "builtin_agf" if agf.is_builtin(source) else "agf"
            if kind == "agf" and agf.agf_import_stem(filename).casefold() != key[4:]:
                raise ValueError(f"原 AGF 文件名与引用标识不一致：{key}")
            entry.update(kind=kind, filename=filename, sha256=_digest(raw))
        elif key.startswith("optiland:"):
            _, meta = _builtin(codes[0])
            provenance = meta["provenance"]
            raw = None
            entry.update(kind="optiland", sha256=provenance["sha256"],
                         package_version=provenance["package_version"])
        else:
            raw = _coating_source(key)
            _check_coating(raw, codes)
            entry.update(kind="coating", sha256=_digest(raw))
        if member := _attachment(entry):
            attachments[member] = raw
        entries.append(entry)

    manifest_data = {"format": FORMAT, "project_sha256": _digest(payload), "dependencies": entries}
    workspace_bytes = None
    if workspace is not None:
        summary = _workspace_summary(workspace)
        workspace_bytes = _json_bytes(workspace)
        if len(workspace_bytes) > MAX_UPLOAD:
            raise ValueError("工作会话附件超过 64 MiB；可仅导出工程或分别导出分析数据。")
        manifest_data["workspace"] = {"sha256": _digest(workspace_bytes), "counts": summary}
    manifest = _json_bytes(manifest_data)
    if (len(manifest) > 8 * 1024 * 1024 or len(attachments) + 2 + bool(workspace_bytes) > 5000
            or len(payload) + len(manifest) + len(workspace_bytes or b"") + sum(map(len, attachments.values())) > MAX_EXPANDED):
        raise ValueError("工程包清单、文件数量或展开内容超过允许限制。")
    target = BytesIO()
    with ZipFile(target, "w", ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", manifest)
        archive.writestr("project.json", payload)
        if workspace_bytes is not None:
            archive.writestr("workspace.json", workspace_bytes)
        for name, raw in sorted(attachments.items()):
            archive.writestr(name, raw)
    result = target.getvalue()
    if len(result) > MAX_UPLOAD:
        raise ValueError("工程 ZIP 超过 64 MiB。")
    return result


def _read_package(raw):
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError("工程 ZIP 须非空且不超过 64 MiB。")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            members = _inventory(archive)
            if "manifest.json" not in members or "project.json" not in members:
                raise ValueError("工程包缺少清单或工程数据。")
            manifest = json.loads(_read(archive, members["manifest.json"], 8 * 1024 * 1024))
            payload = _read(archive, members["project.json"])
            if (manifest["format"] != FORMAT
                    or manifest["project_sha256"] != _digest(payload)):
                raise ValueError("工程包格式或工程文件校验不一致。")
            project = json.loads(payload)
            if project.get("format") != "opticcopilot.project/1" or not isinstance(project.get("lens"), dict):
                raise ValueError("工程包内工程格式无效。")
            refs = _references(project)
            entries, found, attachments = manifest["dependencies"], set(), {}
            expected = {"manifest.json", "project.json"}
            workspace = None
            if "workspace" in manifest:
                expected.add("workspace.json")
                if "workspace.json" not in members:
                    raise ValueError("工程包缺少工作会话附件。")
                workspace_meta = manifest["workspace"]
                workspace_raw = _read(archive, members["workspace.json"])
                if workspace_meta["sha256"] != _digest(workspace_raw):
                    raise ValueError("工作会话附件 SHA-256 校验失败。")
                workspace = json.loads(workspace_raw)
                if workspace is None or _workspace_summary(workspace) != workspace_meta["counts"]:
                    raise ValueError("工作会话附件清单与内容不一致。")
            if not isinstance(entries, list):
                raise ValueError("工程包材料清单格式无效。")
            for entry in entries:
                key, codes, kind, digest = (entry["key"], entry["codes"], entry["kind"], entry["sha256"])
                if (key in found or not isinstance(codes, list) or sorted(codes) != refs.get(key)
                        or not re.fullmatch(r"[a-f0-9]{64}", digest)):
                    raise ValueError(f"工程包材料清单标识、引用或摘要无效：{key}")
                found.add(key)
                required_kind = ("builtin_agf" if key.startswith("agf:builtin-") else
                                 "agf" if key.startswith("agf:") else
                                 "optiland" if key.startswith("optiland:") else "coating")
                if kind != required_kind:
                    raise ValueError(f"材料清单类型与引用不一致：{key}")
                if member := _attachment(entry):
                    expected.add(member)
                    if member not in members:
                        raise ValueError(f"工程包缺少附件：{key}")
                    if member not in attachments:
                        attachments[member] = _read(archive, members[member])
                    content = attachments[member]
                    if _digest(content) != digest:
                        raise ValueError(f"材料附件校验失败：{key}")
                    if kind == "agf":
                        filename = entry["filename"]
                        if agf.agf_import_stem(filename).casefold() != key[4:]:
                            raise ValueError(f"AGF 文件名与原引用不一致：{key}")
                        _check_agf(content, filename, codes)
                    else:
                        if key not in ("coating:global", "coating:builtin", "coating:" + digest):
                            raise ValueError(f"膜材存档原标识与附件摘要不一致：{key}")
                        _check_coating(content, codes)
            if found != set(refs) or expected != set(members):
                raise ValueError("工程包材料清单不完整，或含未声明附件。")
            return project, entries, attachments, workspace
    except (BadZipFile, RuntimeError, KeyError, IndexError, AttributeError, TypeError,
            RecursionError, UnicodeError) as exc:
        raise ValueError(f"工程包内容不能读取：{exc}") from exc


def _live_lenses(project):
    return [lens for lens in [project.get("lens"), project.get("candidate"),
            *[item.get("lens") for item in project.get("candidate_archive", [])]]
            if isinstance(lens, dict)]


def inspect_package(raw, *, restore=False, expected_package=None, expected_plan=None, validate=None):
    project, entries, attachments, workspace = _read_package(raw)
    rows, rewrites = [], {}
    conflicts = {}
    catalogs = agf.catalogs(conflicts=conflicts) if any(entry["kind"] in ("agf", "builtin_agf") for entry in entries) else {}
    for entry in entries:
        key, kind, digest = entry["key"], entry["kind"], entry["sha256"]
        row = dict(entry)
        try:
            if kind in ("agf", "builtin_agf"):
                if key[4:] in conflicts:
                    raise ValueError(conflicts[key[4:]])
                source = catalogs.get(key[4:])
                if source is None:
                    if kind == "builtin_agf":
                        raise ValueError("当前系统缺少指定的内置 AGF，不能用其他版本代替。")
                    row["status"] = "restore"
                elif _digest(read(source)) != digest:
                    raise ValueError("同名 AGF 字节不同，不覆盖现有目录。")
                elif kind == "builtin_agf" and not agf.is_builtin(source):
                    raise ValueError("内置目录身份不匹配。")
                else:
                    row["status"] = "present"
            elif kind == "optiland":
                _, meta = _builtin(entry["codes"][0])
                provenance = meta["provenance"]
                if (provenance["sha256"] != digest or provenance["package_version"] != entry["package_version"]):
                    raise ValueError("Optiland 材料版本或文件摘要不同，不自动替代。")
                row["status"] = "present"
            else:
                try:
                    matches = key in ("coating:global", "coating:builtin") and _digest(_coating_source(key)) == digest
                except (ValueError, OSError):
                    # A broken unrelated global file does not prevent recovery of verified archive bytes.
                    matches = False
                if matches:
                    row["status"] = "present"
                else:
                    path = archive_coating_path(digest)
                    if path.exists() and (path.stat().st_size > MAX_UPLOAD or _digest(path.read_bytes()) != digest):
                        raise ValueError("同摘要路径下已有不同膜材字节，不覆盖。")
                    row["status"] = "present" if path.exists() else "restore"
                    if key in ("coating:global", "coating:builtin"):
                        for lens in _live_lenses(project):
                            for surface in lens["surfaces"]:
                                for layer in surface.get("layers", []):
                                    code = layer.get("material")
                                    if code in entry["codes"]:
                                        alias = f"zar:{digest}:{code.removeprefix('builtin:')}"
                                        if len(alias) > 192:
                                            raise ValueError(f"膜材 {code} 的存档引用超过模型长度限制。")
                                        rewrites[code] = alias
                        row["scoped_alias"] = True
        except (ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
            row.update(status="blocked", error=str(exc))
        rows.append(row)
    ready = all(row["status"] != "blocked" for row in rows)
    review = {"format": FORMAT, "package_sha256": _digest(raw),
              "project_name": project["lens"].get("name"), "dependencies": rows,
              "rewrites": [{"before": code, "after": alias} for code, alias in sorted(rewrites.items())],
              "ready": ready}
    if workspace is not None:
        review["workspace_counts"] = _workspace_summary(workspace)
    review["plan_sha256"] = _digest(_json_bytes(review))
    # The package digest and count summary are bound before attaching preview
    # data. The browser validates the actual archived graph/record formats
    # before offering installation; they never participate in live materials.
    if workspace is not None:
        review["workspace"] = workspace
    if not restore:
        return review
    if not ready:
        raise ValueError("工程包存在阻塞依赖，未执行恢复。")
    if expected_package != review["package_sha256"] or expected_plan != review["plan_sha256"]:
        raise ValueError("工程包或目标依赖状态已变化，请重新预览。")
    restored = []
    try:
        for entry, row in zip(entries, rows, strict=True):
            if row["status"] != "restore":
                continue
            content = attachments[_attachment(entry)]
            if entry["kind"] == "agf":
                import_result = agf.import_agf(entry["filename"], content)
                restored.append(import_result["id"])
            elif entry["kind"] == "coating":
                restored.append("coating:" + persist_coating(content))
        # Confirm all material identities once more after restoring attachments,
        # before validating and returning the live project for adoption.
        verified = inspect_package(raw)
        if (not verified["ready"]
                or any(row["status"] != "present" for row in verified["dependencies"])
                or verified["rewrites"] != review["rewrites"]):
            raise ValueError("恢复后目标材料身份或膜材引用发生变化，请重新预览。")
        for lens in _live_lenses(project):
            for surface in lens["surfaces"]:
                for layer in surface.get("layers", []):
                    if layer.get("material") in rewrites:
                        layer["material"] = rewrites[layer["material"]]
        review["project"] = validate(project)
    except (ValueError, OSError, ArithmeticError) as exc:
        raise ValueError(f"工程验证未完成；当前工程未替换。已恢复的独立来源不会覆盖旧文件："
                         f"{'、'.join(restored) or '无'}；{exc}") from exc
    review["restored"] = restored
    return review
