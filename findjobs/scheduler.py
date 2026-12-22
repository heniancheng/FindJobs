"""Manage the current user's Windows task for one FindJobs database."""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path


class TaskAccessDenied(OSError):
    pass


def task_error(message):
    text = str(message).casefold()
    if isinstance(message, TaskAccessDenied):
        return message
    if getattr(message, "winerror", None) == 5 or any(
        marker in text for marker in ("0x80070005", "-2147024891", "2147942405", "e_accessdenied",
                                      "access is denied", "access denied", "访问被拒绝", "拒绝访问")
    ):
        return TaskAccessDenied("Windows 计划任务访问权限不足。")
    if "超时" in text or "timed out" in text:
        return OSError("连接 Windows 任务计划程序超时，请刷新核对实际计划。")
    return OSError("无法访问 Windows 计划任务，请稍后重试。")


_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
try {
    $options = $env:FINDJOBS_TASK_OPTIONS | ConvertFrom-Json
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    $folder = $service.GetFolder('\')
    $task = $null
    try {
        $task = $folder.GetTask($options.name)
    } catch {
        if ($_.Exception.HResult -ne -2147024894) { throw }
    }
    if ($options.operation -eq 'save') {
        $definition = $service.NewTask(0)
        $definition.RegistrationInfo.Description = 'FindJobs public recruitment collection'
        $definition.Settings.StartWhenAvailable = $true
        $definition.Settings.DisallowStartIfOnBatteries = $false
        $definition.Settings.StopIfGoingOnBatteries = $false
        $definition.Settings.MultipleInstances = 2
        $definition.Settings.ExecutionTimeLimit = 'PT30M'
        if ($options.mode -eq 'daily') {
            $trigger = $definition.Triggers.Create(2)
            $trigger.DaysInterval = 1
        } else {
            $trigger = $definition.Triggers.Create(1)
            $trigger.Repetition.Interval = 'PT' + $options.hours + 'H'
        }
        $trigger.StartBoundary = $options.start
        $action = $definition.Actions.Create(0)
        $action.Path = $options.executable
        $action.Arguments = $options.arguments
        $action.WorkingDirectory = $options.directory
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        $task = $folder.RegisterTaskDefinition($options.name, $definition, 6, $user, $null, 3, $null)
    } elseif ($options.operation -eq 'disable' -and $null -ne $task) {
        $task.Enabled = $false
    }
    if ($null -eq $task) {
        '{}'
    } else {
        $trigger = $task.Definition.Triggers.Item(1)
        $nextRun = $null
        if ($task.Enabled -and $task.NextRunTime.Year -ge 2000) {
            $nextRun = $task.NextRunTime.ToString('yyyy-MM-dd HH:mm:ss')
        }
        @{
            enabled = $task.Enabled
            type = $trigger.Type
            start = $trigger.StartBoundary
            interval = $trigger.Repetition.Interval
            next = $nextRun
            result = $task.LastTaskResult
        } | ConvertTo-Json -Compress
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
"""


def task_name(database):
    path = os.path.normcase(str(Path(database).resolve()))
    suffix = hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]
    return "FindJobs-" + suffix


def command(database, trigger):
    return [sys.executable, "-m", "findjobs.cli", "--db", str(Path(database).resolve()),
            "run", "--trigger", trigger]


def working_directory(database):
    project = Path(__file__).resolve().parent.parent
    return project if (project / "pyproject.toml").is_file() else Path(database).resolve().parent


def run_now(database):
    subprocess.Popen(command(database, "manual"), cwd=working_directory(database),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def task(database, operation="read", mode=None, time=None, hours=None):
    options = {"name": task_name(database), "operation": operation}
    if operation == "save":
        now = datetime.now()
        if mode == "daily" and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", time or ""):
            hour, minute = map(int, time.split(":"))
            start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if start <= now:
                start += timedelta(days=1)
        elif mode == "interval" and re.fullmatch(r"(?:[1-9]|1[0-9]|2[0-4])", hours or ""):
            start = now + timedelta(hours=int(hours))
        else:
            raise ValueError("请选择有效的本地时间，或输入 1 至 24 小时的间隔")
        executable, *arguments = command(database, "scheduled")
        windowless = Path(executable).with_name("pythonw.exe")
        options.update(mode=mode, hours=hours, start=start.isoformat(timespec="seconds"),
                       executable=str(windowless) if windowless.is_file() else executable,
                       arguments=subprocess.list2cmdline(arguments),
                       directory=str(working_directory(database)))
    if os.name != "nt":
        raise OSError("Windows 任务计划程序仅在 Windows 上可用")
    script = base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand", script],
            env={**os.environ, "FINDJOBS_TASK_OPTIONS": json.dumps(options)},
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=25, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise OSError("连接 Windows 任务计划程序超时，请刷新核对实际计划。") from exc
    if result.returncode:
        raise task_error(result.stderr or result.stdout)
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise OSError("无法读取 Windows 任务计划程序返回的状态") from exc
