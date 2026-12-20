using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using Durango.Offline;
using Durango.Utils;
using Messages;

namespace DurangoTestClient;

// Fixed loopback only. One event loop pumps all sockets. At most one outstanding
// request per kind per client, because inventory replies do not carry request IDs.
internal static class Capacity
{
    static double Now => Stopwatch.GetTimestamp() * 1000.0 / Stopwatch.Frequency;
    static readonly HttpClient Http = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
        { BaseAddress = new Uri("http://127.0.0.1:8190/"), Timeout = TimeSpan.FromSeconds(8) };

    static JsonNode Post(string path, Dictionary<string,string> fields)
    {
        using var data = new FormUrlEncodedContent(fields);
        using var response = Http.PostAsync(path, data).GetAwaiter().GetResult();
        response.EnsureSuccessStatusCode();
        return JsonNode.Parse(response.Content.ReadAsStringAsync().GetAwaiter().GetResult());
    }

    static string Register(int i)
    {
        string pin = RandomNumberGenerator.GetInt32(10000000, 100000000).ToString();
        string name = "qa" + Guid.NewGuid().ToString("N")[..7];
        var reg = Post("id/register", new() { ["name"] = name, ["pin"] = pin });
        if (!reg["bound"].GetValue<bool>()) throw new Exception("binding");
        string id = reg["id"].GetValue<string>();
        string player = CreateCharacterCheck.CreatePlayer("127.0.0.1", 8190, name, false, "{}");
        var info = Post("id/login", new() { ["id"] = id, ["pin"] = pin });
        if (string.IsNullOrEmpty(player) || info["id"]?.GetValue<string>() != id ||
            info["bound"]?.GetValue<bool>() != true ||
            info["characters"]?[0]?["entity_id"]?.GetValue<string>() != player)
            throw new Exception("ownership");
        return player;
    }

    sealed class Actor
    {
        public readonly string Id;
        public readonly Connection Link;
        public readonly HashSet<string> Seen = new();
        public int Errors;
        public bool Ready;
        public double Next;
        readonly double[] pending = new double[3];
        int sequence;
        string chat;
        public List<int>[] Latency = [new(), new(), new()];
        public int[] Sent = new int[3];

        void Receive(int kind)
        {
            if (pending[kind] == 0) return;
            Latency[kind].Add((int)((Now - pending[kind]) * 1000));
            pending[kind] = 0;
        }

        public Actor(string id)
        {
            Id = id;
            string token = SessionClient.FetchRaw("127.0.0.1", 8190,
                JsonSerializer.Serialize(new { appear_player = new { entity_id = id } }));
            if (string.IsNullOrWhiteSpace(token)) throw new Exception("session");
            var socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
            socket.Connect(IPAddress.Loopback, 8191);
            Link = new Connection(socket);
            Link.Recv<Abort>((_, _) => Errors++);
            Link.Recv<Inventory>((_, _) => { Ready = true; Receive(0); });
            Link.Recv<Move>((m, _) => { if (m.EntityId == Id) Receive(1); });
            Link.Recv<AppearPlayer>((m, _) => { if (!string.IsNullOrEmpty(m.EntityId) && m.EntityId != Id) Seen.Add(m.EntityId); });
            Link.Recv<SayInExclusiveChannel>((m, _) =>
            {
                if (m.Message.Body is RadioTalk t && t.Text == chat) Receive(2);
            });
            Link.StartReceive();
            if (!AuthenticatedSession.Login(Link, id, token, "Capacity", () => Errors > 0))
                throw new Exception("auth");
            Link.Send(default(Ready));
        }

        void Send<T>(int kind, T message)
        {
            if (pending[kind] != 0) return;
            Sent[kind]++;
            pending[kind] = Now;
            if (!Link.Send(message)) pending[kind] = 0;
        }

