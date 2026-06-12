# Apple Music Playlist Probe

This is a small test tool for learning how Apple Music behaves when it reaches
an unavailable playlist track.

## Run the test

1. In Music, turn **shuffle** and **repeat** off.
2. Start playing anywhere in the playlist represented by `playlist_export.json`.
3. Double-click **Run Playlist Probe.command**.
4. Choose **Auto-skip** and start with 10 tracks.
5. Leave Music alone until the test finishes.

macOS may ask whether Terminal can control Music. Allow it for this test.

The probe creates a timestamped `probe_results_*.csv` in this folder. It records:

- `played`: Music reached at least three seconds of playback.
- `not_observed_before_next_track`: Music moved to a later exported track before
  this one reached three seconds.
- `ambiguous_start_track`: the starting song occurs more than once, so the test
  stopped rather than guessing its position.
- `unexpected_track` or `unexpected_order`: the test stopped because Music was
  no longer following the expected playlist.

`not_observed_before_next_track` is deliberately cautious. During this test, it
could mean an unavailable track, a playback error, or a manual skip. Do not use
Music's playback controls while the probe is running.

Stop at any time with **Control-C**.

## Run the simulated checks

```sh
python3 -m unittest test_playlist_probe.py
```
