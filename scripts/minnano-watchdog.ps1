# 看门狗: 发现批量循环没在跑就重新拉起来, 并把事件写进同一个日志。
$log = "C:\Users\Administrator\AppData\Local\Temp\minnano-batch-loop.log"
$script = "D:\Projects\gfriends-info\scripts\minnano-batch-loop.ps1"
function Log($text) {
    Add-Content -LiteralPath $log -Value ("[{0}] [watchdog] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $text) -Encoding utf8
}
$alive = Get-CimInstance Win32_Process -Filter "Name='pwsh.exe'" |
    Where-Object { $_.CommandLine -like "*minnano-batch-loop.ps1*" }
if ($alive) { exit 0 }
Log "检测到批量循环不在运行,重新启动"
Start-Process -FilePath "pwsh" -ArgumentList "-NoProfile","-ExecutionPolicy","Bypass","-File",$script -WindowStyle Hidden
