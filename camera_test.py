#!/usr/bin/python3
"""AeroMaze camera test: preview Jetson CSI cameras side by side and read their RGB frames in Python."""

import argparse
import json
import sys
from pathlib import Path

import cv2
import gi
import numpy as np

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

WINDOW = "Cameras (press q to quit)"
SHADING_FILE = str(Path(__file__).resolve().parent / "shading_sensor{}.json")


SHADING_DEGREE = 4  # degree of the 2-D polynomial used for the color map
FIT_SIZE = (192, 108)  # calibration frames are shrunk to this size before fitting


def _poly_terms(h, w, degree=SHADING_DEGREE):
    """Polynomial terms u^i * v^j (i + j <= degree) over the image, u and v in [-1, 1]."""
    v, u = np.mgrid[0:h, 0:w].astype(np.float32)
    u = (u - (w - 1) / 2) / (w / 2)
    v = (v - (h - 1) / 2) / (h / 2)
    return [u**i * v**j for i in range(degree + 1) for j in range(degree + 1 - i)]


def _usable(small):
    """Pixels that are neither too dark nor clipped, so their color ratios can be trusted."""
    return (small[..., 1] > 30) & (small.max(axis=2) < 250) & (small.min(axis=2) > 5)


def _neutral_log_ratios(rgb):
    """log(R/G) and log(B/G) of the dominant (neutral) surface in a frame."""
    small = cv2.resize(rgb, FIT_SIZE, interpolation=cv2.INTER_AREA).astype(np.float32)
    keep = _usable(small)
    green = small[..., 1][keep]
    return {
        "red": float(np.median(np.log(small[..., 0][keep] / green))),
        "blue": float(np.median(np.log(small[..., 2][keep] / green))),
    }


def fit_color_shading(rgb, reference=None):
    """Fit the color map that makes a camera's neutral surfaces evenly neutral.

    Wide-angle IMX219 lenses don't match the Jetson ISP's lens-shading tuning, which
    leaves a pink/magenta tint that grows (unevenly) towards the edges. Call this on a
    frame of an evenly lit white or gray surface (a plain ceiling or wall works).
    reference: {"red": log(R/G), "blue": log(B/G)} that neutral surfaces should end up
    with, e.g. measured on another camera looking at the same surface; by default the
    image center keeps its color. Returns per-pixel log-gain polynomial coefficients.
    """
    small = cv2.resize(rgb, FIT_SIZE, interpolation=cv2.INTER_AREA).astype(np.float32)
    design = np.stack([t.ravel() for t in _poly_terms(FIT_SIZE[1], FIT_SIZE[0])], axis=1)
    usable = _usable(small).ravel()
    green = np.maximum(small[..., 1].ravel(), 1)
    result = {"degree": SHADING_DEGREE}
    for channel, name in ((0, "red"), (2, "blue")):
        target = np.log(np.maximum(small[..., channel].ravel(), 1) / green)
        keep = usable.copy()
        for _ in range(5):  # drop colored objects that aren't part of the neutral surface
            coeffs, *_ = np.linalg.lstsq(design[keep], target[keep], rcond=None)
            residual = target - design @ coeffs
            spread = 1.4826 * np.median(np.abs(residual[keep])) + 1e-3
            keep = usable & (np.abs(residual) < 2.5 * spread)
        goal = coeffs[0] if reference is None else reference[name]  # coeffs[0] = center value
        gain = -coeffs
        gain[0] += goal
        result[name] = gain.tolist()
    return result


def shading_gain_map(model, h, w):
    """Per-pixel RGB gains (green = 1) from fit_color_shading's coefficients."""
    terms = _poly_terms(h, w, model["degree"])
    gains = np.ones((h, w, 3), np.float32)
    for channel, name in ((0, "red"), (2, "blue")):
        gains[..., channel] = np.exp(sum(c * t for c, t in zip(model[name], terms)))
    return gains


