# 潮讯 Trend Publisher

把 **NewsNow / RSSHub → OpenAI 兼容模型 → 人工审核 → social-auto-upload** 组合成一个本地内容系统。支持小红书和抖音的图文、视频发布；不会把“进程已启动”冒充“平台已发布”。

## 已实现

- NewsNow 热榜与资讯采集，调用 `/api/s?id=<source>`，不强制刷新上游缓存。
- 任意 RSS/Atom 采集，RSSHub 路由可直接作为 feed 添加。
- URL 规范化与标题指纹去重，SQLite 持久化。
- OpenAI 兼容 Chat Completions API 生成分平台标题、正文、标签，统一附原始来源。
- 自动排版 1080×1440 新闻图片卡片；也可上传图片或一个视频。
- 草稿编辑、素材管理、人工审核、二次发布确认和发布历史。
- 独立 `sau` 子进程发布，无 Shell 拼接，不接收平台密码。
- 发布超时或异常退出标为“结果未知”，必须先到平台后台人工核销，防止重复发布。
- CLI 单次流水线和循环定时任务；**定时任务不自动发布**。

## 架构

```text
NewsNow ─┐
         ├→ collectors → SQLite → generator → draft review → SAUPublisher → 小红书 / 抖音
RSSHub ──┘                   ↑          ↓             ↑
                        source URL   image cards   audit log
```

主程序不复制第三方源码。NewsNow、RSSHub 通过 HTTP 接入；[social-auto-upload](https://github.com/dreammis/social-auto-upload) 通过官方 `sau` CLI 接入。各项目许可证仍分别适用。

## 1. 安装主程序

主程序支持 Python 3.9+：

```bash
cd /tmp/trend-publisher
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
```

默认只监听 `127.0.0.1`，工作台没有登录认证，不要直接暴露到公网。

## 2. 配置新闻源

编辑 `config/sources.json`：

```json
{
  "newsnow": {
    "base_url": "",
    "sources": ["ithome", "36kr", "zhihu", "weibo", "douyin"]
  },
  "feeds": [
    {
      "name": "IT之家",
      "url": "https://www.ithome.com/rss/"
    },
    {
      "name": "Example RSSHub",
      "url": "https://your-rsshub.example/telegram/channel/awesomeRSSHub"
    }
  ]
}
```

默认启用 IT之家 RSS，NewsNow 的 `base_url` 留空表示禁用。公开 NewsNow 演示站可能拒绝 API 访问；使用时按 [NewsNow](https://github.com/newsnext/newsnow) 文档自行部署并填写实例地址。RSSHub 示例配置需要替换成实际实例和路由，不需要时可删除。RSSHub 路由和实例要求见 [RSSHub 文档](https://docs.rsshub.app/guide/)。不同路由可能需要自建实例、Cookie 或访问密钥。

## 3. 配置 AI

在 `.env` 中填写：

```dotenv
TP_LLM_API_KEY=你的密钥
TP_LLM_BASE_URL=https://api.openai.com/v1
TP_LLM_MODEL=你的模型名
```

接口必须兼容 `POST /chat/completions` 和 `response_format={"type":"json_object"}`。系统只把已采集的标题、摘要、URL 交给模型，不会把模型生成内容当作已核实新闻。发布前必须打开原文核对。

## 4. 安装发布器并登录

social-auto-upload 当前要求 Python 3.10–3.12，因此使用独立环境：

```bash
bash scripts/bootstrap_sau.sh
```

也可以手动安装，然后在 `.env` 配置：

```dotenv
TP_SAU_COMMAND=/absolute/path/social-auto-upload/.venv/bin/sau
TP_SAU_WORKDIR=/absolute/path/social-auto-upload
```

扫码登录，账号别名可自行命名：

```bash
<SAU>/xiaohongshu login --account creator
<SAU>/douyin login --account creator

# 主程序检查登录态
trend-publisher check-account --platform xiaohongshu --account creator
trend-publisher check-account --platform douyin --account creator
```

这里的 `creator` 是本地 Cookie 会话别名，不是账号密码。不要把 `.env`、Cookie 或 `data/` 提交到 Git。

## 5. 启动工作台

```bash
source .venv/bin/activate
trend-publisher serve
# 打开 http://127.0.0.1:8000
```

操作顺序：

1. 总览或新闻库点击“采集”。
2. 选择新闻，生成小红书或抖音草稿。
3. 打开原文核对，编辑标题、正文和标签。
4. 自动生成图片卡片，或上传图片/视频。
5. 填写已登录的 `sau` 账号别名并审核。
6. 勾选真实发布确认，执行发布。
7. 若状态为“待人工核销”，先到平台后台检查，再选择“已发布”或“允许重试”。

### 图片字体

自动卡片需要本机中文字体。macOS 通常可直接发现苹方；其他系统可设置：

```dotenv
TP_CARD_FONT_PATH=/absolute/path/NotoSansCJK-Regular.ttc
```

## 6. 命令行和定时采集

```bash
# 只采集
trend-publisher collect

# 为最新3条无草稿新闻生成两个平台的草稿，不发布
trend-publisher pipeline --limit 3

# 每30分钟执行一次，不自动发布
trend-publisher schedule --interval 30 --limit 3

# 发布一个已审核草稿
trend-publisher publish --draft-id <草稿ID>
```

Cron 示例（把路径换成实际绝对路径）：

```cron
*/30 * * * * cd /tmp/trend-publisher && .venv/bin/trend-publisher pipeline --limit 3 >> data/cron.log 2>&1
```

模型调用可能收费，定时生成应控制 `limit`。同一新闻同一平台只保留一份草稿；已审核或已发布内容不会被重新生成覆盖。

## 验证

```bash
ruff check src tests
pytest
```

测试使用 HTTP MockTransport、临时数据库和临时可执行命令，不需要真实模型额度或社交账号。真实发布仍需你扫码登录后自行验证。

## 边界与风险

- 当前不自动抓取每篇新闻全文；NewsNow 只有标题时，模型也只能依据标题写简短草稿。
- 当前不自动生成视频；视频发布需上传本地 MP4/MOV。
- 小红书、抖音通过浏览器自动化操作，可能遇到扫码、短信验证、Cookie 失效、页面变更或风控。
- 不绕过验证码和平台限制，不批量无人值守发账号，不保证平台审核结果。
- 新闻版权和素材版权由使用者核实；系统保留来源不等于获得转载授权。
