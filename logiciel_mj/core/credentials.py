"""Clé API dans le Gestionnaire d'identification Windows (API Cred*, sans dépendance)."""

import ctypes
from ctypes import wintypes

TARGET = "LogicielMJ/Gemini"
_GENERIC, _LOCAL_MACHINE, _NOT_FOUND = 1, 2, 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


_api = ctypes.WinDLL("advapi32", use_last_error=True)
_api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
_api.CredReadW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential)),
]  # fmt: skip
_api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_api.CredFree.argtypes = [ctypes.c_void_p]
_api.CredFree.restype = None


def _check(succeeded: int) -> bool:
    """False si l'identifiant n'existe pas ; lève OSError pour toute autre erreur."""
    if succeeded:
        return True
    code = ctypes.get_last_error()
    if code == _NOT_FOUND:
        return False
    raise ctypes.WinError(code)


def save_key(key: str) -> None:
    blob = key.encode("utf-8")
    buffer = ctypes.create_string_buffer(blob, len(blob))
    credential = _Credential(
        Type=_GENERIC,
        TargetName=TARGET,
        CredentialBlobSize=len(blob),
        CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)),
        Persist=_LOCAL_MACHINE,
        UserName="Gemini",
    )
    _check(_api.CredWriteW(ctypes.byref(credential), 0))


def read_key() -> str | None:
    pointer = ctypes.POINTER(_Credential)()
    if not _check(_api.CredReadW(TARGET, _GENERIC, 0, ctypes.byref(pointer))):
        return None
    try:
        found = pointer.contents
        return ctypes.string_at(found.CredentialBlob, found.CredentialBlobSize).decode("utf-8")
    finally:
        _api.CredFree(pointer)


def delete_key() -> None:
    _check(_api.CredDeleteW(TARGET, _GENERIC, 0))
