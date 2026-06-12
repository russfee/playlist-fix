import unittest

from playlist_probe import PlaylistMatcher, Snapshot, Track


def track(index: int) -> Track:
    return Track(index, f"Song {index}", "Artist", "Album", f"ID{index}")


def snapshot(index: int, position: float = 3.2) -> Snapshot:
    return Snapshot("playing", position, f"ID{index}", f"Song {index}", "Artist", "Album")


class PlaylistMatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.matcher = PlaylistMatcher([track(0), track(1), track(2)], 3.0)

    def test_confirms_a_track_only_after_playback_threshold(self) -> None:
        self.assertEqual(self.matcher.observe(snapshot(0, 0.5)), [])
        results = self.matcher.observe(snapshot(0, 3.1))
        self.assertEqual([result["result"] for result in results], ["played"])

    def test_logs_tracks_music_jumps_over(self) -> None:
        self.matcher.observe(snapshot(0))
        results = self.matcher.observe(snapshot(2))
        self.assertEqual(
            [result["result"] for result in results],
            ["not_observed_before_next_track", "played"],
        )
        self.assertEqual(results[0]["index"], 1)

    def test_starts_from_current_track_without_flagging_earlier_tracks(self) -> None:
        results = self.matcher.observe(snapshot(2))
        self.assertEqual([result["result"] for result in results], ["played"])

    def test_stops_on_a_track_outside_the_export(self) -> None:
        results = self.matcher.observe(
            Snapshot("playing", 4.0, "OTHER", "Other Song", "Other Artist", "Other Album")
        )
        self.assertEqual(results[0]["result"], "unexpected_track")

    def test_does_not_log_a_confirmed_track_again_while_it_keeps_playing(self) -> None:
        self.matcher.observe(snapshot(0))
        self.assertEqual(self.matcher.observe(snapshot(0, 4.0)), [])

    def test_stops_if_the_first_track_has_an_ambiguous_playlist_position(self) -> None:
        duplicate = track(0)
        matcher = PlaylistMatcher(
            [duplicate, Track(1, duplicate.name, duplicate.artist, duplicate.album, "ID0")],
            3.0,
        )
        results = matcher.observe(snapshot(0))
        self.assertEqual(results[0]["result"], "ambiguous_start_track")

    def test_uses_the_next_duplicate_after_the_position_is_known(self) -> None:
        matcher = PlaylistMatcher(
            [track(0), track(1), Track(2, "Song 0", "Artist", "Album", "ID0")],
            3.0,
        )
        matcher.observe(snapshot(0))
        matcher.observe(snapshot(1))
        results = matcher.observe(snapshot(0))
        self.assertEqual(results[0]["index"], 2)
        self.assertEqual(results[0]["result"], "played")


if __name__ == "__main__":
    unittest.main()
