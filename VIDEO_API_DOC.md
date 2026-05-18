# 当前项目视频 API 调用文档

> 本文档基于当前仓库实现整理，覆盖 `kk_seedance_api_demo.py`、`asset_first_last_frame_demo.py` 已支持的调用方式、素材库预处理逻辑和各模式参数约束。

## 1. 接口总览

| 类型 | 默认域名 | 方法 | 路径 | 说明 |
|---|---|---|---|---|
| 视频生成 | `https://ai-api.kkidc.com` | `POST` | `/v1/video/generations` | 创建视频生成任务 |
| 任务查询 | `https://ai-api.kkidc.com` | `GET` | `/v1/video/generations/{task_id}` | 查询任务状态、进度和结果 |
| 素材上传 | `https://ai.kkidc.com` | `POST` | `/api/assets/upload` | 将图片 URL 上传到素材库 |
| 素材详情 | `https://ai.kkidc.com` | `GET` | `/api/assets/{asset_id}` | 轮询素材处理状态，拿到可用素材 URL |

## 2. 鉴权与环境变量

| 项目 | 环境变量 | 说明 |
|---|---|---|
| 视频 API Key | `KK_API_KEY` | 用于调用视频生成和任务查询接口 |
| 素材库 Token | `KK_ASSET_TOKEN` | 用于调用素材库上传和素材详情接口 |

| 接口类型 | `Authorization` 请求头格式 | 说明 |
|---|---|---|
| 视频生成 / 任务查询 | `Bearer <KK_API_KEY>` | 项目内通过 `request_json(..., auth_prefix="Bearer")` 发送 |
| 素材库相关接口 | `<KK_ASSET_TOKEN>` | 项目内通过 `request_asset_json(..., auth_prefix=None)` 发送，不加 `Bearer` 前缀 |

## 3. 通用请求结构

### 3.1 顶层结构

```json
{
  "model": "seed-2",
  "prompt": "描述你要生成的视频内容",
  "image": "https://example.com/first-frame.png",
  "metadata": {
    "first_frame_image": "https://example.com/first.jpg",
    "last_frame_image": "https://example.com/last.jpg",
    "reference_images": [
      "https://example.com/ref-1.jpg"
    ],
    "reference_videos": [
      "https://example.com/ref-1.mp4"
    ],
    "reference_audios": [
      "https://example.com/ref-1.mp3"
    ],
    "generate_audio": true,
    "ratio": "16:9",
    "duration": 5,
    "resolution": "720p",
    "watermark": false
  }
}
```

### 3.2 当前项目通用字段

| 字段 | 层级 | 类型 | 当前项目支持情况 | 说明 |
|---|---|---|---|---|
| `model` | 顶层 | `string` | 支持 | GUI 当前提供 `seed-2`、`seed-2-vision` |
| `prompt` | 顶层 | `string` | 支持 | 视频生成提示词 |
| `image` | 顶层 | `string` | 仅 `first_frame` 模式使用 | 首帧图生视频入口 |
| `metadata.first_frame_image` | `metadata` | `string` | 支持 | 首尾帧模式的首帧图 |
| `metadata.last_frame_image` | `metadata` | `string` | 支持 | 首尾帧模式的尾帧图 |
| `metadata.reference_images` | `metadata` | `string[]` | 支持 | 多模态图片参考 |
| `metadata.reference_videos` | `metadata` | `string[]` | 支持 | 多模态视频参考 |
| `metadata.reference_audios` | `metadata` | `string[]` | 支持 | 多模态音频参考 |
| `metadata.generate_audio` | `metadata` | `boolean` | 支持 | 是否生成音频 |
| `metadata.ratio` | `metadata` | `string` | 支持 | 画幅，见下表 |
| `metadata.duration` | `metadata` | `int` | 支持 | 视频时长，示例里常见为 `5`、`9`、`11` |
| `metadata.resolution` | `metadata` | `string` | 支持 | GUI 当前提供 `480p`、`720p` |
| `metadata.watermark` | `metadata` | `boolean` | 支持 | 是否添加水印 |

### 3.3 当前项目内置可选值

| 字段 | 可选值 |
|---|---|
| `model` | `seed-2`、`seed-2-vision` |
| `metadata.ratio` | `16:9`、`4:3`、`1:1`、`3:4`、`9:16`、`21:9`、`adaptive` |
| `metadata.resolution` | `480p`、`720p` |

