using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace Escriture.Monitor;

public sealed record NfceReservation(string Id, string Key, string Period, long Generation, string Token, string Worker);
public sealed record NfceDelivery(NfceReservation Task, string? Hash, string? Protocol, string State);

public static class NfceOriginal
{
    public static (string Key, string Period) Reference(byte[] raw, string establishment)
    {
        if (raw.Length is 0 or > Content.Limit) throw new InvalidDataException("Tamanho de XML inválido.");
        using var stream = new MemoryStream(raw);
        using var reader = XmlReader.Create(stream, new XmlReaderSettings {
            DtdProcessing=DtdProcessing.Prohibit, XmlResolver=null, MaxCharactersInDocument=Content.Limit });
        string key="", period="";
        while (reader.Read())
        {
            if (reader.NodeType!=XmlNodeType.Element || reader.NamespaceURI!="http://www.portalfiscal.inf.br/nfe") continue;
            if (reader.LocalName=="infNFe" && reader.GetAttribute("Id") is string id && id.StartsWith("NFe",StringComparison.Ordinal))
                key=id[3..];
            if (reader.LocalName=="dhEmi")
            {
                string stamp=reader.ReadElementContentAsString();
                if (stamp.Length>=7) period=stamp[..7];
                break;
            }
        }
        Validate(raw,key,establishment,period);
        return (key,period);
    }

    public static void ValidateKey(string key, string establishment, string period)
    {
        if (!Regex.IsMatch(key, @"\A29[0-9]{4}[0-9A-Z]{12}[0-9]{2}65[0-9]{22}\z") ||
            key.Substring(6,14)!=establishment || period.Length!=7 || period.Substring(2,2)+period[5..]!=key.Substring(2,4))
            throw new InvalidDataException("Chave fora do estabelecimento ou da competência.");
        int sum=0;
        for (int i=0;i<43;i++) sum+=(key[42-i]-'0')*(2+i%8);
        int remainder=sum%11;
        if (key[43]-'0'!=(remainder>1?11-remainder:0)) throw new InvalidDataException("Dígito verificador inválido.");
    }
    public static void Validate(byte[] raw, string key, string establishment, string period)
    {
        ValidateKey(key,establishment,period);
        if (raw.Length is 0 or > Content.Limit) throw new InvalidDataException("Tamanho de XML inválido.");
        var settings=new XmlReaderSettings { DtdProcessing=DtdProcessing.Prohibit, XmlResolver=null, MaxCharactersInDocument=Content.Limit };
        using var input=new MemoryStream(raw);
        using (var check=XmlReader.Create(input,settings))
        {
            int elements=0;
            while(check.Read())
                if(check.Depth>128 || (check.NodeType==XmlNodeType.Element && ++elements>200000))
                    throw new InvalidDataException("XML ultrapassa os limites de estrutura.");
        }
        input.Position=0;
        using var reader=XmlReader.Create(input,settings);
        var root=XElement.Load(reader);
        XNamespace ns="http://www.portalfiscal.inf.br/nfe";
        var infos=root.Elements(ns+"NFe").Elements(ns+"infNFe").ToList();
        var protocols=root.Elements(ns+"protNFe").Elements(ns+"infProt").ToList();
        if (root.Name!=ns+"nfeProc" || (string?)root.Attribute("versao")!="4.00" || infos.Count!=1 || protocols.Count!=1)
            throw new InvalidDataException("O arquivo não contém a NFC-e processada.");
        var info=infos[0]; var prot=protocols[0]; var ide=info.Element(ns+"ide");
        if ((string?)info.Attribute("Id")!="NFe"+key || (string?)info.Attribute("versao")!="4.00" ||
            (string?)info.Element(ns+"emit")?.Element(ns+"CNPJ")!=establishment ||
            (string?)ide?.Element(ns+"mod")!="65" || (string?)ide?.Element(ns+"tpAmb")!="1" ||
            ((string?)ide?.Element(ns+"dhEmi"))?.StartsWith(period+"-",StringComparison.Ordinal)!=true ||
            (string?)prot.Element(ns+"tpAmb")!="1" || (string?)prot.Element(ns+"chNFe")!=key ||
            (string?)prot.Element(ns+"cStat") is not ("100" or "150") || string.IsNullOrWhiteSpace((string?)prot.Element(ns+"nProt")))
            throw new InvalidDataException("O XML diverge da chave, competência, ambiente ou protocolo.");
    }
}

