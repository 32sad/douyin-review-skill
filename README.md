# 抖音审片助手 · Douyin Review Skill

输入一个抖音主页链接，比较这位创作者最近 10 条公开发布的视频。用连续画面核对动效，用作品链接和时间码说明哪些做法经常出现，哪些只用过一次。

**[下载 Windows 安装包](https://github.com/32sad/douyin-review-skill/releases/latest/download/Douyin-Review-Skill-Windows.zip)**　·　[安装与排障](安装与分享.md)　·　[MIT](LICENSE)

适用于 Windows 64 位上的 Codex 和 Antigravity。非官方项目。采集、取帧、转写在本机完成，风格总结由你选择的视觉模型完成。

## 三步开始

1. 准备 Python 3.11 x64、FFmpeg（含 ffprobe）和 Microsoft Edge。将 FFmpeg 加入 PATH，或将两个 exe 放进解压目录下的 bin 文件夹。
2. 解压，查看源码，运行 install.cmd。按 1 选 Codex、2 选 Antigravity、3 两边都装。按 N 快速审片，按 Y 增装本地语音和 OCR 模型。
3. 新开对话，粘贴主页链接和下面的提问。如果客户端仍没有识别到 Skill，保存工作后重启客户端。

> 用 douyin-video-analysis 看这个主页最近 10 条视频。开场先展示什么？字幕和图卡怎么进出？讲解者和录屏如何交替？每种手法给出出现次数、时间码、反例。最后给我一套能自己拍的原创分镜。

> 先只列出作品和日期。我选好后再分析，暂时不做口播转写。

> 只分析这条视频的用户需求，读 50 条主评论，每楼最多 5 条回复，优先看高赞。把作者引导的口令互动分开统计。

## 取样方法

- 支持主页长链接、可解析到用户主页的分享短链、精确抖音号。第一次按号搜索可能打开专用 Edge 窗口。搜索不到时，直接给主页链接更可靠。需要登录或人工验证时由本人完成。
- 从主页作品列表读取近期候选，用公开分享页核对主发布者和发布时间，按北京时间降序，置顶按真实日期排。跳过图文、重复、他人主发的共创和无法核实的作品。隐藏、下架、未加载、验证受限或不支持的播放地址可能使样本不足。这里的“最近”仅指网页当前可见、可核实的候选。
- 默认快速模式。每秒抽 6 帧，查找局部和大范围变化。报告包含时间码、开场与片中连续帧、收尾和静音循环预览。变化率会受到镜头移动和光线影响，不能直接当作剪辑次数。每次最多 20 条，每条不超过 60 分钟或 1 GiB。
- 也支持单条作品、链接列表、获得使用许可的本地视频、可选中文口播转写、字幕抽样和按需评论分析。评论默认输出 HTML。Excel 依赖另行提供的兼容 Codex 表格环境。抖音官方 CLI 本人作品功能为独立可选集成。

## 命令行与 MCP

安装后的 PowerShell 示例。用自己的链接替换示例值。

~~~powershell
$root = Join-Path $env:LOCALAPPDATA 'DouyinReviewKit'
$py = Join-Path $root '.venv\Scripts\python.exe'
$dy = Join-Path $root 'dy.py'
$source = '在这里粘贴主页链接或精确抖音号'
& $py -I $dy profile $source --list-only
& $py -I $dy profile $source --count 10 --background
& $py -I $dy batch-status '上一步返回的批次编号'
& $py -I $dy motion '单条作品编号' 2 --duration 2
~~~

CLI 支持 --visible、--speech 和 --count 1 至 20。运行 --help 查看全部命令。默认不修改客户端的 MCP 配置。可选的 mcp-entry.json 由安装器按本机路径生成，按客户端支持的格式加入 douyin_tools 服务即可。调用 douyin_profile_start 后，使用 douyin_batch_status 读取进度与样本，使用 douyin_motion 查看单条作品的连续帧。

## 数据与反馈

仅处理有权访问的素材。网页内容与评论均按外部数据处理。请遵守平台规则，尊重作者权益。默认不采集评论，专用 Edge 与日常浏览器资料分开。模型服务可能接收交给 AI 的文字和图像。缓存、报告、登录状态和个人配置保存在本机，分享时只转发发布包。

遇到问题请在 Issues 写明系统、版本、使用的命令和脱敏后的错误信息。不要上传浏览器配置、登录凭据、私密视频或原始评论。MIT 许可适用于本项目代码，第三方依赖、模型、视频及评论各有其权利归属。