## 4. 各模式可用参数

| 模式 key | 说明 | 推荐模型 | 允许的输入字段 |
|---|---|---|---|
| `multimodal` | 多模态参考生视频 | `seed-2-vision` | 参考图、参考视频、参考音频 |
| `edit` | 多模态编辑视频 | `seed-2-vision` | 参考图、参考视频、参考音频 |
| `extend` | 多模态延长视频 | `seed-2-vision` | 参考图、参考视频、参考音频 |
| `first_frame` | 首帧图生视频 | `seed-2` | 顶层 `image` |
| `first_last_frame` | 首尾帧图生视频 | `seed-2` | 首帧图、尾帧图 |

| 简写 | 实际字段 |
|---|---|
| 参考图 | `metadata.reference_images` |
| 参考视频 | `metadata.reference_videos` |
| 参考音频 | `metadata.reference_audios` |
| 首帧图 | `metadata.first_frame_image` |
| 尾帧图 | `metadata.last_frame_image` |

### 4.1 `multimodal`

| 参数 | 必填建议 | 说明 |
|---|---|---|
| `model` | 是 | 建议 `seed-2-vision` |
| `prompt` | 是 | 描述多模态参考如何参与生成 |
| `metadata.reference_images` | 按需 | 图片参考，当前项目会自动走素材库预处理 |
| `metadata.reference_videos` | 按需 | 视频参考，不会自动走素材库 |
| `metadata.reference_audios` | 按需 | 音频参考，不会自动走素材库 |
| `metadata.generate_audio` | 否 | 是否生成音频 |
| `metadata.ratio` | 否 | 建议明确指定 |
| `metadata.duration` | 否 | 建议明确指定 |
| `metadata.resolution` | 否 | 如需分辨率可显式设置 |
| `metadata.watermark` | 否 | 是否水印 |

示例：

```json
{
  "model": "seed-2-vision",
  "prompt": "参考图片、视频、音频生成一个新的广告视频",
  "metadata": {
    "reference_images": [
      "https://example.com/ref-1.jpg",
      "https://example.com/ref-2.jpg"
    ],
    "reference_videos": [
      "https://example.com/ref-1.mp4"
    ],
    "reference_audios": [
      "https://example.com/ref-1.mp3"
    ],
    "generate_audio": true,
    "ratio": "16:9",
    "duration": 11,
    "watermark": false
  }
}
```

### 4.2 `edit`

| 参数 | 必填建议 | 说明 |
|---|---|---|
| `model` | 是 | 建议 `seed-2-vision` |
| `prompt` | 是 | 说明要替换什么、保持什么不变 |
| `metadata.reference_images` | 按需 | 提供替换目标或风格参考图 |
| `metadata.reference_videos` | 建议有 | 作为被编辑的视频输入 |
| `metadata.reference_audios` | 按需 | 若需要参考音频可传 |
| 其他通用 `metadata` 字段 | 否 | 同上 |

示例：

```json
{
  "model": "seed-2-vision",
  "prompt": "将视频1礼盒中的香水替换成图片1中的面霜，运镜不变",
  "metadata": {
    "reference_images": [
      "https://example.com/cream.jpg"
    ],
    "reference_videos": [
      "https://example.com/source.mp4"
    ],
    "generate_audio": true,
    "ratio": "16:9",
    "duration": 5,
    "watermark": false
  }
}
```

### 4.3 `extend`

| 参数 | 必填建议 | 说明 |
|---|---|---|
| `model` | 是 | 建议 `seed-2-vision` |
| `prompt` | 是 | 说明如何衔接和延长参考片段 |
| `metadata.reference_videos` | 建议有 | 当前示例主要依赖多段视频拼接延长 |
| `metadata.reference_images` | 按需 | 如需提供画面参考可补充 |
| `metadata.reference_audios` | 按需 | 如需声音参考可补充 |
| 其他通用 `metadata` 字段 | 否 | 同上 |

示例：

```json
{
  "model": "seed-2-vision",
  "prompt": "视频1中的拱形窗户打开，进入美术馆室内，接视频2，之后镜头进入画内，接视频3",
  "metadata": {
    "reference_videos": [
      "https://example.com/part-1.mp4",
      "https://example.com/part-2.mp4",
      "https://example.com/part-3.mp4"
    ],
    "generate_audio": true,
    "ratio": "16:9",
    "duration": 9,
    "watermark": false
  }
}
```

