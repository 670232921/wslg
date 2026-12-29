"""Optional end-to-end smoke test for the installed WSLg bridge. Uses synthetic data only."""
import subprocess
import time
import dbus
import dbus.mainloop.glib
from gi.repository import GLib

def send(replace, version):
    return int(client.Notify("WSLg Test", replace, "bytedance-feishu", "WSLg 通知测试",
                             f"Windows notification bridge · {version}", ["default", "Open", "done", "OK"],
                             {"suppress-sound": dbus.Boolean(True)}, 45000))


def check(ident, expected):
    script = r"""
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]
$app = ($env:LOCALAPPDATA + '\WSLgTray\WSLgTray.exe').Replace('\','/')
$tag = '@TAG@'
$expected = '@EXPECTED@'
for ($i=0; $i -lt 20; $i++) {
    $items = @([Windows.UI.Notifications.ToastNotificationManager]::History.GetHistory($app) |
        Where-Object { $_.Tag -eq $tag -and $_.Group -eq 'WSLg' })
    if ($expected -eq 'removed' -and $items.Count -eq 0) { 'PASS removed'; exit 0 }
    if ($expected -ne 'removed' -and $items.Count -eq 1) {
        $xml = $items[0].Content
        if ($xml.GetXml().Contains($expected) -and $xml.GetElementsByTagName('action').Length -eq 1) {
            if ($expected -eq 'stage-action') {
# Invoke only this bridge's notification activator and only for our synthetic item.
$root = [Microsoft.Win32.Registry]::CurrentUser
$registration = $root.OpenSubKey("Software\Classes\AppUserModelId\$app")
$clsid = $registration.GetValue('CustomActivator')
$server = $root.OpenSubKey("Software\Classes\CLSID\$clsid\LocalServer32").GetValue('')
if ($server -ne ('"' + $app.Replace('/','\') + '" -ToastActivated')) { throw 'Unexpected host' }
$argument = $xml.DocumentElement.GetAttribute('launch')
if (!$argument -or !$xml.GetXml().Contains('stage-action')) { throw 'Missing synthetic payload' }
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class BridgeActionTest {
    [ComImport, Guid("53e31837-6600-4a81-9395-75cffe746f94"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface INotificationActivationCallback
    {
        void Activate([MarshalAs(UnmanagedType.LPWStr)] string app,
                      [MarshalAs(UnmanagedType.LPWStr)] string argument,
                      IntPtr inputs, uint count);
    }
    public static void Invoke(string clsid, string app, string argument) {
        var server = Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid(clsid)));
        ((INotificationActivationCallback)server).Activate(app, argument, IntPtr.Zero, 0);
    }
}
'@
[BridgeActionTest]::Invoke($clsid, $app, $argument)
'PASS Windows activation callback'
            }
            'PASS history ' + $expected
            exit 0
        }
    }
    Start-Sleep -Milliseconds 200
}
throw ('Notification check failed, matching records: ' + $items.Count)
"""
    script = script.replace("@TAG@", f"{ident:08x}").replace("@EXPECTED@", expected)
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=18)
    if result.returncode:
        raise RuntimeError("Windows test failed")


def check_action():
    number = send(0, "stage-action")
    try:
        check(number, "stage-action")
        ctx = GLib.MainContext.default()
        deadline = time.monotonic() + 4
        while ("closed", number, 2) not in events and time.monotonic() < deadline:
            ctx.iteration(False)
            time.sleep(0.02)
        assert ("action", number, "default") in events
        assert ("closed", number, 2) in events
        check(number, "removed")
        print("PASS Windows activation -> Linux default action")
    finally:
        if not any(entry[:2] == ("closed", number) for entry in events):
            client.CloseNotification(number)


if __name__ == "__main__":
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    iface = "org.freedesktop.Notifications"
    client = dbus.Interface(bus.get_object(iface, "/org/freedesktop/Notifications"), iface)
    assert client.GetServerInformation()[0] == "WSLg Tray"
    events = []
    bus.add_signal_receiver(lambda n, key: events.append(("action", int(n), str(key))),
                            "ActionInvoked", iface, bus_name=iface)
    bus.add_signal_receiver(lambda n, code: events.append(("closed", int(n), int(code))),
                            "NotificationClosed", iface, bus_name=iface)
    id_ = send(0, "stage-one")
    try:
        check(id_, "stage-one")
        assert send(id_, "stage-two") == id_
        check(id_, "stage-two")
    finally:
        client.CloseNotification(id_)
    check(id_, "removed")
    ctx = GLib.MainContext.default()
    deadline = time.monotonic() + 2
    while not events and time.monotonic() < deadline:
        ctx.iteration(False)
        time.sleep(0.02)
    assert ("closed", id_, 3) in events
    print("PASS close signal")

    check_action()
