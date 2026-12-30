"""Interactive Windows 11 consent for one operation in Start Omni.

The accelerator never collects a PIN. Only the system verifier can confirm.
Callers bind the public review message to the exact action and recheck it
before dispatch. No stored decision, command argument or window is accepted.
"""
from contextlib import ExitStack
import ctypes as C
import importlib.util
import os
from pathlib import Path
import sys
import threading
import time
from uuid import UUID


# Windows SDK userconsentverifierinterop.h, windows.security.credentials.ui.h,
# and asyncinfo.h. The async operation is specialized for the result enum.
_INTEROP = UUID('39e050c3-4e74-441a-8dc0-b81104df949c')
_RESULT = UUID('fd596ffd-2318-558f-9dbe-d21df43764a5')
_INFO = UUID('00000036-0000-0000-c000-000000000046')
_CLASS = 'Windows.Security.Credentials.UI.UserConsentVerifier'
_LOCK = threading.Lock()
_PTR, _INT, _DWORD = C.c_void_p, C.c_int32, C.c_uint32


def _supported():
    return (sys.platform == 'win32' and os.name == 'nt' and C.sizeof(_PTR) == 8
            and sys.getwindowsversion().build >= 22000 and sys.getwindowsversion().product_type == 1)


def _active():
    path = Path(__file__).resolve().parents[2] / 'omni-artifact-accelerator/scripts/api_setup.py'
    spec = importlib.util.spec_from_file_location('_draft_desktop', path)
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    return setup._active_windows_desktop()