def load_shading(sensor_id, h, w):
    """Return the saved gain map for this sensor, or None if it hasn't been calibrated."""
    path = Path(SHADING_FILE.format(sensor_id))
    if not path.exists():
        return None
    model = json.loads(path.read_text())
    if "degree" not in model:
        print(f"Ignoring {path} from an older version; run --calibrate-shading again.",
              file=sys.stderr)
        return None
    return shading_gain_map(model, h, w)


def apply_shading(rgb, gains):
    """Apply a gain map, keeping blown-out (clipped) pixels white instead of tinting them."""
    out = cv2.multiply(rgb, gains, dtype=cv2.CV_8U)
    clipped = cv2.threshold(rgb[..., 1], 244, 255, cv2.THRESH_BINARY)[1]
    out[clipped > 0] = 255
    return out


def build_pipeline(sensor_ids, width, height, fps):
    """Return a GStreamer description with one RGB appsink per camera."""
    return " ".join(
        f"nvarguscamerasrc sensor-id={sensor_id} ! "
        f"video/x-raw(memory:NVMM),width={width},height={height},"
        f"framerate={fps}/1,format=NV12 ! "
        "nvvidconv ! video/x-raw,format=BGRx ! "
        "videoconvert ! video/x-raw,format=RGB ! "
        f"appsink name=frames{i} max-buffers=1 drop=true sync=false"
        for i, sensor_id in enumerate(sensor_ids)
    )


