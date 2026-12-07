# 人脸识别签到系统（Django 单进程）

一个基于 Django 单进程的人脸识别签到 / 考勤演示系统。系统遵循一条固定识别主线：

```
登录 → 人脸识别页 → 打开摄像头 → 抓拍 → 后台比对 → 显示结果 → 写入记录
```

后端使用 `face_recognition`（底层 dlib ResNet）提取人脸 128 维特征向量，与人脸库中已登记人员的特征做欧氏距离比对；一张抓拍照片支持检测并识别**多个人脸**，每个人分别写入一条识别记录，结果在页面上按“第 N 人”展示，并在抓拍预览图上框出人脸与姓名/工号。

本文档说明项目的技术栈、分层架构、目录职责、数据库表设计、比对算法、路由与接口契约、配置项、运行方式与常见问题，便于课程答辩与后续二次开发。

---

## 一、技术栈

| 分类 | 技术 / 组件 | 用途 |
|------|-------------|------|
| Web 框架 | Django 4.2（兼容 5.x） | 路由、视图、ORM、认证、后台管理、模板渲染 |
| 数据库 | SQLite（`db.sqlite3`） | 零配置本地文件库，保存人脸库与识别记录；可平滑切换 PostgreSQL/MySQL |
| 人脸识别 | face-recognition 1.3.0 + dlib 19.24.6 | 人脸检测（HOG）、128 维特征编码、特征比对 |
| 图像处理 | Pillow、NumPy | 抓拍图解码 / 保存、特征向量数值计算 |
| 前端 | 原生 HTML / CSS / JavaScript | 摄像头调用（`getUserMedia`）、Canvas 抓拍、结果渲染与人脸框叠加，无前端框架依赖 |
| 数据导出 | Python 标准库 `csv` | 识别记录导出 CSV（带 UTF-8 BOM，Excel 直接打开中文不乱码） |

> 说明：本系统不使用机器学习训练流程，人脸特征由 dlib 预训练 ResNet 模型直接提取；应用层只负责特征入库、距离比对与业务记录。

## 二、分层架构与工作流程

系统按 Django 标准分层组织，请求自上而下流经四层：

```
浏览器（摄像头 / Canvas / 结果页）
        │  抓拍图片 base64、表单提交、筛选查询
        ▼
recognition.views（视图层）
        │  鉴权、参数解析、结果组装、记录落库
        ▼
recognition.face_service（人脸服务层）
        │  特征提取、向量编码、欧氏距离比对、依赖可用性探测
        ▼
Django ORM → Person / RecognitionRecord → SQLite
```

一次签到识别的完整时序：

1. 用户登录，Django 会话保存认证状态；未登录访问受保护页面会重定向到登录页。
2. 进入人脸识别页，前端调用 `navigator.mediaDevices.getUserMedia` 打开摄像头，视频流显示在页面 `<video>` 元素。
3. 点击“抓拍并后台比对”，前端把当前视频帧绘制到离屏 `<canvas>`，导出 JPEG base64，通过 `POST /recognize/api/` 发送到后端。
4. 后端解码图片、保存抓拍快照到 `media/snapshots/`，调用服务层检测所有人脸并逐一提特征。
5. 每张人脸特征与人脸库逐一比对，得到最近距离与匹配结论；同一人当天已成功签到时标注“重复签到”。
6. 每张人脸写一条 `RecognitionRecord`，后端返回结果数组（含人脸框归一化坐标）。
7. 前端按结果逐人渲染状态、姓名/工号、距离与说明，并在预览图上叠加人脸框；记录可在“识别记录”页查询、筛选与导出。

## 三、目录结构与职责

