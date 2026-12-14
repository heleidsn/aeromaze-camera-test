#!/usr/bin/python3
"""AeroMaze camera test: preview a USB (UVC) camera and read its RGB frames in Python."""

import argparse
import glob
import sys

import cv2

WINDOW = "USB camera (press q to quit)"


def default_device():
    """The first USB camera's stable /dev/v4l/by-id path (survives renumbering), else video0."""
    devices = sorted(glob.glob("/dev/v4l/by-id/usb-*-video-index0"))
    return devices[0] if devices else "/dev/video0"


def open_camera(device, width, height, fps):
    """Open a UVC camera in MJPG mode (needed for full resolution at 30/60 fps)."""
    # A plain number means /dev/video<number>.
    source = int(device) if str(device).isdigit() else device
    cap = cv2.VideoCapture(source, cv2.CAP_V4L2)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {device}. Is it in use by another program?")
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    # Two buffers: one being filled while we decode the other. With only one, every
    # frame that arrives during decoding is dropped and the rate halves.
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
    return cap


def capture_frames(device=None, width=1920, height=1080, fps=30):
    """Yield height x width x 3 RGB numpy arrays from a USB camera."""
    device = device or default_device()
    cap = open_camera(device, width, height, fps)
    try:
        while True:
            ok, bgr = cap.read()
            if not ok:
                raise RuntimeError(f"Lost the camera at {device}.")
            yield cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    finally:
        cap.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device",
        help="Camera device, e.g. /dev/video2 or 2 (default: first USB camera found)",
    )
    parser.add_argument("--width", type=int, default=1920, help="Capture width (default: 1920)")
    parser.add_argument("--height", type=int, default=1080, help="Capture height (default: 1080)")
    parser.add_argument("--fps", type=int, default=30, help="Capture frame rate (default: 30)")
    parser.add_argument(
        "--preview-width", type=int, default=960,
        help="Width of the preview window (default: 960)",
    )
    parser.add_argument("--headless", action="store_true", help="Capture without a preview window")
    args = parser.parse_args()

    frames = capture_frames(args.device, args.width, args.height, args.fps)
    shown = False
    try:
        for index, rgb in enumerate(frames):
            if index == 0:
                h, w = rgb.shape[:2]
                print(f"Capturing {w}x{h} RGB video. Press q or Ctrl+C to stop.", flush=True)
            # Process frames here: rgb is a height x width x 3 RGB numpy array.
            if args.headless:
                continue
            h, w = rgb.shape[:2]
            small = cv2.resize(rgb, (args.preview_width, h * args.preview_width // w),
                               interpolation=cv2.INTER_AREA)
            cv2.imshow(WINDOW, cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            # The window takes a few frames to appear; after that, closing it quits.
            visible = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) >= 1
            if shown and not visible:
                break
            shown = shown or visible
    except KeyboardInterrupt:
        pass
    except RuntimeError as error:
        print(f"Camera error: {error}", file=sys.stderr)
        return 1
    finally:
        frames.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
