# FindJobs 个人求职看板

可以用本地结构化公告样本验证采集命令、SQLite 和看板。样本为虚构数据。真实来源采集的结果显示在「招聘来源与正文补录」页面。

## 本地运行

在项目根目录用 PowerShell 执行。需要 Python 3.9 或更高版本。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m findjobs.cli collect --fixture tests/fixtures/announcements.json
.\.venv\Scripts\python.exe -m findjobs.cli serve
```

Windows 启动脚本使用项目的 `.venv`，默认端口为 5000，数据库位于项目的 `data/findjobs.sqlite`。

```powershell
.\start.ps1
.\start.ps1 -Port 5001
.\start.ps1 -Port 5001 -Database data/test.sqlite
```

数据库相对路径以项目根目录为准。脚本确认首页可访问后显示网址。按任意键退出启动脚本，看板继续在后台运行。日志保存在 `data/service/<端口>.log`。

如需按键后直接关闭启动窗口，可在项目根目录运行以下命令。脚本路径会自动解析。

```powershell
$startScript = (Resolve-Path -LiteralPath '.\start.ps1').Path
Start-Process powershell.exe -ArgumentList ('-NoProfile -File "{0}" -Port 5001' -f $startScript)
```

在另一个 PowerShell 窗口关停看板。

```powershell
.\stop.ps1
.\stop.ps1 -Port 5001
```

停止脚本只关停对应端口由启动脚本管理的看板。Windows 定时采集独立运行，关停看板后仍会执行。

打开 [本地看板](http://127.0.0.1:5000/)，可查看已收录岗位和最近采集结果。采集命令可以在网页服务关闭时运行，也可以在另一个终端运行，之后刷新网页即可。

两条命令默认使用当前目录下的 `data/findjobs.sqlite`。从不同目录启动或使用独立数据库时，在子命令前用 `--db` 指定同一个绝对路径。用 `serve --port 5001` 可切换端口。

## 采集公开招聘来源

```powershell
.\.venv\Scripts\python.exe -m findjobs.cli scan
.\.venv\Scripts\python.exe -m findjobs.cli scan --keyword 招聘 --search
.\.venv\Scripts\python.exe -m findjobs.cli article "https://rsc.scu.edu.cn/info/1102/3074.htm"
```

试点入口包括成都信息工程大学人事处、四川大学人事处及四川高校公开招聘门户。扫描先读取栏目，`--search` 另用 Bing RSS 按域名搜索补充。搜索覆盖受公开索引影响，栏目结果仍可使用。

在「招聘来源与正文补录」输入已支持站点的公告链接或公开公众号文章链接。也可按公众号名称找候选文章，打开候选链接核对发布主体。若搜索没有返回候选，可打开浏览器搜索链接，找到文章后粘贴直链。若正文不可公开读取，页面会标记待核实，仍可补录。以「岗位名称：科研助理」等逐行填写已明确的字段，系统会保留手工出处。

可识别的正文和附件字段会显示原值、链接和位置。XLSX 显示工作表、行和列，可读 PDF 显示页码和提取文本行。无法识别的附件标为待核实。

## 岗位归并与意向匹配

带「岗位名称」的正文段落和可识别岗位表按岗位收录。跨来源优先用招聘单位、明确批次和岗位编号归并。没有编号时，要求单位、明确批次、岗位名和地点一致，且该公告中没有歧义。缺少批次或无法可靠判断时保留独立记录。详情展示各公告及入选字段的出处。原公告更新或同一官方站点明确引用原公告的更正，会在详情中记录报名条件和截止时间的旧值、新值及来源。

已有的本地公告可用以下命令补建岗位。该命令读取已存证据，不联网。

```powershell
.\.venv\Scripts\python.exe -m findjobs.cli project
```

在「求职意向」输入自然语言，用「预览识别结果」查看规则解析，再编辑并保存条件。看板把符合条件的岗位排在前面，单位类型按偏好排序，学历或地区缺失的岗位会显示「待核实」。可用「仅看匹配岗位」筛选。

## 看板设置与 Windows 定时采集

「新增」按最近 7 个自然日的首次收录时间分组。「即将截止」包括今天及之后 6 个自然日。「收藏」随岗位保存在 SQLite。可按地区、单位类型、学历和截止日期范围筛选。岗位详情保留原文链接、字段出处和变更历史。

在「设置与采集」启用试点栏目或填写支持的公告及公开公众号文章直链，保存后可立即采集，或登记每天指定本地时间、每隔 1 至 24 小时执行的任务。设置页回读 Windows 中的计划和下次运行时间，展示最近一次全量成功及各来源状态。「停用计划」会阻止后续定时启动。

勾选「宁波招考网」并填写关键词，例如 `AI 应用、大模型`，保存后即可用「立即采集」或现有 Windows 计划查询。多个关键词以逗号、顿号或换行分隔，任一命中即可。每个查询读取最新一页，每轮最多检查 20 篇不同公告。多岗位公告按可确认的岗位名称及对应表格行筛选。看板仍保留已收录的过期岗位和报名状态待核实的岗位。

Windows 计划任务使用当前已登录账户和启动看板时使用的 Python 环境，直接调用独立采集命令。关闭网页与网页服务后仍可执行。计划启用了 Windows 的错过任务补跑选项。也可在命令行手动运行同一采集流程。

```powershell
.\.venv\Scripts\python.exe -m findjobs.cli run
```

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试使用临时数据库，覆盖本地采集、来源搜索回退、公众号补录、附件字段出处、旧库迁移、重复和跨批次岗位、公告更新以及意向匹配。
