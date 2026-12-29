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
        var hints = Hotkeys.Parse("""{"allow":["Alt+T"],"focus":{"Alt+T":["Demo (Linux)"],"Alt+S":["Other"]}}""");
        var titles = hints["Alt+T"].Focus!;
        if (hints.Count != 1 || !RemoteFocus.Matches("(8) Demo (Linux)", titles) ||
            RemoteFocus.Matches("Other - Demo (Linux)", titles) || RemoteFocus.Matches("Demo (Other)", titles))
            throw new InvalidOperationException("Remote window match");
        var policy = Hotkeys.Parse("""{"allow":["Ctrl+Alt+Shift+F11","F12","X","Ctrl+*","Ctrl+Alt+Shift+F11"]}""");
        if (policy.Count != 1 || Hotkeys.Parse("{}").Count != 0 ||
            Hotkeys.Parse("""{"allow":"Alt+P"}""").Count != 0)
            throw new InvalidOperationException("Unexpected policy");
        var packets = new List<System.Text.Json.JsonElement>();
        using (var keys = new Hotkeys(policy, p => packets.Add(System.Text.Json.JsonSerializer.SerializeToElement(p))))
        {
            keys.Apply(shell.Handle, ["Ctrl+J"]);
            if (packets.Count != 0) throw new InvalidOperationException("Unapproved shortcut");
            keys.Apply(shell.Handle, ["Ctrl+Alt+Shift+F11", "Ctrl+J"]);
            keys.Apply(shell.Handle, ["Ctrl+Alt+Shift+F11"]);
            if (packets.Count != 1 || packets[0].GetProperty("status").GetString() != "registered")
                throw new InvalidOperationException("Shortcut registration");
            var hotkeyId = new IntPtr(0x4701);
            var info = new IntPtr((0x7a << 16) | 7);
            if (keys.OnHotKey(hotkeyId, IntPtr.Zero) || !keys.OnHotKey(hotkeyId, info) ||
                packets[1].GetProperty("shortcut").GetString() != "Ctrl+Alt+Shift+F11")
                throw new InvalidOperationException("Shortcut callback");
            keys.Apply(shell.Handle, []);
            if (packets.Count != 3 || packets[2].GetProperty("status").GetString() != "released"
                || keys.OnHotKey(hotkeyId, info)) throw new InvalidOperationException("Stale shortcut");
        }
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
