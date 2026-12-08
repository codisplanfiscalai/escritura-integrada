using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Windows;
using System.Windows.Threading;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;

namespace Escriture.Monitor.Desktop;

public sealed class NfceBrowserSession : INfcePortal
{
    static readonly Uri Portal = new("https://dfe-portal.svrs.rs.gov.br/NFCESSL/DownloadXMLDFe");
    readonly Dispatcher dispatcher;
    readonly string profileId;
    readonly Uri entry;
    bool swept;
    public NfceBrowserSession(Dispatcher dispatcher, string profileId) : this(dispatcher, profileId, Portal) { }
    internal NfceBrowserSession(Dispatcher dispatcher, string profileId, Uri entry)
    {
        if (entry != Portal && (!entry.IsLoopback || entry.Scheme != "https")) throw new ArgumentException("Origem inválida.");
        this.dispatcher = dispatcher;
        this.profileId = profileId;
        this.entry = entry;
    }
    static readonly Lazy<string> Driver = new(() =>
    {
        using var stream = typeof(NfceBrowserSession).Assembly.GetManifestResourceStream("Escriture.SvrsForm.js")!;
        using var reader = new StreamReader(stream);
        return reader.ReadToEnd();
    });
    public string Engine => "browser";
    public string Runtime
    {
        get
        {
            try { return string.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString()) ? "missing" : "ready"; }
            catch (Exception) { return "missing"; }
        }
    }

    bool Official(string? value)
    {
        if (value?.StartsWith("blob:", StringComparison.Ordinal) == true) value = value[5..];
        return Uri.TryCreate(value, UriKind.Absolute, out var uri) && uri.Scheme == "https" &&
               uri.IdnHost == entry.IdnHost && uri.Port == entry.Port && uri.UserInfo.Length == 0;
    }

    static long RetryAfter(CoreWebView2HttpResponseHeaders headers)
    {
        if (!headers.Contains("Retry-After") || !RetryConditionHeaderValue.TryParse(headers.GetHeader("Retry-After"), out var retry)) return 0;
        return Math.Max(0, (long)Math.Ceiling((retry.Delta ?? (retry.Date!.Value - DateTimeOffset.UtcNow)).TotalSeconds));
    }

    public Task<byte[]> Obtain(NfceReservation task, X509Certificate2 certificate, CancellationToken ct)
        => dispatcher.InvokeAsync(() => Download(task, certificate, ct), DispatcherPriority.Normal, ct).Task.Unwrap();

    async Task<byte[]> Download(NfceReservation task, X509Certificate2 cert, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Escriture", "SVRS", profileId);
        Directory.CreateDirectory(root);
        if (!swept)
        {
            swept = true;
            foreach (var path in Directory.EnumerateDirectories(root))
                if (Guid.TryParseExact(Path.GetFileName(path), "N", out _) && Directory.GetLastWriteTimeUtc(path) < DateTime.UtcNow.AddDays(-1))
                    _ = RemoveProfile(path);
        }
        // Each proof uses a fresh cookie jar and client-certificate selection.
        string work = Directory.CreateDirectory(Path.Combine(root, Guid.NewGuid().ToString("N"))).FullName;
        string partial = Path.Combine(work, "original.part");
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(ct);
        deadline.CancelAfter(TimeSpan.FromSeconds(120));
        var view = new WebView2();
        var window = new Window { Title = "NFC-e Bahia · SVRS", Width = 920, Height = 680, Content = view,
            ShowActivated = false, ShowInTaskbar = false, WindowState = WindowState.Minimized };
        var result = new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
        bool closed = false, selected = false, loaded = false, started = false, downloading = false, interaction = false;
        string phase = "lookup", responseMethod = "", responseRoute = "";
        CoreWebView2DownloadOperation? transfer = null;
        var trace = new List<object>();
        void Observe(string step, string detail = "")
        {
            if (trace.Count < 32) trace.Add(new { step, detail });
        }
        void Receipt(string outcome, byte[]? bytes = null)
        {
            var evidence = new { recorded_at = DateTimeOffset.UtcNow, entry = entry.AbsoluteUri, engine = Engine,
                outcome, stage = phase, certificate_selected = selected, method = responseMethod, path = responseRoute,
                delivery = bytes == null ? null : downloading ? "download_completed" : "xml_response",
                size = bytes?.Length, sha256 = bytes == null ? null : Content.Hash(bytes), steps = trace };
            try
            {
                string tmp = Path.Combine(work, "receipt.tmp");
                File.WriteAllText(tmp, JsonSerializer.Serialize(evidence));
                File.Move(tmp, Path.Combine(root, "ultima-coleta.json"), true);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
        }
        void Fail(string code, long wait = 0) => result.TrySetException(new NfcePortalFailure(code, wait));
        void Status(int status, long wait = 0)
        {
            if (status == 429) Fail("nfce_portal_rate_limited", wait);
            else if (status is 401 or 403) Fail("nfce_access_denied");
            else if (status >= 500) Fail("nfce_portal_unavailable", wait);
        }
        void ReadOriginal(byte[] bytes)
        {
            if (!selected) { Fail("nfce_certificate_unavailable"); return; }
            try { NfceOriginal.Validate(bytes, task.Key, task.Key.Substring(6,14), task.Period); }
            catch (Exception ex) when (ex is InvalidDataException or System.Xml.XmlException)
            { Fail("nfce_invalid_original"); return; }
            result.TrySetResult(bytes);
        }
        void ShowInteraction()
        {
            if (interaction) return;
            interaction = true;
            window.ShowInTaskbar = true;
            window.WindowState = WindowState.Normal;
            window.Activate();
        }
        window.Closing += (_, e) => { if (!closed) { e.Cancel = true; Fail("nfce_interaction_required"); } };
        using var cancel = deadline.Token.Register(() => result.TrySetCanceled(deadline.Token));
        try
        {
            window.Show();
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(work, "webview")).WaitAsync(deadline.Token);
            await view.EnsureCoreWebView2Async(env).WaitAsync(deadline.Token);
            var web = view.CoreWebView2;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.IsWebMessageEnabled = false;
            web.Settings.IsPasswordAutosaveEnabled = false;
            web.Settings.IsGeneralAutofillEnabled = false;
            Observe("webview_ready");
            web.ClientCertificateRequested += (_, e) =>
            {
                e.Handled = true;
                Observe("certificate_requested", e.MutuallyTrustedCertificates.Count.ToString());
                if (e.Host == entry.IdnHost && e.Port == entry.Port && !e.IsProxy)
                {
                    foreach (var candidate in e.MutuallyTrustedCertificates)
                    {
                        using var publicCert = X509Certificate2.CreateFromPem(candidate.ToPemEncoding());
                        if (!publicCert.RawData.AsSpan().SequenceEqual(cert.RawData)) continue;
                        e.SelectedCertificate = candidate;
                        selected = true;
                        Observe("certificate_selected");
                        return;
                    }
                }
                e.Cancel = true;
                if (e.Host == entry.IdnHost && !e.IsProxy) Fail("nfce_certificate_unavailable");
            };
            web.NavigationStarting += (_, e) =>
            {
                if (!Official(e.Uri)) { e.Cancel = true; Fail("nfce_portal_contract_changed"); }
                loaded = false;
            };
            web.ServerCertificateErrorDetected += (_, e) =>
            { Observe("server_certificate", e.ErrorStatus.ToString()); e.Action = CoreWebView2ServerCertificateErrorAction.Cancel; Fail("nfce_portal_unavailable"); };
            web.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
            web.NewWindowRequested += (_, e) =>
            {
                e.Handled = true;
                if (Official(e.Uri) && started) web.Navigate(e.Uri);
                else Fail("nfce_portal_contract_changed");
            };
            web.NavigationCompleted += (_, e) =>
            {
                loaded = e.IsSuccess && Official(web.Source);
                Observe("navigation", $"{e.HttpStatusCode} {e.WebErrorStatus}");
                Status(e.HttpStatusCode);
                // Edge aborts the document navigation before DownloadStarting takes ownership of an attachment.
                // Only the completed file or a validated inline response can satisfy the request.
                bool handedOff = started && e.WebErrorStatus is CoreWebView2WebErrorStatus.ConnectionAborted
                    or CoreWebView2WebErrorStatus.OperationCanceled;
                if (!e.IsSuccess && !downloading && !handedOff) Fail("nfce_portal_unavailable");
            };
            web.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            web.WebResourceRequested += (_, e) =>
            {
                var uri = e.Request.Uri;
                if (!Official(uri) && !uri.StartsWith("data:",StringComparison.Ordinal) && uri != "about:blank")
                    e.Response = env.CreateWebResourceResponse(null, 403, "Origem externa", "");
            };
            web.WebResourceResponseReceived += async (_, e) =>
            {
                if (closed || result.Task.IsCompleted || !Official(e.Request.Uri)) return;
                try
                {
                    var headers = e.Response.Headers;
                    var requestHeaders = e.Request.Headers;
                    string dest = requestHeaders.Contains("Sec-Fetch-Dest") ? requestHeaders.GetHeader("Sec-Fetch-Dest") : "";
                    if (dest is "" or "empty" or "document" or "iframe")
                    {
                        Observe("response", $"{e.Request.Method} {e.Response.StatusCode}");
                        Status(e.Response.StatusCode, RetryAfter(headers));
                    }
                    if (!started || e.Response.StatusCode != 200) return;
                    string mime = headers.Contains("Content-Type") ? headers.GetHeader("Content-Type").Split(';')[0].Trim().ToLowerInvariant() : "";
                    bool attachment = headers.Contains("Content-Disposition") &&
                        headers.GetHeader("Content-Disposition").Contains("attachment",StringComparison.OrdinalIgnoreCase);
                    if (attachment || mime is "application/xml" or "text/xml")
                    {
                        responseMethod = e.Request.Method;
                        var path = new Uri(e.Request.Uri).AbsolutePath;
                        responseRoute = System.Text.RegularExpressions.Regex.IsMatch(path, @"^/[A-Za-z]{1,16}/[A-Za-z]{1,32}$") ? path : "(omitida)";
                    }
                    if (attachment || mime is not ("application/xml" or "text/xml")) return;
                    using var input = await e.Response.GetContentAsync().WaitAsync(deadline.Token);
                    if (input != null && !closed) ReadOriginal(await Content.Read(input, Content.Limit, deadline.Token));
                }
                catch (Exception ex) when (!closed && !deadline.IsCancellationRequested)
                { Observe("response_read", ex.GetType().Name); Fail(ex is InvalidDataException ? "nfce_invalid_original" : "nfce_portal_unavailable"); }
                catch (Exception) when (closed || deadline.IsCancellationRequested) { }
            };
            web.DownloadStarting += (_, e) =>
            {
                e.Handled = true;
                var op = e.DownloadOperation;
                if (!started || !selected || !Official(op.Uri) || downloading || result.Task.IsCompleted)
                { e.Cancel = true; Fail("nfce_portal_contract_changed"); return; }
                downloading = true;
                Observe("download_start");
                transfer = op;
                e.ResultFilePath = partial;
                void Size()
                {
                    if (op.BytesReceived > Content.Limit || op.TotalBytesToReceive > Content.Limit)
                    { Fail("nfce_invalid_original"); op.Cancel(); }
                }
                op.BytesReceivedChanged += (_, _) => Size();
                op.StateChanged += async (_, _) =>
                {
                    if (closed || result.Task.IsCompleted) return;
                    try
                    {
                        if (op.State == CoreWebView2DownloadState.Interrupted) { Observe("download_interrupted", op.InterruptReason.ToString()); Fail("nfce_portal_unavailable"); return; }
                        if (op.State != CoreWebView2DownloadState.Completed) return;
                        Observe("download_completed");
                        using var input = File.OpenRead(partial);
                        ReadOriginal(await Content.Read(input, Content.Limit, deadline.Token));
                    }
                    catch (Exception ex) { Observe("download_read", ex.GetType().Name); Fail(ex is InvalidDataException ? "nfce_invalid_original" : "nfce_portal_unavailable"); }
                };
                Size();
            };
            web.Navigate(entry.AbsoluteUri);
            while (!result.Task.IsCompleted)
            {
                await Task.WhenAny(result.Task, Task.Delay(350, deadline.Token));
                if (result.Task.IsCompleted || !loaded || downloading || !Official(web.Source)) continue;
                // Mark lookup before clicking: some portals return a file directly from the form.
                started = true;
                string script = "(" + Driver.Value + ")(" + JsonSerializer.Serialize(task.Key) + "," + JsonSerializer.Serialize(phase) + ")";
                var reply = await web.ExecuteScriptAsync(script).WaitAsync(deadline.Token);
                switch (reply)
                {
                    case "\"submitted\"": phase = "export"; Observe("form_submitted"); break;
                    case "\"exported\"": phase = "download"; Observe("export_clicked"); break;
                    case "\"interaction\"": ShowInteraction(); break;
                    case "\"changed\"": Fail("nfce_portal_contract_changed"); break;
                }
            }
            var raw = await result.Task;
            Receipt("ok", raw);
            return raw;
        }
        catch (NfcePortalFailure e) { Receipt(e.Code); throw; }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            string code = interaction ? "nfce_interaction_required" : loaded && !downloading ? "nfce_portal_contract_changed" : "nfce_portal_unavailable";
            Receipt(code);
            throw new NfcePortalFailure(code);
        }
        catch (Exception ex) when (ex is WebView2RuntimeNotFoundException or System.Runtime.InteropServices.COMException or HttpRequestException)
        { Observe("webview_error", ex.GetType().Name); Receipt("nfce_portal_unavailable"); throw new NfcePortalFailure("nfce_portal_unavailable"); }
        finally
        {
            closed = true;
            if (transfer?.State == CoreWebView2DownloadState.InProgress) transfer.Cancel();
            window.Content = null;
            view.Dispose();
            window.Close();
            _ = Task.Run(() => RemoveProfile(work));
        }
    }
    static async Task RemoveProfile(string path)
    {
        for (int i = 0; i < 12; i++)
        {
            try { Directory.Delete(path, true); return; }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { await Task.Delay(1000); }
        }
    }
}
