using System.IO.Compression;
using System.Text;
using System.Xml.Linq;
namespace Escriture.Monitor;

public static class Regional
{
    public static readonly string[] Services = ["RS NF-e", "RS NFC-e", "RS CT-e", "SC NF-e"];
    public static async Task<Page> Fetch(HttpClient client, string service, string tax, string uf, long cursor, CancellationToken ct)
    {
        bool sc = service == "SC NF-e", cte = service == "RS CT-e";
        if (uf != (sc ? "42" : "43")) throw new InvalidDataException("A UF da empresa difere do serviço estadual selecionado.");
        if (!sc && tax.Length != 14) throw new InvalidDataException("A distribuição contábil RS requer o CNPJ da empresa.");
        XNamespace ns = sc ? "http://www.satnfe.sef.sc.gov.br/ws/distribuicao-v2" : "http://www.portalfiscal.inf.br/" + (cte ? "cte" : "nfe");
        string ws = cte ? "CTeIntegracao" : "NFeIntegracao";
        XNamespace wsdl = sc ? ns : ns.NamespaceName + "/wsdl/" + ws;
        XNamespace soap = cte ? "http://schemas.xmlsoap.org/soap/envelope/" : "http://www.w3.org/2003/05/soap-envelope";
        string op = sc ? "NfeDownloadContab" : cte ? "cteIntegracaoContab" : "nfeIntegracaoContab";
        var select = new XElement(ns+"solRel", new XElement(ns+"indXML","1"));
        if (sc) select.Add(new XElement(ns+"indAtor","3"));
        else select.Add(new XElement(ns+"indEmit",cte?"3":"7"),new XElement(ns+(cte?"indToma":"indDest"),cte?"3":"7"));
        select.Add(new XElement(ns+(sc?"ultNuNSU":"ultNSU"),sc ? cursor.ToString() : cursor.ToString("D15")));
        var data = new XElement(ns+(sc?"distNFeSC":cte?"distCTeRS":"distNFeRS"),new XAttribute("versao",sc?"2.00":"1.00"),
            new XElement(ns+"tpAmb","1"),new XElement(ns+"verAplic",sc?"Escriture 1.0":cte?"1":"1.00"),new XElement(ns+"cUF",uf),
            new XElement(ns+(tax.Length==11?"CPF":"CNPJ"),tax));
        if (!sc) data.Add(new XElement(ns+"mod",cte?"57":service=="RS NFC-e"?"65":"55"));
        data.Add(select);
        var envelope=new XElement(soap+"Envelope",new XElement(soap+"Body",new XElement(wsdl+op,
            new XElement(wsdl+(sc?"pXml":cte?"xml":"nfeDadosMsgDownload"),data))));
        string url=sc?"https://satnfe.sef.sc.gov.br/ws/distribuicao/nfedownloadV2.asmx":$"https://dfe-servico.svrs.rs.gov.br/WS/{ws}/{ws}.asmx";
        using var request=new HttpRequestMessage(HttpMethod.Post,url);
        request.Content=new StringContent(envelope.ToString(SaveOptions.DisableFormatting),Encoding.UTF8,cte?"text/xml":"application/soap+xml");
        if(cte) request.Headers.Add("SOAPAction","\""+wsdl.NamespaceName+"/"+op+"\"");
        using var response=await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,ct);
        response.EnsureSuccessStatusCode();
        using var stream=await response.Content.ReadAsStreamAsync(ct);
        var root=Distribution.Xml(await Content.Read(stream,32*1024*1024,ct))
            .Descendants(ns+(sc?"retDistNFeSC":cte?"retDistCTeRS":"retDistNFeRS")).Single();
        if ((string?)root.Element(ns+"tpAmb") is string env && env!="1") throw new InvalidDataException("Ambiente estadual divergente.");
        string? target=(string?)root.Element(ns+"CNPJ") ?? (string?)root.Element(ns+"CPF");
        if(target!=null && target!=tax) throw new InvalidDataException("Destinatário da consulta estadual divergente.");
        string? status=(string?)root.Element(ns+"cStat");
        var cooldown=sc?TimeSpan.FromHours(12):TimeSpan.FromMinutes(70);
        if(status=="117") return new(cursor,cooldown,[]);
        if(status!="118") throw new InvalidDataException($"Distribuição estadual retornou cStat {status}.");
        long last=Distribution.Number((string?)root.Element(ns+(sc?"ultNuNSURet":"ultNSURet")));
        if(last<=cursor) throw new InvalidDataException("Cursor estadual inválido.");
        var compressed=Convert.FromBase64String((string?)root.Element(ns+"loteDistComp") ?? "");
        using var archive=new MemoryStream(compressed);
        using var gzip=new GZipStream(archive,CompressionMode.Decompress);
        var lot=Distribution.Xml(await Content.Read(gzip,32*1024*1024,ct));
        var docs=new List<Document>();
        var seen=new HashSet<long>();
        foreach(var row in lot.Root!.Elements())
        {
            long id=Distribution.Number((string?)row.Attribute("NSU"));
            if(id<=cursor||id>last||!seen.Add(id)) throw new InvalidDataException("NSU estadual divergente.");
            var original=row.Elements().Single();
            var raw=Encoding.UTF8.GetBytes(original.ToString(SaveOptions.DisableFormatting));
            if(raw.Length>Content.Limit) throw new InvalidDataException("Documento estadual excede o limite.");
            docs.Add(new(service.Replace(' ','_')+"_"+id+".xml",raw));
        }
        if(docs.Count==0) throw new InvalidDataException("Lote estadual vazio.");
        return new(last,docs.Count==50?TimeSpan.FromSeconds(10):cooldown,docs);
    }
}