```
face_recognition/
├── manage.py                     # Django 命令行入口（迁移、启动、自定义命令）
├── requirements.txt               # Python 依赖清单（纯 ASCII，避免 Windows GBK 解码问题）
├── README.md                      # 项目自述文档（本文件）
├── config/                        # Django 项目配置包
│   ├── settings.py                # 应用注册、数据库、媒体目录、登录重定向、比对阈值等
│   ├── urls.py                    # 总路由；DEBUG 下提供 media 静态文件访问
│   ├── wsgi.py / asgi.py          # WSGI / ASGI 部署入口
│   └── __init__.py
├── recognition/                   # 业务应用
│   ├── models.py                  # Person（人脸库）、RecognitionRecord（识别记录）
│   ├── face_service.py             # 人脸服务：后端探测、检测编码、编码入库、距离比对、图片解码
│   ├── views.py                   # 登录、录入、删除、抓拍比对、统计仪表盘、记录列表、CSV 导出
│   ├── forms.py                   # 人员录入表单（姓名、工号、照片校验）
│   ├── admin.py                    # Django 后台注册两模型，便于直接查看数据
│   ├── urls.py                     # 应用路由与命名空间 recognition
│   ├── apps.py                    # 应用配置
│   ├── management/commands/seedadmin.py  # 创建默认管理员 admin / admin123
│   ├── migrations/0001_initial.py  # 初始数据库迁移
│   └── templates/                 # base / login / person_form / people / recognize / dashboard / records
└── media/                          # 运行时生成：faces/ 入库照片、snapshots/ 抓拍快照
```

`face_service.py` 对外提供的主要函数：

- `available()`：后端 `face_recognition` 是否可用（导入并校验具备 `face_locations`、`face_encodings` 方法）。
- `import_error()`：依赖不可用时的原始错误信息，用于页面友好提示。
- `encode_person(image)`：从单人照片提取唯一特征，返回 `(encoding_list, error)`；无人脸或多张人脸时返回明确错误。
- `detect_encodings(image)`：检测画面中所有人脸，返回 `[(encoding, bbox), ...]`。
- `compare(query_encoding, persons, threshold)`：与库内人员逐一欧氏距离比对，返回最近人员与其距离。
- `decode_data_url(data_url)`：解析前端 Canvas 输出的 base64 图片为 PIL 图像。

## 四、数据库表设计

### 4.1 Person（人脸库人员）

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | BigAutoField | 主键 |
| `name` | CharField(50) | 姓名 |
| `employee_id` | CharField(50)，唯一 | 工号，业务唯一标识 |
| `encoding` | TextField | 128 维特征向量的 JSON 字符串；无特征时为空 |
| `photo` | ImageField，可选 | 入库正面照片，存放于 `media/faces/` |
| `created_at` | DateTimeField | 录入时间（自动） |
| `updated_at` | DateTimeField | 更新时间（自动） |
| `encoding_dim` | 属性 | 解析 `encoding` 得到的向量维度，用于页面展示 |

### 4.2 RecognitionRecord（识别记录）

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | BigAutoField | 主键 |
| `person` | FK → Person，可空，`SET_NULL` | 匹配到的库内人员；删除人员后记录保留、人员置空 |
| `operator` | FK → User，可空，`SET_NULL` | 触发本次识别的登录账号 |
| `status` | CharField | 结果状态：`success` / `unknown` / `no_face` / `error` |
| `distance` | FloatField，可空 | 与最近库内特征的欧氏距离 |
| `message` | TextField | 结果说明（含第 N 人、距离、阈值、重复签到等） |
| `snapshot` | ImageField，可选 | 本次抓拍快照，存放于 `media/snapshots/` |
| `created_at` | DateTimeField | 识别时间（自动），列表与统计按此排序 |

关系说明：一个 Person 对应多条历史 RecognitionRecord；人员被删除时，其历史记录通过外键 `SET_NULL` 保留，不被级联删除，便于考勤追溯。

## 五、人脸比对规则与策略

- **特征提取**：`face_recognition.face_encodings` 输出 128 维浮点向量，序列化为 JSON 存入 `Person.encoding`。
- **相似度度量**：抓拍特征与每个库内特征计算欧氏距离（L2 范数），取距离最小者作为候选。
- **判定阈值**：`config/settings.py` 中 `FACE_MATCH_THRESHOLD = 0.55`。距离 ≤ 阈值判定为同一人（`success`）；大于阈值判定为未登记人员（`unknown`）；人脸库为空或无可用特征同样记为 `unknown`。阈值可调：调大更宽松、调小更严格。
- **多人识别**：检测到多张人脸时不拒绝，而是逐脸编码、分别比对、分别落库；后端结果数组按“第 N 人”顺序返回，附归一化人脸框坐标。
- **重复签到**：识别成功时，若该人员当天已存在一条 `success` 记录，本次结果标注“今日已签到，本次为重复签到”，记录仍保留以留痕。
- **依赖降级**：若 `face_recognition` / `dlib` 未安装，或导入的同名模块缺少必要方法，服务层判定为不可用；抓拍接口返回 JSON 错误提示（HTTP 503），不会抛出未捕获异常导致 500 白页。
- **结果状态枚举**：`success`（识别成功）、`unknown`（未登记或库内无匹配）、`no_face`（未检测到人脸）、`error`（依赖或系统错误）。

