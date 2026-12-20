using Durango.Offline;
using Messages;

namespace DurangoTestClient;

// A successful HTTP session is not proof that the game socket was authenticated.
internal static class AuthenticatedSession
{
    internal static bool Login(Connection connection, string id, string token,
        string device, Func<bool> aborted)
    {
        bool welcomed = false, rejected = false;
        connection.Recv<Welcome>((message, _) =>
        {
            welcomed = message.UserId == id;
            rejected = !welcomed;
        });
        connection.Recv<Messages.Error>((_, _) => rejected = true);
        connection.Send(new Auth { EntityId = id, SessionToken = token,
            ClientVersion = "5.2.1", DeviceModel = device });
        long deadline = Environment.TickCount64 + 5000;
        while (Environment.TickCount64 < deadline)
        {
            connection.Process();
            if (rejected || aborted() || !connection.Connected()) break;
            if (welcomed) return true;
            Thread.Sleep(10);
        }
        Console.Error.WriteLine("[auth] Missing or rejected Welcome. Stopping before Ready.");
        return false;
    }
}
