"""Unit tests for Windows Core Audio COM wrappers (afk_optimizer.audio)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer import audio  # noqa: E402


class AudioTests(unittest.TestCase):
    def test_guid_parsing_and_master_mute_read_only_safe(self) -> None:
        g = audio.GUID.from_string("BCDE0395-E52F-467C-8E3D-C4579291692E")
        self.assertEqual(g.Data1, 0xBCDE0395)
        self.assertEqual(g.Data2, 0xE52F)
        # Safe read-only query must never crash (returns bool or None)
        cur = audio.get_master_mute()
        self.assertIn(cur, (True, False, None))

    def test_mute_and_restore_master_mocked(self) -> None:
        with mock.patch.object(audio, "_set_master_mute", side_effect=[False, True]) as mock_set:
            ok, snap, _ = audio.mute_master_audio()
            self.assertTrue(ok)
            self.assertEqual(snap, {"mode": "master", "prev_muted": False})
            mock_set.assert_called_with(True)

            ok_r, _ = audio.restore_audio_mute(snap)
            self.assertTrue(ok_r)
            mock_set.assert_called_with(False)

    def test_mute_and_restore_process_sessions_mocked(self) -> None:
        ok_empty, snap_empty, _ = audio.mute_process_audio([])
        self.assertFalse(ok_empty)
        self.assertIsNone(snap_empty)

        with mock.patch.object(audio, "_iter_and_update_process_sessions", return_value={}) as mock_it:
            ok_none, snap_none, _ = audio.mute_process_audio([1234])
            self.assertFalse(ok_none)
            self.assertIsNone(snap_none)
            mock_it.assert_called_once_with({1234: True})

        with mock.patch.object(audio, "_iter_and_update_process_sessions", return_value={1234: False}) as mock_it:
            ok_m, snap_m, _ = audio.mute_process_audio([1234])
            self.assertTrue(ok_m)
            self.assertEqual(snap_m, {"mode": "app", "prev_sessions": {"1234": False}})

            ok_r, _ = audio.restore_audio_mute(snap_m)
            self.assertTrue(ok_r)
            mock_it.assert_called_with({1234: False})

    def test_restore_none_snapshot_is_noop(self) -> None:
        ok, _ = audio.restore_audio_mute(None)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
