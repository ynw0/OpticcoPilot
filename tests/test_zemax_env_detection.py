from __future__ import annotations


def test_install_root_resolution_ignores_zemax_data_root(monkeypatch) -> None:
    import opticcopilot.zemax.env_detection as env_detection

    data_root = r"C:\Users\user\Documents\Zemax"
    nethelper = data_root + r"\ZOS-API\Libraries\ZOSAPI_NetHelper.dll"

    def fake_isfile(path: str) -> bool:
        return path == nethelper

    monkeypatch.setattr(env_detection.os.path, "isfile", fake_isfile)

    assert env_detection._first_existing_zemax_root([data_root]) is None


def test_install_root_resolution_accepts_zosapi_dll_path(monkeypatch) -> None:
    import opticcopilot.zemax.env_detection as env_detection

    install_root = r"C:\Program Files\Ansys Zemax OpticStudio 2026 R1"
    dll_path = install_root + r"\ZOSAPI.dll"

    def fake_isfile(path: str) -> bool:
        return path == dll_path

    monkeypatch.setattr(env_detection.os.path, "isfile", fake_isfile)

    assert env_detection.resolve_zemax_install_root(dll_path) == install_root
