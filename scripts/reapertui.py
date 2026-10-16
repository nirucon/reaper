"""Terminal user interface for reaper-suite.

Standard library only: the tool must run on a fresh Arch, Debian or Void box
without installing anything.

The interface is a small full-screen application. It draws a framed layout with
a title bar, a status list, and a context-sensitive key hint at the bottom, and
redraws only when something changes. On a non-interactive terminal it degrades
to plain numbered questions so timers and pipes keep working.
"""

from __future__ import annotations

import os
import shutil
import sys
import termios
import tty

ESC = "\033["


class C:
    """Colour helpers that turn themselves off when colour is unwanted."""

    enabled = True

    @classmethod
    def _wrap(cls, code: str, text) -> str:
        return f"{ESC}{code}m{text}{ESC}0m" if cls.enabled else str(text)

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
    def bold_red(cls, t): return cls._wrap("1;31", t)
    @classmethod
    def invert(cls, t): return cls._wrap("7", t)


# Status glyphs. Kept as ASCII-safe where it matters, with a nicer set when the
# terminal clearly handles UTF-8.
GLYPH_OK = "OK"
GLYPH_WARN = "!!"
GLYPH_DOT = "--"
GLYPH_ARROW = "->"


def setup_colour() -> None:
    C.enabled = (
        sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb")
        and not os.environ.get("NO_COLOR")
    )


# --------------------------------------------------------------------------
# Plain output (used by CLI flags and inside action screens)
# --------------------------------------------------------------------------

def header(text: str) -> None:
    print(C.bold_cyan(f"\n {text}"))
    print(C.dim(f" {'-' * max(len(text), 30)}"))


def kv(key: str, value: str, indent: int = 2, width: int = 24) -> None:
    print(f"{' ' * indent}{key:<{width}} {value}")


def info(text: str) -> None:
    print(f"  {C.cyan(GLYPH_ARROW)} {text}")


def ok(text: str) -> None:
    print(f"  {C.green('+')} {text}")


def warn(text: str) -> None:
    print(f"  {C.yellow('!')} {text}", file=sys.stderr)


def error(text: str) -> None:
    print(f"  {C.red('x')} {text}", file=sys.stderr)


def dim(text: str) -> None:
    print(C.dim(f"  {text}"))


def pause(text: str = "Press Enter to continue") -> None:
    if not _interactive():
        return
    try:
        input(C.dim(f"\n  {text}..."))
    except (EOFError, KeyboardInterrupt):
        print()


# --------------------------------------------------------------------------
# Terminal control
# --------------------------------------------------------------------------

def _interactive() -> bool:
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except ValueError:
        return False


def _size() -> tuple[int, int]:
    try:
        cols, rows = shutil.get_terminal_size((80, 24))
    except OSError:
        cols, rows = 80, 24
    return max(cols, 40), max(rows, 12)


def _write(s: str) -> None:
    sys.stdout.write(s)


def _flush() -> None:
    sys.stdout.flush()


def _hide_cursor() -> None:
    _write(f"{ESC}?25l")


def _show_cursor() -> None:
    _write(f"{ESC}?25h")


def _clear() -> None:
    _write(f"{ESC}2J{ESC}H")


def _move(row: int, col: int) -> None:
    _write(f"{ESC}{row};{col}H")


def _visible_len(s: str) -> int:
    """Length of a string ignoring ANSI escapes, for box drawing."""
    import re
    return len(re.sub(r"\033\[[0-9;]*m", "", s))


def _clip(text: str, width: int) -> str:
    """Trim text (with escapes) to a visible width."""
    import re
    out = []
    visible = 0
    i = 0
    while i < len(text) and visible < width:
        m = re.match(r"\033\[[0-9;]*m", text[i:])
        if m:
            out.append(m.group(0))
            i += len(m.group(0))
            continue
        out.append(text[i])
        visible += 1
        i += 1
    return "".join(out)


