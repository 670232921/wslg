using System.Text;
using System.Text.Json;

internal sealed class Row
{
    public int Id { get; set; }
    public string Label { get; set; } = "";
    public bool Enabled { get; set; } = true;
    public bool Checked { get; set; }
    public bool Separator { get; set; }
    public Row[] Children { get; set; } = [];
}

internal sealed class Packet
{
    public string Op { get; set; } = "";
    public string Key { get; set; } = "";
    public string Identity { get; set; } = "";
    public string Title { get; set; } = "";
    public string[]? Shortcuts { get; set; }
    public string App { get; set; } = "";
    public string Body { get; set; } = "";
    public uint Id { get; set; }
    public int Timeout { get; set; }
    public bool Silent { get; set; }
    public bool Transient { get; set; }
    public string Pixels { get; set; } = "";
    public bool LeftMenu { get; set; }
    public Row[] Rows { get; set; } = [];
}

internal static class Program
{
    static readonly JsonSerializerOptions Json = new() { PropertyNameCaseInsensitive = true };
    static readonly StreamWriter Output = new(Console.OpenStandardOutput(), new UTF8Encoding(false))
        { AutoFlush = true, NewLine = "\n" };

    public static void Send(object data)
    {
        try { Output.WriteLine(JsonSerializer.Serialize(data)); }
        catch (IOException) { Application.ExitThread(); }
    }

    [STAThread]
    static void Main()
    {
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        using var shell = new Shell();
        using var toasts = new Toasts(shell);
        using var retry = new System.Windows.Forms.Timer { Interval = 5000, Enabled = true };
        retry.Tick += (_, _) => shell.Retry();
        var reader = new Thread(() => {
            try
            {
                using var input = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8);
                while (input.ReadLine() is string line)
                {
                    if (line.Length > 262144) continue;
                    Packet? packet;
                    try { packet = JsonSerializer.Deserialize<Packet>(line, Json); }
                    catch (JsonException) { continue; }
                    if (packet == null || string.IsNullOrEmpty(packet.Key)) continue;
                    shell.BeginInvoke(() => {
                        try
                        {
                            switch (packet.Op)
                            {
                                case "x11-dispatched": shell.Shortcuts.Confirm(packet.Key, packet.Id); break;
                                case "x11-grabs": shell.Shortcuts.Apply(shell.Handle, packet.Shortcuts); break;
                                case "notify": toasts.Show(packet); break;
                                case "withdraw": toasts.Remove(packet.Id, packet.Key); break;
                                case "icon": shell.UpdateIcon(packet); break;
                                case "remove": shell.RemoveIcon(packet.Key); break;
                                case "menu": shell.ShowMenu(packet); break;
                            }
                        }
                        catch (Exception) { Send(new { op = "invalid", key = packet.Key }); }
                    });
                }
            }
            catch (IOException) { }
            finally
            {
                try { shell.BeginInvoke(Application.ExitThread); }
                catch (InvalidOperationException) { }
            }
        }) { IsBackground = true };
        reader.Start();
        Send(new { op = "ready", allow = shell.Shortcuts.Allowed });
        Application.Run();
    }
}
