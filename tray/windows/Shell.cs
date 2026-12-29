using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

// One invisible top-level window receives callbacks for all icons and TaskbarCreated.
internal sealed class Shell : Form
{
    public Hotkeys Shortcuts { get; } = new();
    const int Callback = 0x8019;
    const uint Add = 0, Modify = 1, Delete = 2, SetVersion = 4;
    const uint MessageFlag = 1, IconFlag = 2, TipFlag = 4, GuidFlag = 32, ShowTip = 128;
    const int IconSelect = 0x400, KeySelect = 0x401, ContextMenuMsg = 0x7B, MiddleUp = 0x208;
    readonly uint taskbarCreated = RegisterWindowMessage("TaskbarCreated");
    readonly Dictionary<int, Entry> icons = new();
    readonly Dictionary<string, int> ids = new();
    int nextId;
    ContextMenuStrip? menu;
    string? requestedKey;
    Point menuPoint;
    long requestTime;

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Data
    {
        public int Size;
        public IntPtr Window;
        public uint Id, Flags, Callback;
        public IntPtr Icon;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Tip;
        public uint State, StateMask;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string Info;
        public uint Version;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string InfoTitle;
        public uint InfoFlags;
        public Guid Guid;
        public IntPtr BalloonIcon;
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    static extern bool Shell_NotifyIcon(uint message, ref Data data);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern uint RegisterWindowMessage(string name);
    [DllImport("user32.dll")] static extern bool DestroyIcon(IntPtr icon);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);

    sealed class Entry
    {
        public required string Key;
        public required Data ShellData;
        public bool Added;
        public bool LeftMenu;
        public long LastClick;
    }

    public Shell()
    {
        ShowInTaskbar = false;
        Text = "WSLg Tray";
        _ = Handle;
    }

    static IntPtr MakeIcon(string pixels)
    {
        // Only raw, fixed-size BGRA passes the boundary. Never load paths sent by clients.
        byte[] bytes = Convert.FromBase64String(pixels);
        if (bytes.Length != 32 * 32 * 4) throw new FormatException();
        using var bmp = new Bitmap(32, 32, PixelFormat.Format32bppArgb);
        var bits = bmp.LockBits(new Rectangle(0, 0, 32, 32), ImageLockMode.WriteOnly, bmp.PixelFormat);
        try { Marshal.Copy(bytes, 0, bits.Scan0, bytes.Length); }
        finally { bmp.UnlockBits(bits); }
        return bmp.GetHicon();
    }

    void Publish(Entry e)
    {
        if (e.Added && Shell_NotifyIcon(Modify, ref e.ShellData)) return;
        e.Added = Shell_NotifyIcon(Add, ref e.ShellData);
        if (!e.Added) e.Added = Shell_NotifyIcon(Modify, ref e.ShellData);
        if (e.Added && !Shell_NotifyIcon(SetVersion, ref e.ShellData))
        {
            Shell_NotifyIcon(Delete, ref e.ShellData);
            e.Added = false;
        }
        Program.Send(new { op = e.Added ? "shown" : "failed", key = e.Key });
    }

    public void Retry()
    {
        foreach (var e in icons.Values)
            if (!e.Added) Publish(e);
    }

    public void UpdateIcon(Packet p)
    {
        if (!ids.TryGetValue(p.Key, out int id))
        {
            if (icons.Count >= 128) return;
            do { id = nextId = nextId % 65535 + 1; } while (icons.ContainsKey(id));
            var guid = SHA256.HashData(Encoding.UTF8.GetBytes("WSLgTray:" + p.Identity));
            var data = new Data {
                Size = Marshal.SizeOf<Data>(), Window = Handle, Id = (uint)id, Version = 4,
                Flags = MessageFlag | IconFlag | TipFlag | GuidFlag | ShowTip,
                Callback = Callback, Guid = new Guid(guid.AsSpan(0, 16)), Info = "", InfoTitle = ""
            };
            icons.Add(id, new Entry { Key = p.Key, ShellData = data });
            ids.Add(p.Key, id);
        }
        Entry entry = icons[id];
        IntPtr old = entry.ShellData.Icon;
        entry.ShellData.Icon = MakeIcon(p.Pixels);
        entry.ShellData.Tip = p.Title.Length > 126 ? p.Title[..126] : p.Title;
        entry.LeftMenu = p.LeftMenu;
        Publish(entry);
        if (old != IntPtr.Zero) DestroyIcon(old);
    }

    public void RemoveIcon(string key)
    {
        if (!ids.Remove(key, out int id) || !icons.Remove(id, out var e)) return;
        if (requestedKey == key) { requestedKey = null; menu?.Close(); }
        Shell_NotifyIcon(Delete, ref e.ShellData);
        if (e.ShellData.Icon != IntPtr.Zero) DestroyIcon(e.ShellData.Icon);
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x0312 && Shortcuts.OnHotKey(m.WParam, m.LParam)) return; // WM_HOTKEY
        if (m.Msg == taskbarCreated && taskbarCreated != 0)
        {
            foreach (var e in icons.Values) { e.Added = false; Publish(e); }
        }
        if (m.Msg == Callback)
        {
            int id = (int)((m.LParam.ToInt64() >> 16) & 0xffff);
            if (!icons.TryGetValue(id, out var entry)) return;
            int action = (int)(m.LParam.ToInt64() & 0xffff);
            int x = (short)m.WParam.ToInt64(), y = (short)(m.WParam.ToInt64() >> 16);
            bool left = action is IconSelect or KeySelect;
            long now = Environment.TickCount64;
            if (left && now - entry.LastClick < SystemInformation.DoubleClickTime) return;
            if (left) entry.LastClick = now;
            if (action == ContextMenuMsg || (left && entry.LeftMenu))
            {
                requestTime = now;
                requestedKey = entry.Key;
                menuPoint = action == ContextMenuMsg ? Cursor.Position : new Point(x, y);
                Program.Send(new { op = "menu", key = entry.Key, x = menuPoint.X, y = menuPoint.Y });
            }
            else if (left || action == MiddleUp)
            {
                Program.Send(new { op = left ? "activate" : "secondary", key = entry.Key, x, y });
            }
            return;
        }
        base.WndProc(ref m);
    }

    static void Fill(ToolStripItemCollection items, Row[] rows, string key, int depth)
    {
        if (depth > 6) return;
        foreach (var row in rows.Take(150))
        {
            if (row.Separator) { items.Add(new ToolStripSeparator()); continue; }
            var item = new ToolStripMenuItem(row.Label.Replace("&", "&&")) {
                Enabled = row.Enabled, Checked = row.Checked
            };
            if (row.Children.Length > 0) Fill(item.DropDownItems, row.Children, key, depth + 1);
            else if (row.Enabled)
                item.Click += (_, _) => Program.Send(new { op = "click", key, id = row.Id });
            items.Add(item);
        }
    }

    public void ShowMenu(Packet p)
    {
        if (p.Key != requestedKey || !ids.ContainsKey(p.Key) ||
            Environment.TickCount64 - requestTime > 3500) return;
        menu?.Dispose();
        menu = new ContextMenuStrip();
        Fill(menu.Items, p.Rows, p.Key, 0);
        if (menu.Items.Count == 0) return;
        SetForegroundWindow(Handle);
        menu.Show(menuPoint);
        menu.Focus();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            foreach (var key in ids.Keys.ToArray()) RemoveIcon(key);
            menu?.Dispose();
            Shortcuts.Dispose();
        }
        base.Dispose(disposing);
    }
}
