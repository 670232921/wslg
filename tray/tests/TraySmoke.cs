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
        var notice = new Packet {
            Id = 3, Key = new string('a', 32), Title = "Feishu <&>", Body = "Hello <audio/>",
            Rows = [new Row { Id = 1, Label = "OK & Go" }], Silent = true
        };
        var xml = System.Xml.Linq.XElement.Parse(Toasts.Payload(notice));
        string link = (string)xml.Descendants("action").Single().Attribute("arguments")!;
        if (xml.Descendants("audio").Count() != 1 ||
            !Toasts.ParseAction(link, out uint id, out string token, out int action) ||
            id != notice.Id || token != notice.Key || action != 1 ||
            Toasts.ParseAction("file:invalid", out _, out _, out _))
            throw new InvalidOperationException("Unsafe or malformed toast XML");
        Program.Send(new { op = "done" });
    }
}
