"""Terminal user interface for reaper-suite.

Pure standard library. Uses raw ANSI escapes for a clean look and falls back to
plain numbered prompts when the terminal is not interactive (for example when an
autoupdate timer runs it).
"""

from __future__ import annotations

import os
import sys
import termios
import tty

ESCAPE = "\033["


class C:
    """ANSI helpers that no-op when colour is disabled."""

    enabled = True

    @classmethod
    def _wrap(cls, code: str, text: str) -> str:
        return f"{ESCAPE}{code}m{text}{ESCAPE}0m" if cls.enabled else str(text)

    @classmethod
    def bold(cls, t): return cls._wrap("1", t)
    @classmethod
    def dim(cls, t): return cls._wrap("2", t)
    @classmethod
    def red(cls, t): return cls._wrap("31", t)
    @classmethod
    def green(cls, t): return cls._wrap("32", t)
    @classmethod
    def yellow(cls, t): return cls._wrap("33", t)
    @classmethod
    def blue(cls, t): return cls._wrap("34", t)
    @classmethod
    def magenta(cls, t): return cls._wrap("35", t)
    @classmethod
    def cyan(cls, t): return cls._wrap("36", t)
    @classmethod
    def bold_cyan(cls, t): return cls._wrap("1;36", t)
    @classmethod
    def bold_green(cls, t): return cls._wrap("1;32", t)
    @classmethod
    def bold_yellow(cls, t): return cls._wrap("1;33", t)
    @classmethod
    def invert(cls, t): return cls._wrap("7", t)


def setup_colour() -> None:
    C.enabled = (
        sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb")
        and not os.environ.get("NO_COLOR")
    )


# --------------------------------------------------------------------------
# Messages
# --------------------------------------------------------------------------

def header(text: str) -> None:
    line = "─" * max(len(text) + 2, 40)
    print(C.bold_cyan(f"\n {text}"))
    print(C.dim(f" {line}"))


def kv(key: str, value: str) -> None:
    print(f"  {key:<16} {value}")


def info(text: str) -> None:
    print(f"  {C.cyan('→')} {text}")


def ok(text: str) -> None:
    print(f"  {C.green('✓')} {text}")


def warn(text: str) -> None:
    print(f"  {C.yellow('!')} {text}", file=sys.stderr)


def dim(text: str) -> None:
    print(C.dim(f"  {text}"))


def pause(text: str = "Press Enter to continue…") -> None:
    if not sys.stdin.isatty():
        return
    try:
        input(C.dim(f"\n  {text}"))
    except (EOFError, KeyboardInterrupt):
        print()


# --------------------------------------------------------------------------
# Input helpers
# --------------------------------------------------------------------------

def _read_key() -> str:
    """Read one keypress in raw mode. Returns 'up', 'down', 'space', 'enter',
    'quit' or the literal character."""
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            seq = sys.stdin.read(1)
            if seq == "[":
                code = sys.stdin.read(1)
                return {"A": "up", "B": "down"}.get(code, "")
            return "quit"
        if ch in ("\r", "\n"):
            return "enter"
        if ch == " ":
            return "space"
        if ch in ("q", "Q"):
            return "quit"
        if ch == "\x03":  # Ctrl-C
            raise KeyboardInterrupt
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _interactive() -> bool:
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except ValueError:
        return False


def menu(options: list[str]) -> int | None:
    """Vertical menu. Returns the chosen index, or None when non-interactive."""
    if not _interactive():
        # Numbered fallback.
        for i, opt in enumerate(options, 1):
            print(f"  {i}) {opt}")
        try:
            raw = input("  Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        return None

    selected = 0
    lines = len(options)
    # Reserve the block with newlines so we can move the cursor back up.
    for _ in options:
        print()
    sys.stdout.write(f"{ESCAPE}{lines}A")
    sys.stdout.flush()

    def render() -> None:
        for i, opt in enumerate(options):
            if i == selected:
                sys.stdout.write(f"\r{ESCAPE}K  {C.invert(' ' + opt + ' ')}\n")
            else:
                sys.stdout.write(f"\r{ESCAPE}K    {opt}\n")
        sys.stdout.flush()
        sys.stdout.write(f"{ESCAPE}{lines}A")
        sys.stdout.flush()

    render()
    try:
        while True:
            key = _read_key()
            if key == "up":
                selected = (selected - 1) % len(options)
            elif key == "down":
                selected = (selected + 1) % len(options)
            elif key == "enter":
                sys.stdout.write(f"{ESCAPE}{lines}B")
                sys.stdout.flush()
                return selected
            elif key == "quit":
                sys.stdout.write(f"{ESCAPE}{lines}B")
                sys.stdout.flush()
                return None
            render()
    except KeyboardInterrupt:
        sys.stdout.write(f"{ESCAPE}{lines}B")
        sys.stdout.flush()
        return None


def checklist(items: list[str], preselected: list[str] | None = None) -> list[str]:
    """Multi-select list. Returns the selected items (empty = none chosen)."""
    preselected = set(preselected or [])
    if not _interactive():
        chosen = []
        for item in items:
            mark = "Y/n" if item in preselected else "y/N"
            try:
                raw = input(f"  Install {item}? [{mark}] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                break
            if raw in ("y", "yes") or (raw == "" and item in preselected):
                chosen.append(item)
        return chosen

    checked = [item in preselected for item in items]
    cursor = 0
    lines = len(items) + 2
    print(C.dim("  ↑/↓ move · Space toggle · Enter confirm"))
    for _ in range(len(items)):
        print()
    sys.stdout.write(f"{ESCAPE}{len(items)}A")
    sys.stdout.flush()

    def render() -> None:
        for i, item in enumerate(items):
            box = "[x]" if checked[i] else "[ ]"
            text = f" {box} {item}"
            if i == cursor:
                sys.stdout.write(f"\r{ESCAPE}K{C.invert(text)}\n")
            else:
                sys.stdout.write(f"\r{ESCAPE}K{text}\n")
        sys.stdout.flush()
        sys.stdout.write(f"{ESCAPE}{len(items)}A")
        sys.stdout.flush()

    render()
    try:
        while True:
            key = _read_key()
            if key == "up":
                cursor = (cursor - 1) % len(items)
            elif key == "down":
                cursor = (cursor + 1) % len(items)
            elif key == "space":
                checked[cursor] = not checked[cursor]
            elif key == "enter":
                sys.stdout.write(f"{ESCAPE}{len(items)}B")
                sys.stdout.flush()
                return [item for item, on in zip(items, checked) if on]
            elif key == "quit":
                sys.stdout.write(f"{ESCAPE}{len(items)}B")
                sys.stdout.flush()
                return []
            render()
    except KeyboardInterrupt:
        sys.stdout.write(f"{ESCAPE}{len(items)}B")
        sys.stdout.flush()
        return []


def confirm(question: str, default: bool = True) -> bool:
    if not _interactive():
        return default
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        raw = input(f"  {question} {suffix} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not raw:
        return default
    return raw in ("y", "yes")


def select_one(options: list[str]) -> int | None:
    """Pick one entry from a list. Alias of menu(), kept for readability at call
    sites that choose from a set of items rather than commands."""
    return menu(options)
