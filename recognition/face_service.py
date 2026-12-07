"""人脸特征提取与比对服务层。

依赖 face_recognition（内部使用 dlib 的 ResNet 128 维特征）。
若当前环境未安装该依赖，服务层不抛异常，而是通过 available() 暴露状态，
由视图返回友好提示，避免后台 500。
"""
import base64
import io
import logging

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

def _load_backend():
    """加载 face_recognition 后端，并校验其确有 face_locations / face_encodings。

    某些环境下本地同名目录或占位包会遮蔽真实库（import 成功但缺方法），
    此时同样按“依赖不可用”降级，避免后台 AttributeError 导致 500。
    """
    try:
        backend = __import__(
            "face_recognition", fromlist=["face_locations", "face_encodings"]
        )
    except Exception as exc:  # pragma: no cover - 依赖缺失时走降级分支
        return None, False, f"{type(exc).__name__}: {exc}"

    if not (hasattr(backend, "face_locations") and hasattr(backend, "face_encodings")):
        return None, False, (
            "导入的 face_recognition 模块缺少 face_locations/face_encodings，"
            "可能被本地同名目录或占位包遮蔽；请安装官方 face-recognition(dlib) 库。"
        )
    return backend, True, ""


fr, FR_AVAILABLE, FR_IMPORT_ERROR = _load_backend()


def available():
    """face_recognition 是否可用。"""
    return FR_AVAILABLE


def import_error():
    """依赖不可用时的原始错误信息，便于排查。"""
    return FR_IMPORT_ERROR


def detect_encodings(image):
    """检测图像中的所有人脸，返回 [(encoding(np.ndarray), bbox), ...]。"""
    if not FR_AVAILABLE:
        return []
    arr = np.array(image.convert("RGB"))
    locations = fr.face_locations(arr)
    encodings = fr.face_encodings(arr, locations)
    return list(zip(encodings, locations))


def encode_person(image):
    """从一张入库照片提取唯一特征向量。

    返回 (encoding_list, error)：成功时 error 为 None；失败时 encoding_list 为 None。
    """
    if not FR_AVAILABLE:
        return None, f"未安装 face_recognition 依赖：{FR_IMPORT_ERROR}"

    faces = detect_encodings(image)
    if len(faces) == 0:
        return None, "照片中未检测到人脸，请换一张正面、光线充足、无遮挡的照片重试。"
    if len(faces) > 1:
        return None, "照片中检测到多张人脸，请只保留本人单人正面照片。"

    encoding = faces[0][0]
    return [float(x) for x in encoding], None


def compare(query_encoding, persons, threshold):
    """将抓拍特征与库内人员逐一做欧氏距离比对。

    返回 (best_person, best_distance)；库内无可用特征时返回 (None, None)。
    """
    q = np.asarray(query_encoding, dtype="float64")
    best_person, best_distance = None, None

    for person in persons:
        db = person.get_encoding()
        if not db:
            continue
        db_arr = np.asarray(db, dtype="float64")
        if db_arr.shape != q.shape:
            continue
        distance = float(np.linalg.norm(q - db_arr))
        if best_distance is None or distance < best_distance:
            best_person, best_distance = person, distance

    return best_person, best_distance


def decode_data_url(data_url):
    """解析前端 canvas 输出的 data:image/...;base64,.... 为 PIL.Image。"""
    if "," in data_url:
        _, b64 = data_url.split(",", 1)
    else:
        b64 = data_url
    raw = base64.b64decode(b64)
    return Image.open(io.BytesIO(raw))