def _api(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


def _ok(hr):
    if hr != 0:
        raise OSError('verification_unavailable')


def _guid(value):
    return (_DWORD * 4).from_buffer_copy(value.bytes_le)


def _method(obj, index, *args):
    # IUnknown occupies slots 0-2, IInspectable 3-5.
    table = C.cast(obj, C.POINTER(C.POINTER(_PTR))).contents
    if not table[index]:
        raise OSError('verification_unavailable')
    return C.WINFUNCTYPE(_INT, _PTR, *args)(table[index])


def _interface(stack, call, *args):
    obj = _PTR()
    _ok(call(*args, C.byref(obj)))
    if not obj.value:
        raise OSError('verification_unavailable')
    stack.callback(_method(obj, 2), obj)  # IUnknown.Release
    return obj


def _string(stack, rt, text):
    create = _api(rt, 'WindowsCreateString', _INT, C.c_wchar_p, _DWORD, C.POINTER(_PTR))
    delete = _api(rt, 'WindowsDeleteString', _INT, _PTR)
    handle = _PTR()
    _ok(create(text, len(text.encode('utf-16-le')) // 2, C.byref(handle)))
    stack.callback(delete, handle)
    return handle


def _owner(stack):
    """Use a visible window on our own dedicated thread. Never borrow a chat window."""
    from ctypes import wintypes as W
    user = C.WinDLL('user32.dll', winmode=0x800)
    kernel = C.WinDLL('kernel32.dll', winmode=0x800)
    thread = _api(kernel, 'GetCurrentThreadId', _DWORD)()
    module = _api(kernel, 'GetModuleHandleW', _PTR, C.c_wchar_p)(None)
    create = _api(user, 'CreateWindowExW', _PTR, _DWORD, C.c_wchar_p, C.c_wchar_p, _DWORD,
                  _INT, _INT, _INT, _INT, _PTR, _PTR, _PTR, _PTR)
    destroy = _api(user, 'DestroyWindow', _INT, _PTR)
    foreground = _api(user, 'GetForegroundWindow', _PTR)
    owner = _api(user, 'GetWindowThreadProcessId', _DWORD, _PTR, C.POINTER(_DWORD))
    visible = _api(user, 'IsWindowVisible', _INT, _PTR)
    minimized = _api(user, 'IsIconic', _INT, _PTR)
    peek = _api(user, 'PeekMessageW', _INT, C.POINTER(W.MSG), _PTR, _DWORD, _DWORD, _DWORD)
    dispatch = _api(user, 'DispatchMessageW', C.c_ssize_t, C.POINTER(W.MSG))
    # System STATIC class, top-level caption and close button. Never force focus.
    hwnd = create(0, 'STATIC', 'Start Omni draft verification', 0x00C80000,
                  -2147483648, 0, 420, 100, None, None, module, None)
    if not hwnd:
        raise OSError('window_unavailable')
    stack.callback(destroy, hwnd)
    show = _api(user, 'ShowWindow', _INT, _PTR, _INT)
    show(hwnd, 1)
    if not visible(hwnd):
        show(hwnd, 1)  # A desktop launcher may have suppressed the first ShowWindow.

    def pump(require_focus=False):
        msg = W.MSG()
        for _ in range(64):
            if not peek(C.byref(msg), None, 0, 0, 1):
                break
            if msg.message in (0x10, 0x12):  # WM_CLOSE, WM_QUIT
                return False
            dispatch(C.byref(msg))
        pid = _DWORD()
        return (owner(hwnd, C.byref(pid)) == thread and pid.value == os.getpid()
                and visible(hwnd) and not minimized(hwnd) and (not require_focus or foreground() == hwnd))

    return hwnd, pump


def _wait(info, operation, pump, deadline, stopped):
    status = _method(info, 7, C.POINTER(_INT))
    completed = False
    try:
        while not stopped.is_set() and time.monotonic() < deadline and pump():
            state = _INT(-1)
            _ok(status(info, C.byref(state)))
            if state.value == 0:  # Started
                stopped.wait(0.04)
                continue
            completed = True
            if state.value != 1:  # Completed
                return False
            result = _INT(-1)
            _ok(_method(operation, 8, C.POINTER(_INT))(operation, C.byref(result)))
            return (result.value == 0 and not stopped.is_set() and time.monotonic() < deadline
                    and pump() and _active())  # UserConsentVerificationResult.Verified
        return False
    finally:
        if completed:
            _ok(_method(info, 10)(info))  # IAsyncInfo.Close
        else:
            _method(info, 9)(info)  # IAsyncInfo.Cancel


def _verify(message, deadline, stopped):
    rt = C.WinDLL('combase.dll', winmode=0x800)
    initialize = _api(rt, 'RoInitialize', _INT, _DWORD)
    uninitialize = _api(rt, 'RoUninitialize', None)
    factory = _api(rt, 'RoGetActivationFactory', _INT, _PTR, _PTR, C.POINTER(_PTR))
    with ExitStack() as stack:
        if initialize(0) not in (0, 1):  # Single-threaded apartment
            return False
        stack.callback(uninitialize)
        hwnd, pump = _owner(stack)
        verifier = _interface(stack, factory, _string(stack, rt, _CLASS), _guid(_INTEROP))
        request = _method(verifier, 6, _PTR, _PTR, _PTR, C.POINTER(_PTR))
        prompt = _string(stack, rt, message)
        # Let the user activate this window when foreground switching is restricted.
        while not pump(True):
            if not pump() or time.monotonic() >= deadline or stopped.wait(0.04):
                return False
        if not _active() or stopped.is_set() or time.monotonic() >= deadline or not pump(True):
            return False
        operation = _interface(stack, request, verifier, hwnd, prompt, _guid(_RESULT))
        query = _method(operation, 0, _PTR, C.POINTER(_PTR))
        info = _interface(stack, query, operation, _guid(_INFO))
        return _wait(info, operation, pump, deadline, stopped)


def confirm(message: str, *, timeout=120) -> bool:
    """Ask Windows once. A canceled, interrupted, incomplete or late verification always holds."""
    stopped = threading.Event()
    verified = threading.Event()

    def run():
        try:
            if _verify(message, deadline, stopped) is True:
                verified.set()
        except (Exception, KeyboardInterrupt):
            pass
        finally:
            _LOCK.release()

    try:
        if (type(message) is not str or not message.strip() or not message.replace('\n', ' ').isprintable()
                or len(message.encode('utf-16-le')) > 1024 or type(timeout) is not int or not 1 <= timeout <= 120
                or not _supported() or not _active()):
            return False
        deadline = time.monotonic() + timeout
        worker = threading.Thread(target=run, daemon=True)
        if not _LOCK.acquire(blocking=False):
            return False
        try:
            worker.start()
        except Exception:
            _LOCK.release()
            raise
        worker.join(timeout)
        return not worker.is_alive() and time.monotonic() < deadline and verified.is_set()
    except (Exception, KeyboardInterrupt):
        return False
    finally:
        stopped.set()
