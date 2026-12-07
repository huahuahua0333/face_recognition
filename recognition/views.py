"""视图：登录 → 人脸库录入/删除 → 摄像头抓拍 → 多人后台比对 → 结果展示 → 写入记录；另含统计与 CSV 导出。"""
import csv
import json
import uuid
from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from PIL import Image

from . import face_service
from .forms import PersonForm
from .models import Person, RecognitionRecord


# ---------------- 登录 / 退出 ----------------


def login_view(request):
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect(settings.LOGIN_REDIRECT_URL)
        messages.error(request, "账号或密码错误，请重试。")

    return render(request, "login.html")


@require_POST
def logout_view(request):
    logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)


# ---------------- 人脸库 ----------------


@login_required
def people_list(request):
    persons = Person.objects.all()
    return render(request, "people.html", {"persons": persons})


@login_required
@require_http_methods(["GET", "POST"])
def person_add(request):
    if request.method == "POST":
        form = PersonForm(request.POST, request.FILES)
        if form.is_valid():
            person = form.save(commit=False)
            try:
                image = Image.open(form.cleaned_data["photo"])
                encoding, error = face_service.encode_person(image)
            except Exception as exc:  # 图片损坏、格式不支持等
                encoding, error = None, f"图片无法解析：{exc}"

            if error:
                messages.error(request, error)
                return render(request, "person_form.html", {"form": form})

            person.encoding = json.dumps(encoding)
            person.save()
            messages.success(request, f"已录入 {person.name}（{person.employee_id}），人脸特征已入库。")
            return redirect("recognition:people_list")
    else:
        form = PersonForm()

    return render(request, "person_form.html", {"form": form})


@login_required
@require_POST
def person_delete(request, pk):
    person = get_object_or_404(Person, pk=pk)
    name = person.name
    person.delete()  # 其历史记录通过 SET_NULL 保留
    messages.success(request, f"已删除人员 {name}。")
    return redirect("recognition:people_list")


# ---------------- 人脸识别 ----------------


@login_required
def recognize_page(request):
    context = {
        "fr_available": face_service.available(),
        "fr_error": face_service.import_error(),
        "person_count": Person.objects.count(),
        "threshold": settings.FACE_MATCH_THRESHOLD,
    }
    return render(request, "recognize.html", context)


@login_required
@require_POST
def recognize_api(request):
    """检测抓拍画面中的所有人脸，逐一与库内比对；每人写入一条记录，返回结果列表（含人脸框坐标）。"""
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "message": "请求数据格式错误。", "results": []}, status=400)

    data_url = payload.get("image", "")
    if not data_url:
        return JsonResponse({"ok": False, "message": "未收到抓拍图像。", "results": []}, status=400)

    snapshot_rel = None
    try:
        image = face_service.decode_data_url(data_url).convert("RGB")
        snapshot_rel = _save_snapshot(image)
    except Exception as exc:
        record = RecognitionRecord(
            operator=request.user,
            status=RecognitionRecord.STATUS_ERROR,
            message=f"抓拍图像解析失败：{exc}",
        )
        record.save()
        return JsonResponse(_single_error(record, "抓拍图像解析失败。"), status=500)

    # 依赖检查
    if not face_service.available():
        record = RecognitionRecord(
            operator=request.user,
            status=RecognitionRecord.STATUS_ERROR,
            message=f"人脸识别依赖不可用：{face_service.import_error()}",
        )
        _attach_snapshot(record, snapshot_rel)
        record.save()
        return JsonResponse(_single_error(record, "人脸识别依赖不可用。"), status=503)

    faces = face_service.detect_encodings(image)
    img_w, img_h = image.size
    threshold = settings.FACE_MATCH_THRESHOLD
    persons = list(Person.objects.all())
    today = timezone.localdate()

    # 未检测到人脸
    if len(faces) == 0:
        record = RecognitionRecord(
            operator=request.user,
            status=RecognitionRecord.STATUS_NO_FACE,
            message="未检测到人脸，请正对摄像头、保证光线充足后重新抓拍。",
        )
        _attach_snapshot(record, snapshot_rel)
        record.save()
        return JsonResponse(
            {
                "ok": True,
                "status": record.status,
                "face_count": 0,
                "success_count": 0,
                "message": record.message,
                "results": [],
                "snapshot_url": _snapshot_url(record),
                "time": _time(record),
            }
        )

    # 多人：逐脸编码、比对、落库
    results = []
    last_record = None
    for idx, (encoding_arr, location) in enumerate(faces, start=1):
        encoding = [float(x) for x in encoding_arr]
        best_person, best_distance = face_service.compare(encoding, persons, threshold)

        record = RecognitionRecord(operator=request.user)
        _attach_snapshot(record, snapshot_rel)

        already_checked_in = False
        if best_person is not None and best_distance <= threshold:
            record.status = RecognitionRecord.STATUS_SUCCESS
            record.person = best_person
            record.distance = best_distance
            already_checked_in = RecognitionRecord.objects.filter(
                person=best_person,
                status=RecognitionRecord.STATUS_SUCCESS,
                created_at__date=today,
            ).exists()
            suffix = "，今日已签到，本次为重复签到。" if already_checked_in else "。"
            record.message = (
                f"第 {idx} 人识别成功：{best_person.name}（工号 {best_person.employee_id}），"
                f"特征距离 {best_distance:.3f}，阈值 {threshold:.2f}{suffix}"
            )
        elif best_person is not None:
            record.status = RecognitionRecord.STATUS_UNKNOWN
            record.distance = best_distance
            record.message = (
                f"第 {idx} 人为未登记人员，与库内最接近的 {best_person.name} 距离 "
                f"{best_distance:.3f}，超过阈值 {threshold:.2f}。"
            )
        else:
            record.status = RecognitionRecord.STATUS_UNKNOWN
            record.message = f"第 {idx} 人未匹配到库内人员（人脸库为空或无可比对特征）。"

        record.save()
        last_record = record

        top, right, bottom, left = location
        results.append(
            {
                "index": idx,
                "status": record.status,
                "status_label": record.get_status_display(),
                "message": record.message,
                "distance": record.distance,
                "already_checked_in": already_checked_in,
                "box": {
                    "x": round(left / img_w, 4),
                    "y": round(top / img_h, 4),
                    "w": round((right - left) / img_w, 4),
                    "h": round((bottom - top) / img_h, 4),
                },
                "person": (
                    {"name": record.person.name, "employee_id": record.person.employee_id}
                    if record.person
                    else None
                ),
            }
        )

    success_count = sum(1 for r in results if r["status"] == RecognitionRecord.STATUS_SUCCESS)
    overall = RecognitionRecord.STATUS_SUCCESS if success_count == len(results) else "partial"
    return JsonResponse(
        {
            "ok": True,
            "status": overall,
            "face_count": len(results),
            "success_count": success_count,
            "message": f"共检测到 {len(results)} 人，识别成功 {success_count} 人。",
            "results": results,
            "snapshot_url": _snapshot_url(last_record),
            "time": _time(last_record),
        }
    )


