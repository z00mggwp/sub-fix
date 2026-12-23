> **Note:** This project is no longer actively developed. The code and releases stay available.

# sub-fix

[![CI](https://github.com/z00mggwp/sub-fix/actions/workflows/ci.yml/badge.svg)](https://github.com/z00mggwp/sub-fix/actions/workflows/ci.yml)

**Subtitles late, drifting, or full of `Ã¼` and `þ`? One command.**

```sh
pip install git+https://github.com/z00mggwp/sub-fix

sub-fix film.srt                                        # fix broken characters, save as UTF-8
sub-fix film.srt -s 2.5                                 # subtitles appear 2.5 s too early: move them later
sub-fix film.srt -s -3                                  # move them 3 s earlier
sub-fix film.srt --sync 0:01:10=0:01:12 1:30:00=1:30:20  # fine at first, wrong by the end
sub-fix film.srt --fps 25 23.976                        # made for another frame rate
sub-fix *.srt -i -t vtt                                 # convert many files
```

The result is saved next to the original as `film.fixed.srt`. With `-i` the file is replaced and the original is kept as `film.srt.bak`.

## Which one do I need?

- **Always wrong by the same amount:** `-s`. Positive moves subtitles later, negative earlier.
- **Right at the start, wrong at the end:** `--sync`. Note one line near the start and one near the end. For each, write the time in the subtitle file, `=`, and the time you hear it in the film.
- **Strange letters:** nothing extra. If the guess is wrong, name the encoding: `-e cp1250`.

## What it repairs on its own

- UTF-8, UTF-16, Turkish, Western European and Cyrillic encodings
- Text already damaged by a wrong conversion (`gÃ¼neÅŸ` → `güneş`, `beþ` → `beş`)
- Missing or wrong numbering, times without hours, odd arrows and blank lines
- Overlapping, repeated and empty subtitles

It reads and writes SRT and WebVTT. When both input and output are WebVTT, cue settings after the end time (such as `align:start line:70%`) are kept. Separate `STYLE` blocks are not kept. Python 3.10+, no dependencies.

## License

MIT
