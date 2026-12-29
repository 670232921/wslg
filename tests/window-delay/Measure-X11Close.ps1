# Run in Windows PowerShell while the WSLg instance under test is running.
param([string]$Distribution = 'Ubuntu')
$ErrorActionPreference = 'Stop'

if (-not ('WslCloseProbe' -as [type])) {
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class WslCloseProbe {
    private delegate bool Callback(IntPtr h, IntPtr data);
    [DllImport("user32.dll")]
    private static extern bool EnumWindows(Callback callback, IntPtr data);
    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr window, StringBuilder title, int length);
    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out int value, int size);

    public static bool Visible(string marker) {
        bool found = false;
        EnumWindows((window, data) => {
            if (!IsWindowVisible(window)) return true;
            var title = new StringBuilder(256);
            GetWindowText(window, title, title.Capacity);
            if (!title.ToString().Contains(marker)) return true;
            int cloaked;
            const int DWMWA_CLOAKED = 14;
            if (DwmGetWindowAttribute(window, DWMWA_CLOAKED, out cloaked, sizeof(int)) == 0 && cloaked == 0)
                found = true;
            return !found;
        }, IntPtr.Zero);
        return found;
    }
}
"@
}

$marker = 'WSLgCloseProbe-' + [guid]::NewGuid().ToString('N')
$job = Start-Job -ArgumentList $Distribution, $marker -ScriptBlock {
    param($Distro, $Label)
    $probe = @'
import gi, sys, time
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib
window = Gtk.Window(title=sys.argv[1])
window.set_default_size(240, 100)
window.show_all()
GLib.timeout_add(2200, Gtk.main_quit)
Gtk.main()
window.hide()
window.get_display().sync()
print(int(time.time() * 1000), flush=True)
time.sleep(3)
'@
    wsl.exe -d $Distro --exec env GDK_BACKEND=x11 python -c $probe $Label
}
$clock = [Diagnostics.Stopwatch]::StartNew()
while ($clock.ElapsedMilliseconds -lt 9500 -and ![WslCloseProbe]::Visible($marker)) {
    Start-Sleep -Milliseconds 15
}
$seen = [WslCloseProbe]::Visible($marker)
while ($clock.ElapsedMilliseconds -lt 12500 -and [WslCloseProbe]::Visible($marker)) {
    Start-Sleep -Milliseconds 8
}
$end = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$hidden = ![WslCloseProbe]::Visible($marker)
$stamp = Receive-Job $job -Wait -AutoRemoveJob
if (!$seen -or !$hidden -or $stamp -notmatch '^\d+$') {
    throw 'The probe did not complete a visible-to-hidden transition.'
}
[pscustomobject]@{ Distribution = $Distribution; HideLatencyMs = $end - [long]$stamp }
