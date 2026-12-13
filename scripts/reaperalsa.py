"""A very small ALSA sequencer binding (ctypes, libasound.so.2), for the pedal
learn flow and its tests.

Only what reaper-suite needs: open a client, make one port, connect it to
every MIDI source (or to the ones whose name matches a filter), read Program
Change, Control Change and Note On events, and send them (the tests drive the
learn flow through a virtual port). No third-party Python package is needed;
libasound is on every Linux desktop with sound.

The event layout is the kernel's struct snd_seq_event (28 bytes): type,
flags, tag, queue, an 8-byte time stamp, source and destination addresses
(client, port), then 12 bytes of event data.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import time
from dataclasses import dataclass

# Event types (alsa/seq_event.h).
EV_NOTEON = 6
EV_NOTEOFF = 7
EV_CONTROLLER = 10
EV_PGMCHANGE = 11

# Port capabilities and types (alsa/seq.h).
CAP_READ = 1 << 0
CAP_WRITE = 1 << 1
CAP_SUBS_READ = 1 << 5
CAP_SUBS_WRITE = 1 << 6
CAP_NO_EXPORT = 1 << 7
TYPE_MIDI_GENERIC = 1 << 1
TYPE_APPLICATION = 1 << 20

OPEN_OUTPUT = 1
OPEN_INPUT = 2
OPEN_DUPLEX = 3
NONBLOCK = 1

QUEUE_DIRECT = 253
ADDRESS_SUBSCRIBERS = 254
ADDRESS_UNKNOWN = 253
SYSTEM_CLIENT = 0

EAGAIN = 11


class AlsaError(Exception):
    """No ALSA sequencer (no libasound, no /dev/snd/seq) or a call failed."""


class _Event(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ubyte),
        ("flags", ctypes.c_ubyte),
        ("tag", ctypes.c_ubyte),
        ("queue", ctypes.c_ubyte),
        ("time", ctypes.c_ubyte * 8),
        ("src_client", ctypes.c_ubyte),
        ("src_port", ctypes.c_ubyte),
        ("dst_client", ctypes.c_ubyte),
        ("dst_port", ctypes.c_ubyte),
        ("data", ctypes.c_ubyte * 12),
    ]


assert ctypes.sizeof(_Event) == 28


@dataclass(frozen=True)
class Message:
    """One MIDI message: kind is "pc", "cc" or "note"; channel 1 to 16;
    number is the program, controller or note number; value is the CC value
    or note velocity (0 for a Program Change)."""
    kind: str
    channel: int
    number: int
    value: int = 0
    source: str = ""

    def describe(self) -> str:
        what = {"pc": "Program Change", "cc": "CC", "note": "Note"}[self.kind]
        return f"{what} {self.number} on channel {self.channel}"


_lib = None


def _load():
    global _lib
    if _lib is not None:
        return _lib
    name = ctypes.util.find_library("asound") or "libasound.so.2"
    try:
        lib = ctypes.CDLL(name)
    except OSError as exc:
        raise AlsaError(f"libasound is not available: {exc}") from exc
    vp = ctypes.c_void_p
    lib.snd_seq_open.argtypes = [ctypes.POINTER(vp), ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    lib.snd_seq_close.argtypes = [vp]
    lib.snd_seq_set_client_name.argtypes = [vp, ctypes.c_char_p]
    lib.snd_seq_client_id.argtypes = [vp]
    lib.snd_seq_create_simple_port.argtypes = [vp, ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint]
    lib.snd_seq_connect_from.argtypes = [vp, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lib.snd_seq_connect_to.argtypes = [vp, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lib.snd_seq_event_input.argtypes = [vp, ctypes.POINTER(ctypes.POINTER(_Event))]
    lib.snd_seq_event_output_direct.argtypes = [vp, ctypes.POINTER(_Event)]
    lib.snd_seq_client_info_malloc.argtypes = [ctypes.POINTER(vp)]
    lib.snd_seq_client_info_free.argtypes = [vp]
    lib.snd_seq_client_info_set_client.argtypes = [vp, ctypes.c_int]
    lib.snd_seq_client_info_get_client.argtypes = [vp]
    lib.snd_seq_client_info_get_name.argtypes = [vp]
    lib.snd_seq_client_info_get_name.restype = ctypes.c_char_p
    lib.snd_seq_query_next_client.argtypes = [vp, vp]
    lib.snd_seq_port_info_malloc.argtypes = [ctypes.POINTER(vp)]
    lib.snd_seq_port_info_free.argtypes = [vp]
    lib.snd_seq_port_info_set_client.argtypes = [vp, ctypes.c_int]
    lib.snd_seq_port_info_set_port.argtypes = [vp, ctypes.c_int]
    lib.snd_seq_port_info_get_port.argtypes = [vp]
    lib.snd_seq_port_info_get_capability.argtypes = [vp]
    lib.snd_seq_port_info_get_capability.restype = ctypes.c_uint
    lib.snd_seq_port_info_get_name.argtypes = [vp]
    lib.snd_seq_port_info_get_name.restype = ctypes.c_char_p
    lib.snd_seq_query_next_port.argtypes = [vp, vp]
    _lib = lib
    return lib


def available() -> bool:
    try:
        _load()
    except AlsaError:
        return False
    return os.path.exists("/dev/snd/seq")


@dataclass(frozen=True)
class Port:
    client: int
    port: int
    client_name: str
    port_name: str
    caps: int

    @property
    def label(self) -> str:
        return f"{self.client_name}: {self.port_name} ({self.client}:{self.port})"


class Sequencer:
    """One ALSA sequencer client with one port."""

    def __init__(self, name: str, *, receive: bool):
        lib = _load()
        self._lib = lib
        handle = ctypes.c_void_p()
        rc = lib.snd_seq_open(ctypes.byref(handle), b"default", OPEN_DUPLEX, NONBLOCK)
        if rc < 0:
            raise AlsaError(f"cannot open the ALSA sequencer (error {rc}); is /dev/snd/seq there?")
        self._seq = handle
        lib.snd_seq_set_client_name(handle, name.encode())
        if receive:
            caps = CAP_WRITE | CAP_SUBS_WRITE
        else:
            caps = CAP_READ | CAP_SUBS_READ
        port = lib.snd_seq_create_simple_port(handle, name.encode(), caps,
                                              TYPE_MIDI_GENERIC | TYPE_APPLICATION)
        if port < 0:
            self.close()
            raise AlsaError(f"cannot create an ALSA sequencer port (error {port})")
        self.port = port
        self.client = lib.snd_seq_client_id(handle)

    def close(self) -> None:
        if self._seq:
            self._lib.snd_seq_close(self._seq)
            self._seq = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- ports -------------------------------------------------------------

    def ports(self) -> list[Port]:
        lib = self._lib
        out: list[Port] = []
        ci = ctypes.c_void_p()
        pi = ctypes.c_void_p()
        lib.snd_seq_client_info_malloc(ctypes.byref(ci))
        lib.snd_seq_port_info_malloc(ctypes.byref(pi))
        try:
            lib.snd_seq_client_info_set_client(ci, -1)
            while lib.snd_seq_query_next_client(self._seq, ci) >= 0:
                client = lib.snd_seq_client_info_get_client(ci)
                cname = (lib.snd_seq_client_info_get_name(ci) or b"").decode("utf-8", "replace")
                lib.snd_seq_port_info_set_client(pi, client)
                lib.snd_seq_port_info_set_port(pi, -1)
                while lib.snd_seq_query_next_port(self._seq, pi) >= 0:
                    out.append(Port(client, lib.snd_seq_port_info_get_port(pi), cname,
                                    (lib.snd_seq_port_info_get_name(pi) or b"").decode("utf-8", "replace"),
                                    lib.snd_seq_port_info_get_capability(pi)))
        finally:
            lib.snd_seq_port_info_free(pi)
            lib.snd_seq_client_info_free(ci)
        return out

    def sources(self, match: str | None = None) -> list[Port]:
        """Ports that send MIDI and accept subscribers: every MIDI source but
        the System client, ourselves and REAPER's own ports. With `match`,
        only ports whose client or port name contains it (any case)."""
        out = []
        for p in self.ports():
            if p.client in (SYSTEM_CLIENT, self.client):
                continue
            if (p.caps & (CAP_READ | CAP_SUBS_READ)) != (CAP_READ | CAP_SUBS_READ) or p.caps & CAP_NO_EXPORT:
                continue
            if "reaper" in p.client_name.lower():
                continue
            if match and match.lower() not in (p.client_name + " " + p.port_name).lower():
                continue
            out.append(p)
        return out

    def connect_from(self, port: Port) -> bool:
        return self._lib.snd_seq_connect_from(self._seq, self.port, port.client, port.port) >= 0

    def connect_to(self, client: int, port: int) -> bool:
        return self._lib.snd_seq_connect_to(self._seq, self.port, client, port) >= 0

    # -- events ------------------------------------------------------------

    def read(self) -> Message | None:
        """The next PC, CC or Note On (velocity > 0); None when nothing is
        waiting. Other events are dropped."""
        ev = ctypes.POINTER(_Event)()
        while True:
            rc = self._lib.snd_seq_event_input(self._seq, ctypes.byref(ev))
            if rc < 0:
                return None
            e = ev.contents
            d = bytes(e.data)
            src = f"{e.src_client}:{e.src_port}"
            if e.type in (EV_CONTROLLER, EV_PGMCHANGE):
                channel = d[0]
                param = int.from_bytes(d[4:8], "little")
                value = int.from_bytes(d[8:12], "little", signed=True)
                if e.type == EV_PGMCHANGE:
                    return Message("pc", channel + 1, value & 127, 0, src)
                return Message("cc", channel + 1, param & 127, value & 127, src)
            if e.type == EV_NOTEON and d[2] > 0:
                return Message("note", d[0] + 1, d[1], d[2], src)

    def wait(self, timeout: float) -> Message | None:
        end = time.monotonic() + timeout
        while True:
            msg = self.read()
            if msg is not None:
                return msg
            if time.monotonic() >= end:
                return None
            time.sleep(0.005)

    def drain(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.read() is None:
                time.sleep(0.005)

    def send(self, msg: Message) -> None:
        """Send to every subscriber of our port (the tests' fake pedal)."""
        e = _Event()
        e.queue = QUEUE_DIRECT
        e.src_port = self.port
        e.dst_client = ADDRESS_SUBSCRIBERS
        e.dst_port = ADDRESS_UNKNOWN
        data = bytearray(12)
        data[0] = (msg.channel - 1) & 15
        if msg.kind == "pc":
            e.type = EV_PGMCHANGE
            data[8:12] = int(msg.number).to_bytes(4, "little", signed=True)
        elif msg.kind == "cc":
            e.type = EV_CONTROLLER
            data[4:8] = int(msg.number).to_bytes(4, "little")
            data[8:12] = int(msg.value).to_bytes(4, "little", signed=True)
        elif msg.kind == "note":
            e.type = EV_NOTEON
            data[1] = msg.number & 127
            data[2] = (msg.value or 100) & 127
        else:
            raise ValueError(msg.kind)
        ctypes.memmove(e.data, bytes(data), 12)
        rc = self._lib.snd_seq_event_output_direct(self._seq, ctypes.byref(e))
        if rc < 0:
            raise AlsaError(f"sending failed (error {rc})")
