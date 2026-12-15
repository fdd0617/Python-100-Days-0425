# Python 100 天在线练习系统

## 本地运行

要求 Python 3.11+、Docker Desktop / Docker Engine。首次运行需安装 Python 依赖并下载 python:3.13-slim 判题镜像。

    python3 -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt
    docker pull python:3.13-slim
    python manage.py migrate
    python manage.py import_curriculum --source .
    python manage.py seed_exercises
    python manage.py createsuperuser

在两个终端分别启动 Web 和 runner：

    python manage.py runserver 127.0.0.1:8080
    python manage.py run_worker

打开 http://127.0.0.1:8080/。管理后台在 /admin/。已有课程以文章和示例草稿入库；Day02–20 提供经过测试的填空题，Day21 之后的 Python 示例可以通过 `seed_exercises` 自动生成完整代码语法练习。题目页面会显示输入说明、输出说明和公开示例；输出按精确文本比较时，大小写、标点、空格和换行都必须符合要求。编辑题目时使用 {{blank_key}} 标记空位，在空位 inline 中创建同名字段，并填写输入说明、输出说明和公开示例；配置隐藏测试后从题目列表选择“验证配置并发布新版本”。可以通过“预览与试运行”检查草稿；预览提交不会影响学习者进度。

## Oracle + 宝塔部署

本项目不要求在开发电脑运行服务。把代码提交到 Git 仓库，在 Oracle 云服务器上由宝塔管理 Nginx、SSL 和 Docker Compose。建议使用 Ubuntu 22.04/24.04，开放公网 80/443，只允许自己的固定 IP 访问 SSH 22。

### 1. 宝塔准备

在宝塔中安装：Nginx、Docker、Docker Compose。创建网站 `your-domain.com`，先把 DNS 的 A/AAAA 记录指向 Oracle 实例。创建站点后申请 Let's Encrypt 证书，并打开 HTTPS。

在宝塔网站“反向代理”中指向 `http://127.0.0.1:8080`，代理配置至少包含：

    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 120s;

### 2. Oracle 服务器部署目录

在宝塔终端执行以下命令。`/www/wwwroot/python-study-platform` 是代码目录，`/www/wwwroot/python-study-data` 只保存 SQLite 和运行数据。

    cd /www/wwwroot
    git clone https://github.com/fdd0617/Python-100-Days-0425.git python-study-platform
    cd /www/wwwroot/python-study-platform
    cp .env.platform.example .env
    mkdir -p /www/wwwroot/python-study-data
    chown -R 10001:10001 /www/wwwroot/python-study-data
    chmod 750 /www/wwwroot/python-study-data

编辑 `.env`：

    DJANGO_SECRET_KEY=使用密码生成器生成的长随机字符串
    DJANGO_ALLOWED_HOSTS=your-domain.com
    DJANGO_CSRF_TRUSTED_ORIGINS=https://your-domain.com
    DJANGO_SECURE_COOKIES=1
    DJANGO_SSL_REDIRECT=1
    DJANGO_TRUST_PROXY=1
    ALLOW_REGISTRATION=1
    PLATFORM_DATA_DIR=/www/wwwroot/python-study-data

`DJANGO_SECRET_KEY` 不要提交到 Git，也不要放进前端。确认站点域名和证书已经就绪后再启用 HTTPS 跳转。

### 3. 首次启动

    cd /www/wwwroot/python-study-platform
    docker compose config
    docker pull python:3.13-slim
    docker compose build
    docker compose up -d
    docker compose ps
    docker compose logs --tail=100 web runner

等待 `web` 显示 `healthy`，然后初始化课程和管理员：

    docker compose exec web python manage.py import_curriculum --source /app
    docker compose exec web python manage.py seed_exercises
    docker compose exec web python manage.py createsuperuser

浏览器访问 `https://your-domain.com/` 和 `/admin/` 检查课程阅读、注册、题目提交及后台发布。公开注册确认可用后，建议改为 `ALLOW_REGISTRATION=0`，再执行：

    docker compose up -d --force-recreate web runner