class Screen:
    """A full-screen canvas. Builds lines in memory, then paints once.

    Painting in a single write avoids the flicker of writing row by row with
    cursor moves, which is what the earlier version did.
    """

    def __init__(self) -> None:
        self.cols, self.rows = _size()
        self.lines: list[str] = []

    def text(self, s: str = "") -> None:
        self.lines.append(_clip(s, self.cols))

    def rule(self) -> None:
        self.text(C.dim(" " + "-" * (self.cols - 2)))

    def blank(self) -> None:
        self.text("")

    def paint(self) -> None:
        out = [f"{ESC}H"]
        body = self.lines[: self.rows]
        for i in range(self.rows):
            line = body[i] if i < len(body) else ""
            pad = self.cols - _visible_len(line)
            out.append(f"{ESC}K{line}" + (" " * max(pad, 0)))
            if i < self.rows - 1:
                out.append("\r\n")
        _write("".join(out))
        _flush()


def _read_key() -> str:
    """Read one keypress. Returns a symbolic name or the literal character."""
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            nxt = sys.stdin.read(1)
            if nxt == "[":
                code = sys.stdin.read(1)
                return {"A": "up", "B": "down", "C": "right", "D": "left",
                        "H": "home", "F": "end"}.get(code, "unknown")
            return "escape"
        if ch in ("\r", "\n"):
            return "enter"
        if ch == " ":
            return "space"
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch == "\x04":
            return "quit"
        if ch in ("q", "Q"):
            return "quit"
        if ch == "\x1b":
            return "escape"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


# --------------------------------------------------------------------------
# Non-interactive fallbacks
# --------------------------------------------------------------------------