        public void Step()
        {
            if (Now < Next) return;
            Next += 1000;
            Send(0, default(GetInventory));
            Send(1, new Move { EntityId = Id, Movements = [new Movement {
                MotionName = "Barehand_Walk", MotionOption = 5, PlaybackRate = 1f, RotSpeed = 540f,
                Path = [new Location { Position = new WorldPosition(25600 + (sequence % 2) * 40, 25600),
                    Time = Times.UnixTimeNow() }] }] });
            if (sequence++ % 4 == 0 && pending[2] == 0)
            {
                chat = "qa" + Id + "-" + sequence;
                Send(2, new SayInExclusiveChannel { ChannelType = Shared.Chat.ChannelType.Region,
                    Message = new Message_ { EntityId = Id, Body = new RadioTalk { Text = chat }, Time = Times.UnixTimeNow() } });
            }
        }
        public bool Busy => pending.Any(x => x != 0);
    }

    public static int Run(string[] args)
    {
        if (args.Length != 5 || !File.Exists("/.dockerenv") ||
            System.Net.NetworkInformation.NetworkInterface.GetAllNetworkInterfaces().Any(n => n.Name != "lo"))
            return 2;
        int n = int.Parse(args[1]), warm = int.Parse(args[2]), seconds = int.Parse(args[3]), repeats = int.Parse(args[4]);
        if (n is < 0 or > 100 || warm is < 2 or > 60 || seconds is < 4 or > 120 || repeats is < 2 or > 5) return 2;
        using var self = Process.GetCurrentProcess();
        var users = new List<Actor>();
        void Pump()
        {
            foreach (var u in users) u.Link.Process();
            Thread.Sleep(2);
        }
        var output = Console.Out;
        Console.SetOut(TextWriter.Null);
        void Emit(object value) => output.WriteLine("BENCH " + JsonSerializer.Serialize(value));
        string phase = "registration";
        int registered = 0;
        try
        {
            var ids = new HashSet<string>();
            for (int i = 0; i < n; i++)
            {
                if (!ids.Add(Register(i))) throw new Exception("duplicate");
                registered++;
            }
            phase = "authentication";
            foreach (string id in ids) { users.Add(new Actor(id)); Pump(); }
            double limit = Now + 5000;
            while (users.Any(u => !u.Ready) && Now < limit) Pump();
            if (users.Any(u => !u.Ready)) throw new Exception("ready");
            phase = "load";
            for (int round = 0; round <= repeats; round++)
            {
                int duration = round == 0 ? warm : seconds;
                double start = Now, cpu = self.TotalProcessorTime.TotalMilliseconds;
                for (int i = 0; i < n; i++)
                {
                    var u = users[i];
                    u.Next = start + (i + .5) * 900 / n;
                    u.Sent = new int[3];
                    u.Latency = [new(), new(), new()];
                }
                while (Now < start + duration * 1000)
                {
                    foreach (var u in users) u.Step();
                    Pump();
                }
                double end = Now;
                limit = end + 1500;
                while (users.Any(u => u.Busy) && Now < limit) Pump();
                self.Refresh();
                Emit(new { n, round, start, end, registered, auth = users.Count,
                    disconnected = users.Count(u => !u.Link.Connected()), errors = users.Sum(u => u.Errors),
                    seen = users.Sum(u => u.Seen.Count), genCpuMs = self.TotalProcessorTime.TotalMilliseconds - cpu,
                    genRss = self.WorkingSet64, genEnd = Now,
                    sent = Enumerable.Range(0,3).Select(k => users.Sum(u => u.Sent[k])),
                    latencyUs = Enumerable.Range(0,3).Select(k => users.SelectMany(u => u.Latency[k])) });
                if (users.Any(u => u.Busy || !u.Link.Connected())) return 1;
            }
            return 0;
        }
        catch (Exception e)
        {
            Emit(new { n, phase, registered, auth = users.Count, failure = e.GetType().Name });
            return 1;
        }
        finally
        {
            foreach (var u in users) u.Link.Close();
            Console.SetOut(output);
        }
    }
}