### 4. 日常更新

    cd /www/wwwroot/python-study-platform
    docker compose stop web runner
    cp /www/wwwroot/python-study-data/study_platform.sqlite3 /www/wwwroot/python-study-data/pre-update.sqlite3
    git pull --ff-only
    docker compose build
    docker compose up -d
    docker compose exec web python manage.py migrate --noinput
    docker compose exec web python manage.py import_curriculum --source /app

课程正文存储在数据库中，因此新增或修改 Markdown 后，还需要执行上面的课程同步命令，页面才会显示新内容。导入可重复执行。

如果更新失败，先查看 `docker compose logs --tail=200 web runner`，再回退 Git 提交并重新 build。不要执行 `docker system prune -a`，避免误删判题镜像。

### 5. 备份与磁盘

每天备份数据目录到 Oracle 之外的对象存储或另一台机器；至少保留 7 个日备份和 4 个周备份。SQLite 文件备份前停止 web 和 worker，避免正在写入：

    cd /www/wwwroot/python-study-platform
    docker compose stop web runner
    mkdir -p /www/wwwroot/backups
    tar -czf /www/wwwroot/backups/python-study-$(date +%F).tar.gz -C /www/wwwroot python-study-data
    docker compose start web runner

定期检查：

    df -h
    docker system df
    du -sh /www/wwwroot/python-study-data

应用和判题容器已经配置日志上限；判题临时容器使用 `--log-driver none`，防止每次运行把输出留在 Docker 日志目录。

**运行隔离说明：** worker 拥有 Docker socket 权限，该权限相当于主机管理员权限。将 worker 部署在专用主机或虚拟机上，不要与保存敏感数据的业务主机共用 Docker daemon；不要把 Docker socket、网络、宿主目录或额外 capability 挂进学生运行容器。示例运行容器使用非 root 用户、无网络、只读 rootfs、进程/CPU/内存/输出限制和超时清理。

## 内容导入规则

import_curriculum 仅导入已知课程目录中的 Markdown；命令可重复运行。正文按 Markdown 渲染并清理危险 HTML，文章内相对 Markdown 链接和图片重写为站内路径。`seed_exercises` 会保留 Day21 之后依赖数据库、网络、浏览器或大型数据科学包的示例为草稿，同时为每篇包含标准 Python 代码块的后续课程发布一个“完整代码 · 语法检查”模块。该模块支持全屏编辑、提交和语法反馈，但不伪造输入输出结果；管理员可以在后台把它改造成带空位和隐藏测试的正式题目。源代码更新时仅标记草稿待复核。

所有已识别的 100 天文章均可阅读；依赖数据库、网络、浏览器或大型数据科学包的代码保持草稿，直到相应 runtime image 和测试已配置。首版发布的题目只使用容器内预装依赖，不提供运行时 pip install，以限制网络和任意依赖风险。

“后端开发专题”已包含 [FastAPI 学习路线](后端开发专题/00.后端开发学习地图.md)：第 09–16 节覆盖路由、Pydantic 2、依赖注入、SQLAlchemy 2、认证授权、异步、接口测试与 Oracle/宝塔部署。这些课程随 `import_curriculum` 导入同一分组；HTTP 示例仍作为草稿保留，不会自动发布为标准库判题练习。运行示例需按课程说明，在服务器的独立练习项目安装对应依赖。

## 判题接口

登录后提交：

    POST /exercises/<id>/run
    Content-Type: application/json

    {"answers":{"blank_1":"range(1, 101)"}}

页面表单也可直接通过 HTMX 提交。初始结果为 202 和 queued / running；可读取 GET /submissions/<id>/ 轮询，JSON 响应只显示状态、通过数及安全摘要，不包含隐藏用例和预期值。每个账号同时最多 3 个待运行/运行中任务。

测试类型：语法检查、脚本标准输入输出精确比较、函数调用返回 JSON 值，以及管理员维护的可信断言脚本。题目发布时冻结代码模板、空位、运行环境和测试的版本快照，旧提交始终引用原版本。

## 验证

    python manage.py check
    python manage.py test learning
    RUN_DOCKER_TESTS=1 python manage.py test learning.tests.DockerIntegrationTests

最后一组会启动临时 Docker 容器；它验证标准输入输出、函数题、可信断言、死循环超时、输出上限、容器清理和基础练习参考答案。python manage.py check --deploy 用于上线前查看 Django 部署配置。
