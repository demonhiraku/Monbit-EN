param(
  [string]$ProcName = 'retroarch',
  [string]$Out = "$env:LOCALAPPDATA\hermes\cache\scratch\grab.png",
  [int]$Foreground = 1
)
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32Grab {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
}
"@
$p = Get-Process -Name $ProcName -ErrorAction Stop |
     Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $p) { Write-Error "no window for process '$ProcName'"; exit 1 }
$h = $p.MainWindowHandle
if ([Win32Grab]::IsIconic($h)) { [void][Win32Grab]::ShowWindow($h, 9) }
if ($Foreground) {
  [void][Win32Grab]::SetForegroundWindow($h)
  Start-Sleep -Milliseconds 400
}
$r = New-Object Win32Grab+RECT
[void][Win32Grab]::GetClientRect($h, [ref]$r)
$w = $r.Right - $r.Left; $ht = $r.Bottom - $r.Top
if ($w -le 0 -or $ht -le 0) { Write-Error "bad client rect ${w}x${ht}"; exit 1 }
$pt = New-Object Win32Grab+RECT
# client origin in screen coords
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32Pt {
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
}
"@
$origin = New-Object Win32Pt+POINT
[void][Win32Pt]::ClientToScreen($h, [ref]$origin)
$bmp = New-Object System.Drawing.Bitmap $w, $ht
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($origin.X, $origin.Y, 0, 0, (New-Object System.Drawing.Size $w, $ht))
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
"$Out (client ${w} x ${ht} at $($origin.X),$($origin.Y))  title='$($p.MainWindowTitle)'"
