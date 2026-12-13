using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.Web.WebView2.Core;

internal sealed class WebViewFrameProtocol
{
    private const int SourceLimit = 16 * 1024 * 1024;
    private const int ResponseLimit = 256;
    private const string NetworkOptions = "{\"maxTotalBufferSize\":33554432,\"maxResourceBufferSize\":16777216," +
        "\"enableDurableMessages\":true}";
    private const string AttachOptions = "{\"autoAttach\":true,\"waitForDebuggerOnStart\":false,\"flatten\":true," +
        "\"filter\":[{\"type\":\"iframe\"}]}";
    private readonly CoreWebView2 browser;
    private readonly JavaScriptSerializer json;
    private readonly Dictionary<string, string> sessions = new Dictionary<string, string>();
    private readonly Dictionary<string, Response> responses = new Dictionary<string, Response>();
    private readonly Queue<string> responseOrder = new Queue<string>();

    private string rootFrame;
    private string documentRequest;
    private long received;
    private long? expected;
    private bool compressed;

    public void StartTransfer()
    {
        documentRequest = null;
        received = 0;
        expected = null;
    }

    public object Progress()
    {
        return new { pending = true, received, total = expected };
    }

    private void DataReceived(object sender, CoreWebView2DevToolsProtocolEventReceivedEventArgs args)
    {
        if (documentRequest == null)
            return;
        var data = Parse(args.ParameterObjectAsJson);
        if (Field(data, "requestId") != documentRequest)
            return;
        object count;
        if (data.TryGetValue(compressed ? "encodedDataLength" : "dataLength", out count))
            received += Convert.ToInt64(count, CultureInfo.InvariantCulture);
    }

    private void Finished(object sender, CoreWebView2DevToolsProtocolEventReceivedEventArgs args)
    {
        if (documentRequest != null && Field(Parse(args.ParameterObjectAsJson), "requestId") == documentRequest)
        {
            received = expected ?? received;
            documentRequest = null;
        }
    }

    private sealed class Response
    {
        public string Frame;
        public string Request;
        public string Session;
    }

    private sealed class FrameTarget
    {
        public string Session = "";
        public string Id;
        public Dictionary<string, object> Owner;
    }

    public WebViewFrameProtocol(CoreWebView2 browser, JavaScriptSerializer json)
    {
        this.browser = browser;
        this.json = json;
    }

    public async Task Enable()
    {
        browser.GetDevToolsProtocolEventReceiver("Network.responseReceived").DevToolsProtocolEventReceived += Record;
        browser.GetDevToolsProtocolEventReceiver("Target.attachedToTarget").DevToolsProtocolEventReceived += Attached;
        browser.GetDevToolsProtocolEventReceiver("Target.detachedFromTarget").DevToolsProtocolEventReceived += Detached;
        await EnableSession("");
        browser.GetDevToolsProtocolEventReceiver("Network.dataReceived").DevToolsProtocolEventReceived += DataReceived;
        browser.GetDevToolsProtocolEventReceiver("Network.loadingFinished").DevToolsProtocolEventReceived += Finished;
        try
        {
            var tree = Child(await Call("", "Page.getFrameTree", new { }), "frameTree");
            rootFrame = Field(Child(tree, "frame"), "id");
        }
        catch (COMException) { /* O motor pode não oferecer contagem de bytes. */ }
    }

    private async Task EnableSession(string session)
    {
        try
        {
            await browser.CallDevToolsProtocolMethodForSessionAsync(session, "Network.enable", NetworkOptions);
            await browser.CallDevToolsProtocolMethodForSessionAsync(session, "Target.setAutoAttach", AttachOptions);
        }
        catch (COMException)
        {
            // Uma versão do motor pode recusar a observação ou encerrar o quadro antes de ativá-la.
        }
    }

    private async void Attached(object sender, CoreWebView2DevToolsProtocolEventReceivedEventArgs args)
    {
        var data = Parse(args.ParameterObjectAsJson);
        var target = Child(data, "targetInfo");
        string session = Field(data, "sessionId");
        string id = Field(target, "targetId");
        if (Field(target, "type") != "iframe" || session == null || id == null)
            return;
        sessions[id] = session;
        await EnableSession(session);
    }

    private void Detached(object sender, CoreWebView2DevToolsProtocolEventReceivedEventArgs args)
    {
        string session = Field(Parse(args.ParameterObjectAsJson), "sessionId");
        string detached = null;
        foreach (var entry in sessions)
            if (entry.Value == session)
            {
                detached = entry.Key;
                break;
            }
        if (detached != null)
            sessions.Remove(detached);
    }