def _numbered_choice(options: list[str], prompt: str = "Choice") -> int | None:
    for i, opt in enumerate(options, 1):
        print(f"  {i:2}) {opt}")
    try:
        raw = input(f"  {prompt}: ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return int(raw) - 1
    return None


# --------------------------------------------------------------------------
# Interactive widgets
# --------------------------------------------------------------------------

def menu(options: list[str], *, title: str = "", footer: str = "") -> int | None:
    """A single-choice menu. Returns the index, or None if cancelled."""
    if not _interactive():
        if title:
            print(f"\n  {title}\n")
        return _numbered_choice(options)

    selected = 0
    _hide_cursor()
    try:
        while True:
            screen = Screen()
            if title:
                screen.text(" " + C.bold_cyan(title))
                screen.rule()
                screen.blank()
            for i, opt in enumerate(options):
                if i == selected:
                    screen.text(C.invert(f"  {GLYPH_ARROW} {opt}"))
                else:
                    screen.text(f"    {opt}")
            # Pad so the footer sits at the bottom.
            while len(screen.lines) < screen.rows - 2:
                screen.blank()
            screen.rule()
            screen.text(" " + C.dim(footer or "up/down move  enter select  q quit"))
            screen.paint()

            key = _read_key()
            if key == "up":
                selected = (selected - 1) % len(options)
            elif key == "down":
                selected = (selected + 1) % len(options)
            elif key == "home":
                selected = 0
            elif key == "end":
                selected = len(options) - 1
            elif key == "enter":
                return selected
            elif key in ("quit", "escape"):
                return None
    except KeyboardInterrupt:
        return None
    finally:
        _clear()
        _show_cursor()


def checklist(items: list[str], *, preselected: list[str] | None = None,
              detailed: list[str] | None = None, title: str = "",
              footer: str = "") -> list[str]:
    """A multi-select list. Returns the chosen items (empty when none)."""
    preselected = set(preselected or [])
    if not _interactive():
        chosen = []
        for item in items:
            mark = "Y/n" if item in preselected else "y/N"
            try:
                raw = input(f"  {item}? [{mark}] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                break
            if raw in ("y", "yes") or (raw == "" and item in preselected):
                chosen.append(item)
        return chosen

    checked = [item in preselected for item in items]
    cursor = 0
    _hide_cursor()
    try:
        while True:
            screen = Screen()
            if title:
                screen.text(" " + C.bold_cyan(title))
                screen.rule()
                screen.blank()
            for i, item in enumerate(items):
                box = C.green("[x]") if checked[i] else "[ ]"
                detail = detailed[i] if detailed and i < len(detailed) else ""
                line = f"  {box} {item}"
                if detail:
                    line += "  " + C.dim(detail)
                if i == cursor:
                    line = C.invert(_pad_to(line, screen.cols - 2))
                screen.text(line)
            while len(screen.lines) < screen.rows - 2:
                screen.blank()
            screen.rule()
            screen.text(" " + C.dim(footer or "space toggle  enter confirm  q cancel"))
            screen.paint()

            key = _read_key()
            if key == "up":
                cursor = (cursor - 1) % len(items)
            elif key == "down":
                cursor = (cursor + 1) % len(items)
            elif key == "space":
                checked[cursor] = not checked[cursor]
            elif key == "a":
                for i in range(len(items)):
                    checked[i] = True
            elif key == "n":
                for i in range(len(items)):
                    checked[i] = False
            elif key == "enter":
                return [item for item, on in zip(items, checked) if on]
            elif key in ("quit", "escape"):
                return []
    except KeyboardInterrupt:
        return []
    finally:
        _clear()
        _show_cursor()


def _pad_to(text: str, width: int) -> str:
    pad = width - _visible_len(text)
    return text + " " * max(pad, 0)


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
    """Choose one entry from a list. Same widget as a menu, named for clarity."""
    return menu(options)


# --------------------------------------------------------------------------
# Status screen
# --------------------------------------------------------------------------

def status_screen(rows: list[tuple[str, str, str]], *, title: str, actions: list[str],
                  subtitle: str = "") -> int | None:
    """The main overview: a table of status rows over a menu of actions.

    Each row is (label, value, state) where state is 'ok', 'warn' or 'info'.
    Returns the chosen action index, or None to quit.
    """
    if not _interactive():
        print(f"\n  {title}")
        if subtitle:
            print(f"  {subtitle}")
        print()
        for label, value, state in rows:
            print(f"    {label:<24} {value}")
        print()
        return _numbered_choice(actions)

    selected = 0
    _hide_cursor()
    try:
        while True:
            screen = Screen()
            screen.text(" " + C.bold_cyan(title))
            if subtitle:
                screen.text(" " + C.dim(subtitle))
            screen.rule()
            screen.blank()

            for label, value, state in rows:
                if state == "ok":
                    glyph = C.green(GLYPH_OK)
                elif state == "warn":
                    glyph = C.yellow(GLYPH_WARN)
                else:
                    glyph = C.dim(GLYPH_DOT)
                screen.text(f"   {glyph} {label:<26} {value}")

            screen.blank()
            screen.rule()
            for i, act in enumerate(actions):
                if i == selected:
                    screen.text(C.invert(f"  {GLYPH_ARROW} {act}"))
                else:
                    screen.text(f"    {act}")
            screen.blank()
            screen.text(" " + C.dim("up/down move  enter select  q quit"))
            screen.paint()

            key = _read_key()
            if key == "up":
                selected = (selected - 1) % len(actions)
            elif key == "down":
                selected = (selected + 1) % len(actions)
            elif key == "home":
                selected = 0
            elif key == "end":
                selected = len(actions) - 1
            elif key == "enter":
                return selected
            elif key in ("quit", "escape"):
                return None
    except KeyboardInterrupt:
        return None
    finally:
        _clear()
        _show_cursor()


def notify(title: str, lines: list[str]) -> None:
    """A one-shot full-screen message, then wait for a keypress."""
    if not _interactive():
        header(title)
        for line in lines:
            print(f"  {line}")
        return
    _hide_cursor()
    try:
        screen = Screen()
        screen.text(" " + C.bold_cyan(title))
        screen.rule()
        screen.blank()
        for line in lines:
            screen.text(f"  {line}")
        while len(screen.lines) < screen.rows - 2:
            screen.blank()
        screen.rule()
        screen.text(" " + C.dim("press any key to continue"))
        screen.paint()
        _read_key()
    finally:
        _clear()
        _show_cursor()
