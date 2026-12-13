using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

internal sealed class WebViewProtocolException : Exception
{
    public readonly string Code;

    public WebViewProtocolException(string code, string message) : base(message)
    {
        Code = code;
    }
}

internal sealed class WebViewCommand
{
    public object id { get; set; }
    public string method { get; set; }
    public string url { get; set; }
    public string script { get; set; }
    public object[] parameters { get; set; }
    public bool observing { get; set; }
    public long? sinceRevision { get; set; }
    public bool followNewWindow { get; set; }
    public uint? frameId { get; set; }
    public int? index { get; set; }
    public string downloadDirectory { get; set; }
    public string downloadId { get; set; }
    public int node { get; set; }
    public string documentId { get; set; }
    public string filePath { get; set; }
    public bool interactiveAuthentication { get; set; }
    public string acceptLanguage { get; set; }
    public int authenticationId { get; set; }
    public string username { get; set; }
    public string password { get; set; }
}

internal sealed class WebViewFrame
{
    public readonly CoreWebView2Frame Native;
    public WebViewFrame Parent;
    public ulong NavigationId;
    public ulong? VerifiedNavigationId;
    public string Url = "about:blank";
    public string Entry;
    public bool Ready = true;
    public bool Completed = true;
    public int Status;
    public string Error;
    public bool Destroyed;

    public WebViewFrame(CoreWebView2Frame native, WebViewFrame parent)
    {
        Native = native;
        Parent = parent;
    }
}

internal sealed class GoogleWebView
{
    private const int SourceLimit = 16 * 1024 * 1024;
    private const string FrameIndexScript = "(() => {" +
        "for (let i = 0; i < parent.length; i++) if (parent[i] === window) return i; return -1; })()";
    private const string FrameLocationScript = "[location.href, window.navigation?.currentEntry?.key ?? null]";
    private readonly string profile;
    private readonly StreamReader input;
    private readonly StreamWriter output;
    private readonly WebViewWindow window;
    private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
    private readonly Stopwatch lifetime = Stopwatch.StartNew();
    private readonly Dictionary<uint, WebViewFrame> frames = new Dictionary<uint, WebViewFrame>();
    private readonly List<object> downloadEvents = new List<object>();
    private readonly Dictionary<string, CoreWebView2DownloadOperation> downloads =
        new Dictionary<string, CoreWebView2DownloadOperation>();
    private TaskCompletionSource<bool> change = NewChangeSignal();
    private long revision;
    private ulong navigationId;
    private ulong? domVerifiedNavigationId;
    private long sourceRevision;
    private bool ready = true;
    private bool completed = true;
    private int status;
    private string navigationError;
    private string requestedSource;
    private ulong committedSourceNavigationId;
    private ulong sourceNavigationId;
    private Task<string> sourceResponse;
    private Task<object> pageTransfer;
    private long? sourceLength;
    private WebViewFrameProtocol frameProtocol;
    private CoreWebView2ProcessFailedKind? processFailure;
    private string version;
    private string readerScript;
    private string downloadDirectory;
    private long downloadRevision;
    private ulong? downloadNavigationId;
    private CoreWebView2ScriptDialogOpeningEventArgs dialog;
    private CoreWebView2Deferral dialogDeferral;
    private readonly WebViewAuthentication authentication;
    private TimeSpan popupUntil;
    private bool stopping;
    private CoreWebView2 Browser { get { return window.Browser; } }

