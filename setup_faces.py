"""Install OpenCV Zoo face models locally for offline use."""
import hashlib
from pathlib import Path
from urllib.request import urlopen

MODELS = {
    "yunet": ("face_detection_yunet/face_detection_yunet_2023mar.onnx",
              "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "sface": ("face_recognition_sface/face_recognition_sface_2021dec.onnx",
              "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}

if __name__ == "__main__":
    folder = Path(__file__).resolve().parent / "face_models"
    folder.mkdir(exist_ok=True)
    for name, (path, digest) in MODELS.items():
        target = folder / f"{name}.onnx"
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            continue
        url = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/" + path
        with urlopen(url, timeout=90) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected download for {name}. Check the model version.")
        target.write_bytes(data)