### 4.4 `first_frame`

| 参数 | 必填建议 | 说明 |
|---|---|---|
| `model` | 是 | 建议 `seed-2` |
| `prompt` | 是 | 描述首帧之后的视频运动与内容 |
| `image` | 是 | 顶层首帧图，当前项目会自动走素材库预处理 |
| `metadata.generate_audio` | 否 | 是否生成音频 |
| `metadata.ratio` | 否 | 示例常用 `adaptive` |
| `metadata.duration` | 否 | 建议明确指定 |
| `metadata.resolution` | 否 | 可选 |
| `metadata.watermark` | 否 | 可选 |

示例：

```json
{
  "model": "seed-2",
  "prompt": "女孩抱着狐狸，女孩睁开眼，温柔地看向镜头，镜头缓缓拉出",
  "image": "https://example.com/first-frame.png",
  "metadata": {
    "generate_audio": true,
    "ratio": "adaptive",
    "duration": 5,
    "watermark": false
  }
}
```

### 4.5 `first_last_frame` 首尾帧模式

| 参数 | 必填建议 | 说明 |
|---|---|---|
| `model` | 是 | 建议 `seed-2` |
| `prompt` | 是 | 描述从首帧到尾帧的运动过程 |
| `metadata.first_frame_image` | 是 | 首帧图片，当前项目会自动走素材库预处理 |
| `metadata.last_frame_image` | 是 | 尾帧图片，当前项目会自动走素材库预处理 |
| `metadata.generate_audio` | 否 | 是否生成音频 |
| `metadata.ratio` | 否 | 示例常用 `adaptive` |
| `metadata.duration` | 否 | 建议明确指定 |
| `metadata.resolution` | 否 | 可选 |
| `metadata.watermark` | 否 | 可选 |

示例：

```json
{
  "model": "seed-2",
  "prompt": "图中女孩对着镜头说茄子，360 度环绕运镜",
  "metadata": {
    "first_frame_image": "https://example.com/first.jpg",
    "last_frame_image": "https://example.com/last.jpg",
    "generate_audio": true,
    "ratio": "adaptive",
    "duration": 5,
    "watermark": false
  }
}
```

## 5. 素材库使用说明

### 5.1 当前项目会自动预处理哪些字段

| 字段 | 是否自动上传素材库 | 处理结果 |
|---|---|---|
| 顶层 `image` | 是 | 替换为 `asset://{asset_id}` |
| `metadata.first_frame_image` | 是 | 替换为 `asset://{asset_id}` |
| `metadata.last_frame_image` | 是 | 替换为 `asset://{asset_id}` |
| `metadata.reference_images[]` | 是 | 每个 URL 替换为 `asset://{asset_id}` |
| `metadata.reference_videos[]` | 否 | 原样透传 |
| `metadata.reference_audios[]` | 否 | 原样透传 |

### 5.2 素材库调用流程

| 步骤 | 接口 | 请求/行为 | 说明 |
|---|---|---|---|
| 1 | `POST /api/assets/upload` | `{"url":"图片URL","asset_type":"Image"}` | 上传原始图片 URL |
| 2 | `GET /api/assets/{asset_id}` | 轮询素材详情 | 当前项目默认每 2 秒轮询一次，最多 30 次 |
| 3 | 获取素材详情中的 `url` / `URL` | 读取处理结果 | 成功后构造生成接口引用 `asset://{asset_id}` |
| 4 | 替换原 payload 中的图片 URL | 提交视频生成 | 生成请求只发送 `asset://{asset_id}` |

### 5.3 项目内素材预处理规则

| 规则 | 说明 |
|---|---|
| 只处理图片字段 | 当前项目仅处理 `image`、`first_frame_image`、`last_frame_image`、`reference_images[]` |
| 只处理 `http://` / `https://` 字符串 | 已经是 `asset://` 的值不会再次上传 |
| 相同 URL 只上传一次 | 预处理过程带缓存，重复图片会复用同一个素材结果 |
| 没有素材库 Token 会直接报错 | 只要 payload 中含图片 URL，就必须提供 `KK_ASSET_TOKEN` 或 `--asset-token` |
| 控制台 / GUI 日志会打印素材信息 | 包括输入 URL、素材 ID、`asset://` 引用、素材库返回 URL |