def capture_frames(sensor_ids=(0, 1), width=1920, height=1080, fps=30, correct_shading=True):
    """Yield a list with one height x width x 3 RGB array per camera, in sensor_ids order.

    With correct_shading, cameras that have a shading_sensor<N>.json file (made with
    --calibrate-shading N) get their pink/magenta edge tint removed.
    """
    Gst.init(None)
    pipeline = Gst.parse_launch(build_pipeline(sensor_ids, width, height, fps))
    sinks = [pipeline.get_by_name(f"frames{i}") for i in range(len(sensor_ids))]
    gain_maps = {}  # sensor id -> gain map or None, loaded once the frame size is known
    bus = pipeline.get_bus()
    try:
        pipeline.set_state(Gst.State.PLAYING)
        while True:
            frames = []
            for sensor_id, sink in zip(sensor_ids, sinks):
                sample = sink.emit("try-pull-sample", 5 * Gst.SECOND)
                if sample is None:
                    message = bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
                    if message and message.type == Gst.MessageType.ERROR:
                        error, _ = message.parse_error()
                        raise RuntimeError(error.message)
                    if message:
                        return
                    raise RuntimeError(f"Timed out waiting for a frame from sensor {sensor_id}.")
                size = sample.get_caps().get_structure(0)
                w, h = size.get_value("width"), size.get_value("height")
                buffer = sample.get_buffer()
                data = buffer.extract_dup(0, buffer.get_size())
                # Rows are padded to a multiple of four bytes; drop the padding.
                rows = np.frombuffer(data, np.uint8).reshape(h, len(data) // h)
                rgb = rows[:, : w * 3].reshape(h, w, 3)
                if correct_shading:
                    if sensor_id not in gain_maps:
                        gain_maps[sensor_id] = load_shading(sensor_id, h, w)
                    if gain_maps[sensor_id] is not None:
                        rgb = apply_shading(rgb, gain_maps[sensor_id])
                frames.append(rgb)
            yield frames
    finally:
        pipeline.set_state(Gst.State.NULL)


def show_side_by_side(frames, tile_width, state={"shown": False}):
    """Show RGB frames next to each other in one window; return False once the user quits."""
    tiles = []
    for rgb in frames:
        h, w = rgb.shape[:2]
        small = cv2.resize(rgb, (tile_width, h * tile_width // w), interpolation=cv2.INTER_AREA)
        tiles.append(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
    cv2.imshow(WINDOW, cv2.hconcat(tiles))
    if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
        return False
    # The window takes a few frames to appear; after that, closing it quits.
    visible = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) >= 1
    if visible:
        state["shown"] = True
    return visible or not state["shown"]


def calibrate(sensor_id, reference_id, width, height, fps):
    """Average a second of frames, fit the camera's color map, and save it.

    With reference_id, both cameras must look at the same evenly lit white/gray surface;
    the camera is then corrected to match the reference camera's colors.
    """
    ids = (sensor_id,) if reference_id is None else (sensor_id, reference_id)
    # The reference camera is used as it is shown (with its own correction, if any).
    frames = capture_frames(ids, width, height, fps, correct_shading=False)
    totals, count = None, 0
    try:
        for index, cameras in enumerate(frames):
            if index < 30:  # let auto exposure and white balance settle
                continue
            cameras = [f.astype(np.float32) for f in cameras]
            totals = cameras if totals is None else [t + f for t, f in zip(totals, cameras)]
            count += 1
            if count == 30:
                break
    except (RuntimeError, GLib.Error) as error:
        print(f"Camera error: {error}", file=sys.stderr)
        return 1
    finally:
        frames.close()
    means = [(t / count).astype(np.uint8) for t in totals]
    reference = None
    if reference_id is not None:
        h, w = means[1].shape[:2]
        ref_gains = load_shading(reference_id, h, w)
        ref_frame = means[1] if ref_gains is None else apply_shading(means[1], ref_gains)
        reference = _neutral_log_ratios(ref_frame)
    model = fit_color_shading(means[0], reference)
    path = Path(SHADING_FILE.format(sensor_id))
    path.write_text(json.dumps(model, indent=2) + "\n")
    target = "its center" if reference_id is None else f"sensor {reference_id}"
    print(f"Saved color correction for sensor {sensor_id} (matched to {target}) to {path}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sensor-ids", type=int, nargs="+", default=[0, 1],
        help="Argus camera indexes to open (default: 0 1)",
    )
    parser.add_argument("--width", type=int, default=1920, help="Capture width (default: 1920)")
    parser.add_argument("--height", type=int, default=1080, help="Capture height (default: 1080)")
    parser.add_argument("--fps", type=int, default=30, help="Capture frame rate (default: 30)")
    parser.add_argument(
        "--preview-width", type=int, default=960,
        help="Width of each camera in the preview window (default: 960)",
    )
    parser.add_argument("--headless", action="store_true", help="Capture without a preview window")
    parser.add_argument(
        "--calibrate-shading", type=int, metavar="SENSOR",
        help="Fit the pink-edge correction for one camera while it looks at an evenly lit "
             "white/gray surface, save it to shading_sensor<SENSOR>.json, and exit",
    )
    parser.add_argument(
        "--match", type=int, metavar="SENSOR",
        help="With --calibrate-shading: also match the colors of this camera, which must "
             "look at the same surface",
    )
    parser.add_argument(
        "--no-shading", action="store_true", help="Show raw colors (ignore shading files)"
    )
    args = parser.parse_args()
    if any(s < 0 for s in args.sensor_ids):
        parser.error("--sensor-ids must be nonnegative")
    if args.calibrate_shading is not None:
        if args.match == args.calibrate_shading:
            parser.error("--match must name a different camera")
        return calibrate(args.calibrate_shading, args.match, args.width, args.height, args.fps)

    frames = capture_frames(
        args.sensor_ids, args.width, args.height, args.fps, correct_shading=not args.no_shading
    )
    try:
        for index, cameras in enumerate(frames):
            if index == 0:
                sizes = ", ".join(
                    f"sensor {s}: {f.shape[1]}x{f.shape[0]}"
                    for s, f in zip(args.sensor_ids, cameras)
                )
                print(f"Capturing RGB video ({sizes}). Press q or Ctrl+C to stop.", flush=True)
            # Process frames here: cameras[i] is a height x width x 3 RGB numpy array
            # from camera args.sensor_ids[i].
            if not args.headless and not show_side_by_side(cameras, args.preview_width):
                break
    except KeyboardInterrupt:
        pass
    except (RuntimeError, GLib.Error) as error:
        print(f"Camera error: {error}", file=sys.stderr)
        return 1
    finally:
        frames.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
