using System.Runtime.InteropServices;
using System.Text.Json;

// Only the Windows policy defines the keys that can be reserved. The peer
// reports which of those names have a live X11 root grab.
internal sealed class Hotkeys : IDisposable
{
    internal readonly record struct Chord(uint Modifiers, uint Key, string[]? Focus = null);
    const uint NoRepeat = 0x4000;
    const int FirstId = 0x4700;
    readonly Dictionary<string, Chord> allowed;
    readonly Dictionary<int, string> active = new();
    readonly Action<object> send;
    readonly RemoteFocus focus = new();
    IntPtr window;
    uint sequence;
    string? pending;

    [DllImport("user32.dll", SetLastError = true)]
    static extern bool RegisterHotKey(IntPtr h, int id, uint mods, uint key);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr h, int id);

    public Hotkeys() : this(ReadPolicy(), Program.Send) { }

    internal Hotkeys(Dictionary<string, Chord> policy, Action<object> output)
    {
        allowed = policy;
        send = output;
    }

    public string[] Allowed => allowed.Keys.ToArray();

    static Dictionary<string, Chord> ReadPolicy()
    {
        try
        {
            string file = Path.Combine(Environment.GetFolderPath(
                Environment.SpecialFolder.LocalApplicationData), "WSLgTray", "shortcuts.json");
            if (new FileInfo(file) is not { Exists: true, Length: <= 8192 }) return new();
            return Parse(File.ReadAllText(file));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException)
        {
            return new();
        }
    }

    internal static Dictionary<string, Chord> Parse(string json)
    {
        var result = new Dictionary<string, Chord>(StringComparer.Ordinal);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("allow", out var list)
            || list.ValueKind != JsonValueKind.Array || list.GetArrayLength() > 32) return result;
        foreach (var value in list.EnumerateArray())
        {
            if (value.ValueKind != JsonValueKind.String) continue;
            string name = value.GetString()!;
            string key = name;
            uint mods = 0;
            if (key.StartsWith("Ctrl+", StringComparison.Ordinal)) { mods |= 2; key = key[5..]; }
            if (key.StartsWith("Alt+", StringComparison.Ordinal)) { mods |= 1; key = key[4..]; }
            if (key.StartsWith("Shift+", StringComparison.Ordinal)) { mods |= 4; key = key[6..]; }
            if (mods != 0 && key.Length == 1 && key[0] is (>= 'A' and <= 'Z') or (>= '0' and <= '9'))
                result[name] = new(mods, key[0]);
            else if (key.StartsWith('F') && uint.TryParse(key.AsSpan(1), out uint f)
                     && f is >= 1 and <= 24 and not 12 && key == $"F{f}")
                result[name] = new(mods, 0x70 + f - 1);
        }
        if (root.TryGetProperty("focus", out var rules) && rules.ValueKind == JsonValueKind.Object)
        {
            foreach (var rule in rules.EnumerateObject())
            {
                if (!result.TryGetValue(rule.Name, out var chord) ||
                    rule.Value.ValueKind != JsonValueKind.Array || rule.Value.GetArrayLength() > 8)
                    continue;
                var titles = rule.Value.EnumerateArray().Where(v => v.ValueKind == JsonValueKind.String)
                    .Select(v => v.GetString()!).Where(s => s.Length is > 0 and <= 256).ToArray();
                result[rule.Name] = chord with { Focus = titles };
            }
        }
        return result;
    }

    public void Apply(IntPtr hwnd, string[]? requested)
    {
        if (window != hwnd) Clear();
        window = hwnd;
        int id = FirstId;
        foreach (var (name, chord) in allowed)
        {
            id++;
            bool needed = requested is { Length: <= 32 } && Array.IndexOf(requested, name) >= 0;
            if (needed == active.ContainsKey(id)) continue;
            if (!needed)
            {
                UnregisterHotKey(window, id);
                active.Remove(id);
                if (pending == name) { pending = null; focus.Begin(0, null); }
                send(new { op = "shortcut-status", status = "released", shortcut = name });
            }
            else if (RegisterHotKey(window, id, chord.Modifiers | NoRepeat, chord.Key))
            {
                active[id] = name;
                send(new { op = "shortcut-status", status = "registered", shortcut = name });
            }
            else
                send(new { op = "shortcut-status", status = "unavailable", shortcut = name,
                           error = Marshal.GetLastWin32Error() });
        }
    }

    public bool OnHotKey(IntPtr id, IntPtr info)
    {
        if (!active.TryGetValue(unchecked((int)id.ToInt64()), out var name)) return false;
        var chord = allowed[name];
        if ((info.ToInt64() >> 16) != chord.Key || (info.ToInt64() & 15) != chord.Modifiers)
            return false;
        pending = name;
        focus.Begin(++sequence, chord.Focus);
        send(new { op = "x11-activate", shortcut = name, id = sequence });
        return true;
    }

    public void Confirm(string name, uint id)
    {
        if (name == pending && id == sequence) focus.Confirm(id);
    }

    void Clear()
    {
        pending = null;
        focus.Begin(0, null);
        foreach (int id in active.Keys) UnregisterHotKey(window, id);
        active.Clear();
    }

    public void Dispose()
    {
        Clear();
        focus.Dispose();
    }
}
