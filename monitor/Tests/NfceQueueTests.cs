using System.Net.Http.Json;
using System.Text;
using System.Xml;
using Microsoft.Data.Sqlite;
using Escriture.Monitor;

static class NfceQueueTests
{
    static void Check(bool ok,string message)
    {
        if (!ok) throw new InvalidDataException(message);
    }
    static string Key(string establishment, int number)
    {
        string prefix="292601"+establishment+"65001"+number.ToString("D18");
        int sum=0;
        for(int i=0;i<prefix.Length;i++) sum+=(prefix[42-i]-'0')*(i%8+2);
        int r=sum%11;
        return prefix+(r<2?0:11-r);
    }
    static byte[] Original(string key,string est) => Encoding.UTF8.GetBytes($"""
        <?xml version="1.0" encoding="UTF-8"?>
        <nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
          <NFe><infNFe Id="NFe{key}" versao="4.00"><ide><mod>65</mod><tpAmb>1</tpAmb><dhEmi>2026-01-02T13:30:00-03:00</dhEmi></ide><emit><CNPJ>{est}</CNPJ></emit></infNFe></NFe>
          <protNFe><infProt><tpAmb>1</tpAmb><chNFe>{key}</chNFe><nProt>1234567</nProt><cStat>100</cStat></infProt></protNFe>
        </nfeProc>
        """);
    static long Length(string path,string sha)
    {
        using var db=new SqliteConnection(new SqliteConnectionStringBuilder {DataSource=path}.ToString());
        db.Open();
        using var q=db.CreateCommand();
        q.CommandText="SELECT COALESCE(length(data),0) FROM files WHERE hash=$hash";
        q.Parameters.AddWithValue("$hash",sha);
        return (long)q.ExecuteScalar()!;
    }
    static void Refuses(Action fn)
    {
        try { fn(); }
        catch(Exception ex) when(ex is InvalidDataException or IOException or XmlException) { return; }
        throw new Exception("Conteúdo ou estado inválido aceito.");
    }
    public static async Task Run(string root,Profile p)
    {
        const string protocol="cccccccccccccccccccccccccccccccc";
        for(int i=0;i<3;i++)
        {
            string est=p.Binding.TaxId, key=Key(est,i);
            string path=Path.Combine(root,$"nfce-{i}.sqlite3");
            byte[] raw=Original(key,est);
            string sha=Content.Hash(raw);
            var t=new NfceReservation(Guid.NewGuid().ToString("N"),key,"2026-01",1,new string('s',43),new string('w',32));
            var doc=new Document("pasta.xml",raw);
            using(var q=new Queue(path))
            {
                if(i==1)
                {
                    q.Add(doc);
                    var standard=q.Next()!;
                    q.Sent(standard,new string('d',32));
                    q.Checked(standard,"concluido");
                    Check(Length(path,sha)==0,"Entrega standard finalizada libera o BLOB.");
                }
                q.ReserveNfce(p,t);
                Refuses(()=>q.PersistDownloaded(p,t,raw,1,long.MaxValue));
                Refuses(()=>q.PersistDownloaded(p,t,raw,long.MaxValue,0));
                Check(q.NfcePendingBytes()==0,"Falha de espaço não consumiu quota.");
                q.PersistDownloaded(p,t,raw,long.MaxValue,long.MaxValue);
                Check(q.Next()==null,"Uploader standard encontrou entrega exclusiva da SVRS.");
                if(i!=1)
                {
                    q.Add(doc);
                    var standard=q.Next()!;
                    Check(standard.Data.SequenceEqual(raw),"Pasta deve encontrar os mesmos bytes.");
                    q.Sent(standard,new string('d',32));
                    q.Checked(standard,"concluido");
                }
                Check(Length(path,sha)==raw.Length,"BLOB liberado antes do recibo da SVRS.");
            }
            using var restored=new Queue(path);
            var delivery=restored.PendingNfce(p)!;
            Check(restored.NfcePendingBytes()==raw.Length && restored.NfceItem(delivery).Data.SequenceEqual(raw),
                "Bytes, reserva e orçamento devem sobreviver ao reinício.");
            using var gateway=new Gateway(p.Origin,"token-sintetico",new Mock(async req=>{
                Check(req.RequestUri!.AbsolutePath=="/integrations/v1/monitor/files","Rota do upload.");
                Check(req.Headers.GetValues("X-Escriture-Task-Id").Single()==t.Id &&
                      req.Headers.GetValues("X-Escriture-Lease-Token").Single()==t.Token &&
                      req.Headers.GetValues("X-Escriture-Lease-Generation").Single()=="1","Correlação da entrega.");
                Check((await req.Content!.ReadAsByteArrayAsync()).SequenceEqual(raw),"Bytes do upload alterados.");
                return JsonContent.Create(new {company_id=p.Binding.Company,establishment=est,sha256=sha,protocol});
            }));
            restored.NfceSent(delivery,await gateway.SendNfce(restored.NfceItem(delivery),p.Binding,t,CancellationToken.None));
            delivery=restored.PendingNfce(p)!;
            restored.NfceResolved(delivery,"available",i==2?new string('0',64):sha,protocol);
            Check(Length(path,sha)==(i==2?raw.Length:0),"Somente a confirmação do hash e protocolo libera o original.");
            Check(restored.PendingNfce(p)==null && restored.Next()==null,"Entrega resolvida não deve voltar ao uploader.");
            Refuses(()=>NfceOriginal.Validate(raw,Key(est,i+1),est,"2026-01"));
            Refuses(()=>NfceOriginal.Validate(raw,key,est,"2026-02"));
            Refuses(()=>NfceOriginal.Validate("<!DOCTYPE nfeProc SYSTEM 'invalid'><nfeProc/>"u8.ToArray(),key,est,"2026-01"));
        }
        var service=new NfceStationSlot(root);
        var tray=new NfceStationSlot(root);
        Check(service.Take("service") && !tray.Take("tray"),"Consulta simultânea entre processos.");
        Check(service.Renew("service") && !tray.Renew("tray"),"Renovação sem posse.");
        tray.Release("tray",0);
        Check(!tray.Take("tray"),"Liberação da reserva de outro processo.");
        service.Release("service",30);
        Check(!tray.Take("tray"),"Intervalo entre perfis não foi preservado.");
        Console.WriteLine("NFC-e BA: ordens de entrega, colisão, quota, reabertura, headers, XML e coordenação entre processos OK.");
    }
}
