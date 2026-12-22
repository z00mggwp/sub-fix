"""sub-fix: repair subtitles that are out of sync or full of broken characters."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

__version__ = "0.1.0"

TIME = r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.:](\d{1,3})"
ARROW = re.compile(rf"^\s*{TIME}\s*-{{1,2}}>\s*{TIME}")


class SubError(Exception):
    """A problem the person can fix; shown without a traceback."""


@dataclass(frozen=True)
class Cue:
    start: int  # milliseconds
    end: int
    text: str
    vtt_suffix: str = ""  # cue settings, including their leading space or tab


# ---------- text encoding ----------

# Letters that differ between the two code pages Turkish subtitles get mixed up in.
_TURKISH_FIX = str.maketrans("ðÐýÝþÞ", "ğĞıİşŞ")


def decode(data: bytes, encoding: str | None = None) -> tuple[str, str]:
    """Return the text and the encoding it was read with."""
    if encoding:
        try:
            return data.decode(encoding), encoding
        except (LookupError, UnicodeDecodeError) as e:
            raise SubError(f"cannot read the file as {encoding}: {e}") from None
    for bom, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(name, errors="replace"), name
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    # Cyrillic text in windows-1251 is mostly bytes >= 0xC0 in long runs; Latin text is not.
    high = sum(b >= 0xC0 for b in data)
    letters = high + sum(65 <= b <= 90 or 97 <= b <= 122 for b in data)
    if letters and high / letters > 0.5:
        return data.decode("cp1251", errors="replace"), "cp1251"
    # In cp1254 these bytes are ğ ı ş İ Ş Ğ; in cp1252 they are rare Icelandic letters.
    if any(b in data for b in (0xF0, 0xFD, 0xFE, 0xDD, 0xDE, 0xD0)):
        return data.decode("cp1254", errors="replace"), "cp1254"
    return data.decode("cp1252", errors="replace"), "cp1252"


def _to_byte(ch: str) -> int | None:
    try:
        return ch.encode("cp1252")[0]
    except UnicodeEncodeError:
        return ord(ch) if ord(ch) < 256 else None


def fix_mojibake(text: str) -> str:
    """Undo UTF-8 that was read as cp1252 ("Ã¼" -> "ü"), and Turkish read as cp1252 ("þ" -> "ş").

    Works on each run of non-ASCII characters, so correct text next to broken text is left alone.
    """

    def repair(m: re.Match) -> str:
        codes = [_to_byte(c) for c in m.group()]
        if None in codes:
            return m.group()
        try:
            return bytes(codes).decode("utf-8")
        except UnicodeDecodeError:
            return m.group()

    for _ in range(3):  # some files were broken more than once
        fixed = re.sub(r"[^\x00-\x7f]+", repair, text)
        if fixed == text:
            break
        text = fixed
    # Only when the text has these letters but none of the correct ones, and is not Icelandic.
    if re.search("[ðýþÐÝÞ]", text) and not re.search("[ğışĞİŞáíúæÁÍÚÆ]", text):
        text = text.translate(_TURKISH_FIX)
    return text


# ---------- reading and writing ----------


def _ms(h: str | None, m: str, s: str, frac: str) -> int:
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0"))


def parse(text: str, *, keep_vtt_settings: bool = True) -> list[Cue]:
    """Read SRT or WebVTT, tolerating missing numbers, blank lines and odd arrows."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n")
    webvtt = keep_vtt_settings and re.match(r"^WEBVTT(?:[ \t]|$)", lines[0]) is not None
    times = [(i, m) for i, line in enumerate(lines) if (m := ARROW.match(line))]
    if not times:
        raise SubError("no subtitle times found; is this an .srt or .vtt file?")
    cues = []
    for k, (i, m) in enumerate(times):
        stop = times[k + 1][0] if k + 1 < len(times) else len(lines)
        body = lines[i + 1 : stop]
        # Drop the next cue's number (or WebVTT id), which sits right above its time.
        last = body[-1].strip() if body and k + 1 < len(times) else ""
        if last and (last.isdigit() or (len(body) > 1 and not body[-2].strip())):
            body.pop()
        body = [b.rstrip() for b in body if b.strip()]
        for j, b in enumerate(body):
            if re.match(r"(NOTE|STYLE|REGION)\b", b):  # WebVTT blocks that are not speech
                body = body[:j]
                break
        g = m.groups()
        suffix = lines[i][m.end() :] if webvtt else ""
        if not suffix.startswith((" ", "\t")):
            suffix = ""
        cues.append(Cue(_ms(*g[:4]), _ms(*g[4:]), "\n".join(body), suffix))
    return cues


def _stamp(ms: int, sep: str) -> str:
    s, ms = divmod(max(0, ms), 1000)
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}{sep}{ms:03}"


def to_srt(cues: list[Cue]) -> str:
    return "\n".join(f"{i}\n{_stamp(c.start, ',')} --> {_stamp(c.end, ',')}\n{c.text}\n" for i, c in enumerate(cues, 1))


def to_vtt(cues: list[Cue]) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{_stamp(c.start, '.')} --> {_stamp(c.end, '.')}{c.vtt_suffix}\n{c.text}\n" for c in cues)


# ---------- timing ----------


def parse_time(text: str) -> int:
    """'1:02:03.5', '62.5' or '-3' (seconds) to milliseconds."""
    m = re.fullmatch(r"\s*([+-]?)(?:(?:(\d+):)?(\d+):)?(\d+)(?:[.,](\d{1,3}))?s?\s*", text)
    if not m:
        raise SubError(f'"{text}" is not a time; write 2.5, -3 or 1:02:03')
    sign, h, mi, s, frac = m.groups()
    return (-1 if sign == "-" else 1) * _ms(h, mi or "0", s, frac or "0")


