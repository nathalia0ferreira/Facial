"""
janela.py — ajustes da janela nativa do Windows: centralizar na tela e pintar
a barra de título NATIVA com as cores do app (static/style.css), em vez de
trocar por uma barra desenhada em HTML.

A barra nativa mantém tudo o que o Windows faz sozinho (arrastar, encaixar
nas bordas, duplo clique para maximizar, redimensionar); só a cor muda.
Usa a API DWM do Windows 11. No Windows 10 só o modo escuro é aplicado e as
cores exatas são ignoradas, sem erro.
"""

import ctypes
import os
from ctypes import wintypes

# Atributos de DwmSetWindowAttribute
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36


def _colorref(hex_color: str) -> int:
    """'#rrggbb' -> COLORREF (0x00bbggrr), formato que a DWM espera."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return (b << 16) | (g << 8) | r


def _find_own_window(title: str) -> int:
    """HWND da janela deste processo com o título dado. Filtra pelo PID para
    não pegar outra janela com o mesmo nome (ex.: uma pasta aberta)."""
    user32 = ctypes.windll.user32
    pid = os.getpid()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(callback, 0)
    return found[0] if found else 0


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def centralizar(title: str) -> bool:
    """Centraliza a janela na área útil (sem a barra de tarefas) do monitor
    em que ela está. Tudo em pixels físicos, então funciona com qualquer
    escala de tela. Antes, encolhe a janela para no máximo 90% da área útil
    (o Windows respeita o min_size). Se nem o mínimo couber, abre maximizada
    em vez de ficar cortada para fora da tela.
    Retorna False se a janela não foi achada."""
    hwnd = _find_own_window(title)
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    _MONITOR_DEFAULTTONEAREST = 2
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    monitor = user32.MonitorFromWindow(wintypes.HWND(hwnd), _MONITOR_DEFAULTTONEAREST)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    work = info.rcWork
    work_w, work_h = work.right - work.left, work.bottom - work.top
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    target_w = min(rect.right - rect.left, int(work_w * 0.9))
    target_h = min(rect.bottom - rect.top, int(work_h * 0.9))
    _SWP_NOMOVE, _SWP_NOZORDER = 0x0002, 0x0004
    user32.SetWindowPos(
        wintypes.HWND(hwnd), None, 0, 0, target_w, target_h, _SWP_NOMOVE | _SWP_NOZORDER
    )
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    win_w, win_h = rect.right - rect.left, rect.bottom - rect.top
    if win_w > work_w or win_h > work_h:
        _SW_MAXIMIZE = 3
        user32.ShowWindow(wintypes.HWND(hwnd), _SW_MAXIMIZE)
        return True
    x = work.left + (work_w - win_w) // 2
    y = work.top + (work_h - win_h) // 2
    _SWP_NOSIZE = 0x0001
    return bool(user32.SetWindowPos(
        wintypes.HWND(hwnd), None, x, y, 0, 0, _SWP_NOSIZE | _SWP_NOZORDER
    ))


def aplicar_tema(title: str, fundo: str, texto: str, borda: str) -> bool:
    """Aplica as cores à barra de título. Retorna False se a janela não foi
    achada; a barra fica no padrão do Windows, sem afetar o resto do app."""
    hwnd = _find_own_window(title)
    if not hwnd:
        return False
    dwm = ctypes.windll.dwmapi
    attrs = [
        (_DWMWA_USE_IMMERSIVE_DARK_MODE, 1),  # ícones de minimizar/fechar claros
        (_DWMWA_CAPTION_COLOR, _colorref(fundo)),
        (_DWMWA_TEXT_COLOR, _colorref(texto)),
        (_DWMWA_BORDER_COLOR, _colorref(borda)),
    ]
    for attr, value in attrs:
        val = ctypes.c_int(value)
        # Retorno ignorado de propósito: Windows 10 recusa as cores (só aceita
        # o modo escuro) e isso não deve impedir a janela de abrir.
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val))
    return True


class _WtaOptions(ctypes.Structure):
    _fields_ = [("dwFlags", wintypes.DWORD), ("dwMask", wintypes.DWORD)]


def ocultar_titulo_e_icone(title: str) -> bool:
    """Não desenha o ícone nem o texto na barra de título. O título continua
    existindo para a barra de tarefas e o Alt+Tab; só some da barra."""
    hwnd = _find_own_window(title)
    if not hwnd:
        return False
    _WTA_NONCLIENT = 1
    _WTNCA_NODRAWCAPTION, _WTNCA_NODRAWICON = 0x1, 0x2
    flags = _WTNCA_NODRAWCAPTION | _WTNCA_NODRAWICON
    opts = _WtaOptions(flags, flags)
    result = ctypes.windll.uxtheme.SetWindowThemeAttribute(
        wintypes.HWND(hwnd), _WTA_NONCLIENT, ctypes.byref(opts), ctypes.sizeof(opts)
    )
    # Nesta janela o Windows ignora NODRAWICON; trocar o ícone PEQUENO (o da
    # barra) por um transparente resolve. O ícone grande, usado na barra de
    # tarefas e no Alt+Tab, não muda.
    _set_blank_small_icon(hwnd)
    return result == 0  # S_OK


_blank_icon = None  # mantido vivo enquanto a janela existir


def _set_blank_small_icon(hwnd: int) -> None:
    global _blank_icon
    user32 = ctypes.windll.user32
    user32.CreateIcon.restype = wintypes.HICON
    if _blank_icon is None:
        size = 16
        and_mask = (ctypes.c_ubyte * (size * size // 8))(*([0xFF] * (size * size // 8)))
        xor_mask = (ctypes.c_ubyte * (size * size // 8))()
        _blank_icon = user32.CreateIcon(None, size, size, 1, 1, and_mask, xor_mask)
    _WM_SETICON, _ICON_SMALL = 0x0080, 0
    user32.SendMessageW(wintypes.HWND(hwnd), _WM_SETICON, _ICON_SMALL, _blank_icon)


assert _colorref("#0d1526") == 0x0026150D  # autoteste da conversão de cor


def liberar_camera_local() -> None:
    """
    Concede a câmera automaticamente à página do próprio app. Sem isso, o
    WebView2 trata o app como um site e pergunta a cada abertura (a porta
    do servidor interno muda a cada execução, então ele nunca lembra).

    Só a câmera, e só para http://127.0.0.1 (o servidor interno do app):
    qualquer outra origem ou permissão segue o comportamento padrão.

    shortcut: estende um método interno do pywebview (EdgeChrome.on_webview_ready),
    versão fixada em requirements.txt; conferir ao atualizar o pywebview.
    """
    from webview.platforms import edgechromium

    original = edgechromium.EdgeChrome.on_webview_ready

    def on_webview_ready(self, sender, args):
        original(self, sender, args)
        if sender.CoreWebView2 is not None:
            sender.CoreWebView2.PermissionRequested += _conceder_camera

    edgechromium.EdgeChrome.on_webview_ready = on_webview_ready


def _conceder_camera(_sender, args) -> None:
    from Microsoft.Web.WebView2.Core import (
        CoreWebView2PermissionKind,
        CoreWebView2PermissionState,
    )

    if (
        args.PermissionKind == CoreWebView2PermissionKind.Camera
        and args.Uri.startswith("http://127.0.0.1:")
    ):
        args.State = CoreWebView2PermissionState.Allow
