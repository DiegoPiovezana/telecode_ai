"""Área de transferência do Windows somente para o login solicitado no PC."""

import ctypes
import logging
from contextlib import contextmanager
from ctypes import wintypes as win

from core.desktop_rpc import DesktopError

logger = logging.getLogger(__name__)
COPY_SECONDS = 90
_EXCLUDE = "ExcludeClipboardContentFromMonitorProcessing"
_UNICODE = 13  # CF_UNICODETEXT


def _apis():
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user.CreateWindowExW.argtypes = [win.DWORD, win.LPCWSTR, win.LPCWSTR, win.DWORD,
                                     win.INT, win.INT, win.INT, win.INT, win.HWND,
                                     win.HMENU, win.HINSTANCE, win.LPVOID]
    user.CreateWindowExW.restype = win.HWND
    user.DestroyWindow.argtypes = user.OpenClipboard.argtypes = [win.HWND]
    user.GetClipboardSequenceNumber.restype = win.DWORD
    user.RegisterClipboardFormatW.argtypes = [win.LPCWSTR]
    user.SetClipboardData.argtypes = [win.UINT, win.HANDLE]
    user.SetClipboardData.restype = win.HANDLE
    kernel.GlobalAlloc.argtypes = [win.UINT, ctypes.c_size_t]
    kernel.GlobalAlloc.restype = win.HGLOBAL
    kernel.GlobalLock.argtypes = kernel.GlobalUnlock.argtypes = kernel.GlobalFree.argtypes = [win.HGLOBAL]
    kernel.GlobalLock.restype = win.LPVOID
    kernel.GlobalFree.restype = win.HGLOBAL
    return user, kernel


@contextmanager
def _open():
    user, kernel = _apis()
    # HWND_MESSAGE cria um proprietário sem janela visível para SetClipboardData.
    hwnd = user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, -3, None, None, None)
    if not hwnd:
        raise OSError()
    try:
        if not user.OpenClipboard(hwnd):
            raise OSError()
        try:
            yield user, kernel
        finally:
            user.CloseClipboard()
    finally:
        user.DestroyWindow(hwnd)


def _put(user, kernel, fmt, data):
    handle = kernel.GlobalAlloc(2, len(data))  # GMEM_MOVEABLE
    if not handle:
        raise OSError()
    try:
        address = kernel.GlobalLock(handle)
        if not address:
            raise OSError()
        try:
            ctypes.memmove(address, data, len(data))
        finally:
            kernel.GlobalUnlock(handle)
        if not user.SetClipboardData(fmt, handle):
            raise OSError()
    except BaseException:
        kernel.GlobalFree(handle)
        raise
    # Ao aceitar o formato, o Windows assume a memória.


def copy_login(url):
    try:
        with _open() as (user, kernel):
            exclude = user.RegisterClipboardFormatW(_EXCLUDE)
            if not exclude or not user.EmptyClipboard():
                raise OSError()
            # Não publicar o endereço sem a exclusão de histórico e sincronização.
            _put(user, kernel, exclude, b"\x01")
            _put(user, kernel, _UNICODE, (url + "\0").encode("utf-16-le"))
            serial = user.GetClipboardSequenceNumber()
            if not serial:
                user.EmptyClipboard()
                raise OSError()
            return serial
    except (AttributeError, OSError):
        raise DesktopError("Não foi possível copiar o link no PC. Tente abrir uma janela privada.") from None


def clear_login(serial):
    try:
        with _open() as (user, _):
            # Comparar com a área bloqueada, sem ler nem apagar uma cópia posterior.
            if serial and user.GetClipboardSequenceNumber() == serial and not user.EmptyClipboard():
                raise OSError()
    except (AttributeError, OSError):
        logger.warning("Não foi possível limpar a área de transferência do login.")
