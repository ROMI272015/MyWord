# Creates a Windows Desktop shortcut (MyWord.lnk) that opens MyWord without a console window.
$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "MyWord.lnk"
$pyw = "C:\Users\91874\AppData\Local\Programs\Python\Python311\pythonw.exe"
if (-not (Test-Path $pyw)) { $pyw = "pythonw.exe" }

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pyw
$shortcut.Arguments = '"D:\MS_WORD\main.py"'
$shortcut.WorkingDirectory = "D:\MS_WORD"
$shortcut.Description = "MyWord - Clean-Room Word Processor"
$shortcut.Save()

Write-Output "Created shortcut: $shortcutPath"
