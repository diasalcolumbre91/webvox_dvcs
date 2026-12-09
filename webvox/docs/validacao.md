# Validação no Windows

Ambiente do ensaio. Windows 11 Pro, AMD Ryzen 9 7900X com 12 núcleos e 24 threads, CPython 3.15.2 x86, DVCS v0.3, Chrome 158.0.8127.108 e ChromeDriver 158.0.8127.107. Os testes do navegador usam páginas locais e um perfil descartável do Chrome.

O manifesto do pacote opcional usa `158.0.8127.107`, publicado no canal estável do Chrome for Testing na consulta de 7 de dezembro de 2026. [Versões estáveis do Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json)

## Cobertura aferida

| Código de produção | Linhas | Desvios |
| --- | --- | --- |
| Python | 4.662 de 4.775, **97,63%** | 1.477 de 1.590, **92,89%** |
| JavaScript de leitura | 262 de 263, **99,61%** | 195 de 208, **93,75%** |
| JavaScript de mídia | 85 de 85, **100%** | 43 de 44, **97,72%** |
| C# do host WebView2 (`GoogleWebView.cs`) | 723 de 797, **90,72%** | |
| C# de autenticação (`WebViewAuthentication.cs`) | 57 de 59, **96,61%** | |
| C# de quadros (`WebViewFrameProtocol.cs`) | 187 de 205, **91,22%** | |

Passaram 174 testes unitários, 24 testes de integração ChromeDriver, um percurso pela janela DVCS e a instrumentação V8 dos dois arquivos JavaScript. O mínimo de cobertura de linhas por módulo Python foi 91,10%, no adaptador de autenticação do Chrome. O módulo da Liane teve 99,40%. Os 17 percursos C# passaram com o WebView2 real e com o servidor de teste local. A janela de ensaio usa um desktop separado do teclado do usuário. Os três arquivos C# passaram pelo limite de 90% de cobertura de linhas.

O lançador x86 em Go atingiu 19 de 20 instruções, **95,00%**. O ensaio passou argumentos com acentos e espaços ao CPython empacotado, conferiu a saída com código 7 e verificou a mensagem de erro quando o runtime está ausente. O OpenCover mede separadamente as linhas dos três arquivos C# em um conector de teste com símbolos. [Instrumentação de executáveis Go](https://go.dev/doc/build-cover) · [OpenCover em processos x86](https://github.com/OpenCover/opencover/wiki/Usage)

O ensaio de Ctrl+C envia a tecla para a janela DVCS depois de avançar do elo para o parágrafo seguinte. O texto copiado é conferido num arquivo de ensaio. Os testes de unidade cobrem o conteúdo Unicode e a liberação do identificador de memória em falhas. [Contrato de SetClipboardData](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setclipboarddata)

Durante a validação inicial, a CPU total do Windows atingiu 61% em uma amostra e a RAM livre ficou em torno de 21,9 GiB. A execução paralela empregou quatro suítes independentes e até 24 tarefas de integridade e decodificação de áudio. A reprodução dos WAV e a digitação foram serializadas em suas respectivas sessões.

## Como reproduzir

Execute este comando na pasta de código do Webvox com as ferramentas de teste instaladas.

```powershell
.\testes\cobertura.ps1 -Preparar
```

O comando roda em paralelo os testes unitários, a integração WebDriver, as mensagens de teclado dirigidas à janela DVCS real e a cobertura V8 da leitura e do controle de mídia. A bateria exige mais de 90% de linhas em cada módulo Python e nos arquivos `pagina.js` e `midia.js`. O relatório Python também verifica o percentual combinado de linhas e desvios calculado pelo Coverage.py. Os relatórios detalhados ficam em `pesquisa/cobertura-python.json`, `pesquisa/cobertura-javascript.json` e `pesquisa/cobertura-midia.json`.

Após gerar o portátil, execute os ensaios adicionais. O primeiro grava a cobertura do lançador em `pesquisa/cobertura-lancador.txt`. O segundo prepara o OpenCover, executa o conector com o WebView2 e a janela DVCS e grava `pesquisa/cobertura-webview2.json`. Cada linha C# entra na medição quando contém o início de um ponto executável dos símbolos PDB. O comando retorna 1 quando algum dos três arquivos fica em 90% ou menos.

```powershell
python -X utf8 .\testes\medir_lancador.py
python -X utf8 .\testes\medir_webview2.py --preparar
```

