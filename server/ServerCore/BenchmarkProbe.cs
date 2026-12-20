using System.Diagnostics;
using System.Text.Json;

namespace DurangoServer.Core;

// Optional local telemetry. Only used by disposable benchmark containers.
internal sealed class BenchmarkProbe : IDisposable
{
    private readonly StreamWriter output = new("/tmp/durango-ticks.jsonl");
    private readonly Process process = Process.GetCurrentProcess();
    private readonly List<int[]> ticks = new(160);
    private long last = Stopwatch.GetTimestamp();
    private long window;
    private long sleep;
    private int save, files;

    public static BenchmarkProbe? Open() =>
        OperatingSystem.IsLinux() && Environment.GetEnvironmentVariable("DURANGO_BENCH") == "1"
            ? new BenchmarkProbe() : null;

    private static int Us(long delta) => (int)(delta * 1e6 / Stopwatch.Frequency);
    public void Slept(long start) => sleep = Stopwatch.GetTimestamp() - start;
    public void Saved(long start, int count)
    {
        save = Us(Stopwatch.GetTimestamp() - start);
        files = count;
    }

    public void EndTick(int online)
    {
        long now = Stopwatch.GetTimestamp();
        ticks.Add([Us(now - last), Us(now - last - sleep), save, files]);
        sleep = save = files = 0;
        last = now;
        if (now - window < Stopwatch.Frequency) return;
        window = now;
        process.Refresh();
        output.WriteLine(JsonSerializer.Serialize(new {
            ms = now * 1000.0 / Stopwatch.Frequency, online,
            cpu = process.TotalProcessorTime.TotalMilliseconds,
            rss = process.WorkingSet64, heap = GC.GetTotalMemory(false),
            gc = new[] { GC.CollectionCount(0), GC.CollectionCount(1), GC.CollectionCount(2) },
            pause = GC.GetTotalPauseDuration().TotalMilliseconds, ticks
        }));
        output.Flush();
        ticks.Clear();
    }

    public void Dispose() { output.Dispose(); process.Dispose(); }
}