## 六、路由与页面清单

| 路由 | 视图 | 方法 | 鉴权 | 说明 |
|------|------|------|------|------|
| `/login/` | `login_view` | GET / POST | 否 | 账号密码登录 |
| `/logout/` | `logout_view` | POST | 是 | 退出登录 |
| `/people/` | `people_list` | GET | 是 | 人脸库列表 |
| `/people/add/` | `person_add` | GET / POST | 是 | 录入新人、提取特征入库 |
| `/people/<pk>/delete/` | `person_delete` | POST | 是 | 删除人员（历史记录保留） |
| `/recognize/` | `recognize_page` | GET | 是 | 摄像头抓拍与人脸识别页 |
| `/recognize/api/` | `recognize_api` | POST | 是 | 抓拍比对接口，返回 JSON 并落库 |
| `/dashboard/` | `dashboard` | GET | 是 | 统计仪表盘 |
| `/records/` | `records_list` | GET | 是 | 识别记录列表（关键字 / 状态 / 日期筛选） |
| `/records/export/csv/` | `export_records` | GET | 是 | 按当前筛选条件导出 CSV |
| `/admin/` | Django 后台 | — | 是 | 直接查看与维护人脸库、记录数据 |

## 七、比对接口契约（`POST /recognize/api/`）

**请求体**（JSON）

| 字段 | 类型 | 说明 |
|------|------|------|
| `image` | string | Canvas 导出的 `data:image/jpeg;base64,...` 抓拍图 |

**响应体**（JSON）

| 字段 | 类型 | 说明 |
|------|------|------|
| `ok` | bool | 是否为可接受的比对结果（`error` 时为 false） |
| `status` | string | 汇总状态：`success` / `partial` / `no_face` / `error` |
| `face_count` | int | 检测到的人脸数 |
| `success_count` | int | 其中识别成功的人数 |
| `message` | string | 汇总说明，如“共检测到 2 人，识别成功 1 人” |
| `results` | array | 逐人结果，结构见下表；无人脸时为空数组 |
| `snapshot_url` | string | 抓拍快照访问路径 |
| `time` | string | 本次识别时间（`YYYY-mm-dd HH:MM:SS`） |

**`results[]` 元素**

| 字段 | 类型 | 说明 |
|------|------|------|
| `index` | int | 画面中第几张人脸（从 1 开始） |
| `status` | string | 单人结果状态 |
| `status_label` | string | 状态中文展示名 |
| `message` | string | 单人结果说明 |
| `distance` | float / null | 最近特征距离 |
| `already_checked_in` | bool | 当天是否已成功签到过 |
| `box` | object / null | 归一化人脸框：`x, y, w, h`（0–1，相对抓拍图宽高） |
| `person` | object / null | `{name, employee_id}`；未匹配为 null |

**HTTP 状态码**：`200` 正常比对；`400` 请求格式错误或未收到图片；`500` 抓拍图解析失败；`503` 人脸识别依赖不可用。

## 八、关键配置项（`config/settings.py`）

| 配置 | 默认值 | 说明 |
|------|--------|------|
| `FACE_MATCH_THRESHOLD` | `0.55` | 人脸匹配距离阈值 |
| `MEDIA_ROOT` | `BASE_DIR/media` | 入库照片与抓拍快照本地目录 |
| `MEDIA_URL` | `media/` | 媒体文件访问前缀（DEBUG 下由总路由托管） |
| `LOGIN_URL` | `/login/` | 未登录跳转地址 |
| `LOGIN_REDIRECT_URL` | `/recognize/` | 登录成功后跳转 |
| `LOGOUT_REDIRECT_URL` | `/login/` | 退出后跳转 |
| `DEBUG` | `True` | 开发模式；生产环境必须关闭，可用环境变量 `DJANGO_DEBUG` 覆盖 |
| `SECRET_KEY` | 内置开发密钥 | 生产环境须用环境变量 `DJANGO_SECRET_KEY` 覆盖 |
| `ALLOWED_HOSTS` | `*` | 生产环境用环境变量 `DJANGO_ALLOWED_HOSTS` 指定域名（逗号分隔） |
| `DATABASES` | SQLite | 可切换 PostgreSQL / MySQL |