def shift(cues: list[Cue], ms: int) -> list[Cue]:
    """Move every cue; cues that would end before the film starts are dropped."""
    return [replace(c, start=max(0, c.start + ms), end=c.end + ms) for c in cues if c.end + ms > 0]


def scale(cues: list[Cue], factor: float, offset: float = 0) -> list[Cue]:
    moved = [replace(c, start=round(c.start * factor + offset), end=round(c.end * factor + offset)) for c in cues]
    return [replace(c, start=max(0, c.start)) for c in moved if c.end > 0]


def sync(cues: list[Cue], first: tuple[int, int], second: tuple[int, int]) -> list[Cue]:
    """Stretch so that the subtitle times first[0], second[0] land on the film times first[1], second[1]."""
    (a, fa), (b, fb) = first, second
    if a == b:
        raise SubError("the two sync points must be at different subtitle times")
    factor = (fb - fa) / (b - a)
    if not 0.5 < factor < 2:
        raise SubError("those sync points would change the speed a lot; check that each is subtitle=film")
    return scale(cues, factor, fa - a * factor)


def tidy(cues: list[Cue]) -> tuple[list[Cue], int]:
    """Sort, drop empty and repeated cues, and stop cues from overlapping. Returns the cues and how many changed."""
    out: list[Cue] = []
    changed = 0
    ordered = sorted(cues, key=lambda c: (c.start, c.end))
    changed += sum(a != b for a, b in zip(ordered, cues))
    for c in ordered:
        if not c.text.strip() or (out and out[-1] == c):
            changed += 1
            continue
        if c.end <= c.start:
            c = replace(c, end=c.start + 1500)
            changed += 1
        if out and out[-1].end > c.start > out[-1].start:
            out[-1] = replace(out[-1], end=c.start)
            changed += 1
        out.append(c)
    return out, changed


def _point(text: str) -> tuple[int, int]:
    a, eq, b = text.partition("=")
    if not eq:
        raise SubError(f'"{text}" should be SUBTITLE=FILM, for example 0:01:10=0:01:12.5')
    return parse_time(a), parse_time(b)


# ---------- command line ----------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sub-fix", description="Fix subtitles that are out of sync or show broken characters.")
    p.add_argument("files", nargs="+", type=Path, help=".srt or .vtt files")
    how = p.add_mutually_exclusive_group()
    how.add_argument("-s", "--shift", metavar="SECONDS", help="move all subtitles, e.g. 2.5 (later) or -3 (earlier)")
    how.add_argument("--sync", nargs=2, metavar="SUB=FILM", help="two points: time in the subtitle = time in the film")
    how.add_argument("--fps", nargs=2, type=float, metavar=("FROM", "TO"), help="convert the frame rate, e.g. --fps 25 23.976")
    p.add_argument("-t", "--to", choices=("srt", "vtt"), help="output format (default: same as the input)")
    p.add_argument("-e", "--encoding", help="read the input with this encoding instead of guessing")
    out = p.add_mutually_exclusive_group()
    out.add_argument("-o", "--output", type=Path, help="output file (one input only)")
    out.add_argument("-i", "--in-place", action="store_true", help="replace the file and keep the original as .bak")
    p.add_argument("--version", action="version", version=__version__)
    # Lets "-s -3" work: argparse would read "-3" as an option.
    args_in = list(sys.argv[1:] if argv is None else argv)
    for i, a in enumerate(args_in[:-1]):
        if a in ("-s", "--shift") and re.match(r"-[\d.]", args_in[i + 1]):
            args_in[i : i + 2] = [f"--shift={args_in[i + 1]}"]
            break
    args = p.parse_args(args_in)
    if args.output and len(args.files) > 1:
        p.error("-o works with one input file")
    if args.fps and min(args.fps) <= 0:
        p.error("frame rates must be more than zero")

    failed = 0
    for path in args.files:
        try:
            _run(path, args)
        except (SubError, OSError) as e:
            print(f"{path}: {e}", file=sys.stderr)
            failed = 1
    return failed


def _run(path: Path, args: argparse.Namespace) -> None:
    data = path.read_bytes()
    raw, encoding = decode(data, args.encoding)
    text = fix_mojibake(raw)
    kind = args.to or ("vtt" if path.suffix.lower() == ".vtt" else "srt")
    cues = parse(text, keep_vtt_settings=kind == "vtt")
    count = len(cues)
    if args.shift:
        cues = shift(cues, parse_time(args.shift))
    elif args.sync:
        cues = sync(cues, _point(args.sync[0]), _point(args.sync[1]))
    elif args.fps:
        cues = scale(cues, args.fps[0] / args.fps[1])
    cues, changed = tidy(cues)
    if not cues:
        raise SubError("no subtitles would be left")
    if args.in_place:
        target = path.with_suffix(f".{kind}")
        if target != path and target.exists():
            raise SubError(f"{target} already exists")
        backup = path.with_name(path.name + ".bak")
        if not backup.exists():  # never overwrite the first original
            backup.write_bytes(data)
    else:
        target = args.output or path.with_name(f"{path.stem}.fixed.{kind}")
        if target.resolve() == path.resolve():
            raise SubError("the output is the input file; use -i to replace it")
    target.write_bytes((to_vtt if kind == "vtt" else to_srt)(cues).encode("utf-8"))
    notes = [f"read as {encoding}"]
    if text != raw:
        notes.append("repaired broken characters")
    if changed:
        notes.append(f"tidied {changed}")
    if len(cues) < count:
        notes.append(f"dropped {count - len(cues)}")
    print(f"{target}: {len(cues)} subtitles ({', '.join(notes)})")


if __name__ == "__main__":
    sys.exit(main())