Para recertificar cada WAV, use Python completo, FFmpeg e o ZIP original. O Scoop instala as ferramentas.

```powershell
scoop install python ffmpeg
python .\testes\validar_sons.py --origem caminho\para\webvox.zip
```

O teste compara o SHA-256 com os bytes do ZIP, decodifica em até 24 tarefas independentes e reproduz cada WAV em série com a API WinMM. A coluna de reprodução registra o retorno do Windows no dispositivo de áudio padrão.

Na mesma pasta, estes comandos constroem e verificam o pacote executável.

```powershell
.\instalacao\empacotar-exe.ps1 -Preparar
python -X utf8 .\testes\validar_executavel.py
python -X utf8 .\testes\validar_executavel.py --instalador .\dist\Webvox-Setup.exe
python -X utf8 .\testes\validar_executavel.py --perfil
python -X utf8 .\testes\validar_executavel.py --dialogos-webview2
python -X utf8 .\testes\validar_executavel.py --quadros-webview2
python -X utf8 .\testes\validar_executavel.py --anexos-webview2
python -X utf8 .\testes\validar_executavel.py --fonte-webview2
python -X utf8 .\testes\validar_executavel.py --fonte-quadros
python -X utf8 .\testes\validar_executavel.py --avisos-http
python -X utf8 .\testes\validar_executavel.py --envio-webview2
python -X utf8 .\testes\validar_executavel.py --carregamento-webview2
python -X utf8 .\testes\validar_executavel.py --leitura-antes-recursos
python -X utf8 .\testes\validar_executavel.py --cancelamento-link
python -X utf8 .\testes\validar_executavel.py --perfis-de-leitura
python -X utf8 .\testes\validar_executavel.py --midia
python -X utf8 .\testes\validar_executavel.py --liane --instalador .\dist\Webvox-Setup.exe
python -X utf8 .\testes\validar_executavel.py --avisos-protocolo
python -X utf8 .\testes\validar_executavel.py --bipe-de-elos
python -X utf8 .\testes\validar_executavel.py --autenticacao-webview2
python -X utf8 .\testes\validar_executavel.py --autenticacao-chrome
python -X utf8 .\testes\validar_executavel.py --idiomas-http
python -X utf8 .\testes\validar_executavel.py --areas-de-texto
python -X utf8 .\testes\validar_executavel.py --marcas-de-formulario
python -X utf8 .\testes\validar_executavel.py --atalhos-de-elo --instalador .\dist\Webvox-Setup.exe
python -X utf8 .\testes\validar_sites.py
python -X utf8 .\testes\validar_sites.py --uol-dinamico
python -X utf8 .\testes\validar_sites.py --uol-webview2
python -X utf8 .\testes\validar_sites.py --google
python -X utf8 .\testes\validar_sites.py --google-webview2
python -X utf8 .\testes\validar_sites.py --youtube-webview2
python -X utf8 .\testes\validar_sites.py --youtube-chrome
python -X utf8 .\testes\validar_sites.py --atalhos-web
python -X utf8 .\testes\validar_sites.py --controles-web
python -X utf8 .\testes\validar_sites.py --google-pelo-menu
python -X utf8 .\testes\validar_sites.py --google-webview2 --exigir-latencia-google
python -X utf8 .\testes\validar_sites.py --google-webview2 --instalador .\dist\Webvox-Setup.exe
python -X utf8 .\testes\validar_sites.py --buscadores
```

O ensaio `--fonte-quadros` usa ChromeDriver e WebView2. Em cada motor, grava pelo teclado o segundo de dois quadros de outra origem com o mesmo endereço e o quadro aninhado. O teste compara os arquivos gravados com as respostas Windows-1252 servidas em gzip e verifica o número de requisições.

