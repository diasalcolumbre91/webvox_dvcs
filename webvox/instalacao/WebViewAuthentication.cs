using System;
using System.Collections.Generic;
using Microsoft.Web.WebView2.Core;

internal sealed class WebViewAuthentication
{
    private sealed class Request
    {
        public int Id;
        public string Origin;
        public CoreWebView2BasicAuthenticationRequestedEventArgs Event;
        public CoreWebView2Deferral Deferral;
    }

    private readonly Queue<Request> pending = new Queue<Request>();
    private readonly Action notify;
    private int sequence;
    private string attemptedOrigin;
    private string attemptedChallenge;

    public WebViewAuthentication(Action notify)
    {
        this.notify = notify;
    }

    public void Receive(CoreWebView2BasicAuthenticationRequestedEventArgs args, bool interactive)
    {
        Uri address;
        if (!interactive || !Uri.TryCreate(args.Uri, UriKind.Absolute, out address) ||
            (address.Scheme != "https" && address.Scheme != "http"))
        {
            args.Cancel = true;
            return;
        }
        var origin = new UriBuilder(address.Scheme, address.Host, address.Port).Uri;
        pending.Enqueue(new Request { Id = ++sequence, Origin = origin.GetLeftPart(UriPartial.Authority),
            Event = args, Deferral = args.GetDeferral() });
        notify();
    }

    public void Check()
    {
        if (pending.Count != 0)
            throw new WebViewProtocolException("authentication required", "O navegador solicitou autenticação.");
    }

    public object Describe()
    {
        var request = Current();
        return new { id = request.Id, origin = request.Origin,
            rejected = request.Origin == attemptedOrigin && request.Event.Challenge == attemptedChallenge };
    }

    public void Respond(int id, string username, string password)
    {
        var request = Current();
        if (request.Id != id)
            throw new WebViewProtocolException("no such authentication", "O pedido de autenticação mudou.");
        pending.Dequeue();
        try
        {
            if (String.IsNullOrEmpty(username) || password == null)
            {
                request.Event.Cancel = true;
                ClearAttempt();
                return;
            }
            request.Event.Cancel = true;
            request.Event.Response.UserName = username;
            request.Event.Response.Password = password;
            attemptedOrigin = request.Origin;
            attemptedChallenge = request.Event.Challenge;
            request.Event.Cancel = false;
        }
        finally
        {
            request.Deferral.Complete();
            notify();
        }
    }

    public void CancelPending()
    {
        while (pending.Count != 0)
            Respond(pending.Peek().Id, null, null);
        ClearAttempt();
    }

    public void ClearAttempt()
    {
        attemptedOrigin = null;
        attemptedChallenge = null;
    }

    private Request Current()
    {
        if (pending.Count == 0)
            throw new WebViewProtocolException("no such authentication", "O navegador não está aguardando uma senha.");
        return pending.Peek();
    }
}
