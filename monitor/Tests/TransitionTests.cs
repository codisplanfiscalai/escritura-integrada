using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using Escriture.Monitor;

static class TransitionTests
{
    static void Require(bool ok, string message)
    {
        if (!ok) throw new InvalidDataException(message);
    }

    static void Sql(SqliteConnection db, string sql, params object[] values)
    {
        using var cmd = db.CreateCommand();
        cmd.CommandText = sql;
        for (int i = 0; i < values.Length; i++) cmd.Parameters.AddWithValue("$p"+i, values[i]);
        cmd.ExecuteNonQuery();
    }

    public static async Task Run(string dir, Profile profile)
    {
        byte[] xml = "<nota>teste</nota>"u8.ToArray();
        string hash = Content.Hash(xml);
        string previous = Path.Combine(dir, "sync.db");
        string current = Path.Combine(dir, "monitor.db");
        const string originToken = "origem-ficticia-preservada";
        using var legacy = new SqliteConnection(new SqliteConnectionStringBuilder {DataSource=previous, Pooling=false}.ToString());
        legacy.Open();
        // Colunas lidas do banco do Sync 0.5, incluindo recibos já entregues e bloqueios.
        Sql(legacy, """
            CREATE TABLE binding(id INTEGER PRIMARY KEY,url TEXT,company INTEGER,est TEXT);
            CREATE TABLE sync_options(id INTEGER PRIMARY KEY,installation TEXT,port INTEGER,api INTEGER,webhook INTEGER);
            CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT);
            CREATE TABLE processing(sha TEXT PRIMARY KEY,state TEXT);
            CREATE TABLE file_holds(sha TEXT PRIMARY KEY,reason TEXT);
            CREATE TABLE local_sources(id INTEGER PRIMARY KEY,name TEXT,channel TEXT,digest TEXT,active INTEGER);
            CREATE TABLE captures(sha TEXT,source TEXT);
            """);
        Sql(legacy,"INSERT INTO binding VALUES(1,$p0,$p1,$p2)",profile.Origin,profile.Binding.Company,profile.Binding.TaxId);
        Sql(legacy,"INSERT INTO sync_options VALUES(1,$p0,61002,1,0)",profile.Binding.Installation);
        Sql(legacy,"INSERT INTO local_sources VALUES(1,'ERP','api',$p0,1)",Content.Hash(Encoding.UTF8.GetBytes(originToken)));
        Sql(legacy,"INSERT INTO queue VALUES($p0,'nota.xml',$p1,NULL)",hash,xml);
        string delivered=Content.Hash("entregue"u8.ToArray()), protocol=new('a',32);
        Sql(legacy,"INSERT INTO queue VALUES($p0,'entregue.xml',NULL,$p1)",delivered,protocol);
        Sql(legacy,"INSERT INTO processing VALUES($p0,'disponivel')",delivered);
        Sql(legacy,"INSERT INTO captures VALUES($p0,'api:1')",delivered);
        string held=Content.Hash("bloqueado"u8.ToArray());
        Sql(legacy,"INSERT INTO queue VALUES($p0,'bloqueado.xml',$p1,NULL)",held,"bloqueado"u8.ToArray());
        Sql(legacy,"INSERT INTO file_holds VALUES($p0,'revisar')",held);
        using var queue=new Queue(current);
        try {
            queue.ImportSync(previous,profile with {Origin="https://outra.example"},default);
            throw new Exception("Aceitou vínculo estranho.");
        } catch (InvalidDataException) { }
        string bad = new('0',64);
        Sql(legacy,"INSERT INTO queue VALUES($p0,'erro.xml',$p1,NULL)",bad,xml);
        try {
            queue.ImportSync(previous,profile,default);
            throw new Exception("Aceitou bytes divergentes.");
        } catch (InvalidDataException) { }
        Require(queue.Recent().Count==0 && queue.Sources().Count==0,"Falha parcial alterou a fila.");
        Sql(legacy,"DELETE FROM queue WHERE sha=$p0",bad);
        Require(queue.ImportSync(previous,profile,default)==new Imported(1,1,1,1,61002),"Importação inicial.");
        Require(queue.ImportSync(previous,profile,default)==new Imported(0,0,1,0,61002),"Reimportação.");
        Require(queue.Recent().Count==2 && queue.Next()!.Hash==hash,"Recibo ou bloqueio retornou à transmissão.");

        int port;
        using (var probe=new TcpListener(IPAddress.Loopback,0)) {
            probe.Start();
            port=((IPEndPoint)probe.LocalEndpoint).Port;
        }
        string hook=queue.IssueSource("Webhook de teste","webhook");
        string ws=queue.IssueSource("Socket de teste","websocket");
        string secondFile=Path.Combine(dir,"empresa2.db");
        using var second=new Queue(secondFile);
        string other=second.IssueSource("ERP de outra empresa","api");
        await using var receiver=new LocalReceiver(_=>{});
        using var ct=new CancellationTokenSource(TimeSpan.FromSeconds(25));
        await receiver.Configure([current,secondFile],port,ct.Token);
        using var http=new HttpClient {BaseAddress=new Uri($"http://127.0.0.1:{port}")};
        async Task<HttpResponseMessage> Call(HttpMethod method,string path,string token,HttpContent? body=null,bool webhook=false)
        {
            using var request=new HttpRequestMessage(method,path) {Content=body};
            if(webhook) request.Headers.Add("X-Webhook-Token",token);
            else request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",token);
            return await http.SendAsync(request,ct.Token);
        }
        using(var res=await Call(HttpMethod.Get,"/v1/recibos/"+delivered,originToken))
            Require(res.StatusCode==HttpStatusCode.OK && (await res.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("protocolo_escritura").GetString()==protocol,"Recibo migrado por origem.");
        using(var res=await Call(HttpMethod.Get,"/v1/recibos/"+delivered,other))
            Require(res.StatusCode==HttpStatusCode.NotFound,"Vazamento de recibo entre empresas.");
        using(var res=await Call(HttpMethod.Post,"/v1/arquivos?filename=nota.xml",originToken,new ByteArrayContent(xml)))
            Require(res.StatusCode==HttpStatusCode.Accepted && (await res.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("duplicado").GetBoolean(),"Reenvio do ERP.");
        var json=new {filename="nota.xml",content_base64=Convert.ToBase64String(xml)};
        using(var res=await Call(HttpMethod.Post,"/webhooks/arquivos",hook,JsonContent.Create(json),true))
            Require(res.StatusCode==HttpStatusCode.Accepted,"Webhook JSON.");
        using(var res=await Call(HttpMethod.Get,"/webhooks/recibos/"+hash,hook,null,true))
            Require(res.StatusCode==HttpStatusCode.OK,"Recibo de webhook.");
        using(var res=await Call(HttpMethod.Post,"/v1/arquivos?filename=nota.xml",hook,new ByteArrayContent(xml)))
            Require(res.StatusCode==HttpStatusCode.Unauthorized,"Token usado fora do canal.");
        using var socket=new ClientWebSocket();
        socket.Options.SetRequestHeader("Authorization","Bearer "+ws);
        await socket.ConnectAsync(new Uri($"ws://127.0.0.1:{port}/v1/arquivos/ws"),ct.Token);
        async Task<int> Frame()
        {
            await socket.SendAsync(JsonSerializer.SerializeToUtf8Bytes(json), WebSocketMessageType.Text,true,ct.Token);
            byte[] frame=new byte[2048]; using var output=new MemoryStream();
            WebSocketReceiveResult part;
            do {
                part=await socket.ReceiveAsync(new ArraySegment<byte>(frame),ct.Token);
                output.Write(frame,0,part.Count);
            } while(!part.EndOfMessage);
            using var reply=JsonDocument.Parse(output.ToArray());
            return reply.RootElement.GetProperty("status").GetInt32();
        }
        Require(await Frame()==202,"WebSocket não recebeu o arquivo.");
        queue.RevokeSource(queue.Sources().Single(s=>s.Channel=="websocket").Id);
        Require(await Frame()==401,"Sessão WebSocket conservou a credencial revogada.");
        await socket.CloseAsync(WebSocketCloseStatus.NormalClosure,"",ct.Token);
        queue.RevokeSource(queue.Sources().Single(s=>s.Channel=="api").Id);
        queue.ImportSync(previous,profile,default);
        using(var res=await Call(HttpMethod.Get,"/v1/recibos/"+hash,originToken))
            Require(res.StatusCode==HttpStatusCode.Unauthorized,"Reimportação reativou origem revogada.");
        Require(queue.Recent().Count==2 && second.Recent().Count==0,"Arquivos duplicados ou cruzados entre empresas.");
        Console.WriteLine("Transição atômica, API, webhook, WebSocket, revogação e isolamento entre empresas OK.");
    }
}
