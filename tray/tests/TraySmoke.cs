using System.Reflection;
using System.Runtime.InteropServices;

internal static class TraySmoke
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr SendMessage(IntPtr handle, int msg, IntPtr wp, IntPtr lp);

    [STAThread]
    public static void Main()
    {
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        using var shell = new Shell();
        const string key = "private-tray-test";
        var image = new Packet {
            Key = key, Title = "WSLg Tray Test", Identity = "wsldemo:smoke",
            Pixels = Convert.ToBase64String(Enumerable.Repeat(new byte[] { 144, 87, 22, 255 }, 1024)
                                                     .SelectMany(x => x).ToArray())
        };
        shell.UpdateIcon(image);
        shell.UpdateIcon(image);
        void Signal(int action) =>
            SendMessage(shell.Handle, 0x8019, new IntPtr((31 << 16) | 20), new IntPtr(65536 | action));
        Signal(0x400);
        Signal(0x400); // Ignore the second click in a rapid double-click.
        Signal(0x208);
        Signal(0x7B);
        shell.ShowMenu(new Packet {
            Key = key,
            Rows = [new Row { Label = "WSLg test", Children = [new Row { Label = "Test", Id = 42 }] },
                    new Row { Label = "Disabled", Enabled = false }]
        });
        var menu = (ContextMenuStrip)typeof(Shell)
            .GetField("menu", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(shell)!;
        if (!menu.Visible || menu.Items.Count != 2 || menu.Items[1].Enabled)
            throw new InvalidOperationException("Unexpected test menu");
        ((ToolStripMenuItem)menu.Items[0]).DropDownItems[0].PerformClick();
        shell.RemoveIcon(key);
        Signal(0x208); // Do not dispatch to removed items.
        Program.Send(new { op = "done" });
    }
}
