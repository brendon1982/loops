Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python|node|ralph' } | ForEach-Object {
  "{0}  {1}  {2}" -f $_.ProcessId, $_.Name, $_.CommandLine
}
