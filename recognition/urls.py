"""recognition 应用路由（页面 + 统计 + 导出 + 比对接口）。"""
from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "recognition"

urlpatterns = [
    path("", RedirectView.as_view(url="/recognize/", permanent=False)),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),

    # 人脸库：列表 / 录入 / 删除
    path("people/", views.people_list, name="people_list"),
    path("people/add/", views.person_add, name="person_add"),
    path("people/<int:pk>/delete/", views.person_delete, name="person_delete"),

    # 人脸识别（摄像头抓拍 + 结果展示）与比对接口
    path("recognize/", views.recognize_page, name="recognize"),
    path("recognize/api/", views.recognize_api, name="recognize_api"),

    # 统计仪表盘
    path("dashboard/", views.dashboard, name="dashboard"),

    # 识别记录列表与 CSV 导出
    path("records/", views.records_list, name="records_list"),
    path("records/export/csv/", views.export_records, name="export_records"),
]