# ---------------- 统计仪表盘 ----------------


@login_required
def dashboard(request):
    today = timezone.localdate()
    records = RecognitionRecord.objects.select_related("person", "operator")
    today_records = records.filter(created_at__date=today)

    success_total = records.filter(status=RecognitionRecord.STATUS_SUCCESS).count()
    total = records.count()
    success_rate = round(success_total / total * 100, 1) if total else 0.0

    today_checked_in = (
        Person.objects.filter(
            recognitionrecord__status=RecognitionRecord.STATUS_SUCCESS,
            recognitionrecord__created_at__date=today,
        )
        .distinct()
        .count()
    )

    stats = {
        "total": total,
        "today_total": today_records.count(),
        "success_total": success_total,
        "unknown_total": records.filter(status=RecognitionRecord.STATUS_UNKNOWN).count(),
        "no_face_total": records.filter(status=RecognitionRecord.STATUS_NO_FACE).count(),
        "today_checked_in": today_checked_in,
        "person_count": Person.objects.count(),
        "success_rate": success_rate,
    }
    recent = records[:10]
    return render(request, "dashboard.html", {"stats": stats, "recent": recent})


# ---------------- 识别记录 + CSV 导出 ----------------


def _valid_date(value):
    """校验 YYYY-MM-DD 日期；非法或为空时返回空串，避免把错误格式传给 ORM 筛选。"""
    if not value:
        return ""
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return value
    except ValueError:
        return ""


def _filtered_records(request):
    keyword = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    date_from = _valid_date(request.GET.get("date_from", "").strip())
    date_to = _valid_date(request.GET.get("date_to", "").strip())

    qs = RecognitionRecord.objects.select_related("person", "operator").all()
    if keyword:
        qs = qs.filter(
            Q(person__name__icontains=keyword)
            | Q(person__employee_id__icontains=keyword)
            | Q(message__icontains=keyword)
        )
    if status:
        qs = qs.filter(status=status)
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    filters = {"keyword": keyword, "status": status, "date_from": date_from, "date_to": date_to}
    return qs, filters


@login_required
def records_list(request):
    records, filters = _filtered_records(request)
    context = {
        "records": records.order_by("-created_at"),
        "status_choices": RecognitionRecord.STATUS_CHOICES,
        **filters,
    }
    return render(request, "records.html", context)


@login_required
def export_records(request):
    qs, _ = _filtered_records(request)
    qs = qs.order_by("-created_at")

    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = 'attachment; filename="recognition_records.csv"'
    writer = csv.writer(response)
    writer.writerow(["时间", "状态", "姓名", "工号", "特征距离", "说明", "操作账号", "快照路径"])

    for record in qs:
        writer.writerow(
            [
                record.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                record.get_status_display(),
                record.person.name if record.person else "",
                record.person.employee_id if record.person else "",
                f"{record.distance:.3f}" if record.distance is not None else "",
                record.message,
                record.operator.username if record.operator else "",
                record.snapshot.name if record.snapshot else "",
            ]
        )
    return response


# ---------------- 内部工具 ----------------


def _save_snapshot(image):
    """将抓拍图写入 MEDIA_ROOT/snapshots，返回 ImageField 使用的相对路径。"""
    snapshots_dir = settings.MEDIA_ROOT / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    filename = f"snapshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.jpg"
    image.save(snapshots_dir / filename, "JPEG", quality=85)
    return f"snapshots/{filename}"


def _attach_snapshot(record, rel):
    if rel:
        record.snapshot.name = rel


def _snapshot_url(record):
    return record.snapshot.url if record and record.snapshot else ""


def _time(record):
    return record.created_at.strftime("%Y-%m-%d %H:%M:%S") if record else ""


def _single_error(record, fallback):
    return {
        "ok": False,
        "status": record.status,
        "status_label": record.get_status_display(),
        "message": record.message or fallback,
        "results": [],
        "snapshot_url": _snapshot_url(record),
        "time": _time(record),
    }