## 九、环境要求与安装

- 推荐在隔离环境（虚拟环境或 conda 环境）中安装依赖。
- `dlib` 在 Windows 上通常没有 pip 预编译 wheel，建议从 conda-forge 安装预编译包；macOS / Linux 若具备 CMake 与编译工具链，可直接 `pip install`。

**Windows（conda 环境，推荐）**

```bash
cd face_recognition
conda install -y -c conda-forge dlib
pip install -r requirements.txt
```

**macOS / Linux，或已具备编译工具链**

```bash
cd face_recognition
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

> 若只需先跑通页面流程、暂不安装 `face_recognition`，可只安装 `Django`、`Pillow`、`numpy`；此时抓拍接口会返回“人脸识别依赖不可用”的友好提示，而不会后台崩溃。

## 十、初始化与运行

```bash
# 1. 生成并执行数据库迁移（SQLite，零配置）
python manage.py makemigrations recognition
python manage.py migrate

# 2. 创建默认管理员（admin / admin123，已存在则跳过）
python manage.py seedadmin

# 3. 启动开发服务器
python manage.py runserver 127.0.0.1:8000
```

浏览器访问 `http://127.0.0.1:8000/`，使用 `admin / admin123` 登录。建议使用 Chrome / Edge，并通过 `127.0.0.1` 或 `localhost` 访问（摄像头 API 要求安全上下文）。

使用顺序：

1. 登录；
2. 进入「人脸库 → 录入新人」，上传本人正面单人照片，提取特征入库；
3. 回到「人脸识别」，授权摄像头后点击「抓拍并后台比对」；画面中可同时出现多人，系统逐人识别；
4. 在页面查看逐人结果与人脸框，到「统计仪表盘」查看汇总，到「识别记录」查询、筛选或导出历史记录。

## 十一、自检与常见问题

**自检命令**

```bash
python manage.py check          # 检查配置与模型一致性
python manage.py makemigrations --check --dry-run   # 确认模型与迁移无漂移
python manage.py migrate        # 应用数据库迁移
```

**常见问题**

- **摄像头打不开 / 权限报错**：摄像头 API 要求安全上下文，请通过 `http://127.0.0.1:8000` 或 `localhost` 访问（不要用局域网 IP），并在浏览器中允许摄像头权限。
- **`pip install face-recognition` 卡在 dlib 编译**：Windows 下请先用 `conda install -y -c conda-forge dlib` 安装预编译包，再 `pip install -r requirements.txt`；若 conda 求解内存不足，关闭占内存程序释放内存后重试。
- **录入提示“未检测到人脸 / 多张人脸”**：换正面、光线均匀、无口罩眼镜遮挡、画面中只有本人的照片。
- **比对总是“未登记人员”**：适当放宽阈值（调大 `FACE_MATCH_THRESHOLD`，如 0.6），或为同一人补充光线、角度更接近的入库照片。
- **抓拍返回“依赖不可用”**：确认 dlib 与 face-recognition 已在当前运行解释器中安装，并重启开发服务器使新依赖加载生效。

## 十二、生产部署注意事项

当前配置面向课程演示：`DEBUG=True`、使用 SQLite、内置开发密钥。若部署到生产环境，应：关闭 `DEBUG`、通过环境变量注入 `SECRET_KEY`、切换 PostgreSQL / MySQL、使用 WSGI / ASGI 服务器（如 Gunicorn + Nginx）、通过 Web 服务器托管 `media` 静态文件，并为摄像头 HTTPS 安全上下文做相应配置。

## 十三、可扩展方向

- 识别记录详情大图页与按人员的考勤月报 / 周报导出；
- 录入支持同一人多张照片并取特征平均，提升鲁棒性；
- 视频流实时人脸检测与跟踪，而非仅抓拍后出结果；
- 签到时段、排班与迟到 / 早退判定；
- 统计图表（签到趋势、成功率趋势）与更多后台筛选维度。
