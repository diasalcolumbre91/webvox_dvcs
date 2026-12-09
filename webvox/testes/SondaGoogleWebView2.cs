// Sondagem da busca pública com um perfil separado do usuário.
using System;
using System.IO;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class Sonda
{
    [STAThread]
    private static int Main(string[] args)
    {
        string pastaPerfil = args[0];
        string registro = args[1];
        string extrator = File.ReadAllText(args[2]);
        bool usarFormulario = args.Length > 3 && args[3] == "--formulario";
        string mapaParaDvcs = args.Length > 4 ? args[4] : null;
        string usarMapa = "(function() { if (!document.documentElement) return false; " +
            "const pagina = (function() {\n" + extrator + "\n})(); " +
            "const nodes = window[Symbol.for('webvox.reader')].nodes; ";
        string preencher = usarMapa +
            "const termo = pagina.items.find(i => i.kind === 'edit' && /^(pesquisar|search)$/i.test(i.text)); " +
            "const campo = nodes.get(termo?.node); if (!campo) return false; " +
            "campo.value = 'Dosvox UFRJ'; " +
            "for (const tipo of ['input', 'change']) campo.dispatchEvent(new Event(tipo, { bubbles: true })); " +
            "return true; })()";
        string buscar = usarMapa +
            "const pesquisar = pagina.items.find(i => i.kind === 'button' && /^(pesquisa google|google search)$/i.test(i.text)); " +
            "const botao = nodes.get(pesquisar?.node); if (!botao) return false; " +
            "const tipo = botao.type; " +
            "if (botao.form && tipo === 'submit') botao.form.requestSubmit(botao); else botao.click(); " +
            "return { tipo, tag: botao.tagName, temFormulario: !!botao.form }; })()";
        string script = "(function() { if (!document.documentElement) return { estado: document.readyState, " +
            "caminho: location.pathname }; try { const pagina = (function() {\n" + extrator +
            "\n})(); const resultados = pagina.items.filter(item => item.kind === 'link' && " +
            "((item.href || '').includes('intervox.nce.ufrj.br/dosvox') || /dosvox/i.test(item.text))); " +
            "return { titulo: document.title, quantidade: pagina.items.length, " +
            "verificacao: pagina.items.some(item => item.kind === 'frame' && (item.href ?? '').includes('/recaptcha/')), " +
            "resultados: resultados.slice(0, 6).map(item => { " +
            "const url = new URL(item.href, document.baseURI); return { texto: item.text, destino: url.host + url.pathname }; " +
            "}) }; " +
            "} catch (e) { return { erro: String(e), titulo: document.title }; } })()";
        string abrirResultado = "(function() { " +
            "const pagina = (function() {\n" + extrator + "\n})(); " +
            "const elo = pagina.items.find(item => item.kind === 'link' && " +
            "/dosvox/i.test(item.text) && /ufrj|intervox/i.test(item.text)); " +
            "if (!elo) return false; " +
            "window[Symbol.for('webvox.reader')].nodes.get(elo.node).click(); return elo.text; })()";
        int codigo = 4;
        bool formularioEnviado = false;
        Application.EnableVisualStyles();
        using (var janela = new Form { Text = "Webvox - sondagem WebView2", Width = 1000, Height = 750 })
        using (var navegador = new WebView2 { Dock = DockStyle.Fill })
        using (var limite = new Timer { Interval = 25000 })
        {
            janela.Controls.Add(navegador);
            limite.Tick += (origem, evento) =>
            {
                File.AppendAllText(registro, "Tempo limite do WebView2.\n");
                janela.Close();
            };
            janela.Shown += async (origem, evento) =>
            {
                try
                {
                    var ambiente = await CoreWebView2Environment.CreateAsync(null, pastaPerfil);
                    await navegador.EnsureCoreWebView2Async(ambiente);
                    File.AppendAllText(registro, "WebView2 " + ambiente.BrowserVersionString + "\n");
                    ulong ultimaNavegacao = 0;
                    bool abriuResultado = false;
                    navegador.NavigationStarting += (controle, navegacao) => ultimaNavegacao = navegacao.NavigationId;
                    navegador.CoreWebView2.DOMContentLoaded += async (controle, pagina) =>
                    {
                        Uri endereco = navegador.Source;
                        if (!usarFormulario || formularioEnviado || endereco.AbsolutePath != "/" ||
                            (endereco.Host != "www.google.com.br" && endereco.Host != "www.google.com"))
                            return;
                        formularioEnviado = true;
                        bool preencheu = false;
                        string enviou = "false";
                        for (int tentativa = 0; tentativa < 16; tentativa++)
                        {
                            if (pagina.NavigationId != ultimaNavegacao)
                                return;
                            if (!preencheu)
                                preencheu = await navegador.ExecuteScriptAsync(preencher) == "true";
                            else
                                enviou = await navegador.ExecuteScriptAsync(buscar);
                            if (enviou.StartsWith("{"))
                                break;
                            await System.Threading.Tasks.Task.Delay(250);
                        }
                        File.AppendAllText(registro, "Campo preenchido: " + preencheu + "\n");
                        File.AppendAllText(registro, "Formulario enviado: " + enviou + "\n");
                        if (!enviou.StartsWith("{"))
                            janela.Close();
                    };
                    navegador.CoreWebView2.NewWindowRequested += (controle, novaJanela) =>
                    {
                        novaJanela.Handled = true;
                        if (abriuResultado && new Uri(novaJanela.Uri).Scheme == "https")
                            navegador.CoreWebView2.Navigate(novaJanela.Uri);
                    };
                    navegador.NavigationCompleted += async (controle, navegacao) =>
                    {
                        try
                        {
                            Uri endereco = navegador.Source;
                            File.AppendAllText(registro, "HTTP " + navegacao.HttpStatusCode + " " +
                                endereco.Host + endereco.AbsolutePath + " (WebView2 " + navegacao.WebErrorStatus + ")\n");
                            if (usarFormulario && endereco.AbsolutePath == "/" &&
                                (endereco.Host == "www.google.com.br" || endereco.Host == "www.google.com"))
                                return;
                            if (abriuResultado && endereco.Host == "intervox.nce.ufrj.br")
                            {
                                string titulo = await navegador.ExecuteScriptAsync("document.title");
                                File.AppendAllText(registro, "Destino: " + titulo + "\n");
                                codigo = navegacao.HttpStatusCode == 200 && titulo != "null" ? 0 : 2;
                                janela.Close();
                                return;
                            }
                            string mapa = "null";
                            for (int tentativa = 0; tentativa < 20; tentativa++)
                            {
                                if (navegacao.NavigationId != ultimaNavegacao)
                                    return;
                                mapa = await navegador.ExecuteScriptAsync(script);
                                if (mapa.Contains("\"resultados\":[{") || mapa.Contains("\"verificacao\":true"))
                                    break;
                                await System.Threading.Tasks.Task.Delay(250);
                            }
                            File.AppendAllText(registro, mapa + "\n");
                            if (!abriuResultado && navegacao.HttpStatusCode == 200 && mapa.Contains("\"resultados\":[{"))
                            {
                                if (mapaParaDvcs != null)
                                {
                                    string pagina = await navegador.ExecuteScriptAsync("(function() {\n" + extrator + "\n})()");
                                    File.WriteAllText(mapaParaDvcs, pagina);
                                }
                                abriuResultado = true;
                                string clicou = await navegador.ExecuteScriptAsync(abrirResultado);
                                File.AppendAllText(registro, "Elo ativado: " + clicou + "\n");
                                if (clicou.StartsWith("\""))
                                    return;
                            }
                            codigo = 2;
                        }
                        catch (Exception erro)
                        {
                            File.AppendAllText(registro, erro.GetType().Name + ": " + erro.Message + "\n");
                        }
                        janela.Close();
                    };
                    navegador.CoreWebView2.Navigate(usarFormulario ? "https://www.google.com/" :
                        "https://www.google.com/search?q=Dosvox+UFRJ");
                }
                catch (Exception erro)
                {
                    File.AppendAllText(registro, erro.GetType().Name + ": " + erro.Message + "\n");
                    janela.Close();
                }
            };
            limite.Start();
            Application.Run(janela);
        }
        return codigo;
    }
}
