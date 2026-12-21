"""Follow the macOS media output without polling PortAudio's cached device list."""

import ctypes
import sys
import time
from functools import lru_cache


class _Address(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint32) for name in ("selector", "scope", "element")]


@lru_cache(maxsize=1)
def _get_property():
    core = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
    get = core.AudioObjectGetPropertyData
    get.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(_Address),
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    get.restype = ctypes.c_int32
    return get


def default_output():
    """Return kAudioHardwarePropertyDefaultOutputDevice, 0 if absent, None on error."""
    address = _Address(
        int.from_bytes(b"dOut", "big"), int.from_bytes(b"glob", "big"), 0
    )
    device = ctypes.c_uint32()
    size = ctypes.c_uint32(ctypes.sizeof(device))
    try:
        status = _get_property()(
            1, ctypes.byref(address), 0, None, ctypes.byref(size), ctypes.byref(device)
        )
    except (OSError, AttributeError):
        return None
    return device.value if status == 0 else None


class OutputRoute:
    """Only the CLI owns PortAudio. Never reinitialize it from the audio callback."""

    def __init__(self, player, device, notify):
        import sounddevice as sd

        self.player = player
        self.sd = sd
        self.notify = notify
        self.follow = sys.platform == "darwin" and device is None
        self.current = default_output() if self.follow else None
        self.next_check = 0.0
        self.waiting = False
        self.announce()

    def announce(self):
        name = self.sd.query_devices(self.player.stream.device, "output")["name"]
        suffix = " (macOS-Standard)" if self.follow else ""
        self.notify(f"Ausgabe: {name}{suffix}")

    def poll(self):
        if not self.follow or time.monotonic() < self.next_check:
            return
        self.next_check = time.monotonic() + 0.25
        target = default_output()
        if target is None or (target == self.current and not self.waiting):
            return

        sd = self.sd
        try:
            self.player.close()
            if target:
                # A Bluetooth output can have appeared since sounddevice was
                # imported. Re-enumerate only after the old stream is closed.
                if sd._initialized:
                    sd._terminate()
                sd._initialize()
                self.player.start(None)
                self.announce()
                self.current = target
                self.waiting = False
                return
        except (sd.PortAudioError, ValueError, OSError):
            # Bluetooth negotiation can temporarily leave no usable device.
            self.next_check = time.monotonic() + 0.75
        if not self.waiting:
            self.notify("Warte auf den macOS-Audioausgang …")
        self.waiting = True
