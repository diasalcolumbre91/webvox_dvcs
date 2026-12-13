using System;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

// O formulário fornece o HWND e o laço de mensagens. Somente o DVCS
// recebe o teclado. O controlador permanece ativo para renderizar a página.
internal sealed class WebViewWindow : Form
{
    private CoreWebView2Controller controller;
    public CoreWebView2 Browser { get; private set; }

    public WebViewWindow()
    {
        Text = "Google no Webvox";
        Width = 1024;
        Height = 768;
        ShowInTaskbar = false;
    }

    public void Run(Func<Task> runProtocol)
    {
        // Application.Run(this) exibiria o formulário ao iniciar.
        CreateHandle();
        BeginInvoke(new Action(async () =>
        {
            try { await runProtocol(); }
            finally { Application.ExitThread(); }
        }));
        Application.Run();
    }

    public async Task Initialize(CoreWebView2Environment environment)
    {
        controller = await environment.CreateCoreWebView2ControllerAsync(Handle);
        controller.Bounds = ClientRectangle;
        controller.IsVisible = true;
        Browser = controller.CoreWebView2;
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && controller != null)
        {
            controller.Close();
            controller = null;
        }
        base.Dispose(disposing);
    }
}
