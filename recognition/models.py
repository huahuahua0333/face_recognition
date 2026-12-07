"""数据模型：人脸库人员 + 识别签到记录。"""
import json

from django.contrib.auth import get_user_model
from django.db import models

User = get_user_model()


class Person(models.Model):
    """人脸库中的已登记人员。encoding 保存 face_recognition 提取的 128 维特征向量（JSON 字符串）。"""

    name = models.CharField("姓名", max_length=50)
    employee_id = models.CharField("工号", max_length=50, unique=True)
    encoding = models.TextField("人脸特征(JSON)", blank=True, default="")
    photo = models.ImageField("入库照片", upload_to="faces/", blank=True, null=True)
    created_at = models.DateTimeField("录入时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "人员"
        verbose_name_plural = "人员"

    def __str__(self):
        return f"{self.name}（{self.employee_id}）"

    def get_encoding(self):
        """返回特征向量 list[float]；无特征或解析失败返回 None。"""
        if not self.encoding:
            return None
        try:
            data = json.loads(self.encoding)
            return data if isinstance(data, list) and data else None
        except (json.JSONDecodeError, TypeError, ValueError):
            return None

    @property
    def encoding_dim(self):
        encoding = self.get_encoding()
        return len(encoding) if encoding else 0


class RecognitionRecord(models.Model):
    """每一次抓拍后台比对后的结果记录，与主线“写入记录”对应。"""

    STATUS_SUCCESS = "success"
    STATUS_UNKNOWN = "unknown"
    STATUS_NO_FACE = "no_face"
    STATUS_MULTIPLE = "multiple_faces"
    STATUS_ERROR = "error"

    STATUS_CHOICES = [
        (STATUS_SUCCESS, "识别成功"),
        (STATUS_UNKNOWN, "人脸不在库中"),
        (STATUS_NO_FACE, "未检测到人脸"),
        (STATUS_MULTIPLE, "检测到多张人脸"),
        (STATUS_ERROR, "系统错误"),
    ]

    person = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="匹配人员"
    )
    operator = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="操作账号"
    )
    status = models.CharField("状态", max_length=20, choices=STATUS_CHOICES)
    distance = models.FloatField("特征距离", null=True, blank=True)
    message = models.TextField("结果说明", blank=True)
    snapshot = models.ImageField("抓拍照片", upload_to="snapshots/", blank=True, null=True)
    created_at = models.DateTimeField("识别时间", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "识别记录"
        verbose_name_plural = "识别记录"

    def __str__(self):
        return f"{self.get_status_display()} @ {self.created_at:%Y-%m-%d %H:%M:%S}"
