# FindJobs 个人求职看板

可以用本地结构化公告样本验证采集命令、SQLite 和看板。样本为虚构数据。真实来源采集的结果显示在「招聘来源与正文补录」页面。

## 本地运行

在项目根目录用 PowerShell 执行。需要 Python 3.9 或更高版本。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m findjobs.cli collect --fixture tests/fixtures/announcements.json
.\.venv\Scripts\python.exe -m findjobs.cli serve
```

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

可识别的正文和附件字段会显示原值、链接和位置。XLSX 显示工作表、行和列，可读 PDF 显示页码和提取文本行。无法识别的附件标为待核实。采集后的公告和字段证据独立保存，岗位归并与更新跟踪属于后续阶段。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试使用临时数据库，覆盖本地采集、来源搜索回退、公众号补录、附件字段出处和旧库迁移。
