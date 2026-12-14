# aeromaze-camera-test

[中文说明](README_zh.md)

Camera test module of the **AeroMaze** project: scripts for previewing the cameras on a Jetson and reading their frames as RGB NumPy arrays in Python.

Tested on JetPack 6 (L4T R36.4.7) with three cameras:

| Camera | Type | Device | How it is opened |
|---|---|---|---|
| IMX219 #0 | CSI / MIPI | `/dev/video0` | Argus `sensor-id=0` (`nvarguscamerasrc`) |
| IMX219 #1 | CSI / MIPI | `/dev/video1` | Argus `sensor-id=1` (`nvarguscamerasrc`) |
| 1080P USB Camera | USB (UVC) | `/dev/video2` | V4L2 via OpenCV, MJPG mode |

## Files

| File | Purpose |
|---|---|
| [camera_test.py](camera_test.py) | Preview the CSI cameras side by side; `capture_frames()` yields RGB frames. Also fixes the pink edges of wide-angle IMX219 lenses. |
| [usb_camera.py](usb_camera.py) | Preview the USB camera; `capture_frames()` yields RGB frames. |
| [snapshot.py](snapshot.py) | Save one frame from every camera to `results/`. |
| `shading_sensor<N>.json` | Saved pink-edge correction for CSI camera N (made by `--calibrate-shading`). |

## Requirements

Use the **system Python**, `/usr/bin/python3`. It has the OpenCV, GStreamer and PyGObject packages that ship with JetPack. A conda or venv Python usually has no `cv2` or `gi`, so `python3` from conda will fail with `No module named 'cv2'`.

If something is missing:

```bash
sudo apt install python3-opencv python3-gi gir1.2-gstreamer-1.0 v4l-utils
```

## 1. Check that the cameras are detected

```bash
v4l2-ctl --list-devices
```

You should see two `vi-output, imx219 ...` entries (the CSI cameras) and one USB camera. To list the resolutions and frame rates a camera supports:

```bash
v4l2-ctl -d /dev/video0 --list-formats-ext   # IMX219: 3280x2464@21, 1920x1080@30, 1280x720@60 ...
v4l2-ctl -d /dev/video2 --list-formats-ext   # USB: MJPG up to 1920x1080@60
```

If a CSI camera is missing, check the ribbon cable and the camera overlay (`sudo /opt/nvidia/jetson-io/jetson-io.py`), then reboot.

## 2. Quick test with GStreamer (no Python)

CSI camera, through the Jetson ISP:

```bash
gst-launch-1.0 nvarguscamerasrc sensor-id=0 ! \
  'video/x-raw(memory:NVMM),width=1920,height=1080,framerate=30/1' ! \
  nvvidconv ! xvimagesink
```

USB camera:

```bash
gst-launch-1.0 v4l2src device=/dev/video2 ! image/jpeg,width=1920,height=1080,framerate=30/1 ! \
  jpegdec ! videoconvert ! xvimagesink
```

> CSI cameras must be opened through `nvarguscamerasrc` (Argus), not `/dev/video0` directly: the raw device only gives 10-bit Bayer data with no debayering, white balance or exposure control.

## 3. Preview in Python

```bash
/usr/bin/python3 camera_test.py               # both CSI cameras side by side
/usr/bin/python3 camera_test.py --sensor-ids 0  # only one
/usr/bin/python3 usb_camera.py                # USB camera
```

Press `q`, `Esc` or close the window to stop. Useful options (see `--help`):

- `--width`, `--height`, `--fps`: capture mode (default 1920x1080 at 30 fps)
- `--headless`: capture without a window (e.g. over SSH)
- `--device /dev/video2`: pick the USB camera (`usb_camera.py`; default is the first USB camera found)
- `--no-shading`: show the CSI cameras' raw colors

## 4. Use the frames in your own code

Both scripts provide a `capture_frames()` generator that yields `height x width x 3` **RGB** `uint8` arrays:

```python
import camera_test, usb_camera

# CSI cameras: each item is a list with one frame per sensor id
for left, right in camera_test.capture_frames(sensor_ids=(0, 1)):
    ...  # process left / right
    break

# USB camera: each item is one frame
for rgb in usb_camera.capture_frames("/dev/video2"):
    ...
    break
```

OpenCV functions such as `cv2.imwrite` and `cv2.imshow` expect BGR, so convert first: `cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)`.

## 5. Save one frame from every camera

```bash
/usr/bin/python3 snapshot.py
```

This skips the first 30 frames so exposure and white balance can settle, then writes:

```
results/csi_sensor0.jpg
results/csi_sensor1.jpg
results/usb_camera.jpg
```

Options: `--sensor-ids 0` (only some CSI cameras), `--no-usb`, `--usb-device /dev/video2`, `--width/--height`, `--out <folder>`.

### Results

| CSI sensor 0 (IMX219) | CSI sensor 1 (IMX219) | USB camera |
|---|---|---|
| ![sensor 0](results/csi_sensor0.jpg) | ![sensor 1](results/csi_sensor1.jpg) | ![usb](results/usb_camera.jpg) |

All three are 1920x1080. The USB camera does its own white balance in the camera, so its colors look warmer than the two IMX219s, which go through the Jetson ISP.

## 6. Fix pink/magenta edges on the IMX219 (optional)

Wide-angle IMX219 lenses don't match the Jetson ISP's lens-shading tuning, which leaves a pink tint that grows towards the edges. To correct it, point the camera at an evenly lit plain white or gray surface (a ceiling or wall) and run:

```bash
/usr/bin/python3 camera_test.py --calibrate-shading 0              # fit sensor 0
/usr/bin/python3 camera_test.py --calibrate-shading 1 --match 0    # fit sensor 1 and match its colors to sensor 0
```

This writes `shading_sensor<N>.json`, which `camera_test.py` and `snapshot.py` then apply automatically. Delete the file or pass `--no-shading` to go back to the raw colors.

## Troubleshooting

- **`No module named 'cv2'` / `'gi'`**: you are using conda's Python. Run `/usr/bin/python3` instead.
- **`Timed out waiting for a frame` or the CSI camera fails to open**: another program may be holding it, or the Argus daemon is stuck. Close other camera programs, then `sudo systemctl restart nvargus-daemon`.
- **USB camera `Cannot open ...`**: another program is using it, or the number changed after replugging. Check `v4l2-ctl --list-devices`, or rely on the default, which uses the stable `/dev/v4l/by-id/` path.
- **USB camera only reaches 5 fps at 1080p**: it is in YUYV mode. `usb_camera.py` requests MJPG, which is needed for 1080p at 30/60 fps.
- **Permission denied on `/dev/video*`**: add your user to the `video` group: `sudo usermod -aG video $USER`, then log in again.