### 5.4 素材库使用示例

上传请求：

```http
POST /api/assets/upload
Authorization: <KK_ASSET_TOKEN>
Content-Type: application/json

{
  "url": "https://example.com/first-frame.jpg",
  "asset_type": "Image"
}
```

素材详情查询：

```http
GET /api/assets/{asset_id}
Authorization: <KK_ASSET_TOKEN>
Accept: application/json
```

生成前后对比：

| 阶段 | 字段值 |
|---|---|
| 预处理前 | `https://example.com/first-frame.jpg` |
| 预处理后 | `asset://1234567890` |

## 6. 任务查询与状态说明

### 6.1 当前项目读取的常见响应字段

| 信息 | 当前项目读取字段 |
|---|---|
| 任务 ID | `id`、`task_id`、`taskId` |
| 任务状态 | `status`、`state`、`task_status`、`taskStatus` |
| 任务进度 | `data.progress`、`progress` |
| 结果视频地址 | `data.result_url`、`data.data.content.video_url` |

### 6.2 当前项目识别的状态

| 类别 | 状态值 |
|---|---|
| 运行中 | `queued`、`not_start`、`in_progress`、`running`、`pending`、`processing` |
| 成功终态 | `success`、`succeeded`、`completed`、`complete` |
| 失败终态 | `failed`、`fail`、`error`、`cancelled`、`canceled` |

### 6.3 查询示例

```http
GET /v1/video/generations/{task_id}
Authorization: Bearer <KK_API_KEY>
Accept: application/json
```

## 7. 当前项目调用方式

### 7.1 CLI

| 用途 | 命令 |
|---|---|
| 打印所有请求示例，不真实调用 | `python .\kk_seedance_api_demo.py` |
| 真实发起视频任务 | `python .\kk_seedance_api_demo.py --execute --allow-paid-generation --case first_frame` |
| 查询任务 | `python .\kk_seedance_api_demo.py --execute --case query --task-id "你的任务ID"` |
| 查询并轮询到结束 | `python .\kk_seedance_api_demo.py --execute --case query --task-id "你的任务ID" --poll` |


## 8. 推荐调用流程

| 步骤 | 动作 | 说明 |
|---|---|---|
| 1 | 设置环境变量 | `KK_API_KEY`、`KK_ASSET_TOKEN` |
| 2 | 选择模式 | 根据业务决定使用 `multimodal`、`edit`、`extend`、`first_frame`、`first_last_frame` |
| 3 | 组织 payload | 只传当前模式允许的输入字段 |
| 4 | 预处理图片 | 让图片字段转成 `asset://{asset_id}` |
| 5 | 提交生成任务 | `POST /v1/video/generations` |
| 6 | 记录任务 ID | 从 `id` / `task_id` / `taskId` 中读取 |
| 7 | 查询或轮询 | `GET /v1/video/generations/{task_id}` |
| 8 | 读取结果 URL | 从 `data.result_url` 或 `data.data.content.video_url` 获取 |

## 9. 常见注意事项

| 注意点 | 说明 |
|---|---|
| 图片字段必须准备素材库 Token | 当前项目不会直接把公网图片 URL 原样提交到视频生成接口 |
| 视频和音频引用不会自动上传素材库 | `reference_videos`、`reference_audios` 需要直接传服务端可访问地址 |
| GUI 会自动裁剪非法字段 | 比如首帧模式下不会把 `reference_videos` 一起带上 |
| CLI 示例里的固定用例已包含推荐模型 | 模式切换时尽量保持与当前项目默认示例一致 |
| `resolution` 目前主要由 GUI 暴露 | CLI 示例 payload 默认未全部展示该字段，但生成请求允许携带 |

## 10. 相关文件

| 文件 | 用途 |
|---|---|
| `kk_seedance_api_demo.py` | CLI 示例 |
| `asset_first_last_frame_demo.py` | 首尾帧独立示例 |

说明：

| 文件 | 覆盖能力 |
|---|---|
| `kk_seedance_api_demo.py` | 五种模式、素材库处理、任务查询与轮询 |
| `asset_first_last_frame_demo.py` | 首尾帧图生视频的独立素材库处理流程 |
