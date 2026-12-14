# aeromaze-camera-test

[English](README.md)

**AeroMaze** 项目的摄像头测试模块:用于在 Jetson 上预览摄像头、并在 Python 中以 RGB NumPy 数组读取图像的脚本。

测试环境:JetPack 6(L4T R36.4.7),三个摄像头:

| 摄像头 | 类型 | 设备 | 打开方式 |
|---|---|---|---|
| IMX219 #0 | CSI / MIPI | `/dev/video0` | Argus `sensor-id=0`(`nvarguscamerasrc`) |
| IMX219 #1 | CSI / MIPI | `/dev/video1` | Argus `sensor-id=1`(`nvarguscamerasrc`) |
| 1080P USB Camera | USB(UVC) | `/dev/video2` | OpenCV 的 V4L2 接口,MJPG 模式 |

## 文件说明

| 文件 | 作用 |
|---|---|
| [camera_test.py](camera_test.py) | 并排预览 CSI 摄像头;`capture_frames()` 返回 RGB 图像。还可以修正广角 IMX219 镜头边缘偏粉的问题。 |
| [usb_camera.py](usb_camera.py) | 预览 USB 摄像头;`capture_frames()` 返回 RGB 图像。 |
| [snapshot.py](snapshot.py) | 从每个摄像头各保存一帧到 `results/`。 |
| `shading_sensor<N>.json` | CSI 摄像头 N 的边缘偏色校正参数(由 `--calibrate-shading` 生成)。 |

## 环境要求

请使用**系统自带的 Python**,即 `/usr/bin/python3`。JetPack 自带的 OpenCV、GStreamer 和 PyGObject 都装在系统 Python 中。conda 或 venv 的 Python 通常没有 `cv2` 和 `gi`,用它运行会报 `No module named 'cv2'`。

如果缺少依赖:

```bash
sudo apt install python3-opencv python3-gi gir1.2-gstreamer-1.0 v4l-utils
```

## 1. 确认摄像头已被识别

```bash
v4l2-ctl --list-devices
```

应能看到两个 `vi-output, imx219 ...`(CSI 摄像头)和一个 USB 摄像头。查看摄像头支持的分辨率和帧率:

```bash
v4l2-ctl -d /dev/video0 --list-formats-ext   # IMX219:3280x2464@21、1920x1080@30、1280x720@60 ...
v4l2-ctl -d /dev/video2 --list-formats-ext   # USB:MJPG 最高 1920x1080@60
```

如果缺少 CSI 摄像头,请检查排线和摄像头设备树配置(`sudo /opt/nvidia/jetson-io/jetson-io.py`),然后重启。

## 2. 用 GStreamer 快速测试(不需要 Python)

CSI 摄像头(经过 Jetson ISP):

```bash
gst-launch-1.0 nvarguscamerasrc sensor-id=0 ! \
  'video/x-raw(memory:NVMM),width=1920,height=1080,framerate=30/1' ! \
  nvvidconv ! xvimagesink
```

USB 摄像头:

```bash
gst-launch-1.0 v4l2src device=/dev/video2 ! image/jpeg,width=1920,height=1080,framerate=30/1 ! \
  jpegdec ! videoconvert ! xvimagesink
```

> CSI 摄像头必须通过 `nvarguscamerasrc`(Argus)打开,而不是直接读 `/dev/video0`:直接读到的是 10 位 Bayer 原始数据,没有去马赛克、白平衡和自动曝光。

## 3. 在 Python 中预览

```bash
/usr/bin/python3 camera_test.py                 # 两个 CSI 摄像头并排显示
/usr/bin/python3 camera_test.py --sensor-ids 0  # 只打开一个
/usr/bin/python3 usb_camera.py                  # USB 摄像头
```

按 `q`、`Esc` 或关闭窗口退出。常用参数(详见 `--help`):

- `--width`、`--height`、`--fps`:采集模式(默认 1920x1080、30 fps)
- `--headless`:不显示窗口,只采集(例如通过 SSH 运行时)
- `--device /dev/video2`:指定 USB 摄像头(`usb_camera.py`;默认使用找到的第一个 USB 摄像头)
- `--no-shading`:显示 CSI 摄像头的原始颜色

## 4. 在自己的代码中使用图像

两个脚本都提供 `capture_frames()` 生成器,每次返回 `高 x 宽 x 3` 的 **RGB** `uint8` 数组:

```python
import camera_test, usb_camera

# CSI 摄像头:每次返回一个列表,按 sensor id 顺序每个摄像头一帧
for left, right in camera_test.capture_frames(sensor_ids=(0, 1)):
    ...  # 处理 left / right
    break

# USB 摄像头:每次返回一帧
for rgb in usb_camera.capture_frames("/dev/video2"):
    ...
    break
```

`cv2.imwrite`、`cv2.imshow` 等 OpenCV 函数使用 BGR 顺序,需要先转换:`cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)`。

## 5. 从每个摄像头各保存一帧

```bash
/usr/bin/python3 snapshot.py
```

脚本会先跳过前 30 帧,等待自动曝光和白平衡稳定,然后保存:

```
results/csi_sensor0.jpg
results/csi_sensor1.jpg
results/usb_camera.jpg
```

可选参数:`--sensor-ids 0`(只拍部分 CSI 摄像头)、`--no-usb`、`--usb-device /dev/video2`、`--width/--height`、`--out <目录>`。

### 拍摄结果

| CSI 摄像头 0(IMX219) | CSI 摄像头 1(IMX219) | USB 摄像头 |
|---|---|---|
| ![sensor 0](results/csi_sensor0.jpg) | ![sensor 1](results/csi_sensor1.jpg) | ![usb](results/usb_camera.jpg) |

三张图均为 1920x1080。USB 摄像头在摄像头内部做白平衡,所以颜色比经过 Jetson ISP 处理的两个 IMX219 偏暖。

## 6. 修正 IMX219 边缘偏粉/偏紫(可选)

广角 IMX219 镜头与 Jetson ISP 的镜头阴影校正参数不匹配,画面越靠边缘越偏粉。校正方法:让摄像头对准光照均匀的纯白或灰色表面(天花板或墙面),然后运行:

```bash
/usr/bin/python3 camera_test.py --calibrate-shading 0              # 校正摄像头 0
/usr/bin/python3 camera_test.py --calibrate-shading 1 --match 0    # 校正摄像头 1,并使其颜色与摄像头 0 一致
```

校正结果保存在 `shading_sensor<N>.json` 中,`camera_test.py` 和 `snapshot.py` 会自动使用。删除该文件或加 `--no-shading` 参数即可恢复原始颜色。

## 常见问题

- **`No module named 'cv2'` / `'gi'`**:正在使用 conda 的 Python,请改用 `/usr/bin/python3`。
- **`Timed out waiting for a frame` 或 CSI 摄像头打不开**:摄像头可能被其他程序占用,或 Argus 服务卡住。关闭其他使用摄像头的程序,然后执行 `sudo systemctl restart nvargus-daemon`。
- **USB 摄像头报 `Cannot open ...`**:摄像头被其他程序占用,或重新插拔后设备编号变了。用 `v4l2-ctl --list-devices` 查看;或者不指定设备,默认会使用固定的 `/dev/v4l/by-id/` 路径。
- **USB 摄像头 1080p 只有 5 fps**:摄像头处于 YUYV 模式。`usb_camera.py` 会请求 MJPG 格式,1080p 下 30/60 fps 需要 MJPG。
- **`/dev/video*` 权限不足**:将用户加入 `video` 组:`sudo usermod -aG video $USER`,然后重新登录。
