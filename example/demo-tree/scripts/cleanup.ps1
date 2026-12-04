<#
.SYNOPSIS
清理演示项目产生的临时文件。

.DESCRIPTION
只删除本目录下的 *.tmp，不碰其他文件。
#>

Get-ChildItem -Path $PSScriptRoot -Filter *.tmp -File | Remove-Item -Force
