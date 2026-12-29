using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Xml.Linq;
using Microsoft.Toolkit.Uwp.Notifications;
using Windows.UI.Notifications;
using XmlDocument = Windows.Data.Xml.Dom.XmlDocument;

internal sealed class Toasts : IDisposable
{
    const string Group = "WSLg";
    readonly Control owner;
    readonly Dictionary<uint, Active> entries = new();
    readonly System.Windows.Forms.Timer timer = new() { Interval = 8000 };
    readonly ToastNotifierCompat? notifier;
    sealed record Active(string Key, ToastNotification Toast, int Count, long Start, bool Transient);

    public Toasts(Control owner)
    {
        this.owner = owner;
        try
        {
            ToastNotificationManagerCompat.OnActivated += Activated;
            notifier = ToastNotificationManagerCompat.CreateToastNotifier();
            timer.Tick += (_, _) => Reconcile();
            timer.Start();
            Status(notifier.Setting.ToString());
        }
        catch (Exception error) { Status($"init 0x{error.HResult:X8}"); }
    }

    static void Status(string value) => Program.Send(new { op = "toast-status", status = value });
    static string Tag(uint id) => id.ToString("x8");

    void Dispatch(Action action)
    {
        try { if (!owner.IsDisposed) owner.BeginInvoke(action); }
        catch (InvalidOperationException) { }
    }

    void Activated(ToastNotificationActivatedEventArgsCompat args)
    {
        var argument = args.Argument;
        Dispatch(() => {
            if (!ParseAction(argument, out var id, out var key, out var action) ||
                !entries.TryGetValue(id, out var entry) || entry.Key != key ||
                action > entry.Count) return;
            Program.Send(new { op = "invoke", id, key, action });
        });
    }

    internal static bool ParseAction(string? argument, out uint id, out string key, out int action)
    {
        id = 0; key = ""; action = -1;
        var fields = argument?.Split(':');
        if (fields is not [_, _, _] || !uint.TryParse(fields[0], out id) ||
            fields[1].Length != 32 || !int.TryParse(fields[2], out action) || action < 0) return false;
        key = fields[1];
        return true;
    }

    static string? Logo(string raw)
    {
        if (raw.Length == 0) return null;
        try
        {
            var bytes = Convert.FromBase64String(raw);
            if (bytes.Length != 32 * 32 * 4) return null;
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                      "WSLgTray", "Icons");
            Directory.CreateDirectory(dir);
            string name = Convert.ToHexString(SHA256.HashData(bytes))[..24] + ".png";
            string path = Path.Combine(dir, name);
            if (!File.Exists(path))
            {
                if (Directory.EnumerateFiles(dir, "*.png").Take(64).Count() >= 64) return null;
                using var image = new Bitmap(32, 32, PixelFormat.Format32bppArgb);
                var bits = image.LockBits(new Rectangle(0,0,32,32), ImageLockMode.WriteOnly, image.PixelFormat);
                try { Marshal.Copy(bytes, 0, bits.Scan0, bytes.Length); }
                finally { image.UnlockBits(bits); }
                image.Save(path, ImageFormat.Png);
            }
            return new Uri(path).AbsoluteUri;
        }
        catch (Exception) { return null; }
    }

    // Only display strings cross into the XML. No client paths, markup or executable URIs.
    internal static string Payload(Packet p)
    {
        string Handle(int action) => $"{p.Id}:{p.Key}:{action}";
        var contents = new XElement("binding", new XAttribute("template", "ToastGeneric"),
                                   new XElement("text", p.Title));
        if (p.Body.Length != 0) contents.Add(new XElement("text", p.Body));
        if (p.App.Length != 0 && p.App != p.Title)
            contents.Add(new XElement("text", new XAttribute("placement", "attribution"), p.App));
        string? icon = Logo(p.Pixels);
        if (icon != null)
            contents.Add(new XElement("image", new XAttribute("placement", "appLogoOverride"),
                                      new XAttribute("src", icon)));
        var toast = new XElement("toast", new XAttribute("launch", Handle(0)),
                                new XElement("visual", contents));
        if (p.Rows.Length > 0)
            toast.Add(new XElement("actions", p.Rows.Take(5).Select(row =>
                new XElement("action", new XAttribute("content", row.Label),
                             new XAttribute("arguments", Handle(row.Id))))));
        if (p.Silent) toast.Add(new XElement("audio", new XAttribute("silent", true)));
        return toast.ToString(SaveOptions.DisableFormatting);
    }

    public void Show(Packet p)
    {
        try
        {
            if (notifier == null) throw new InvalidOperationException();
            var xml = new XmlDocument();
            xml.LoadXml(Payload(p));
            var toast = new ToastNotification(xml) { Group = Group, Tag = Tag(p.Id) };
            if (p.Timeout > 0)
                toast.ExpirationTime = DateTimeOffset.Now.AddMilliseconds(p.Timeout);
            uint id = p.Id;
            string key = p.Key;
            var active = new Active(key, toast, p.Rows.Length, Environment.TickCount64, p.Transient);
            entries[id] = active;
            toast.Failed += (_, args) => {
                var code = args.ErrorCode.HResult;
                Dispatch(() => {
                    Status($"failed 0x{code:X8}");
                    Dismiss(id, key, 4, true);
                });
            };
            toast.Dismissed += (_, args) => {
                // Normal banner timeout does not remove a persistent notification from history.
                var reason = args.Reason;
                if (reason == ToastDismissalReason.TimedOut && active.Transient)
                    Dispatch(() => Dismiss(id, key, 1, true));
            };
            notifier.Show(toast);
        }
        catch (Exception error)
        {
            Status($"show 0x{error.HResult:X8}");
            Remove(p.Id, p.Key);
            Program.Send(new { op = "dismiss", id = p.Id, key = p.Key, reason = 4 });
        }
    }

    public void Remove(uint id, string key)
    {
        if (!entries.TryGetValue(id, out var entry) || entry.Key != key) return;
        entries.Remove(id);
        try { notifier?.Hide(entry.Toast); }
        catch (Exception) { }
        try { ToastNotificationManagerCompat.History.Remove(Tag(id), Group); }
        catch (Exception error) { Status($"remove 0x{error.HResult:X8}"); }
    }

    void Dismiss(uint id, string key, int reason, bool hide)
    {
        if (!entries.TryGetValue(id, out var entry) || entry.Key != key) return;
        if (hide) Remove(id, key);
        else entries.Remove(id);
        Program.Send(new { op = "dismiss", id, key, reason });
    }

    void Reconcile()
    {
        if (entries.Count == 0) return;
        try
        {
            var tags = ToastNotificationManagerCompat.History.GetHistory()
                .Where(t => t.Group == Group).Select(t => t.Tag).ToHashSet();
            foreach (var (id, e) in entries.ToArray())
                if (Environment.TickCount64 - e.Start > 10000 && !tags.Contains(Tag(id)))
                    Dismiss(id, e.Key, 2, false);
        }
        catch (Exception) { /* Enumeration can be unavailable during an Explorer restart. */ }
    }

    public void Dispose()
    {
        timer.Dispose();
        if (notifier != null) ToastNotificationManagerCompat.OnActivated -= Activated;
    }
}
