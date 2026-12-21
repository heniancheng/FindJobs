# FindJobs 个人求职看板

第一阶段可以用本地结构化公告样本验证采集命令、SQLite 和本地网页。样本为虚构数据，公告链接用于演示。真实招聘来源、定时运行及完整筛选属于 T001 后续阶段。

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

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试使用临时数据库，覆盖空库、独立采集、重复采集、错误记录和旧数据保留。