    private void Record(object sender, CoreWebView2DevToolsProtocolEventReceivedEventArgs args)
    {
        string message = args.ParameterObjectAsJson;
        if (message.IndexOf("\"Document\"", StringComparison.Ordinal) < 0)
            return;
        var data = Parse(message);
        if (Field(data, "type") != "Document")
            return;
        string loader = Field(data, "loaderId");
        string frame = Field(data, "frameId");
        string request = Field(data, "requestId");
        if (String.IsNullOrEmpty(loader) || frame == null || request == null)
            return;
        if (frame == rootFrame)
        {
            StartTransfer();
            documentRequest = request;
            var headers = Child(Child(data, "response"), "headers");
            compressed = false;
            if (headers != null)
                foreach (var header in headers)
                {
                    long length;
                    if (String.Equals(header.Key, "Content-Length", StringComparison.OrdinalIgnoreCase) &&
                        Int64.TryParse(header.Value as string, NumberStyles.None, CultureInfo.InvariantCulture, out length))
                        expected = length;
                    if (String.Equals(header.Key, "Content-Encoding", StringComparison.OrdinalIgnoreCase))
                        compressed = true;
                }
        }
        if (!responses.ContainsKey(loader))
        {
            if (responseOrder.Count == ResponseLimit)
                responses.Remove(responseOrder.Dequeue());
            responseOrder.Enqueue(loader);
        }
        responses[loader] = new Response { Frame = frame, Request = request, Session = args.SessionId };
    }

    public async Task<object> Read(int[] indices, string url, string charset, double timeOrigin)
    {
        try
        {
            var target = await Locate(indices);
            string session = target.Session;
            string frame = target.Id;
            var finalTree = Child(await Call(session, "Page.getFrameTree", new { }), "frameTree");
            var document = FindFrame(finalTree, frame);
            int context = await IsolatedWorld(session, frame);
            var observed = Child(await Call(session, "Runtime.evaluate", new { contextId = context,
                expression = "performance.timeOrigin", returnByValue = true }), "result");
            object observedTime;
            if (document == null || !SameUrl(Field(document, "url"), url) || observed == null ||
                !observed.TryGetValue("value", out observedTime) ||
                Convert.ToDouble(observedTime, CultureInfo.InvariantCulture) != timeOrigin)
                throw Changed();

            if (url == "about:srcdoc")
            {
                string embedded = Attribute(target.Owner, "srcdoc");
                if (embedded == null || Encoding.UTF8.GetByteCount(embedded) > SourceLimit)
                    throw Unavailable();
                return new { body = Convert.ToBase64String(Encoding.UTF8.GetBytes(embedded)), binary = true };
            }
            Response response;
            string loader = Field(document, "loaderId");
            if (loader == null || !responses.TryGetValue(loader, out response) || response.Frame != frame)
                throw Unavailable();
            var resource = await Call(response.Session, "Network.getResponseBody", new { requestId = response.Request });
            string original = Field(resource, "body");
            if (original == null)
                throw Unavailable();
            bool binary = resource["base64Encoded"] is bool && (bool)resource["base64Encoded"];
            if (binary ? original.Length > 4 * ((SourceLimit + 2) / 3) : Encoding.UTF8.GetByteCount(original) > SourceLimit)
                throw Unavailable();
            string body = binary ? original : Convert.ToBase64String(Encoding.UTF8.GetBytes(original));
            return new { body, charset, binary };
        }
        catch (COMException)
        {
            throw Unavailable();
        }
    }

    private async Task<FrameTarget> Locate(int[] indices)
    {
        var root = Child(await Call("", "Page.getFrameTree", new { }), "frameTree");
        var target = new FrameTarget { Id = Field(Child(root, "frame"), "id") };
        foreach (int index in indices)
        {
            target.Owner = await OwnerNode(target.Session, target.Id, index);
            target.Id = Field(target.Owner, "frameId");
            if (target.Id == null)
                throw new WebViewProtocolException("no such frame", "O quadro do WebView2 não está mais disponível.");
            string childSession;
            if (sessions.TryGetValue(target.Id, out childSession))
                target.Session = childSession;
        }
        return target;
    }