public sealed partial class Queue
{
    int StoreStandard(string hash,string name,byte[] bytes) => Run("""
        INSERT INTO files(hash,filename,data) VALUES($p0,$p1,$p2)
        ON CONFLICT(hash) DO UPDATE SET state='pendente',filename=excluded.filename,data=excluded.data,due=0,detail=''
        WHERE files.state='svrs_only'
        """,hash,name,bytes);

    void TryReleaseBlob(string hash) => Run("""
        UPDATE files SET data=NULL WHERE hash=$p0 AND state IN ('concluido','svrs_only')
        AND NOT EXISTS(SELECT 1 FROM nfce_key_deliveries WHERE hash=$p0 AND state<>'available')
        """,hash);

    public long NfcePendingBytes()
    {
        using var c=Command("""
            SELECT COALESCE(SUM(length(data)),0) FROM files WHERE data IS NOT NULL AND
            EXISTS(SELECT 1 FROM nfce_key_deliveries d WHERE d.hash=files.hash AND d.state<>'available')
            """);
        return (long)c.ExecuteScalar()!;
    }
    public void ReserveNfce(Profile profile,NfceReservation t)
    {
        int n=Run("""
            INSERT INTO nfce_key_deliveries(task,company,establishment,installation,origin,certificate,access_key,period,generation,lease,worker,state)
            VALUES($p0,$p1,$p2,$p3,$p4,$p5,$p6,$p7,$p8,$p9,$p10,'leased')
            ON CONFLICT(task) DO UPDATE SET generation=excluded.generation,lease=excluded.lease,worker=excluded.worker,due=0,
                state=CASE WHEN hash IS NULL THEN 'leased' ELSE state END
            WHERE company=excluded.company AND establishment=excluded.establishment AND installation=excluded.installation AND origin=excluded.origin
              AND certificate=excluded.certificate AND access_key=excluded.access_key AND period=excluded.period AND state<>'available'
              AND (excluded.generation>generation OR (excluded.generation=generation AND excluded.lease=lease AND excluded.worker=worker))
            """,t.Id,profile.Binding.Company,profile.Binding.TaxId,profile.Binding.Installation,Gateway.ParseOrigin(profile.Origin).AbsoluteUri,
            profile.Certificate,t.Key,t.Period,t.Generation,t.Token,t.Worker);
        if(n!=1) throw new InvalidDataException("Reserva local incompatível com a instalação.");
    }

    public void PersistDownloaded(Profile profile,NfceReservation t,byte[] raw,long limit,long diskFree)
    {
        NfceOriginal.Validate(raw,t.Key,profile.Binding.TaxId,t.Period);
        string hash=Content.Hash(raw);
        using var tx=db.BeginTransaction();
        using var held=Command("SELECT length(data) FROM files WHERE hash=$p0",hash);
        bool needsBytes=held.ExecuteScalar() is not long;
        using var counted=Command("SELECT EXISTS(SELECT 1 FROM nfce_key_deliveries WHERE hash=$p0 AND state<>'available')",hash);
        bool alreadyCounted=(long)counted.ExecuteScalar()! == 1 && !needsBytes;
        if (NfcePendingBytes()+(alreadyCounted?0:raw.Length)>limit || diskFree < 65536L+(needsBytes?2L*raw.Length:0))
            throw new IOException("Espaço insuficiente para preservar o original local.");
        Run("""
            INSERT INTO files(hash,filename,data,state) VALUES($p0,$p1,$p2,'svrs_only') ON CONFLICT(hash)
            DO UPDATE SET data=excluded.data WHERE files.data IS NULL
            """,hash,t.Key+".xml",raw);
        if(Run("""
            UPDATE nfce_key_deliveries SET hash=$p0,state='downloaded' WHERE task=$p1 AND generation=$p2 AND lease=$p3
            AND (hash IS NULL OR hash=$p0) AND state IN ('leased','downloaded') AND company=$p4 AND installation=$p5 AND establishment=$p6
            """,hash,t.Id,t.Generation,t.Token,profile.Binding.Company,profile.Binding.Installation,profile.Binding.TaxId)!=1)
            throw new InvalidDataException("Geração ou conteúdo incompatível com a entrega local.");
        tx.Commit();
    }

