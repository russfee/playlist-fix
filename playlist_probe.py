#!/usr/bin/env python3
"""Probe an Apple Music playlist by observing playback and logging skipped tracks."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


POLL_SECONDS = 0.35
DEFAULT_CONFIRM_SECONDS = 3.0


@dataclass(frozen=True)
class Track:
    index: int
    name: str
    artist: str
    album: str
    persistent_id: str

    @classmethod
    def from_dict(cls, value: dict) -> "Track":
        return cls(
            index=int(value["index"]),
            name=str(value.get("name", "")),
            artist=str(value.get("artist", "")),
            album=str(value.get("album", "")),
            persistent_id=str(value.get("persistentID", "")),
        )


@dataclass(frozen=True)
class Snapshot:
    state: str
    position: float
    track_id: Optional[str]
    name: str = ""
    artist: str = ""
    album: str = ""
    shuffle_enabled: bool = False


class PlaylistMatcher:
    """Turns observed Music tracks into conservative playlist results."""

    def __init__(self, tracks: List[Track], confirm_seconds: float) -> None:
        self.tracks = tracks
        self.confirm_seconds = confirm_seconds
        self.by_id: Dict[str, List[Track]] = {}
        for track in tracks:
            self.by_id.setdefault(track.persistent_id, []).append(track)
        self.cursor: Optional[int] = None
        self.current_track: Optional[Track] = None
        self.confirmed_indexes: set[int] = set()

    def observe(self, snapshot: Snapshot) -> List[dict]:
        if not snapshot.track_id:
            return []

        candidates = self.by_id.get(snapshot.track_id)
        if candidates is None:
            return [
                {
                    "result": "unexpected_track",
                    "index": "",
                    "name": snapshot.name,
                    "artist": snapshot.artist,
                    "album": snapshot.album,
                    "persistentID": snapshot.track_id,
                    "notes": "Current Music track is not in playlist_export.json.",
                }
            ]

        if self.current_track and self.current_track.persistent_id == snapshot.track_id:
            track = self.current_track
        elif self.cursor is None:
            if len(candidates) > 1:
                return [
                    {
                        "result": "ambiguous_start_track",
                        "index": "",
                        "name": snapshot.name,
                        "artist": snapshot.artist,
                        "album": snapshot.album,
                        "persistentID": snapshot.track_id,
                        "notes": (
                            "This song appears more than once in the export. "
                            "Start the probe from a different song."
                        ),
                    }
                ]
            track = candidates[0]
            self.current_track = track
        else:
            remaining = [candidate for candidate in candidates if candidate.index >= self.cursor]
            if not remaining:
                return [
                    self._result(
                        candidates[-1],
                        "unexpected_order",
                        "Music moved backward or repeat/shuffle changed the playlist order.",
                    )
                ]
            track = remaining[0]
            self.current_track = track

        results: List[dict] = []
        if self.cursor is None:
            self.cursor = track.index

        if track.index in self.confirmed_indexes:
            return []

        if track.index < self.cursor:
            return [
                self._result(
                    track,
                    "unexpected_order",
                    "Music moved backward or repeat/shuffle changed the playlist order.",
                )
            ]

        if track.index > self.cursor:
            for skipped_index in range(self.cursor, track.index):
                results.append(
                    self._result(
                        self.tracks[skipped_index],
                        "not_observed_before_next_track",
                        "Music advanced without this track reaching the confirmation point.",
                    )
                )
            self.cursor = track.index

        if (
            snapshot.state == "playing"
            and snapshot.position >= self.confirm_seconds
            and track.index not in self.confirmed_indexes
        ):
            results.append(
                self._result(
                    track,
                    "played",
                    f"Playback position reached {snapshot.position:.1f} seconds.",
                )
            )
            self.confirmed_indexes.add(track.index)
            self.cursor = track.index + 1

        return results

    @staticmethod
    def _result(track: Track, result: str, notes: str) -> dict:
        return {
            "result": result,
            "index": track.index,
            "name": track.name,
            "artist": track.artist,
            "album": track.album,
            "persistentID": track.persistent_id,
            "notes": notes,
        }


class CsvLog:
    fieldnames = [
        "timestamp",
        "result",
        "index",
        "name",
        "artist",
        "album",
        "persistentID",
        "notes",
    ]

    def __init__(self, path: Path) -> None:
        self.path = path
        self.handle = path.open("w", newline="", encoding="utf-8")
        self.writer = csv.DictWriter(self.handle, fieldnames=self.fieldnames)
        self.writer.writeheader()
        self.handle.flush()

    def write(self, result: dict) -> None:
        row = {"timestamp": datetime.now().isoformat(timespec="seconds"), **result}
        self.writer.writerow(row)
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()


JXA_SNAPSHOT = r"""
const music = Application("Music");
const output = {
  state: String(music.playerState()),
  position: Number(music.playerPosition()) || 0,
  shuffleEnabled: Boolean(music.shuffleEnabled()),
  track: null
};
try {
  const track = music.currentTrack;
  output.track = {
    name: track.name(),
    artist: track.artist(),
    album: track.album(),
    persistentID: track.persistentID()
  };
} catch (error) {
  output.track = null;
}
JSON.stringify(output);
"""


def music_snapshot() -> Snapshot:
    completed = subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", JXA_SNAPSHOT],
        check=True,
        capture_output=True,
        text=True,
    )
    value = json.loads(completed.stdout)
    track = value.get("track")
    return Snapshot(
        state=value.get("state", "stopped"),
        position=float(value.get("position", 0)),
        track_id=track.get("persistentID") if track else None,
        name=track.get("name", "") if track else "",
        artist=track.get("artist", "") if track else "",
        album=track.get("album", "") if track else "",
        shuffle_enabled=bool(value.get("shuffleEnabled", False)),
    )


def next_track() -> None:
    subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", 'Application("Music").nextTrack();'],
        check=True,
        capture_output=True,
        text=True,
    )


def load_tracks(path: Path) -> List[Track]:
    values = json.loads(path.read_text(encoding="utf-8"))
    tracks = [Track.from_dict(value) for value in values]
    if any(track.index != index for index, track in enumerate(tracks)):
        raise ValueError("Playlist indexes must be consecutive and start at zero.")
    if any(not track.persistent_id for track in tracks):
        raise ValueError("Every playlist track must have a persistent ID.")
    return tracks


def print_result(result: dict) -> None:
    marker = "PLAYED" if result["result"] == "played" else "CHECK"
    print(
        f"[{marker}] #{result['index']} {result['name']} - {result['artist']}"
        f" ({result['result']})"
    )


def interactive_settings() -> tuple[bool, int]:
    print("\nApple Music Playlist Probe")
    print("1. Observe only (you control Music)")
    print("2. Auto-skip after a track plays for 3 seconds")
    choice = input("\nChoose 1 or 2 [2]: ").strip() or "2"
    auto_skip = choice != "1"
    raw_limit = input("How many played tracks should this test check? [10]: ").strip()
    try:
        limit = int(raw_limit) if raw_limit else 10
    except ValueError:
        limit = 10
    return auto_skip, max(1, limit)


def run(args: argparse.Namespace) -> int:
    base_dir = Path(__file__).resolve().parent
    playlist_path = Path(args.playlist or base_dir / "playlist_export.json")
    tracks = load_tracks(playlist_path)

    auto_skip = args.auto_skip
    max_tracks = args.max_tracks
    if not args.non_interactive:
        auto_skip, max_tracks = interactive_settings()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = Path(args.output or base_dir / f"probe_results_{timestamp}.csv")
    matcher = PlaylistMatcher(tracks, args.confirm_seconds)
    log = CsvLog(output_path)

    print(f"\nResults will be written to:\n{output_path}")
    print("\nStart the exported playlist in Music, with shuffle and repeat off.")
    print("The probe will begin when it detects a playing track. Press Control-C to stop.\n")

    played_count = 0
    last_displayed_id: Optional[str] = None
    started = False

    try:
        while played_count < max_tracks:
            snapshot = music_snapshot()

            if snapshot.shuffle_enabled:
                print("Stopped: shuffle is on. Turn shuffle off and run the probe again.")
                return 2

            if snapshot.state == "playing" and snapshot.track_id:
                started = True
                if snapshot.track_id != last_displayed_id:
                    print(
                        f"Observed: {snapshot.name} - {snapshot.artist}"
                        f" (position {snapshot.position:.1f}s)"
                    )
                    last_displayed_id = snapshot.track_id

                results = matcher.observe(snapshot)
                should_advance = False
                for result in results:
                    log.write(result)
                    print_result(result)
                    if result["result"] in {
                        "ambiguous_start_track",
                        "unexpected_track",
                        "unexpected_order",
                    }:
                        print("Stopped to avoid advancing the wrong playlist.")
                        return 3
                    if result["result"] == "played":
                        played_count += 1
                        should_advance = True

                if should_advance and auto_skip and played_count < max_tracks:
                    next_track()

            elif started and snapshot.state == "stopped":
                print("Music stopped. Waiting in case playback resumes...")

            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nStopped by user.")
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() if error.stderr else str(error)
        print(f"\nCould not communicate with Music: {detail}", file=sys.stderr)
        return 1
    finally:
        log.close()

    print(f"\nFinished. Logged {played_count} played tracks.")
    print(f"Open the CSV here:\n{output_path}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--playlist", help="Path to playlist_export.json")
    parser.add_argument("--output", help="Path for the result CSV")
    parser.add_argument("--confirm-seconds", type=float, default=DEFAULT_CONFIRM_SECONDS)
    parser.add_argument("--max-tracks", type=int, default=10)
    parser.add_argument("--auto-skip", action="store_true")
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Use command-line settings without asking questions.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