    public async Task<object> RunInDefaultContext(int[] indices, Func<string, string, Task<object>> operation)
    {
        var target = await Locate(indices);
        var context = new TaskCompletionSource<string>();
        var receiver = browser.GetDevToolsProtocolEventReceiver("Runtime.executionContextCreated");
        EventHandler<CoreWebView2DevToolsProtocolEventReceivedEventArgs> created = (sender, args) =>
        {
            if (args.SessionId != target.Session)
                return;
            var details = Child(Parse(args.ParameterObjectAsJson), "context");
            var auxiliary = Child(details, "auxData");
            object isDefault;
            if (Field(auxiliary, "frameId") == target.Id && auxiliary.TryGetValue("isDefault", out isDefault) &&
                Object.Equals(isDefault, true))
                context.TrySetResult(Field(details, "uniqueId"));
        };
        receiver.DevToolsProtocolEventReceived += created;
        object result;
        Task disable;
        try
        {
            await Call(target.Session, "Runtime.enable", new { });
            if (await Task.WhenAny(context.Task, Task.Delay(2000)) != context.Task || await context.Task == null)
                throw new WebViewProtocolException("no such frame", "O contexto do quadro do WebView2 não está disponível.");
            result = await operation(target.Session, await context.Task);
        }
        finally
        {
            receiver.DevToolsProtocolEventReceived -= created;
            disable = DisableRuntime(target.Session);
        }
        await disable;
        return result;
    }

    private async Task DisableRuntime(string session)
    {
        try
        {
            await Call(session, "Runtime.disable", new { });
        }
        catch (COMException)
        {
            // A página pode destruir o contexto durante a seleção de um arquivo.
        }
    }

    private async Task<Dictionary<string, object>> OwnerNode(string session, string frame, int index)
    {
        int context = await IsolatedWorld(session, frame);
        string expression = "(() => { const child = window.frames[" + index.ToString(CultureInfo.InvariantCulture) +
            "]; const roots = [document]; while (roots.length) { for (const node of roots.pop().querySelectorAll('*')) { " +
            "if (node.shadowRoot) roots.push(node.shadowRoot); " +
            "if (node.matches('iframe,frame') && node.contentWindow === child) return node; } } return null; })()";
        var owner = Child(await Call(session, "Runtime.evaluate", new { contextId = context, expression,
            returnByValue = false }), "result");
        string objectId = Field(owner, "objectId");
        if (objectId == null)
            return null;
        var node = Child(await Call(session, "DOM.describeNode", new { objectId }), "node");
        await Call(session, "Runtime.releaseObject", new { objectId });
        return node;
    }

    private async Task<int> IsolatedWorld(string session, string frame)
    {
        if (frame == null)
            throw Unavailable();
        var world = await Call(session, "Page.createIsolatedWorld", new { frameId = frame, worldName = "Webvox" });
        return Convert.ToInt32(world["executionContextId"], CultureInfo.InvariantCulture);
    }

    private async Task<Dictionary<string, object>> Call(string session, string method, object arguments)
    {
        return Parse(await browser.CallDevToolsProtocolMethodForSessionAsync(session ?? "", method, json.Serialize(arguments)));
    }

    private Dictionary<string, object> Parse(string data)
    {
        return json.Deserialize<Dictionary<string, object>>(data);
    }

    private static Dictionary<string, object> FindFrame(Dictionary<string, object> tree, string id)
    {
        var frame = Child(tree, "frame");
        if (Field(frame, "id") == id)
            return frame;
        object children;
        if (tree != null && tree.TryGetValue("childFrames", out children))
            foreach (var child in (System.Collections.IEnumerable)children)
            {
                var found = FindFrame(child as Dictionary<string, object>, id);
                if (found != null)
                    return found;
            }
        return null;
    }

    private static Dictionary<string, object> Child(Dictionary<string, object> data, string key)
    {
        object value;
        return data != null && data.TryGetValue(key, out value) ? value as Dictionary<string, object> : null;
    }

    private static string Field(Dictionary<string, object> data, string key)
    {
        object value;
        return data != null && data.TryGetValue(key, out value) ? value as string : null;
    }

    private static string Attribute(Dictionary<string, object> node, string name)
    {
        object attributes;
        if (node != null && node.TryGetValue("attributes", out attributes))
        {
            var values = attributes as System.Collections.IList;
            if (values != null)
                for (int i = 0; i + 1 < values.Count; i += 2)
                    if ((string)values[i] == name)
                        return values[i + 1] as string;
        }
        return null;
    }

    public static bool SameUrl(string first, string second)
    {
        Uri left, right;
        return Uri.TryCreate(first, UriKind.Absolute, out left) && Uri.TryCreate(second, UriKind.Absolute, out right) &&
            left.GetLeftPart(UriPartial.Query) == right.GetLeftPart(UriPartial.Query);
    }

    public static WebViewProtocolException Changed()
    {
        return new WebViewProtocolException("source changed", "O documento mudou antes de ser recebido.");
    }

    private static WebViewProtocolException Unavailable()
    {
        return new WebViewProtocolException("source unavailable", "O WebView2 não disponibilizou a resposta original deste quadro.");
    }
}