    public NfceDelivery? PendingNfce(Profile profile)
    {
        using var cmd=Command("""
            SELECT task,access_key,period,generation,lease,worker,hash,protocol,state FROM nfce_key_deliveries
            WHERE installation=$p0 AND company=$p1 AND establishment=$p2 AND origin=$p3 AND certificate=$p4
             AND state IN ('leased','downloaded','awaiting_receipt') AND due<=$p5 ORDER BY CASE WHEN hash IS NULL THEN 1 ELSE 0 END,due,rowid LIMIT 1
            """,profile.Binding.Installation,profile.Binding.Company,profile.Binding.TaxId,Gateway.ParseOrigin(profile.Origin).AbsoluteUri,profile.Certificate,Now);
        using var r=cmd.ExecuteReader();
        if(!r.Read()) return null;
        return new(new(r.GetString(0),r.GetString(1),r.GetString(2),r.GetInt64(3),r.GetString(4),r.GetString(5)),
                   r.IsDBNull(6)?null:r.GetString(6),r.IsDBNull(7)?null:r.GetString(7),r.GetString(8));
    }
    public Item NfceItem(NfceDelivery d)
    {
        using var cmd=Command("SELECT data FROM files WHERE hash=$p0",d.Hash!);
        if(cmd.ExecuteScalar() is not byte[] bytes || Content.Hash(bytes)!=d.Hash) throw new InvalidDataException("Original local indisponível.");
        return new(d.Hash,d.Task.Key+".xml",bytes,d.Protocol??"");
    }
    public void NfceSent(NfceDelivery d,string protocol) => Run("""
        UPDATE nfce_key_deliveries SET protocol=$p0,state='awaiting_receipt',due=0
        WHERE task=$p1 AND generation=$p2 AND hash=$p3 AND (protocol IS NULL OR protocol=$p0)
        """,protocol,d.Task.Id,d.Task.Generation,d.Hash!);
    public void NfceDeferred(string id) => Run("UPDATE nfce_key_deliveries SET state='reported' WHERE task=$p0 AND hash IS NULL",id);
    public void NfceDelay(string task,long seconds) => Run("UPDATE nfce_key_deliveries SET due=$p0 WHERE task=$p1",Now+seconds,task);
    public void NfceResolved(NfceDelivery d,string state,string? sha,string? protocol)
    {
        using var tx=db.BeginTransaction();
        if(state=="available" && d.Hash!=null && d.Protocol!=null && d.Protocol==protocol && d.Hash==sha)
        {
            Run("UPDATE nfce_key_deliveries SET state='available',lease='' WHERE task=$p0 AND hash=$p1 AND protocol=$p2",d.Task.Id,d.Hash,d.Protocol);
            TryReleaseBlob(d.Hash);
        }
        else if(d.Hash==null && state is ("blocked" or "awaiting_interaction" or "waiting_retry"))
            NfceDeferred(d.Task.Id);
        else if(state is "canceled" or "failed" or "not_found" or "available")
            Run("UPDATE nfce_key_deliveries SET state='revisao' WHERE task=$p0",d.Task.Id);
        tx.Commit();
    }
}
