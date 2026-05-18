# KK Seedance API Python 示例

视频 API 调用文档：[VIDEO_API_DOC.md](./VIDEO_API_DOC.md)

本目录提供一个 Python 示例脚本，用来测试文档中的所有接口：

文档地址：<https://ai.kkidc.com/kk-api.html>

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `kk_seedance_api_demo.py` | 覆盖文档中所有 `POST /v1/video/generations` 场景和 `GET /v1/video/generations/{task_id}` 查询接口 |
| `refer.mp4` | 当前目录已有参考素材，示例脚本暂未上传本地文件，使用文档中的公网素材 URL |
| `refer.png` | 当前目录已有参考素材，示例脚本暂未上传本地文件，使用文档中的公网素材 URL |

## 安全说明

脚本不会把 API Key 写入代码。请在运行真实请求前设置环境变量：

```powershell
$env:KK_API_KEY="你的 sk-... 密钥"
$env:KK_ASSET_TOKEN="你的素材库 Token"
```

GUI 选择本地图片、视频或音频时，会先上传到火山引擎 TOS，并把本地路径替换为
7 天有效的 GET 预签名 URL。界面中可填写 Bucket、AccessKeyID 和 SecretAccessKey；
Endpoint 与 Region 使用默认值 `tos-cn-beijing.volces.com` / `cn-beijing`。
独立上传脚本仍支持用环境变量覆盖完整 TOS 配置：

```powershell
$env:TOS_BUCKET="fjzs001"
$env:TOS_ACCESS_KEY="你的 AccessKeyID"
$env:TOS_SECRET_KEY="你的 SecretAccessKey"
$env:TOS_ENDPOINT="tos-cn-beijing.volces.com"
$env:TOS_REGION="cn-beijing"
```

真实执行时，所有图片 URL 仍会先通过素材库 `POST /api/assets/upload`
处理，再通过 `GET /api/assets/{id}` 等待素材处理完成。生成请求中会使用
`asset://{素材ID}`，同时在控制台打印素材库返回的 `URL` 方便排查。

如果只是查看请求体，不需要设置密钥。

## 先 dry-run 查看所有请求

默认不会发送任何 HTTP 请求，只打印文档中所有接口的请求示例：

```powershell
python .\kk_seedance_api_demo.py
```

## 启动 PySide6 桌面工具

先安装依赖：

```powershell
pip install -r .\requirements.txt
```

启动 GUI：

```powershell
python .\ui.py
```

桌面工具支持加载 5 个案例、表单配置参数、预览 payload、
TOS 本地文件上传、素材库图片预处理、并发提交、运行中任务查询、自动轮询和视频预览。
提交前会把本地文件上传到 TOS；图片 URL 会继续上传素材库，并用
`asset://{素材ID}` 替换到生成请求中。

独立测试 TOS 上传：

```powershell
python .\upload_image.py --file .\refer.png
python .\upload_refer_wav_to_tos.py
```

GUI 的设置区提供 `提交并发数` 和 `批量提交次数`：

| 设置 | 说明 |
| --- | --- |
| `提交并发数` | 同时运行的提交 worker 数量 |
| `批量提交次数` | 点击 `提交任务` 时把当前表单参数提交多少次 |

每个任务提交成功后会自动进入任务列表，可继续手动查询或启动自动轮询。
任务成功并返回视频 URL 后，右侧预览区会自动加载视频；如果本机 Qt 播放器不可用，
也可以复制 URL 或用浏览器打开。

## 真实测试所有创建接口

这些请求会真实创建视频任务，可能产生费用，所以脚本要求同时传入 `--execute` 和 `--allow-paid-generation`：

```powershell
python .\kk_seedance_api_demo.py --execute --allow-paid-generation
```

## 只测试某一个创建场景

可用场景如下：

| 场景 | 说明 |
| --- | --- |
| `multimodal` | 多模态参考生视频 |
| `edit` | 多模态编辑视频 |
| `extend` | 多模态延长视频 |
| `first_frame` | 首帧图生视频 |
| `first_last_frame` | 首尾帧图生视频 |
| `query` | 只查询任务 |

示例：

```powershell
python .\kk_seedance_api_demo.py --execute --allow-paid-generation --case first_frame
```

## 查询任务

已知任务 ID 时可直接查询：

```powershell
python .\kk_seedance_api_demo.py --execute --case query --task-id "你的任务ID"
```

也可以轮询：

```powershell
python .\kk_seedance_api_demo.py --execute --case query --task-id "你的任务ID" --poll
```

## 常用参数

| 参数 | 说明 |
| --- | --- |
| `--base-url` | API 域名，默认 `https://ai-api.kkidc.com` |
| `--asset-base-url` | 素材库 API 域名，默认 `https://ai.kkidc.com` |
| `--execute` | 真实发送 HTTP 请求 |
| `--allow-paid-generation` | 允许创建视频任务 |
| `--asset-token` | 素材库 Token，也可通过环境变量 `KK_ASSET_TOKEN` 设置 |
| `--case` | 指定要运行的场景，可重复传入 |
| `--task-id` | 指定要查询的任务 ID，可重复传入 |
| `--poll` | 查询任务时启用轮询 |
| `--poll-interval` | 轮询间隔秒数，默认 10 |
| `--poll-attempts` | 最大轮询次数，默认 30 |