    private GoogleWebView(WebViewWindow window, string profile, StreamReader input, StreamWriter output)
    {
        this.window = window;
        this.profile = profile;
        this.input = input;
        this.output = output;
        authentication = new WebViewAuthentication(NotifyChange);
    }

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 1 || !Path.IsPathRooted(args[0]))
            return 2;
        var utf8 = new UTF8Encoding(false);
        Application.EnableVisualStyles();
        using (var input = new StreamReader(Console.OpenStandardInput(), utf8))
        using (var output = new StreamWriter(Console.OpenStandardOutput(), utf8) { AutoFlush = true })
        using (var window = new WebViewWindow())
        {
            var host = new GoogleWebView(window, Path.GetFullPath(args[0]), input, output);
            window.Run(host.RunProtocol);
        }
        return 0;
    }

    private async Task RunProtocol()
    {
        try
        {
            while (!stopping)
            {
                string line = await Task.Run(() => input.ReadLine());
                if (line == null)
                    break;
                string reply = await ProcessCommand(line);
                await Task.Run(() => output.WriteLine(reply));
            }
        }
        catch (IOException)
        {
            // O leitor pode encerrar o processo enquanto uma resposta estiver pendente.
        }
        finally
        {
            stopping = true;
            FinishDialog(false);
            authentication.CancelPending();
        }
    }

    private async Task<string> ProcessCommand(string line)
    {
        WebViewCommand command = null;
        try
        {
            command = json.Deserialize<WebViewCommand>(line);
            if (command == null || String.IsNullOrEmpty(command.method))
                throw new WebViewProtocolException("invalid request", "Informe o comando do WebView2.");
            object result = await Dispatch(command);
            var scriptResult = result as ScriptResult;
            if (scriptResult != null)
            {
                // O runtime já codificou o resultado. Evite reconstruir todo o
                // mapa de leitura na thread da janela só para serializá-lo de novo.
                if (scriptResult.Json.Length > json.MaxJsonLength)
                    throw new WebViewProtocolException("result too large", "O mapa da página excede o limite de leitura.");
                return "{\"id\":" + json.Serialize(command.id) + ",\"result\":" + scriptResult.Json + "}";
            }
            return json.Serialize(new { id = command.id, result });
        }
        catch (WebViewProtocolException error)
        {
            return json.Serialize(new { id = command == null ? null : command.id,
                error = new { code = error.Code, message = error.Message } });
        }
        catch (Exception error)
        {
            return json.Serialize(new { id = command == null ? null : command.id,
                error = new { code = command == null ? "invalid request" : "webview error", message = error.Message } });
        }
    }

    private async Task<object> Dispatch(WebViewCommand command)
    {
        switch (command.method)
        {
            case "init":
                await InitializeBrowser(command.downloadDirectory, command.interactiveAuthentication, command.acceptLanguage);
                return new { version, state = State() };
            case "close":
                stopping = true;
                return null;
        }
        if (Browser == null)
            throw new WebViewProtocolException("not initialized", "O WebView2 ainda não foi inicializado.");
        if (processFailure == CoreWebView2ProcessFailedKind.RenderProcessExited &&
            (command.method == "navigate" || command.method == "transfer" || command.method == "reload" ||
             (command.method == "back" && !command.frameId.HasValue)))
            processFailure = null;
        CheckProcess();
        if (command.method == "downloads")
        {
            foreach (var entry in downloads)
            {
                var operation = entry.Value;
                downloadEvents.Add(new { id = entry.Key, state = "progress",
                    received = operation.BytesReceived, total = operation.TotalBytesToReceive });
            }
            var events = downloadEvents.ToArray();
            downloadEvents.Clear();
            return events;
        }
        if (command.method == "cancelDownload")
        {
            CoreWebView2DownloadOperation operation;
            if (downloads.TryGetValue(command.downloadId, out operation))
                operation.Cancel();
            return null;
        }
        if (command.method == "alert")
            return RequireDialog().Message;
        if (command.method == "acceptAlert" || command.method == "dismissAlert")
        {
            RequireDialog();
            FinishDialog(command.method == "acceptAlert");
            return null;
        }
        if (command.method == "authentication")
            return authentication.Describe();
        if (command.method == "answerAuthentication")
        {
            authentication.Respond(command.authenticationId, command.username, command.password);
            return null;
        }
        if (command.method == "stop")
        {
            Browser.Stop();
            authentication.CancelPending();
            return null;
        }
        if (command.method == "progress")
            return await PollTransfer();
        CheckDialog();
        switch (command.method)
        {
            case "state":
                // Aguarde só se nenhuma transição ocorreu desde a última
                // leitura. Devolva o canal periodicamente para cancelamento.
                if (command.sinceRevision == revision)
                {
                    await Task.WhenAny(change.Task, Task.Delay(25));
                    CheckDialog();
                }
                if (command.frameId.HasValue)
                    return await ReadFrameState(RequireFrame(command.frameId.Value));
                return State();
            case "frame":
                return await FindFrame(command.frameId, command.index);
            case "transfer":
            case "navigate":
                Uri address;
                if (!NavigationAddress(command.url, out address))
                    throw new WebViewProtocolException("invalid argument", "Informe um endereço HTTP, HTTPS ou de arquivo.");
                // O System.Uri do .NET Framework transforma ? em %3F em endereços file:.
                // Preserve a consulta do endereço validado para o Chromium.
                string target = address.IsFile && command.url.StartsWith("file:", StringComparison.OrdinalIgnoreCase)
                    ? command.url : address.AbsoluteUri;
                Action open = () => Browser.Navigate(target);
                if (ready && target == Browser.Source)
                    open = Browser.Reload;
                if (command.method == "navigate")
                    return await Navigate(open);
                frameProtocol.StartTransfer();
                pageTransfer = Navigate(open);
                return await PollTransfer();
            case "back":
                if (command.frameId.HasValue)
                    return await BackFrame(RequireFrame(command.frameId.Value));
                return Browser.CanGoBack ? await Navigate(Browser.GoBack) : State();
            case "reload":
                return await Navigate(Browser.Reload);
            case "snapshot":
                if (!String.IsNullOrWhiteSpace(command.script))
                    readerScript = command.script;
                if (readerScript == null)
                    throw new WebViewProtocolException("invalid request", "O extrator de página não foi informado.");
                command.script = readerScript + ".apply(null, " + json.Serialize(command.parameters) + ")";
                goto case "execute";
            case "execute":
                if (command.frameId.HasValue)
                    return await ExecuteInFrame(RequireFrame(command.frameId.Value), command);
                return await Execute(command);
            case "media":
                return await MediaAction(command);
            case "originalSource":
                if (command.frameId.HasValue)
                    return await OriginalFrameSource(RequireFrame(command.frameId.Value), command.url);
                return await OriginalSource(command.url);
            case "selectFile":
                return await SelectFile(command);
            default:
                throw new WebViewProtocolException("unknown command", "Comando WebView2 desconhecido.");
        }
    }

    private async Task<object> MediaAction(WebViewCommand command)
    {
        TimeSpan maximum = TimeSpan.FromSeconds(4);
        if (!command.frameId.HasValue)
            return await AwaitScript(EvaluateMedia("", null, command.script), maximum);
        var frame = RequireFrame(command.frameId.Value);
        int[] indices = await FrameIndices(frame, maximum);
        return await AwaitScript(frameProtocol.RunInDefaultContext(indices,
            (session, context) => EvaluateMedia(session, context, command.script)), maximum, frame);
    }

    private async Task<object> EvaluateMedia(string session, string context, string script)
    {
        // O comando corresponde a uma tecla explícita da janela Webvox.
        var parameters = new Dictionary<string, object> {
            { "expression", script }, { "userGesture", true }, { "awaitPromise", true }, { "returnByValue", true }
        };
        if (context != null)
            parameters["uniqueContextId"] = context;
        string data = await Browser.CallDevToolsProtocolMethodForSessionAsync(session, "Runtime.evaluate",
            json.Serialize(parameters));
        var response = json.Deserialize<Dictionary<string, object>>(data);
        if (response.ContainsKey("exceptionDetails"))
            throw new WebViewProtocolException("javascript error", "O controle de mídia da página falhou.");
        return ((Dictionary<string, object>)response["result"])["value"];
    }

    private async Task<object> SelectFile(WebViewCommand command)
    {
        string file = command.filePath;
        if (String.IsNullOrEmpty(file) || !Path.IsPathRooted(file) ||
            Path.GetFullPath(file) != file || !File.Exists(file))
            throw new WebViewProtocolException("invalid argument", "Informe o caminho absoluto de um arquivo existente.");
        if (command.node <= 0 || String.IsNullOrEmpty(command.documentId))
            throw new WebViewProtocolException("invalid argument", "Informe o campo de arquivo da página.");
        string document = json.Serialize(command.documentId);
        string node = command.node.ToString(CultureInfo.InvariantCulture);
        string lookup = "const state = window[Symbol.for('webvox.reader')]; " +
            "if (state?.document !== " + document + ") return null; const field = state.nodes.get(" + node + "); " +
            "if (!field?.isConnected || !field.matches('input[type=file]:enabled') || " +
            "field.webkitdirectory || field.getAttribute('aria-disabled') === 'true') return null; ";
        TimeSpan maximum = TimeSpan.FromSeconds(10);
        if (command.frameId.HasValue)
            return await AwaitScript(SelectFrameFile(RequireFrame(command.frameId.Value), file, lookup, maximum), maximum);
        await EnsureDocument();
        return await AwaitScript(SelectFileField("", null, file, lookup + "return field;"), maximum);
    }

    private async Task<object> SelectFrameFile(WebViewFrame frame, string file, string lookup, TimeSpan maximum)
    {
        await EnsureFrameDocument(frame);
        int[] indices = await FrameIndices(frame, maximum);
        // O contexto do protocolo deve ser o mesmo documento que a janela do WebView2 selecionou.
        string marker = json.Serialize(Guid.NewGuid().ToString("N"));
        string identified = lookup + "state.fileSelection = " + marker + "; return true;";
        if (await RunFrameScript(frame, "(() => {" + identified + "})()", maximum) != "true")
            throw StaleFileField();
        string select = lookup + "if (state.fileSelection !== " + marker + ") return null; " +
            "delete state.fileSelection; return field;";
        return await frameProtocol.RunInDefaultContext(indices,
            (session, context) => SelectFileField(session, context, file, select));
    }

    private async Task<object> SelectFileField(string session, string context, string file, string script)
    {
        string expression = "(() => {" + script + "})()";
        object parameters = context == null ? (object)new { expression } : new { expression, uniqueContextId = context };
        string result = await Browser.CallDevToolsProtocolMethodForSessionAsync(session, "Runtime.evaluate",
            json.Serialize(parameters));
        var response = json.Deserialize<Dictionary<string, object>>(result);
        var field = (Dictionary<string, object>)response["result"];
        object objectId;
        if (!field.TryGetValue("objectId", out objectId))
            throw StaleFileField();
        await UpdateFileField(session, file, objectId);
        return null;
    }

    private static WebViewProtocolException StaleFileField()
    {
        return new WebViewProtocolException("stale element reference", "O campo de arquivo mudou. Localize o controle atualizado.");
    }

    private async Task UpdateFileField(string session, string file, object objectId)
    {
        Task release;
        try
        {
            string parameters = json.Serialize(new { files = new[] { file }, objectId });
            await Browser.CallDevToolsProtocolMethodForSessionAsync(session, "DOM.setFileInputFiles", parameters);
        }
        finally
        {
            release = ReleaseFileField(session, objectId);
        }
        await release;
    }

    private async Task ReleaseFileField(string session, object objectId)
    {
        try
        {
            await Browser.CallDevToolsProtocolMethodForSessionAsync(session, "Runtime.releaseObject",
                json.Serialize(new { objectId }));
        }
        catch (System.Runtime.InteropServices.COMException)
        {
            // O navegador pode descartar o objeto ao navegar durante o evento change.
        }
    }

    private async Task InitializeBrowser(string requestedDirectory, bool interactiveAuthentication, string acceptLanguage)
    {
        if (version != null)
            return;
        downloadDirectory = ValidateDownloadDirectory(requestedDirectory);
        CoreWebView2Environment environment;
        try
        {
            environment = await CoreWebView2Environment.CreateAsync(null, profile);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            throw new WebViewProtocolException("webview runtime missing",
                "Instale o Microsoft Edge WebView2 Runtime Evergreen para abrir o Webvox. Consulte o guia do pacote.");
        }
        await window.Initialize(environment);
        version = environment.BrowserVersionString;
        Browser.Settings.AreDefaultScriptDialogsEnabled = false;
        if (!String.IsNullOrEmpty(acceptLanguage))
        {
            Browser.WebResourceRequested += (sender, args) => args.Request.Headers.SetHeader("Accept-Language", acceptLanguage);
            foreach (string scheme in new[] { "http://*", "https://*" })
                Browser.AddWebResourceRequestedFilter(scheme, CoreWebView2WebResourceContext.Document,
                    CoreWebView2WebResourceRequestSourceKinds.All);
        }
        Browser.BasicAuthenticationRequested += (sender, args) =>
            authentication.Receive(args, interactiveAuthentication && !stopping);
        Browser.FrameCreated += (sender, args) => TrackFrame(args.Frame, null);
        if (downloadDirectory != null)
            Browser.DownloadStarting += DownloadStarting;
        Browser.ScriptDialogOpening += (sender, args) =>
        {
            if (stopping)
                return;
            dialogDeferral = args.GetDeferral();
            dialog = args;
            NotifyChange();
        };
        Browser.NavigationStarting += (sender, args) =>
        {
            if (navigationId != args.NavigationId)
            {
                navigationId = args.NavigationId;
                frameProtocol.StartTransfer();
                domVerifiedNavigationId = null;
                ready = false;
                completed = false;
                status = 0;
                navigationError = null;
            }
            Uri address;
            if (!NavigationAddress(args.Uri, out address))
            {
                args.Cancel = true;
                navigationError = "NavigationSchemeBlocked";
                completed = true;
            }
            requestedSource = address == null ? null : WithoutFragment(address);
            NotifyChange();
        };
        Browser.SourceChanged += (sender, args) =>
        {
            sourceRevision++;
            if (args.IsNewDocument)
                committedSourceNavigationId = navigationId;
            NotifyChange();
        };
        Browser.DOMContentLoaded += (sender, args) =>
        {
            if (args.NavigationId != navigationId)
                return;
            ready = true;
            NotifyChange();
        };
        Browser.NavigationCompleted += (sender, args) =>
        {
            if (args.NavigationId != navigationId)
                return;
            status = args.HttpStatusCode;
            if (args.IsSuccess && status < 400)
                authentication.ClearAttempt();
            if (!args.IsSuccess && status < 400 && navigationError == null)
                navigationError = args.WebErrorStatus.ToString();
            completed = true;
            NotifyChange();
        };
        Browser.NewWindowRequested += (sender, args) =>
        {
            args.Handled = true;
            Uri address;
            if ((args.IsUserInitiated || lifetime.Elapsed < popupUntil) &&
                NavigationAddress(args.Uri, out address) && (address.Scheme == "http" || address.Scheme == "https"))
            {
                popupUntil = TimeSpan.Zero;
                // Depois do evento, o controle pode aceitar outra navegação sem reentrância.
                window.BeginInvoke(new Action(() => Browser.Navigate(address.AbsoluteUri)));
            }
        };
        Browser.LaunchingExternalUriScheme += (sender, args) => args.Cancel = true;
        Browser.ProcessFailed += (sender, args) =>
        {
            switch (args.ProcessFailedKind)
            {
                case CoreWebView2ProcessFailedKind.BrowserProcessExited:
                case CoreWebView2ProcessFailedKind.RenderProcessExited:
                    if (processFailure != CoreWebView2ProcessFailedKind.BrowserProcessExited)
                        processFailure = args.ProcessFailedKind;
                    domVerifiedNavigationId = null;
                    NotifyChange();
                    break;
                // RenderProcessUnresponsive também ocorre com scripts demorados.
                // Os prazos das operações permitem a retomada sem invalidar a sessão.
            }
        };
        Browser.WebResourceResponseReceived += CaptureDocumentResponse;
        frameProtocol = new WebViewFrameProtocol(Browser, json);
        await frameProtocol.Enable();
    }

    private static string WithoutFragment(Uri address)
    {
        return address.GetLeftPart(UriPartial.Query);
    }

    private void CaptureDocumentResponse(object sender, CoreWebView2WebResourceResponseReceivedEventArgs args)
    {
        var headers = args.Request.Headers;
        Uri address;
        if (!headers.Contains("Sec-Fetch-Dest") || headers.GetHeader("Sec-Fetch-Dest") != "document" ||
            !Uri.TryCreate(args.Request.Uri, UriKind.Absolute, out address) || WithoutFragment(address) != requestedSource)
            return;
        var response = args.Response;
        int status = response.StatusCode;
        if (status < 200 || (status >= 300 && status < 400))
            return;
        var responseHeaders = response.Headers;
        string type = responseHeaders.Contains("Content-Type")
            ? responseHeaders.GetHeader("Content-Type").Split(';')[0].Trim().ToLowerInvariant() : "";
        if (!type.StartsWith("text/", StringComparison.Ordinal) && type != "application/xhtml+xml" && type != "application/xml")
            return;
        long length;
        sourceLength = !responseHeaders.Contains("Content-Encoding") && responseHeaders.Contains("Content-Length") &&
            Int64.TryParse(responseHeaders.GetHeader("Content-Length"), NumberStyles.None, CultureInfo.InvariantCulture,
                out length) ? (long?)length : null;
        sourceNavigationId = navigationId;
        // O stream só está disponível se solicitado durante a notificação da resposta.
        sourceResponse = ReadDocumentText(response);
    }

    private async Task<object> OriginalSource(string expectedUrl)
    {
        ulong pageId = committedSourceNavigationId;
        Uri current;
        Uri expected;
        if (!String.IsNullOrEmpty(expectedUrl) &&
            (!Uri.TryCreate(expectedUrl, UriKind.Absolute, out expected) ||
             !Uri.TryCreate(Browser.Source, UriKind.Absolute, out current) ||
             WithoutFragment(expected) != WithoutFragment(current)))
            throw new WebViewProtocolException("source changed", "O documento mudou antes de ser recebido.");
        var read = sourceResponse;
        if (read == null || sourceNavigationId != pageId)
            throw SourceUnavailable();
        if (await Task.WhenAny(read, Task.Delay(TimeSpan.FromSeconds(4))) != read)
            throw SourceUnavailable();
        string body = await read;
        if (body == null)
            throw SourceUnavailable();
        var result = await RunScript("document.characterSet");
        if (pageId != committedSourceNavigationId || read != sourceResponse)
            throw new WebViewProtocolException("source changed", "O documento mudou antes de ser recebido.");
        if (!result.Succeeded)
            throw SourceUnavailable();
        string charset = json.Deserialize<string>(result.ResultAsJson);
        return new { body, charset, length = sourceLength };
    }

    private async Task<object> OriginalFrameSource(WebViewFrame frame, string expectedUrl)
    {
        ulong pageId = frame.NavigationId;
        const string metadataScript = "[location.href, document.characterSet, performance.timeOrigin]";
        TimeSpan maximum = TimeSpan.FromSeconds(8);
        var metadata = json.Deserialize<object[]>(await RunFrameScript(frame, metadataScript, maximum));
        if (metadata == null || metadata.Length != 3)
            throw SourceUnavailable();
        string url = metadata[0] as string;
        if (!String.IsNullOrEmpty(expectedUrl) && !WebViewFrameProtocol.SameUrl(expectedUrl, url))
            throw WebViewFrameProtocol.Changed();
        int[] indices = await FrameIndices(frame, maximum);
        var result = await AwaitScript(frameProtocol.Read(indices, url, metadata[1] as string,
            Convert.ToDouble(metadata[2], CultureInfo.InvariantCulture)), maximum, frame);
        if (pageId != frame.NavigationId)
            throw WebViewFrameProtocol.Changed();
        return result;
    }

    private async Task<int[]> FrameIndices(WebViewFrame frame, TimeSpan maximum)
    {
        var indices = new Stack<int>();
        for (var current = frame; current != null; current = current.Parent)
        {
            int index;
            if (!Int32.TryParse(await RunFrameScript(current, FrameIndexScript, maximum),
                NumberStyles.None, CultureInfo.InvariantCulture, out index))
                throw MissingFrame();
            indices.Push(index);
        }
        return indices.ToArray();
    }

    private static WebViewProtocolException SourceUnavailable()
    {
        return new WebViewProtocolException("source unavailable",
            "O WebView2 não disponibilizou a resposta original desta página.");
    }

    private static async Task<string> ReadDocumentText(CoreWebView2WebResourceResponseView response)
    {
        try
        {
            using (Stream stream = await response.GetContentAsync())
            {
                if (stream == null)
                    return null;
                return await Task.Run(() =>
                {
                    using (var output = new MemoryStream())
                    {
                        var buffer = new byte[65536];
                        int count;
                        while ((count = stream.Read(buffer, 0, buffer.Length)) != 0)
                        {
                            if (output.Length + count > SourceLimit)
                                return null;
                            output.Write(buffer, 0, count);
                        }
                        return Convert.ToBase64String(output.GetBuffer(), 0, (int)output.Length);
                    }
                });
            }
        }
        catch (IOException)
        {
            return null;
        }
        catch (System.Runtime.InteropServices.COMException)
        {
            return null;
        }
    }

    private static string ValidateDownloadDirectory(string path)
    {
        if (String.IsNullOrEmpty(path))
            return null;
        string root = Path.GetPathRoot(path);
        // No Windows, "C:arquivos" e "\arquivos" têm raiz, mas dependem do diretório atual.
        if (root == null || root.Length < 3 || !Directory.Exists(path))
            throw new WebViewProtocolException("invalid argument",
                "Informe um diretório absoluto existente para os downloads do WebView2.");
        return Path.GetFullPath(path);
    }

    private void DownloadStarting(object sender, CoreWebView2DownloadStartingEventArgs args)
    {
        if (stopping || !Directory.Exists(downloadDirectory))
        {
            args.Cancel = true;
            return;
        }

        string name = Path.GetFileName(args.ResultFilePath);
        string id;
        string path;
        do
        {
            id = Guid.NewGuid().ToString("D");
            path = Path.Combine(downloadDirectory, id);
        } while (File.Exists(path) || Directory.Exists(path));
        args.ResultFilePath = path;
        args.Handled = true;

        var operation = args.DownloadOperation;
        string mime = operation.MimeType;
        downloadRevision++;
        if (!ready && (!completed || NavigationCanceled(navigationError)))
            downloadNavigationId = navigationId;
        downloads[id] = operation;
        downloadEvents.Add(new { id, name, mime, state = "started" });

        EventHandler<object> changed = null;
        changed = (source, eventArgs) =>
        {
            var state = operation.State;
            if (state == CoreWebView2DownloadState.InProgress)
                return;
            operation.StateChanged -= changed;
            downloads.Remove(id);
            downloadEvents.Add(new { id, name, mime, state = state == CoreWebView2DownloadState.Completed
                ? "completed" : "interrupted" });
        };
        operation.StateChanged += changed;
        changed(operation, EventArgs.Empty);
        NotifyChange();
    }

    private void TrackFrame(CoreWebView2Frame native, WebViewFrame parent)
    {
        uint id = native.FrameId;
        WebViewFrame previous;
        if (frames.TryGetValue(id, out previous))
        {
            if (parent != null)
                previous.Parent = parent;
            return;
        }
        var frame = new WebViewFrame(native, parent);
        frames.Add(id, frame);
        native.FrameCreated += (sender, args) => TrackFrame(args.Frame, frame);
        native.Destroyed += (sender, args) =>
        {
            frame.Destroyed = true;
            frames.Remove(id);
            NotifyChange();
        };
        native.NavigationStarting += (sender, args) =>
        {
            if (frame.NavigationId != args.NavigationId)
            {
                frame.NavigationId = args.NavigationId;
                frame.VerifiedNavigationId = null;
                frame.Entry = null;
                frame.Ready = false;
                frame.Completed = false;
                frame.Status = 0;
                frame.Error = null;
            }
            frame.Url = args.Uri;
            NotifyChange();
        };
        native.DOMContentLoaded += (sender, args) =>
        {
            if (args.NavigationId != frame.NavigationId)
                return;
            frame.Ready = true;
            NotifyChange();
        };
        native.NavigationCompleted += (sender, args) =>
        {
            if (args.NavigationId != frame.NavigationId)
                return;
            frame.Status = args.HttpStatusCode;
            if (!args.IsSuccess && frame.Status < 400)
                frame.Error = args.WebErrorStatus.ToString();
            frame.Completed = true;
            NotifyChange();
        };
        NotifyChange();
    }

    private static bool FrameAvailable(WebViewFrame frame)
    {
        for (var current = frame; current != null; current = current.Parent)
            if (current.Destroyed || current.Native.IsDestroyed() != 0)
                return false;
        return true;
    }

    private static WebViewProtocolException MissingFrame()
    {
        return new WebViewProtocolException("no such frame", "O quadro do WebView2 não está mais disponível.");
    }

    private WebViewFrame RequireFrame(uint id)
    {
        WebViewFrame frame;
        if (!frames.TryGetValue(id, out frame) || !FrameAvailable(frame))
            throw MissingFrame();
        return frame;
    }

    private async Task<uint> FindFrame(uint? parentId, int? index)
    {
        if (!index.HasValue || index.Value < 0)
            throw new WebViewProtocolException("invalid argument", "Informe o índice do quadro do WebView2.");
        WebViewFrame parent = parentId.HasValue ? RequireFrame(parentId.Value) : null;
        TimeSpan deadline = lifetime.Elapsed + TimeSpan.FromSeconds(2);
        string probe = parent == null ? "parent === top ? (" + FrameIndexScript + ") : -1" : FrameIndexScript;
        while (lifetime.Elapsed < deadline)
        {
            if (parent != null && !FrameAvailable(parent))
                throw MissingFrame();
            var candidates = new List<KeyValuePair<uint, WebViewFrame>>(frames);
            foreach (var candidate in candidates)
            {
                if (candidate.Value.Parent != parent || !FrameAvailable(candidate.Value))
                    continue;
                TimeSpan remaining = deadline - lifetime.Elapsed;
                if (remaining <= TimeSpan.Zero)
                    break;
                try
                {
                    string result = await RunFrameScript(candidate.Value, probe, remaining);
                    if (result == index.Value.ToString(CultureInfo.InvariantCulture))
                        return candidate.Key;
                }
                catch (WebViewProtocolException error)
                {
                    if (error.Code == "timeout")
                        throw MissingFrame();
                    if (error.Code != "no such frame")
                        throw;
                }
            }
            await Task.Delay(25);
        }
        throw MissingFrame();
    }

    private async Task RefreshFrameLocation(WebViewFrame frame)
    {
        if (!frame.Ready && !frame.Completed)
            return;
        ulong expectedNavigation = frame.NavigationId;
        string result = await RunFrameScript(frame, FrameLocationScript, TimeSpan.FromSeconds(10));
        var location = json.Deserialize<string[]>(result);
        if (location == null || location.Length != 2 || frame.NavigationId != expectedNavigation)
            return;
        frame.Url = location[0];
        frame.Entry = location[1];
    }

    private async Task<object> ReadFrameState(WebViewFrame frame)
    {
        await RefreshFrameLocation(frame);
        if (!FrameAvailable(frame))
            throw MissingFrame();
        return FrameState(frame);
    }

    private object FrameState(WebViewFrame frame, bool download = false)
    {
        return new
        {
            url = frame.Url,
            revision,
            navigationId = frame.NavigationId.ToString(CultureInfo.InvariantCulture),
            ready = frame.Ready,
            completed = frame.Completed,
            status = frame.Status,
            error = frame.Error,
            canGoBack = Browser.CanGoBack,
            canGoForward = Browser.CanGoForward,
            topNavigationId = navigationId.ToString(CultureInfo.InvariantCulture),
            topUrl = Browser.Source,
            downloadRevision,
            download,
        };
    }

    private async Task<object> BackFrame(WebViewFrame frame)
    {
        await RefreshFrameLocation(frame);
        string historyLength = await RunFrameScript(frame, "history.length", TimeSpan.FromSeconds(10));
        int historyCount;
        if (!Browser.CanGoBack && Int32.TryParse(historyLength, out historyCount) && historyCount <= 1)
            return FrameState(frame);
        var previousNavigation = frame.NavigationId;
        var previousUrl = frame.Url;
        var previousEntry = frame.Entry;
        var previousTopNavigation = navigationId;
        var previousTopSource = sourceRevision;
        long previousDownloads = downloadRevision;
        // O histórico principal pode omitir entradas do quadro em CanGoBack.
        await RunFrameScript(frame, "history.back()", TimeSpan.FromSeconds(10));
        TimeSpan started = lifetime.Elapsed;
        TimeSpan deadline = started + TimeSpan.FromSeconds(15);
        while (lifetime.Elapsed < deadline)
        {
            CheckDialog();
            if (downloadRevision != previousDownloads)
                return FrameAvailable(frame) ? FrameState(frame, true) : State(true);
            if (navigationId != previousTopNavigation || sourceRevision != previousTopSource)
            {
                await WaitUntil(() => ready || completed || downloadRevision != previousDownloads, deadline - lifetime.Elapsed);
                await WaitForCanceledDownload(previousDownloads, navigationError);
                return State(downloadRevision != previousDownloads);
            }
            if (!FrameAvailable(frame))
                throw MissingFrame();
            if (frame.Ready || frame.Completed)
            {
                try
                {
                    await RefreshFrameLocation(frame);
                }
                catch (WebViewProtocolException error)
                {
                    if (error.Code == "no such frame" && navigationId != previousTopNavigation)
                        continue;
                    throw;
                }
                if (frame.NavigationId != previousNavigation || frame.Url != previousUrl || frame.Entry != previousEntry)
                {
                    await WaitForCanceledDownload(previousDownloads, frame.Error);
                    return FrameState(frame, downloadRevision != previousDownloads);
                }
                if (lifetime.Elapsed - started >= TimeSpan.FromMilliseconds(350))
                    return FrameState(frame);
            }
            await Task.Delay(25);
        }
        throw new WebViewProtocolException("timeout", "O histórico do WebView2 não respondeu a tempo.");
    }

    private static bool NavigationAddress(string value, out Uri address)
    {
        return Uri.TryCreate(value, UriKind.Absolute, out address) &&
            (address.Scheme == "http" || address.Scheme == "https" || address.Scheme == "file" ||
             address.AbsoluteUri == "about:blank");
    }

    private static TaskCompletionSource<bool> NewChangeSignal()
    {
        return new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
    }

    private void NotifyChange()
    {
        revision++;
        TaskCompletionSource<bool> previous = change;
        change = NewChangeSignal();
        previous.TrySetResult(true);
    }

    private void CheckProcess()
    {
        if (processFailure == CoreWebView2ProcessFailedKind.BrowserProcessExited)
            throw new WebViewProtocolException("browser process failed", "O processo do WebView2 foi encerrado.");
        if (processFailure == CoreWebView2ProcessFailedKind.RenderProcessExited)
            throw new WebViewProtocolException("renderer exited", "O processo da página foi encerrado.");
    }

    private void CheckDialog()
    {
        CheckProcess();
        if (dialog != null)
            throw new WebViewProtocolException("unexpected alert open", "A página abriu um diálogo.");
        authentication.Check();
    }

    private CoreWebView2ScriptDialogOpeningEventArgs RequireDialog()
    {
        if (dialog == null)
            throw new WebViewProtocolException("no such alert", "A página não tem um diálogo aberto.");
        return dialog;
    }

    private void FinishDialog(bool accept)
    {
        if (dialog == null)
            return;
        var current = dialog;
        var deferral = dialogDeferral;
        dialog = null;
        dialogDeferral = null;
        try
        {
            if (accept)
            {
                if (current.Kind == CoreWebView2ScriptDialogKind.Prompt)
                    current.ResultText = current.DefaultText;
                current.Accept();
            }
        }
        finally
        {
            deferral.Complete();
            NotifyChange();
        }
    }

    private object State(bool download = false)
    {
        return new
        {
            url = Browser.Source,
            revision,
            progress = frameProtocol.Progress(),
            navigationId = navigationId.ToString(CultureInfo.InvariantCulture),
            ready,
            completed,
            status,
            error = navigationError,
            canGoBack = Browser.CanGoBack,
            canGoForward = Browser.CanGoForward,
            downloadRevision,
            download = download || (downloadNavigationId == navigationId && NavigationCanceled(navigationError)),
        };
    }

    private async Task<object> PollTransfer()
    {
        // Devolva o canal ao teclado entre consultas para permitir Stop durante a transferência.
        if (pageTransfer == null)
            throw new WebViewProtocolException("invalid request", "Nenhuma página em transferência.");
        if (await Task.WhenAny(pageTransfer, Task.Delay(25)) != pageTransfer)
            return frameProtocol.Progress();
        var result = pageTransfer;
        pageTransfer = null;
        return await result;
    }

    private async Task<object> Navigate(Action action)
    {
        ulong previousId = navigationId;
        long previousSource = sourceRevision;
        long previousDownloads = downloadRevision;
        action();
        try
        {
            await WaitUntil(() => downloadRevision != previousDownloads ||
                ((navigationId != previousId || sourceRevision != previousSource) && (ready || completed)),
                TimeSpan.FromSeconds(15));
        }
        catch (WebViewProtocolException error)
        {
            if (error.Code == "timeout")
                Browser.Stop();
            throw;
        }
        await WaitForCanceledDownload(previousDownloads, navigationError);
        return State(downloadRevision != previousDownloads);
    }

    private async Task WaitForCanceledDownload(long previousDownloads, string error)
    {
        if (downloadDirectory == null || downloadRevision != previousDownloads || !NavigationCanceled(error))
            return;
        // Uma resposta convertida em anexo pode encerrar a navegação antes do evento DownloadStarting.
        try
        {
            await WaitUntil(() => downloadRevision != previousDownloads, TimeSpan.FromMilliseconds(250));
        }
        catch (WebViewProtocolException exception)
        {
            if (exception.Code != "timeout")
                throw;
        }
    }

    private static bool NavigationCanceled(string error)
    {
        return error == "OperationCanceled" || error == "ConnectionAborted";
    }

    private async Task WaitUntil(Func<bool> condition, TimeSpan maximum)
    {
        Task timeout = Task.Delay(maximum);
        while (!condition())
        {
            CheckDialog();
            if (await Task.WhenAny(change.Task, timeout) == timeout)
                throw new WebViewProtocolException("timeout", "O WebView2 não concluiu a operação a tempo.");
        }
        CheckDialog();
    }

    private sealed class ScriptResult
    {
        public readonly string Json;
        public ScriptResult(string json) { Json = String.IsNullOrEmpty(json) ? "null" : json; }
    }

    private async Task<object> Execute(WebViewCommand command)
    {
        if (String.IsNullOrWhiteSpace(command.script))
            throw new WebViewProtocolException("invalid argument", "Informe o script do WebView2.");
        if (command.observing)
        {
            if (!ready && !completed)
                return null;
        }
        else
            await EnsureDocument();
        if (command.followNewWindow)
            popupUntil = lifetime.Elapsed + TimeSpan.FromSeconds(1);
        try
        {
            var result = await RunScript(command.script, command.observing);
            if (!result.Succeeded)
                throw new WebViewProtocolException("javascript error",
                    result.Exception == null ? "O WebView2 não conseguiu executar o script." : result.Exception.Message);
            return new ScriptResult(result.ResultAsJson);
        }
        catch
        {
            if (command.followNewWindow)
                popupUntil = TimeSpan.Zero;
            throw;
        }
    }

    private async Task<object> ExecuteInFrame(WebViewFrame frame, WebViewCommand command)
    {
        if (String.IsNullOrWhiteSpace(command.script))
            throw new WebViewProtocolException("invalid argument", "Informe o script do WebView2.");
        if (command.observing)
        {
            if (!frame.Ready && !frame.Completed)
                return null;
        }
        else
            await EnsureFrameDocument(frame);
        if (command.followNewWindow)
            popupUntil = lifetime.Elapsed + TimeSpan.FromSeconds(1);
        try
        {
            string result = await RunFrameScript(frame, command.script, ScriptTimeout(command.observing));
            return new ScriptResult(result);
        }
        catch
        {
            if (command.followNewWindow)
                popupUntil = TimeSpan.Zero;
            throw;
        }
    }

    private async Task EnsureFrameDocument(WebViewFrame frame)
    {
        TimeSpan deadline = lifetime.Elapsed + TimeSpan.FromSeconds(10);
        while (frame.VerifiedNavigationId != frame.NavigationId)
        {
            TimeSpan remaining = deadline - lifetime.Elapsed;
            if (remaining <= TimeSpan.Zero)
                throw new WebViewProtocolException("timeout", "O documento do quadro ainda não está disponível.");
            await WaitUntil(() => frame.Ready || frame.Completed || !FrameAvailable(frame), remaining);
            ulong expectedNavigation = frame.NavigationId;
            string probe = await RunFrameScript(frame, "document.documentElement !== null", remaining);
            if (probe == "true" && frame.NavigationId == expectedNavigation)
            {
                frame.VerifiedNavigationId = expectedNavigation;
                return;
            }
            await Task.Delay(30);
        }
    }

    private async Task EnsureDocument()
    {
        TimeSpan deadline = lifetime.Elapsed + TimeSpan.FromSeconds(10);
        while (domVerifiedNavigationId != navigationId)
        {
            TimeSpan remaining = deadline - lifetime.Elapsed;
            if (remaining <= TimeSpan.Zero)
                throw new WebViewProtocolException("timeout", "O documento do WebView2 ainda não está disponível.");
            await WaitUntil(() => ready || completed, remaining);
            ulong expectedNavigation = navigationId;
            var probe = await RunScript("document.documentElement !== null");
            if (probe.Succeeded && probe.ResultAsJson == "true" && navigationId == expectedNavigation)
            {
                domVerifiedNavigationId = expectedNavigation;
                return;
            }
            await Task.Delay(30);
        }
    }

    private static TimeSpan ScriptTimeout(bool observing)
    {
        return TimeSpan.FromSeconds(observing ? 1 : 10);
    }

    private Task<CoreWebView2ExecuteScriptResult> RunScript(string script, bool observing = false)
    {
        CheckDialog();
        return AwaitScript(Browser.ExecuteScriptWithResultAsync(script), ScriptTimeout(observing));
    }

    private async Task<string> RunFrameScript(WebViewFrame frame, string script, TimeSpan maximum)
    {
        CheckDialog();
        if (!FrameAvailable(frame))
            throw MissingFrame();
        try
        {
            return await AwaitScript(frame.Native.ExecuteScriptAsync(script), maximum, frame);
        }
        catch (System.Runtime.InteropServices.COMException)
        {
            if (!FrameAvailable(frame))
                throw MissingFrame();
            throw;
        }
    }

    private async Task<T> AwaitScript<T>(Task<T> execution, TimeSpan maximum, WebViewFrame frame = null)
    {
        Task timeout = Task.Delay(maximum);
        while (!execution.IsCompleted)
        {
            CheckDialog();
            if (frame != null && !FrameAvailable(frame))
                throw MissingFrame();
            if (await Task.WhenAny(execution, change.Task, timeout) == timeout)
                throw new WebViewProtocolException("timeout", "O script do WebView2 excedeu o tempo limite.");
        }
        CheckDialog();
        if (frame != null && !FrameAvailable(frame))
            throw MissingFrame();
        return await execution;
    }
}
