using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

// Optional host-only focus hint. The peer never supplies window titles or HWNDs.
internal sealed class RemoteFocus : IDisposable
{
    readonly System.Windows.Forms.Timer retry = new() { Interval = 50 };
    string[] titles = [];
    IntPtr previous;
    long expires;
    uint pending;
    bool confirmed;

    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr h, int cmd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetClassName(IntPtr h, StringBuilder name, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetWindowText(IntPtr h, StringBuilder text, int size);
    delegate bool InspectWindow(IntPtr h, IntPtr parameter);
    [DllImport("user32.dll")] static extern bool EnumWindows(InspectWindow inspect, IntPtr parameter);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h, int attr,
                                                                  out int value, int size);

    public RemoteFocus() => retry.Tick += (_, _) => TryActivate();

    public void Begin(uint sequence, string[]? hints)
    {
        retry.Stop();
        titles = hints ?? [];
        pending = sequence;
        confirmed = false;
        previous = GetForegroundWindow();
        expires = Environment.TickCount64 + 1400;
    }

    public void Confirm(uint sequence)
    {
        if (pending != sequence || confirmed || titles.Length == 0) return;
        confirmed = true;
        retry.Start();
        TryActivate();
    }

    internal static bool Matches(string text, string[] hints)
    {
        // Allow the common unread-count prefix, but never a substring match.
        if (text.StartsWith('(') || text.StartsWith('['))
        {
            int end = text.IndexOf(text[0] == '(' ? ')' : ']');
            if (end > 1 && text[1..end].All(char.IsAsciiDigit))
                text = text[(end + 1)..].TrimStart();
        }
        return hints.Contains(text, StringComparer.OrdinalIgnoreCase);
    }

    bool IsCandidate(IntPtr h)
    {
        if (!IsWindowVisible(h)) return false;
        var buf = new StringBuilder(512);
        if (GetClassName(h, buf, buf.Capacity) == 0 || buf.ToString() != "RAIL_WINDOW") return false;
        if (DwmGetWindowAttribute(h, 14, out int cloaked, 4) == 0 && cloaked != 0) return false;
        GetWindowThreadProcessId(h, out uint pid);
        try
        {
            using var proc = Process.GetProcessById((int)pid);
            if (!proc.ProcessName.Equals("msrdc", StringComparison.OrdinalIgnoreCase)) return false;
        }
        catch (Exception) { return false; }
        int length = GetWindowText(h, buf, buf.Capacity);
        return length > 0 && length < buf.Capacity - 1 && Matches(buf.ToString(), titles);
    }

    void TryActivate()
    {
        var current = GetForegroundWindow();
        if (Environment.TickCount64 >= expires || (current != IntPtr.Zero && current != previous))
        {
            retry.Stop();
            return;
        }
        IntPtr target = IntPtr.Zero;
        EnumWindows((h, _) => {
            if (!IsCandidate(h)) return true;
            if (target != IntPtr.Zero) { target = IntPtr.Zero; return false; }
            target = h;
            return true;
        }, IntPtr.Zero);
        if (target == IntPtr.Zero || current != GetForegroundWindow()) return;
        if (IsIconic(target)) ShowWindowAsync(target, 9); // SW_RESTORE
        if (target != current) SetForegroundWindow(target);
        if (GetForegroundWindow() == target && !IsIconic(target)) retry.Stop();
    }

    public void Dispose() => retry.Dispose();
}
