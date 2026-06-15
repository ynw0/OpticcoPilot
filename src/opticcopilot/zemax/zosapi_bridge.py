"""Generic ZOS-API bridge for full-interface access.

This module is intentionally low-level: it exposes the real ZOS-API
object graph through explicit JSON paths, so OpticCopilot can inspect and
operate interfaces that do not yet have a polished high-level tool.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opticcopilot.config.settings import get_settings
from opticcopilot.zemax.env_detection import resolve_zemax_install_root
from opticcopilot.zemax.exceptions import ZemaxConnectionError, ZemaxSystemError
from opticcopilot.zemax.helpers import get_zemax_connection


_ROOTS = {
    "application": lambda conn: conn.application,
    "system": lambda conn: conn.primary_system,
    "system_data": lambda conn: conn.primary_system.SystemData,
    "lde": lambda conn: conn.primary_system.LDE,
    "mfe": lambda conn: conn.primary_system.MFE,
    "mce": lambda conn: conn.primary_system.MCE,
    "nce": lambda conn: conn.primary_system.NCE,
    "analyses": lambda conn: conn.primary_system.Analyses,
    "tools": lambda conn: conn.primary_system.Tools,
}


def list_zosapi_inventory(
    namespace_prefix: str = "ZOSAPI",
    kind: str = "",
    limit: int = 500,
) -> dict[str, Any]:
    """Return reflected ZOS-API types from the installed OpticStudio DLLs."""
    assemblies = _load_zosapi_assemblies()
    rows: list[dict[str, Any]] = []
    counts = {"interfaces": 0, "classes": 0, "enums": 0, "delegates": 0, "other": 0}
    namespaces: dict[str, int] = {}

    for assembly in assemblies:
        for typ in assembly.GetTypes():
            full_name = str(typ.FullName)
            if not full_name.startswith(namespace_prefix):
                continue
            type_kind = _type_kind(typ)
            counts[type_kind] += 1
            namespaces[str(typ.Namespace or "")] = namespaces.get(str(typ.Namespace or ""), 0) + 1
            if kind and type_kind != kind:
                continue
            if len(rows) < limit:
                rows.append({
                    "name": full_name,
                    "namespace": str(typ.Namespace or ""),
                    "kind": type_kind,
                    "properties": [str(p.Name) for p in typ.GetProperties()],
                    "methods": [
                        str(m.Name)
                        for m in typ.GetMethods()
                        if not bool(m.IsSpecialName)
                    ],
                })

    return {
        "source": "real_zosapi_reflection",
        "namespace_prefix": namespace_prefix,
        "kind": kind,
        "limit": limit,
        "counts": counts,
        "namespace_count": len(namespaces),
        "namespaces": dict(sorted(namespaces.items())),
        "types": rows,
    }


def describe_zosapi_type(type_name: str) -> dict[str, Any]:
    """Return properties, methods, enum values, and signatures for a ZOS-API type."""
    for assembly in _load_zosapi_assemblies():
        typ = assembly.GetType(type_name, False)
        if typ is None:
            continue
        return {
            "name": str(typ.FullName),
            "namespace": str(typ.Namespace or ""),
            "kind": _type_kind(typ),
            "properties": [
                {
                    "name": str(prop.Name),
                    "type": str(prop.PropertyType.FullName),
                    "can_read": bool(prop.CanRead),
                    "can_write": bool(prop.CanWrite),
                }
                for prop in typ.GetProperties()
            ],
            "methods": [
                {
                    "name": str(method.Name),
                    "return_type": str(method.ReturnType.FullName),
                    "parameters": [
                        {
                            "name": str(param.Name),
                            "type": str(param.ParameterType.FullName),
                            "optional": bool(param.IsOptional),
                        }
                        for param in method.GetParameters()
                    ],
                }
                for method in typ.GetMethods()
                if not bool(method.IsSpecialName)
            ],
            "enum_values": _enum_values(typ),
        }
    raise ZemaxSystemError(f"ZOS-API type not found: {type_name}")


def get_zosapi_value(path: list[Any]) -> dict[str, Any]:
    """Resolve a real ZOS-API object path and return a serialized value."""
    value = _resolve_path(path)
    return {
        "path": path,
        "value": _serialize(value),
        "type": _type_name(value),
    }


def set_zosapi_value(path: list[Any], value: Any) -> dict[str, Any]:
    """Set a property on a real ZOS-API object path."""
    if len(path) < 2:
        raise ZemaxSystemError("set_zosapi_value path must include a property")
    parent = _resolve_path(path[:-1])
    prop = _segment_name(path[-1])
    if not prop:
        raise ZemaxSystemError("Final path segment for set must be a property name")
    setattr(parent, prop, value)
    return {
        "path": path,
        "set": True,
        "value": _serialize(getattr(parent, prop)),
        "type": _type_name(getattr(parent, prop)),
    }


def call_zosapi_method(path: list[Any], method: str, args: list[Any] | None = None) -> dict[str, Any]:
    """Call a method on a real ZOS-API object path."""
    target = _resolve_path(path)
    if method.startswith("_"):
        raise ZemaxSystemError("Private method calls are not allowed")
    fn = getattr(target, method)
    result = fn(*(args or []))
    return {
        "path": path,
        "method": method,
        "args": args or [],
        "result": _serialize(result),
        "type": _type_name(result),
    }


def _resolve_path(path: list[Any]) -> Any:
    if not path:
        raise ZemaxSystemError("ZOS-API path cannot be empty")
    conn = get_zemax_connection()
    if not conn.is_connected:
        raise ZemaxConnectionError("Zemax is not connected; call /api/zemax/connect first")

    root_name = _segment_name(path[0])
    if root_name not in _ROOTS:
        raise ZemaxSystemError(f"Unknown ZOS-API root '{root_name}'. Valid: {sorted(_ROOTS)}")
    obj = _ROOTS[root_name](conn)
    if obj is None:
        raise ZemaxSystemError(f"ZOS-API root '{root_name}' is not available")

    for segment in path[1:]:
        if isinstance(segment, dict):
            method = segment.get("method")
            if method:
                obj = getattr(obj, str(method))(*(segment.get("args") or []))
                continue
            prop = segment.get("property")
            if prop:
                obj = getattr(obj, str(prop))
                continue
            raise ZemaxSystemError(f"Invalid path segment: {segment}")
        obj = getattr(obj, str(segment))
    return obj


def _segment_name(segment: Any) -> str:
    if isinstance(segment, dict):
        return str(segment.get("property") or segment.get("root") or "")
    return str(segment)


def _load_zosapi_assemblies() -> list[Any]:
    import clr  # type: ignore[import-not-found]
    import System

    zemax = _resolve_zosapi_root()
    paths = [zemax / "ZOSAPI_Interfaces.dll", zemax / "ZOSAPI.dll"]
    for path in paths:
        if not path.is_file():
            raise ZemaxConnectionError(f"Required ZOS-API assembly not found: {path}")
        clr.AddReference(str(path))
    return [System.Reflection.Assembly.LoadFile(str(path)) for path in paths]


def _resolve_zosapi_root() -> Path:
    conn = get_zemax_connection()
    if conn.zemax_directory:
        connected_root = Path(conn.zemax_directory)
        if (connected_root / "ZOSAPI.dll").is_file():
            return connected_root

    configured_root = get_settings().zemax.installation_path
    resolved = resolve_zemax_install_root(configured_root)
    if resolved:
        return Path(resolved)
    raise ZemaxConnectionError(
        "Could not resolve OpticStudio installation root. Set "
        "OPTICCOPILOT_ZEMAX__INSTALLATION_PATH to the directory that contains "
        "ZOSAPI.dll."
    )


def _type_kind(typ: Any) -> str:
    import System

    if bool(typ.IsInterface):
        return "interfaces"
    if bool(typ.IsEnum):
        return "enums"
    if bool(typ.IsSubclassOf(System.MulticastDelegate)):
        return "delegates"
    if bool(typ.IsClass):
        return "classes"
    return "other"


def _enum_values(typ: Any) -> list[str]:
    if not bool(typ.IsEnum):
        return []
    return [str(name) for name in typ.GetEnumNames()]


def _type_name(value: Any) -> str:
    if value is None:
        return "None"
    try:
        return str(value.GetType().FullName)
    except Exception:
        return type(value).__name__


def _serialize(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    try:
        if hasattr(value, "ToString"):
            text = str(value.ToString())
            if text and text != type(value).__name__:
                return text
    except Exception:
        pass
    try:
        typ = value.GetType()
        props = []
        for prop in typ.GetProperties():
            props.append({
                "name": str(prop.Name),
                "type": str(prop.PropertyType.FullName),
                "can_read": bool(prop.CanRead),
                "can_write": bool(prop.CanWrite),
            })
        methods = [
            str(method.Name)
            for method in typ.GetMethods()
            if not bool(method.IsSpecialName)
        ]
        return {
            "__zosapi_object__": str(typ.FullName),
            "properties": props,
            "methods": methods,
        }
    except Exception:
        return repr(value)
