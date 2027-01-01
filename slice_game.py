"""Download a game from YouTube and slice it into overlapping clips.

Setup (once):
    python -m pip install -U "yt-dlp[default]"
    winget install Gyan.FFmpeg      (then open a new terminal)
    winget install DenoLand.Deno    (yt-dlp uses it for YouTube downloads)

Run:
    python slice_game.py
"""

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

CLIP_SECONDS = 22
OVERLAP_SECONDS = 5
STEP_SECONDS = CLIP_SECONDS - OVERLAP_SECONDS
MAX_HEIGHT = 480

# Both folders are created next to this script.
BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "raw_videos"
CLIPS_DIR = BASE_DIR / "clips"


class SliceError(Exception):
    """A problem to show the user without a traceback."""


def parse_timestamp(text):
    """Convert MM:SS or HH:MM:SS to seconds. Raises ValueError if invalid."""
    match = re.fullmatch(r"(?:(\d+):)?(\d+):(\d{1,2})", text.strip(), re.ASCII)
    if not match:
        raise ValueError("Use MM:SS or HH:MM:SS, e.g. 12:30 or 1:02:45.")
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    if seconds > 59:
        raise ValueError("Seconds must be between 00 and 59.")
    if match.group(1) is not None and minutes > 59:
        raise ValueError("Minutes must be between 00 and 59 in HH:MM:SS.")
    return hours * 3600 + minutes * 60 + seconds


def format_time(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def ask_url():
    while True:
        url = input("YouTube URL: ").strip().strip('"')
        if re.match(r"https?://\S+$", url, re.IGNORECASE):
            return url
        print("  Please paste a full URL starting with https://")


def ask_label():
    while True:
        label = input("Game label (e.g. game1): ").strip()
        if re.fullmatch(r"[A-Za-z0-9_-]+", label):
            return label
        print("  Use only letters, numbers, hyphens and underscores.")


def ask_tipoff():
    while True:
        try:
            return parse_timestamp(input("Tip-off time (MM:SS or HH:MM:SS): "))
        except ValueError as error:
            print(f"  {error}")


def ask_yes_no(question):
    while True:
        answer = input(f"{question} (y/n): ").strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False


def check_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise SliceError(
                f"{tool} was not found. Install it with:\n"
                "    winget install Gyan.FFmpeg\n"
                "then open a new terminal and try again."
            )
    result = subprocess.run(
        [sys.executable, "-m", "yt_dlp", "--version"], capture_output=True
    )
    if result.returncode != 0:
        raise SliceError(
            "yt-dlp is not installed for this Python. Install it with:\n"
            f'    "{sys.executable}" -m pip install -U "yt-dlp[default]"'
        )


def download_video(url, label):
    RAW_DIR.mkdir(exist_ok=True)
    video = RAW_DIR / f"{label}.mp4"

    if video.exists():
        print(f"\n{video.name} is already in raw_videos.")
        if ask_yes_no("Use it instead of downloading again?"):
            return video

    print(f"\nDownloading at up to {MAX_HEIGHT}p...")
    command = [
        sys.executable, "-m", "yt_dlp",
        "--no-playlist",
        "--force-overwrites",
        "-f", f"bv*[height<={MAX_HEIGHT}]+ba/b[height<={MAX_HEIGHT}]",
        # Highest resolution first, then H.264/AAC, which plays everywhere.
        "-S", "res,vcodec:h264,acodec:aac",
        "--merge-output-format", "mp4",
        "--remux-video", "mp4",
        "-o", f"{label}.%(ext)s",
        "--", url,
    ]
    result = subprocess.run(command, cwd=RAW_DIR)
    if result.returncode != 0 or not video.exists():
        raise SliceError(
            "The download failed (see the yt-dlp message above).\n"
            "An outdated yt-dlp is the most common cause. Update it with:\n"
            f'    "{sys.executable}" -m pip install -U "yt-dlp[default]"'
        )
    return video


def get_duration(video):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        raise SliceError(
            f"Could not read the length of {video.name}.\n{result.stderr.strip()}"
        ) from None


def plan_clips(tipoff, duration):
    """Return (start, length) pairs covering tip-off to the end of the video."""
    clips = []
    start = tipoff
    while start < duration:
        clips.append((start, min(CLIP_SECONDS, duration - start)))
        if start + CLIP_SECONDS >= duration:
            break  # This clip reaches the end; another would only repeat it.
        start += STEP_SECONDS
    return clips


def prepare_clips_folder(label):
    """Clear this label's old clips so two runs never get mixed together."""
    CLIPS_DIR.mkdir(exist_ok=True)
    pattern = re.compile(re.escape(label) + r"_clip_\d+\.mp4", re.IGNORECASE)
    old_clips = [p for p in CLIPS_DIR.iterdir() if pattern.fullmatch(p.name)]
    if old_clips:
        print(f"\nFound {len(old_clips)} existing clips for '{label}'.")
        if not ask_yes_no("Delete them and make new ones?"):
            raise SliceError("Stopped. Run again with a different game label.")
        for clip in old_clips:
            clip.unlink()


def slice_video(video, label, tipoff, clips):
    total = len(clips)
    print(f"\nSlicing {total} clips into {CLIPS_DIR}\n")
    for number, (start, length) in enumerate(clips, 1):
        output = CLIPS_DIR / f"{label}_clip_{number:04d}.mp4"
        game_start = start - tipoff
        print(
            f"[{number}/{total}] {number * 100 // total:3d}%  {output.name}  "
            f"game {game_start}-{game_start + length:.0f}s  "
            f"(video {format_time(start)}-{format_time(start + length)})",
            flush=True,
        )
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-ss", str(start),
                "-i", str(video),
                "-t", f"{length:.3f}",
                "-map", "0:v:0", "-map", "0:a:0?",
                "-c", "copy",
                "-movflags", "+faststart",
                str(output),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            output.unlink(missing_ok=True)
            raise SliceError(
                f"ffmpeg failed on {output.name}:\n{result.stderr.strip()}"
            )


def main():
    print("=== Game Slicer ===\n")
    check_tools()

    url = ask_url()
    label = ask_label()
    tipoff = ask_tipoff()

    video = download_video(url, label)
    duration = get_duration(video)
    print(f"\nVideo ready: {video}")
    print(f"Length {format_time(duration)}, tip-off at {format_time(tipoff)}")

    while tipoff >= duration:
        print("\nThat tip-off time is past the end of the video.")
        tipoff = ask_tipoff()

    clips = plan_clips(tipoff, duration)
    prepare_clips_folder(label)
    started = time.monotonic()
    slice_video(video, label, tipoff, clips)
    elapsed = time.monotonic() - started
    print(f"\nDone! {len(clips)} clips saved in {CLIPS_DIR} ({elapsed:.0f}s)")


if __name__ == "__main__":
    try:
        main()
    except SliceError as error:
        sys.exit(f"\nERROR: {error}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelled.")
