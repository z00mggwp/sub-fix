import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import sub_fix as sf

SRT = "1\n00:00:01,000 --> 00:00:02,500\nMerhaba dünya\n\n2\n00:01:00,000 --> 00:01:03,000\nİkinci satır\nşöyle\n"


class Encoding(unittest.TestCase):
    def test_guesses(self):
        for enc in ("utf-8", "cp1254", "utf-16", "utf-8-sig"):
            text, used = sf.decode(SRT.encode(enc))
            self.assertIn("şöyle", text, enc)
            self.assertEqual(used, enc)
        self.assertEqual(sf.decode("Привет, как дела?".encode("cp1251")), ("Привет, как дела?", "cp1251"))
        self.assertEqual(sf.decode("Déjà vu, où es-tu ?".encode("cp1252")), ("Déjà vu, où es-tu ?", "cp1252"))
        with self.assertRaises(sf.SubError):
            sf.decode(b"\xff", "ascii")

    def test_mojibake(self):
        for good in ("Güneş ışığı, çok güzel", "Où êtes-vous ?", "“Quotes” – dash", "Привет"):
            broken = good.encode("utf-8").decode("latin-1")
            self.assertEqual(sf.fix_mojibake(broken), good)
            self.assertEqual(sf.fix_mojibake(good), good)
        twice = "ışık".encode().decode("latin-1").encode().decode("latin-1")
        self.assertEqual(sf.fix_mojibake(twice), "ışık")
        self.assertEqual(sf.fix_mojibake("Aðaç altýnda beþ"), "Ağaç altında beş")
        self.assertEqual(sf.fix_mojibake("Það er gott, þú"), "Það er gott, þú")


class Parsing(unittest.TestCase):
    def test_srt_round_trip(self):
        cues = sf.parse(SRT)
        self.assertEqual(cues[1], sf.Cue(60000, 63000, "İkinci satır\nşöyle"))
        self.assertEqual(sf.parse(sf.to_srt(cues)), cues)
        self.assertEqual(sf.parse(sf.to_vtt(cues)), cues)

    def test_messy_files(self):
        text = "1\r\n0:00:01.5 -> 0:00:02,000\r\n\r\nLate text\r\n2\r\n00:03,000 --> 00:04,000\r\nNo hours\r\n"
        self.assertEqual(sf.parse(text), [sf.Cue(1500, 2000, "Late text"), sf.Cue(3000, 4000, "No hours")])

    def test_vtt_ids_settings_and_notes(self):
        text = "WEBVTT\n\nintro\n00:01.000 --> 00:02.000 align:start\nHi\n\nNOTE a comment\n\nnext\n00:03.000 --> 00:04.000\n42\n"
        self.assertEqual([c.text for c in sf.parse(text)], ["Hi", "42"])

    def test_vtt_settings_follow_cues_after_retiming(self):
        text = (
            "\ufeffWEBVTT demo\n\n"
            "00:03.000 --> 00:04.000\tposition:20%\nLater\n\n"
            "00:01.000 --> 00:03.500 align:start line:70%\nFirst\n"
        )
        moved = sf.scale(sf.shift(sf.parse(text), 500), 2)
        cues, _ = sf.tidy(moved)
        result = sf.to_vtt(cues)
        self.assertEqual(result, (
            "WEBVTT\n\n"
            "00:00:03.000 --> 00:00:07.000 align:start line:70%\nFirst\n\n"
            "00:00:07.000 --> 00:00:09.000\tposition:20%\nLater\n"
        ))
        self.assertEqual(sf.parse(result), cues)
        self.assertNotIn("align:start", sf.to_srt(cues))

    def test_srt_suffix_is_not_a_vtt_setting(self):
        text = "1\n00:00:01,000 --> 00:00:02,000 align:start\nHi\n"
        self.assertEqual(sf.to_vtt(sf.parse(text)), "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHi\n")

    def test_not_a_subtitle(self):
        with self.assertRaises(sf.SubError):
            sf.parse("hello")


class Timing(unittest.TestCase):
    def test_times(self):
        for text, ms in (("2.5", 2500), ("-3", -3000), ("+1:02", 62000), ("1:02:03,5", 3723500)):
            self.assertEqual(sf.parse_time(text), ms)
        with self.assertRaises(sf.SubError):
            sf.parse_time("soon")

    def test_shift_drops_what_is_before_the_start(self):
        cues = sf.shift(sf.parse(SRT), -2000)
        self.assertEqual([(c.start, c.end) for c in cues], [(0, 500), (58000, 61000)])
        self.assertEqual(len(sf.shift(cues, -10000)), 1)

    def test_sync_two_points(self):
        cues = sf.sync([sf.Cue(1000, 2000, "a"), sf.Cue(101000, 102000, "b")], (1000, 3000), (101000, 107000))
        self.assertEqual([c.start for c in cues], [3000, 107000])
        for bad in (((1, 1), (1, 2)), ((0, 0), (1000, 9000))):
            with self.assertRaises(sf.SubError):
                sf.sync(cues, *bad)

    def test_tidy(self):
        a, b = sf.Cue(1000, 5000, "a"), sf.Cue(3000, 3000, "b")
        cues, changed = sf.tidy([b, a, a, sf.Cue(9000, 9500, " ")])
        self.assertEqual(cues, [sf.Cue(1000, 3000, "a"), sf.Cue(3000, 4500, "b")])
        self.assertGreater(changed, 0)


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sf.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_vtt_settings_only_in_vtt_output(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "film.vtt")
            src.write_text("WEBVTT\n\n00:01.000 --> 00:02.000 align:start\nHi\n", encoding="utf-8")
            self.assertEqual(self.run_cli(src, "--shift", "1")[0], 0)
            self.assertEqual(Path(d, "film.fixed.vtt").read_text("utf-8"),
                             "WEBVTT\n\n00:00:02.000 --> 00:00:03.000 align:start\nHi\n")
            self.assertEqual(self.run_cli(src, "--to", "srt")[0], 0)
            self.assertEqual(Path(d, "film.fixed.srt").read_text("utf-8"),
                             "1\n00:00:01,000 --> 00:00:02,000\nHi\n")

    def test_files(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "film.srt")
            original = SRT.encode("cp1254")
            src.write_bytes(original)
            code, out, _ = self.run_cli(src, "-s", "-0.5")
            self.assertEqual(code, 0)
            self.assertIn("cp1254", out)
            fixed = Path(d, "film.fixed.srt").read_text("utf-8")
            self.assertIn("00:00:00,500", fixed)
            self.assertIn("şöyle", fixed)
            self.assertEqual(src.read_bytes(), original)

            self.assertEqual(self.run_cli(src, "-i")[0], 0)
            self.assertEqual(self.run_cli(src, "-i", "--shift", "1")[0], 0)
            self.assertEqual(Path(d, "film.srt.bak").read_bytes(), original)

            self.assertEqual(self.run_cli(src, "-t", "vtt")[0], 0)
            self.assertTrue(Path(d, "film.fixed.vtt").read_text("utf-8").startswith("WEBVTT"))
            code, _, err = self.run_cli(src, "-o", src)
            self.assertEqual(code, 1)
            self.assertIn("use -i", err)
            self.assertEqual(self.run_cli(Path(d, "missing.srt"))[0], 1)


if __name__ == "__main__":
    unittest.main()
