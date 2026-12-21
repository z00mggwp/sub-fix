# Good first issues

## 1. Greek, Hebrew and Arabic encodings

Extend `decode()` to recognise cp1253, cp1255 and cp1256, with a short sample sentence as a test for each.

## 2. Keep WebVTT settings

Text after the end time, such as `align:start`, is dropped. Keep it when both input and output are WebVTT.

## 3. Read ASS/SSA files

Read the `Dialogue:` lines of `.ass` files and convert them to SRT.

## 4. Remove hearing-impaired notes

Add `--clean` to remove lines such as `[door slams]` and speaker names such as `JOHN:`.

## 5. Merge two languages

Add a mode that combines two subtitle files into one with both languages on screen.
