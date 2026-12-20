using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;

namespace DurangoTestClient;

// Local-only checks for the isolated development container.
internal static class DevelopmentChecks
{
    public static int Run(string command)
    {
        using var http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
        {
            BaseAddress = new Uri("http://127.0.0.1:8190/"),
            Timeout = TimeSpan.FromSeconds(3)
        };
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(4));
        try
        {
            if (command == "--account-check")
            {
                // Receive the temporary test credentials via stdin, never via argv.
                string id = Console.ReadLine() ?? "";
                string pin = Console.ReadLine() ?? "";
                bool register = id.Length == 0;
                using var form = new FormUrlEncodedContent(new Dictionary<string, string>
                    { ["id"] = id, ["pin"] = pin, ["name"] = "RestartQA" });
                using var response = http.PostAsync(register ? "id/register" : "id/login", form).GetAwaiter().GetResult();
                response.EnsureSuccessStatusCode();
                var result = JsonNode.Parse(response.Content.ReadAsStringAsync().GetAwaiter().GetResult());
                if (result?["ok"]?.GetValue<bool>() != true || result["bound"]?.GetValue<bool>() != true)
                    return 1;
                if (!register && result["id"]?.GetValue<string>() != id) return 1;
                Console.WriteLine(result.ToJsonString());
                return 0;
            }

            using var knock = http.GetAsync("knock", timeout.Token).GetAwaiter().GetResult();
            knock.EnsureSuccessStatusCode();
            if (command == "--health-check") return 0;
            foreach (int port in new[] { 8191, 8192 })
            {
                using var tcp = new TcpClient();
                tcp.ConnectAsync(IPAddress.Loopback, port, timeout.Token).AsTask().GetAwaiter().GetResult();
            }
            using var udp = new UdpClient();
            udp.Connect(IPAddress.Loopback, 8191);
            udp.Send("Knock:readiness"u8);
            return udp.ReceiveAsync(timeout.Token).AsTask().GetAwaiter().GetResult().Buffer.Length > 0 ? 0 : 1;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine($"{command} failed ({error.GetType().Name})");
            return 1;
        }
    }
}
