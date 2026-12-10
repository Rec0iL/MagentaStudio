"""Tests for MagentaStudio's core module (no GPU needed).

Set MAGENTASTUDIO_SLOW=1 to also run one real generation through the engine
(loads mrt2_small, ~40 s).
"""
import os
import tempfile
import threading
import unittest
from pathlib import Path

from magentastudio import core


def settings(**kw):
    return {**core.OPTION_DEFAULTS, **kw}


class CoreTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.tmp = Path(self._t.name)
        self.track = self.tmp / "song.wav"
        self.track.write_bytes(b"RIFF")  # only existence is checked before the engine

    def tearDown(self):
        self._t.cleanup()

    # ---- helpers
    def test_unique_path(self):
        p = self.tmp / "a.wav"
        self.assertEqual(core.unique_path(p), p)
        p.write_text("x")
        self.assertEqual(core.unique_path(p).name, "a (2).wav")
        self.assertEqual(core.unique_path(p, "overwrite"), p)

    def test_expand_inputs_only_audio(self):
        (self.tmp / "notes.txt").write_text("x")
        self.assertEqual(core.expand_inputs([self.tmp / "notes.txt", self.track, self.tmp]),
                         [self.track])

    def test_role_switches(self):
        self.assertIsNone(core.role_of(settings(roleBass=False, roleDrums=False, roleOther=False)))
        self.assertEqual(core.role_of(settings(roleBass=True, roleDrums=False)), "bass")
        self.assertEqual(core.role_of(settings(roleBass=True, roleDrums=True, roleOther=True)),
                         "bass+drums+other")
        for combo in [(1, 0, 1), (0, 1, 1), (1, 1, 0)]:
            r = core.role_of(settings(roleBass=combo[0], roleDrums=combo[1], roleOther=combo[2]))
            self.assertIn(r, core.ROLE_NAMES)

    def test_seed_random_vs_fixed(self):
        fixed = core.job_options(settings(randomSeed=False, seed=42))
        self.assertEqual(fixed["seed"], 42)
        seeds = {core.job_options(settings(randomSeed=True))["seed"] for _ in range(5)}
        self.assertGreater(len(seeds), 1)
        self.assertTrue(all(0 <= s < 2**31 for s in seeds))

    def test_unknown_model_falls_back(self):
        self.assertEqual(core.job_options(settings(model="nope"))["model"], "mrt2_small")

    def test_slug(self):
        self.assertEqual(core.slug("Disco Funk!! (with horns)"), "disco-funk-with-horns")
        self.assertEqual(core.slug(""), "untitled")
        self.assertLessEqual(len(core.slug("a" * 100)), 32)

    def test_titles(self):
        self.assertIn("Base", core.job_title(core.job_options(settings(model="mrt2_base", prompt="jazz"))))
        t = core.job_title(core.job_options(settings(model="mrt3_base", inputTrack=str(self.track),
                                                     roleBass=False, roleDrums=True)))
        self.assertIn("song.wav", t)
        self.assertIn("drums", t)

    def test_output_dir(self):
        self.assertEqual(core.output_dir(settings(magentaHome="/x")), Path("/x/magenta-rt-v3/outputs"))
        self.assertEqual(core.output_dir(settings(), str(self.tmp), "custom"), self.tmp)

    # ---- requests
    def test_mrt2_request(self):
        opts = core.job_options(settings(model="mrt2_base", prompt="Lo-Fi", duration=12,
                                         randomSeed=False, seed=9, temperature2=1.1))
        req = core.build_request(opts, self.tmp)
        self.assertEqual(req["model"], "mrt2_base")
        self.assertEqual(req["duration"], 12.0)
        self.assertEqual(req["temperature"], 1.1)
        self.assertEqual(Path(req["out"]).name, "mrt2_base_lo-fi_s9.wav")
        self.assertNotIn("input", req)

    def test_mrt2_needs_prompt(self):
        with self.assertRaises(core.CoreError):
            core.build_request(core.job_options(settings(prompt="  ")), self.tmp)

    def test_mrt2_rejects_bad_duration(self):
        with self.assertRaises(core.CoreError):
            core.build_request(core.job_options(settings(duration=0)), self.tmp)

    def test_mrt3_request_and_mix(self):
        opts = core.job_options(settings(model="mrt3_base", inputTrack=str(self.track),
                                         roleBass=True, roleDrums=True, prompt="", trackSeconds=20,
                                         randomSeed=False, seed=3, cfgAudio3=0.8))
        req = core.build_request(opts, self.tmp)
        self.assertEqual(req["role"], "bass+drums")
        self.assertEqual(req["prompt"], "")
        self.assertEqual(req["track_seconds"], 20.0)
        self.assertEqual(req["cfg_audio"], 0.8)
        self.assertTrue(req["mix_out"].endswith("_mix.wav"))
        self.assertEqual(Path(req["out"]).name, "song_bass-drums_untitled_s3.wav")
        no_mix = core.build_request(dict(opts, writeMix=False), self.tmp)
        self.assertEqual(no_mix["mix_out"], "")

    def test_mrt3_needs_track(self):
        with self.assertRaisesRegex(core.CoreError, "input track"):
            core.build_request(core.job_options(settings(model="mrt3_base", inputTrack="")), self.tmp)
        with self.assertRaisesRegex(core.CoreError, "not found"):
            core.build_request(core.job_options(settings(model="mrt3_base",
                                                         inputTrack=str(self.tmp / "gone.wav"))), self.tmp)

    def test_existing_output_is_renamed(self):
        opts = core.job_options(settings(prompt="x", randomSeed=False, seed=1))
        first = Path(core.build_request(opts, self.tmp)["out"])
        first.write_bytes(b"")
        self.assertEqual(Path(core.build_request(opts, self.tmp)["out"]).name, first.stem + " (2).wav")
        self.assertEqual(Path(core.build_request(opts, self.tmp, "overwrite")["out"]), first)

    # ---- engine
    def test_missing_venv_is_a_clear_error(self):
        opts = core.job_options(settings(prompt="x", enginePython=str(self.tmp / "nope" / "python")))
        opts["overwrite"] = "rename"
        with self.assertRaisesRegex(core.CoreError, "Engine Python not found"):
            core.process(None, self.tmp, opts)

    def test_cancel_before_start(self):
        ev = threading.Event()
        ev.set()
        with self.assertRaises(core.Cancelled):
            core.process(None, self.tmp, core.job_options(settings(prompt="x")), cancel=ev)

    @unittest.skipUnless(os.environ.get("MAGENTASTUDIO_SLOW") and
                         Path(core.DEFAULT_ENGINE_PYTHON).exists(), "slow GPU test")
    def test_real_generation(self):
        opts = core.job_options(settings(model="mrt2_small", prompt="ambient", duration=2,
                                         randomSeed=False, seed=11))
        opts["overwrite"] = "rename"
        try:
            res = core.process(None, self.tmp, opts)
        finally:
            core.ENGINE.stop()
        self.assertEqual(res.status, "done")
        self.assertGreater(res.output.stat().st_size, 2 * 48000 * 2 * 2 * 0.9)


if __name__ == "__main__":
    unittest.main()