Na medição do conector WebView2, o ensaio de quadros verifica três situações. Um recurso auxiliar deve preservar a associação com o documento. Um quadro HTTP acima de 16 MiB deve continuar legível quando a fonte original já está indisponível. Depois de 258 navegações em outro quadro, o documento antigo continua legível e o mais recente fornece a fonte correta. [Protocolo de rede do Chromium](https://chromedevtools.github.io/devtools-protocol/tot/Network/)

O ensaio `--avisos-protocolo` usa ChromeDriver e WebView2. Confere `Wbcontac.wav` ao abrir um endereço local HTTP, digita um endereço `gopher://` pelo comando T, confere `Wbsohttp.wav` e retoma a página anterior com L.

Em `--leitura-antes-recursos`, o servidor segura a resposta de um script assíncrono até o usuário selecionar um elo no documento que acabou de abrir. Após liberar o script, o ensaio confere o texto atualizado, a posição preservada e o retorno à página de origem com V. O ensaio `--cancelamento-link` segura os bytes do documento ou um script necessário para `DOMContentLoaded` e confirma que Escape continua disponível nesses dois casos.

O ensaio `--idiomas-http` confere a lista e os pesos recebidos pelo servidor local depois de um redirecionamento, num quadro de outra origem e num elo que pede nova aba, tanto no ChromeDriver quanto no WebView2.

O ensaio `--avisos-http` abre respostas locais 403 e 404 pelo teclado, confere os WAV de erro e mensagem do servidor e usa V para voltar ao elo que abriu cada resposta. O teste roda com ChromeDriver e WebView2.

O ensaio `--bipe-de-elos` verifica o bipe e a ordem da fala no Normal para um elo HTML, um elo ARIA dentro de um título e uma área de mapa. Confere o ajuste por F2 e a leitura do Resumido nos dois motores. Os testes `--autenticacao-webview2` e `--autenticacao-chrome` cancelam um pedido, digitam uma senha incorreta, corrigem a senha e voltam ao mesmo elo. O servidor local confere o que recebeu, e o teste verifica que a conta e a senha não aparecem no registro. A integração do ChromeDriver também verifica a identificação e a autenticação de um proxy HTTP local.

O ensaio `--atalhos-de-elo` envia os códigos estendidos à janela DVCS. Alt + A e Alt + X localizam o primeiro elo disponível, tocam os cliques de confirmação e deixam a abertura para Enter. Após voltar, o teste recria dois botões sem identificador próprio em ordem inversa e confirma que a seleção continua no mesmo botão. O teste roda com os dois motores.

O ensaio `--perfis-de-leitura` soletra o elo com Home e confere F1, Ctrl+F1, soletração, Home, End e os bipes de limite no endereço aberto com F3. Também abre o bloco nativo com F9 e confere o próximo item após Escape. Em Normal, Detalhado e Resumido, verifica que Esquerda repete a linha na mesma posição sem iniciar avisos sonoros. A suíte da janela DVCS percorre itens dentro de Home, confere o rótulo e o bipe dos botões e aciona um formulário JavaScript por Enter e S. O ensaio `--marcas-de-formulario` confere as instruções das caixas e opções exclusivas e verifica no servidor os dados enviados com Enter nos dois motores.

O ensaio `--atalhos-web` verifica os saltos entre cabeçalhos na Wikipédia e entre botões no Google, incluindo o retorno com Shift. O ensaio `--controles-web` alterna as duas configurações de reprodução automática, reprodução e pausa, e o volume em um vídeo HTML público. Também encontra, marca e desmarca uma caixa em uma página pública e confere os avisos de áudio do Dosvox. Os ensaios do YouTube exercitam o controle do próximo vídeo quando o player o disponibiliza.

O ensaio portátil inicia `Webvox.exe` com o PATH limitado ao System32. Verifica a arquitetura x86, as versões emparelhadas de Chrome e ChromeDriver, a leitura com DVCS, os sons e a busca contra um servidor local. O ensaio do instalador exige um perfil sem Webvox instalado. Ele instala em uma pasta temporária e desinstala depois da verificação. `--envio-webview2` envia o mesmo arquivo no documento principal e em um quadro aninhado, confirma o evento nativo e compara os bytes recebidos.

Os ensaios do executável enviam seis séries de 24 setas a cada 10 ms. Cada série verifica média até 0,5 ms e pico até 4 ms entre o envio da tecla e a aceitação do áudio pela API do Windows. O ensaio de rede usa GOV.BR, Portal da Câmara e UOL Notícias. Ele registra bloqueios HTTP como falhas de acesso ao site. O ensaio dinâmico do UOL mede o intervalo até o DVCS receber a tecla, o avanço do cursor e a aceitação dos avisos de marca pelo WinMM.

Nos registros de áudio, `queue_ms` mede do enfileiramento até a chamada ao WinMM. `winmm_ms` mede a chamada e o retorno ao Python. Os dois valores são relatados separadamente para o Google e o UOL.

O interpretador isolado registra o instante em que o WinMM aceita o aviso. A publicação posterior no arquivo de diagnóstico usa esse horário. Os ensaios comparam a aceitação pelo WinMM. O dispositivo de áudio acrescenta sua própria latência.

No ChromeDriver, a janela DVCS e o decodificador do registro de desempenho têm GILs próprios. O decodificador devolve apenas as informações de tipo, nome e estado necessárias para receber arquivos. O ensaio do instalador percorre a interface e confere os bytes do anexo salvo. [Interpretadores isolados do Python](https://docs.python.org/3.15/library/concurrent.interpreters.html)

O ensaio do UOL também mede a duração de PostMessageW para identificar atrasos no envio sintético. A sonda de diagnóstico x86 registra o retorno nativo da espera por mensagens e a retomada do Python. Os resultados da investigação estão em `pesquisa/uol-escalonamento.log`.

Durante sequências de setas nos perfis Normal e Resumido, a espera solicitada ao Windows é de 2 ms. O mapa em memória continua atendendo às teclas. A janela pode adiar uma atualização até haver 45 ms de pausa, com limite de 200 ms por atualização pendente. O registro marca o adiamento com `snapshot_deferred`, e o teste do UOL exige que o mapa seja atualizado durante o percurso. [Espera por mensagens no Windows](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-msgwaitformultipleobjectsex)

## Pontos observados

- Janela DVCS real. Liane ativa com a configuração do `dosvox.ini`. Abertura pelo comando T, leitura com cima e baixo, salto com direita, abertura de elo com Enter, edição e envio do formulário, busca do resultado, retorno ao elo, mudança do perfil de áudio, catálogo de sons, leitura dentro de quadro, retorno ao quadro, criação de catálogo de páginas selecionadas, gravação e reabertura de um favorito, exportação do texto com referências e saída. [Diagnóstico de voz](voz.md)
- Leitura contínua. A janela leu o cabeçalho e o primeiro parágrafo automaticamente. A tecla S interrompeu e repetiu o mesmo item, com identidade e índice preservados. Dentro do quadro, T interrompeu a leitura do parágrafo e leu o título. O teste registrou também a interrupção de marcadores WAV ao pressionar teclas durante a leitura.
- Liane no executável. Nos dois motores, o teste `--liane` observa o fim do título, mede o corte da fala confirmado pelo WinMM e confere a leitura de todas as partes de um parágrafo na mesma seleção. Na interrupção de um parágrafo longo, o teste também mede quando começa a fala do novo item. O ensaio usa a Liane instalada no Dosvox.
- Setas repetidas. No portátil, o ensaio enviou 144 setas com intervalos de 10 ms, em seis séries de 24. O tempo até solicitar o WAV foi de 0,21 ms em média, 0,29 ms no P95 e 0,68 ms no máximo. A maior latência até a aceitação pelo Windows foi 0,75 ms. As seis séries terminaram com o aviso inteiro. A medição vai até a API do Windows. O dispositivo de áudio acrescenta sua própria latência.
- Na edição atual, 144 setas no portátil e 144 após a instalação tiveram picos até o WinMM de 0,68 ms e 0,42 ms, respectivamente. As médias por série ficaram entre 0,21 e 0,26 ms. A navegação na página já carregada respondeu em 0,3 ms com a requisição seguinte retida no servidor local.
- Sites públicos pelo `Webvox.exe` com o Chrome iniciado minimizado. O teste iniciou a leitura do UOL Notícias, do GOV.BR e do Portal da Câmara, com 118, 174 e 115 itens iniciais. O Chrome sem janela recebeu HTTP 403 no UOL durante o diagnóstico.
- Navegação no UOL Notícias durante mudanças do DOM. O ChromeDriver passou seis vezes com 48 setas a cada 10 ms, com média de 0,10 ms e pico de 1,16 ms até o cursor. O pico até o WinMM foi de 1,52 ms, e os 252 bipes de elo foram aceitos. Últimas Notícias abriu em 0,58 a 1,11 s, incluindo a rede. Na rodada de referência do WebView2, o cursor teve média de 0,09 ms e pico de 0,24 ms. V recuperou o elo nos dois motores.
- Tecla durante o anúncio do título. A sonda enviou a tecla cerca de 2 ms depois que o Webvox iniciou a chamada de voz do DVCS. A entrega esperou 8,29 a 8,30 ms, e o cursor avançou em 0,03 ms após receber a tecla. Essa espera ainda excede a meta de 3 ms.
- Google pelo portátil x86. Na rodada mais recente, S enviou a busca por Dosvox UFRJ no formulário original, Enter abriu o Projeto DOSVOX e V voltou ao elo dos resultados. Esquerda repetiu o item selecionado. Em 24 teclas, a média até o cursor foi de 0,17 ms e o pico foi de 0,27 ms. Os 20 bipes chegaram ao WinMM. Em rodadas anteriores, o servidor devolveu HTTP 429 com verificação, inclusive com um perfil autenticado. [Ajuda da Pesquisa Google](https://support.google.com/websearch/answer/86640?hl=pt-BR)
- Perfil dedicado. O Chrome, fora do ChromeDriver, abriu uma página de teste que criou uma sessão local. Após fechar o Chrome, o portátil e a edição instalada reaproveitaram essa sessão em duas execuções. A execução temporária ficou isolada.
- Avisos de andamento. O Webvox acionou `Wmsubmet.wav` ao enviar com S e os WAV de primeiro item e ajuda ao navegar no gerenciador de catálogos. Na integração do Buscador, uma resposta 404 foi registrada como falha e uma página válida foi gravada com os bytes originais.
- Saltos e soletração. O teste no Chrome distinguiu parágrafos visíveis, ocultos e quebras de linha na navegação por blocos. Na janela DVCS, I abriu as marcas e a soletração do elo, e Escape deixou o elo selecionado.
- O DuckDuckGo HTML e o Startpage abriram o Projeto DOSVOX por Enter a partir dos resultados de uma pesquisa real. Bing, DuckDuckGo e Brave Search também devolveram resultados no ChromeDriver.
- Proxy HTTP. Um Chrome real recebeu uma página de teste cujo endereço foi processado apenas pelo proxy local. A validação da configuração cobriu proxy desativado, porta inválida, IPv6, arquivos de exclusão em CP1252 e em UTF-8, além do caminho para o editor configurado no Dosvox.
- Menu nativo. O ensaio abriu a lista principal com Baixo, percorreu os itens com Baixo e Cima, usou Esquerda e Direita sobre a seleção e acionou T com Enter. O lote do Buscador e a preservação da posição durante atualizações tiveram testes próprios.
- Mini FTP e cartas. O DVCS recebeu um arquivo com bytes binários pela janela real. A listagem de diretório, a preservação do destino ao cancelar e o envio do anexo original foram conferidos em servidores locais. No menu E da janela real, duas cartas foram recebidas pelo SMTP local após confirmar o assunto e o remetente. A primeira omitiu só a linha do arquivo de exclusões. A segunda apresentou o WAV original de lista indisponível e manteve o texto. As variantes TLS e STARTTLS foram exercitadas com clientes simulados.
- ChromeDriver. Ordem estática, exclusão de conteúdo oculto, edição e limpeza de campo, valores de senha ausentes da leitura, envio de arquivo, checkbox, lista, submissão por JavaScript, aba nova, referência de elemento obsoleta, recuperação do cursor em âncoras e navegação em quadros aninhados e removidos dinamicamente.
- Extração JavaScript. Rótulos HTML e ARIA, papéis ARIA, conteúdo condicional e Shadow DOM aberto, além de documento sem título.
- Exportação. O ChromeDriver devolveu o corpo original de documentos externos e quadros incorporados depois de mudanças feitas por JavaScript. Os testes unitários verificaram a cópia do texto por uma interface de área de transferência simulada, a confirmação de substituição e o acréscimo a arquivos legados em CP1252.
- Sons no fluxo. O registro liga `Plon.wav` ao negrito, `Tchi.wav` aos elos nos modos normal e detalhado, `Blimblom.wav` e `Wbinifrm.wav` ao início do formulário, `Digitar.wav` ao campo, `Wbinsubm.wav` à confirmação de envio, `Wbqualtx.wav` ao pedido do texto de busca, `WBCATCRI.wav` à criação do catálogo e `Wbcombmk.wav` ao pedido do comentário sobre a página selecionada. O catálogo de sons tocou a primeira gravação em resposta a Enter.
- Inventário. Os **243 WAV** têm SHA-256 idêntico ao ZIP original. Todos passaram na decodificação pelo FFmpeg e todos foram reproduzidos via WinMM. [Resultado individual](teste-sons.csv)

O parâmetro opcional `-Registro` grava eventos e textos de leitura em JSONL para diagnosticar a ordem. O horário registra quando o evento ocorre. Uma fila entrega os eventos à rotina que escreve o arquivo, fora do ciclo de teclado. Os avisos que precedem uma operação de espera do DVCS são publicados antes de a janela esperar a resposta. As entradas digitadas no prompt de senha ficam fora desses registros.
