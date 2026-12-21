import ctypes
from ctypes import wintypes


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

INSTANCE_NAME = r"Local\Jarvis-Assistant-SingleInstance"
ERROR_ALREADY_EXISTS = 183


class InstanceLock:
    def __init__(self, name=INSTANCE_NAME):
        self.name = name
        self.handle = None

    def acquire(self):
        if self.handle is not None:
            raise RuntimeError("The application instance lock is already held.")
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)
        if error == ERROR_ALREADY_EXISTS:
            if not kernel32.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())
            return False
        self.handle = handle
        return True

    def close(self):
        if self.handle is not None:
            handle = self.handle
            self.handle = None
            if not kernel32.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())
