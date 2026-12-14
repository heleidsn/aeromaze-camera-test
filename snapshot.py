#!/usr/bin/python3
"""AeroMaze camera test: save one frame from each CSI/MIPI camera and the USB camera."""

import argparse
import sys
from pathlib import Path

import cv2

import camera_test
import usb_camera

WARMUP = 30  # frames to skip so auto exposure and white balance can settle


def nth_frame(frames, n=WARMUP):
    """Return frame n of a capture_frames() generator, then close the camera."""
    try:
        for index, frame in enumerate(frames):
            if index >= n:
                return frame
    finally:
        frames.close()
    raise RuntimeError("Camera stopped before a frame was captured.")


def save_rgb(path, rgb):
    cv2.imwrite(str(path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    print(f"Saved {path} ({rgb.shape[1]}x{rgb.shape[0]})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sensor-ids", type=int, nargs="*", default=[0, 1],
                        help="CSI camera indexes (default: 0 1; none to skip)")
    parser.add_argument("--usb-device", help="USB camera device (default: first one found)")
    parser.add_argument("--no-usb", action="store_true", help="Skip the USB camera")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--out", default="results", help="Output folder (default: results)")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        if args.sensor_ids:
            frames = camera_test.capture_frames(args.sensor_ids, args.width, args.height, 30)
            for sensor_id, rgb in zip(args.sensor_ids, nth_frame(frames)):
                save_rgb(out / f"csi_sensor{sensor_id}.jpg", rgb)
        if not args.no_usb:
            frames = usb_camera.capture_frames(args.usb_device, args.width, args.height, 30)
            save_rgb(out / "usb_camera.jpg", nth_frame(frames))
    except RuntimeError as error:
        print(f"Camera error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
