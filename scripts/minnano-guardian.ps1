# 监护人: 每 5 分钟看一眼批量循环是否还在跑, 挂了就重新拉起来。
# 不需要管理员权限(schtasks 要提权, 这里用独立进程常驻)。
# 结束条件: 发现 done flag(表示"工作池已空,正常跑完"), 监护人自己退出。
$log = "C:\Users\Administrator\AppData\Local\Temp\minnano-batch-loop.log"
$loop = "D:\Projects\gfriends-info\scripts\minnano-batch-loop.ps1"
$doneFlag = "C:\Users\Administrator\AppData\Local\Temp\minnano-loop-done.flag"
$self = $MyInvocation.MyCommand.Path

function Log($text) {
    Add-Content -LiteralPath $log -Value ("[{0}] [guardian] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $text) -Encoding utf8
}

function TaskFinished {
    if (Test-Path -LiteralPath $doneFlag) { return $true }
    # 老版本循环正常跑完时不写 flag, 只能看日志里那句收尾语。
    # 2027-01-01 之前那版循环打的是"没有到期的假名名了", 现在改成"工作池已空", 两种都认。
    $tail = Get-Content -LiteralPath $log -Encoding utf8 -Tail 40 -ErrorAction SilentlyContinue
    return [bool]($tail | Where-Object { $_ -like "*工作池已空*" -or $_ -like "*没有到期的假名名了*" })
}

Log "监护启动 (每 5 分钟检查一次)"
while ($true) {
    if (TaskFinished) { Log "任务已正常跑完,监护人退出"; break }

    $alive = Get-CimInstance Win32_Process -Filter "Name='pwsh.exe'" |
        Where-Object { $_.CommandLine -like "*minnano-batch-loop.ps1*" }
    if (-not $alive) {
        Log "批量循环不在了,重新启动"
        Start-Process -FilePath "pwsh" -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $loop -WindowStyle Hidden
        Start-Sleep -Seconds 20
    }
    Start-Sleep -Seconds 300
}
