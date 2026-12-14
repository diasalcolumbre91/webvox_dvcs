# Validação no Windows

Ambiente do ensaio. Windows 11 Pro, AMD Ryzen 9 7900X com 12 núcleos e 24 threads, CPython 3.15.2 x86, DVCS v0.3, Chrome 158.0.8127.108 e ChromeDriver 158.0.8127.107. Os testes do navegador usam páginas locais e um perfil descartável do Chrome.

O manifesto do pacote opcional usa `158.0.8127.107`, publicado no canal estável do Chrome for Testing na consulta de 7 de dezembro de 2026. [Versões estáveis do Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json)

## Login em formulários controlados por JavaScript

Com o portátil em `dist/Webvox`, execute na pasta `webvox`. Aguarde o término de cada comando antes de iniciar outro ensaio de teclado ou áudio.

```powershell
pwsh -NoProfile -File testes/cobertura.ps1
python -X utf8 testes/validar_login.py
```

O arquivo `testes/paginas/login.html` mantém o estado do formulário separado dos valores dos campos. O teste falha se a alteração direta de `value` fizer o site ignorar o evento de edição. Também confere a troca do e-mail, a limpeza da senha, a ausência da senha no mapa, o botão que só responde ao clique, o cancelamento pelo JavaScript e a validação de um campo obrigatório. No WebView2, o ensaio verifica o destino da senha após alterações do tipo, do foco e da disponibilidade do campo, inclusive em uma árvore de sombra.

O segundo comando testa o executável em uma área de trabalho isolada. Usa dados fictícios, um servidor em loopback e perfis separados para Enter e S nos dois motores. O servidor aceita um e-mail com o sinal de mais e uma senha com símbolos e espaço final. Confere um POST por etapa, devolve um redirecionamento 303 e exige o cookie na página seguinte. O percurso com S passa por uma tela de espera e pede um código de teste com zero inicial. A janela precisa anunciar a página de destino. As verificações locais dispensam credenciais reais.

Em `testes/paginas/confirmacao.html`, o servidor mantém o mesmo documento. Primeiro, o teste aciona Entrar com a senha vazia e exige a leitura da correção pedida pelo navegador. Depois de preencher o campo, exige a leitura de um alerta inserido 900 ms após o clique e de outro imediato, sem repetir o aviso antigo nem mover o cursor. Também confirma o sigilo do código de uso único tanto na primeira edição quanto ao voltar ao campo preenchido. O Webvox monitora `role="alert"` e `aria-live="assertive"` após o envio, até o primeiro aviso novo, uma nova tecla, a mudança de página ou o limite de 30 segundos.

## Página inicial, anúncio de versão e janela do WebView2

Execute na pasta `webvox`, com o portátil em `dist/Webvox`.

```powershell
$pythonX86 = Join-Path (scoop prefix webvox-python-x86) 'python.exe'
python -X utf8 testes/validar_margeador_dvcs.py $pythonX86
python -X utf8 testes/validar_janela_webview2.py
```

O primeiro percurso redireciona os ajustes de leitura para um arquivo temporário. Grava a página inicial e a margem em F4, reinicia, troca a página pelo comando P do menu e reinicia outra vez. Confere o endereço solicitado ao servidor local e a leitura da nova página.

O segundo percurso confere a gravação WBINIC e a síntese da versão no portátil. Em uma área de trabalho isolada, envia F11 repetidamente durante a leitura do título e verifica se o primeiro elo é lido automaticamente. Testa os códigos estendidos do DVCS, a repetição do elo selecionado, o catálogo por F12 e a abertura do quarto elo. O Windows deve manter o formulário do conector oculto. O servidor recebe o estado do documento por `requestAnimationFrame` e verifica se a página continua ativa sem tomar o foco.

## Travamentos e tempo de resposta do WebView2

Execute os ensaios do portátil com os outros testes de teclado e áudio encerrados.

```powershell
python -X utf8 testes/validar_recuperacao_webview2.py
python -X utf8 testes/validar_mapas_webview2.py
python -X utf8 testes/medir_webview2.py
python -X utf8 testes/validar_executavel.py --liane
$pythonX86 = Join-Path (scoop prefix webvox-python-x86) 'python.exe'
& $pythonX86 -X utf8 testes/validar_distribuicao.py --fila
```

O teste de recuperação cria uma área de trabalho, um servidor HTTP local e um perfil temporário por caso. Ele encerra somente um processo cuja relação com o Webvox do ensaio foi conferida. Para o navegador e o renderizador, confere também o diretório do perfil na linha de comando. O programa `medir_webview2.py` mede as linhas executadas no conector x86 com OpenCover. O ensaio do protocolo verifica que os antigos comandos de exibição e foco são rejeitados.

- Uma página só apresenta os elos em `requestAnimationFrame`, quando o documento está visível para o motor e não tem o foco. Ela comprova a atualização com a janela do conector sempre oculta. A seguir, um script ocupa o renderizador por até doze segundos. As setas percorrem o mapa anterior durante a espera. O teste exige a recuperação da seleção e a abertura do elo seguinte.
- Os encerramentos do conector, do processo do navegador e do renderizador devem iniciar uma nova conexão, restaurar o trecho selecionado e preservar o histórico de **V**. O teste distingue uma falha definitiva de um aviso transitório de lentidão. [Eventos de processo do WebView2](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/process-related-events)
- Outro elo mantém o JavaScript ocupado no clique. O teste confirma o cancelamento por **Escape** e **S**, a recuperação da origem e a abertura do próximo elo, sem repetir o clique anterior.
- Dois encerramentos seguidos devem ser recuperados. Outros percursos verificam a saída com **Q** durante um bloqueio, a restauração de dois níveis de quadros de origens diferentes, a preservação da leitura após um toque acidental em F11 e a resposta a um diálogo durante a recuperação. Uma tarefa de 2,35 segundos deve terminar com o mesmo navegador e uma única requisição ao servidor.
- Um campo de nome demora um segundo para processar a digitação. F11 deve preservar o conteúdo e Ctrl+F11 deve informar o estado da bateria. O teste confere o texto digitado antecipadamente no campo seguinte, a ausência da senha no registro e a resposta da seta antes de o evento de edição terminar. Quando o site remove o campo de senha, as teclas reservadas devem ser descartadas.
- A página de 4.000 elos muda três pontos distintos a cada 100 ms ou recria toda a lista a cada 300 ms. Cada ensaio envia 220 setas a intervalos de aproximadamente 10 ms, verifica a ordem, a seleção ao atualizar o mapa e a aceitação de cada bipe. A medição começa antes de `PostMessageW` e termina na seleção pelo Webvox ou no retorno do WinMM. A duração das gravações, a saída física do alto-falante, a rede e o tempo de processamento do site ficam fora desses dois intervalos.
- O caso `--caso formatos` alterna o bipe simples, o elo com gravação e o separador. A sequência de 96 setas reproduz a mudança de frequência de áudio observada no UOL.
- O teste de mapas usa o Python x86, o conector e o código compilado do portátil. Move, substitui e recria a notícia selecionada em listas de 252 a 1.052 itens. Compara 128 atualizações com a leitura completa e outras 128 com a ordem e o texto dos elos no DOM. Descarta nove respostas em cada série para simular uma versão desatualizada. Confere o cursor e o histórico após cada mudança.
- Com a Liane do Dosvox instalada, o teste `--liane` mede o corte da fala e a chegada ao WinMM de 24 linhas previamente preparadas, sem avisos de tags. Também interrompe um parágrafo longo logo após seu início. Em seguida, uma série de 48 setas confirma o avanço sem acumular as falas intermediárias. O limite local para a seleção e o aceite dos sons preparados é de 1 ms na média e 4 ms no máximo.
- A conferência final recompila os módulos x86, compara o ZIP com o portátil e verifica a documentação e o JavaScript. Compara os 243 WAV do legado e os três sinais adicionais com as origens, decodifica os 246 pelo FFmpeg e espera o aceite de cada gravação pelo WinMM antes de interrompê-la.

Para conferir também a versão instalada, acrescente `--instalador` ao comando de distribuição em um perfil sem Webvox instalado. O teste instala o pacote em uma pasta temporária, compara todos os arquivos com os do portátil, confere a leitura com a janela oculta, abre o catálogo, responde a diálogos pelo teclado, simula duas quedas sucessivas do conector e uma terceira com uma tecla acidental durante a retomada. Ao concluir, desinstala a cópia de teste.

### Medições locais de 13 de dezembro de 2026

Na página com a janela oculta, o ensaio passou de zero para 32 callbacks de animação em 500 ms. O formulário permanece oculto e o foco continua na janela do DVCS. Uma mensagem maior que o espaço livre no canal, com prazo de 450 ms, levou 7.695 ms no conector anterior. Com a escrita incluída no prazo, levou 455 ms no ensaio direto e 459 ms na execução instrumentada. O comando seguinte recebeu a própria resposta.

| Percurso | Média | Máximo |
| --- | ---: | ---: |
| 48 setas durante bloqueio de JavaScript, até selecionar | 0,124 ms | 0,530 ms |
| Mesmas setas, até o WinMM aceitar o bipe | 0,367 ms | 0,788 ms |
| 24 setas espaçadas em texto, até o WinMM aceitar a linha preparada pela Liane | 0,727 ms | 1,398 ms |
| 32 ativações de elos locais no conector, até detectar a abertura do destino | 6,782 ms | 7,885 ms |

O último percurso tinha média de 26,354 ms antes de o conector aguardar a notificação da navegação. O cronômetro desse percurso termina antes da extração e da fala da página de destino. A síntese de uma linha ainda não preparada depende do texto e da voz. Uma medição isolada de 35 caracteres com a Liane levou 13,64 ms na mediana.

No UOL Notícias, reabrir a saída de áudio ao alternar entre 11.025, 22.050 e 44.100 Hz atrasou um bipe em 11,01 ms. Preparar os formatos do perfil antes das setas reduziu o máximo observado para 0,70 ms. O Windows aceitou os 41 bipes de elo e os dois avisos de separador. No ensaio local das três frequências, os 288 sinais chegaram ao WinMM em até 1,011 ms. No Google, a pesquisa por Dosvox UFRJ permitiu percorrer 24 controles, abrir a página do Projeto DOSVOX e retornar ao mesmo elo. Os 17 bipes de elo chegaram em até 0,70 ms. As duas páginas públicas foram acessadas em perfis temporários. Seus resultados variam com o conteúdo e a rede.

Passaram 227 testes unitários, 41 do adaptador WebView2, 27 de integração ChromeDriver e o percurso da janela DVCS. A cobertura foi medida separadamente para cada linguagem e módulo.

| Código | Linhas executadas | Cobertura |
| --- | ---: | ---: |
| Python de produção, 29 módulos | 6.324 de 6.461 | 97,88% |
| `pagina.js` | 371 de 372 | 99,73% |
| `midia.js` | 110 de 112 | 98,21% |
| `GoogleWebView.cs` | 765 de 844 | 90,64% |
| `WebViewWindow.cs` | 30 de 30 | 100% |
| `WebViewAuthentication.cs` | 57 de 59 | 96,61% |
| `WebViewFrameProtocol.cs` | 231 de 251 | 92,03% |

O menor índice por módulo Python foi 90,82%. O lançador em Go atingiu 19 de 20 instruções, ou 95%.

## Carregamento por T e edição de mensagens

Execute separadamente na pasta `webvox` com o portátil instalado em `dist/Webvox`. Cada comando usa a janela do DVCS com WebView2 e Chrome em sequência.

```powershell
python -X utf8 testes/validar_carga_e_editor.py carga
python -X utf8 testes/validar_carga_e_editor.py arquivo
python -X utf8 testes/validar_atalhos_edicao.py
python -X utf8 testes/validar_executavel.py --areas-de-texto
python -X utf8 testes/validar_carga_e_editor.py editor
python -X utf8 testes/validar_carga_e_editor.py gemini
```

O ensaio de página verifica 0% antes dos cabeçalhos e pausa a resposta local em 8.192 e 16.384 de 32.768 bytes. Verifica os anúncios de 25% e 50%, inclusive por Backspace, o clique aceito pelo WinMM, o silêncio após Espaço, a retomada, o cancelamento e a resposta sem tamanho total.

O ensaio de arquivo desativa o clique antes de receber o cabeçalho de anexo. Confere que o silêncio permanece, consulta 25% com Backspace e 50% com X, reativa o clique e aguarda a oferta de gravação. Outro download é interrompido com Escape e S. O ensaio `--anexos-webview2` recebe o anexo por elo, anuncia 50% com a seta, verifica os bytes salvos e a posição na leitura.

O ensaio de atalhos percorre os perfis Normal e Detalhado nos dois motores. Pressiona F11 no menu, no meio do endereço, durante a leitura e em campos de uma e de várias linhas. O endereço e o texto digitado devem permanecer intactos, sem abertura do navegador. Ctrl+F11 deve continuar informando a bateria na edição. Verifica a entrada direta em um campo comum e em um bloco HTML com `aria-multiline="false"`. Confere o início e a conclusão de um e dois avisos de digitação no Normal, as mensagens do Detalhado e a espera por Enter no bloco de várias linhas. Envia teclas à janela do DVCS e injeta os códigos estendidos de Ctrl na fila da janela. Verifica a posição depois de F1, Ctrl+F1, Ctrl+K e saltos por palavra, a exclusão de palavra e a restauração por Ctrl+U. Remove a linha central com F7, cria outra, salva e reabre para conferir as três linhas. O ensaio registra eventos do áudio e do sintetizador. A audição humana e o teclado físico ficam fora da automação.

O ensaio de editor abre uma página local com dois editores independentes, um auxiliar fora da tela e uma área de texto com uma linha visível. O último acessa bard.google.com com perfil temporário e verifica o editor público após o redirecionamento. Nos dois ensaios, o teclado insere quatro linhas com a terceira em branco, grava com Escape, reabre, percorre as linhas, altera a quarta e localiza o botão de envio sem acioná-lo. O teste externo depende da página que o serviço oferece sem login.

Nos dois tipos de editor, os ensaios verificam a mensagem falada por inteiro e a conclusão das duas chamadas de `dvcs.sintClek()` em cada linha em branco. O roteiro do bloco HTML percorre a linha vazia nos dois sentidos e confirma que a quarta linha continua editável. O da área tradicional verifica ainda o bipe nos limites, o apagamento e a conservação dos espaços finais. Os testes unitários cobrem a linha só com espaços, o texto à direita do cursor após uma quebra e a prioridade da digitação entre os cliques.

Na revisão de 12 de dezembro, os 209 testes unitários, 27 testes do adaptador WebView2, 27 testes com ChromeDriver e o percurso da janela DVCS passaram. A cobertura de linhas ficou em 5.866 de 5.994 no Python (97,86%), com 595 de 598 em `favoritos.py` (99,50%), 340 de 340 em `edicao.py` e mínimo de 90,82% por módulo, e em 336 de 337 em `pagina.js` (99,70%). A suíte do Chrome inclui blocos sem parágrafos iniciais, texto simples, linhas vazias no início, no meio e no fim, Unicode e limpeza do conteúdo.

## Webselec e menu principal

Execute estes ensaios em sequência, na pasta `webvox`. Os dois primeiros usam o portátil e o perfil de testes. O terceiro injeta a resposta `Não` somente na consulta a `[DOSVOX] ECOAROPCAO` do processo x86 de testes. O arquivo de configuração do usuário permanece intacto.

```powershell
python -X utf8 testes/validar_webselec.py
python -X utf8 testes/validar_menu.py
python -X utf8 testes/validar_menu.py "$HOME/scoop/apps/webvox-python-x86/current/python.exe" --sem-eco
& "$HOME/scoop/apps/webvox-python-x86/current/python.exe" -X utf8 testes/testar_catalogo_grande.py
```

O percurso do Webselec abre 120.001 páginas selecionadas em uma base descartável. Compara a sequência de mensagens faladas e de WAV com a esperada no Chrome e no WebView2. Verifica os limites dos blocos, o salto por número, a busca, a desistência e confirmação da exclusão, a consulta pelo campo de endereço e a inclusão da página carregada. A última página é um arquivo local com parâmetros, preservados pelo conector WebView2. O roteiro de `validar_teclado.py` cria um catálogo, confere a ajuda e os avisos de limite, abre a página e volta ao índice na mesma posição. Os testes de menu conferem o eco, a interrupção por Escape e a digitação imediata de um endereço.

Na medição x86 de 12 de dezembro, a importação levou 393,5 ms, a reabertura 1,6 ms e a busca até o fim 68,3 ms. O pico das alocações Python na consulta medida foi de 35.284 bytes. Outro teste exporta 120.001 páginas para edição e incorpora a página acrescentada, impedindo leitura integral do arquivo ou materialização da lista no Webvox. O editor externo recebe o arquivo completo. O custo dentro desse programa depende do editor configurado.

## Revisão do teclado e dos sinais de navegação

Em 11 de dezembro, o teste do catálogo percorreu 120.001 páginas com paginação de 128 registros. A primeira importação no Python x86 levou cerca de 404 ms e a reabertura, 1,18 ms. No ensaio de abertura e salto ao fim, o pico de alocações do Python caiu de 19.140.011 para 17.602 bytes. A busca até o fim e a primeira importação ainda são síncronas. O editor externo abre o arquivo completo.

O ensaio com SAPI 5 e DVCS compara a aceitação do sinal pelo WinMM, a devolução do buffer PCM e a solicitação da fala. Confere a atividade do sintetizador para formulário, elo, botão, caixa marcada e caixa desmarcada nos perfis Normal e Detalhado. A medição termina na interface do Windows. A tabela de WAV preserva os tempos de reprodução dos 243 originais e acrescenta as três medições dos sinais de controle. Os 246 arquivos foram decodificados pelo FFmpeg e comparados por SHA-256 com as respectivas origens.

O teste de campos verifica uma reprodução de Digitar.wav por seleção, os dois cliques no campo vazio e a conclusão dos sinais antes da fala. Confere os bipes com zero, um e 303 caracteres, a volta a zero depois de apagar, a digitação durante um bipe e o valor recuperado ao voltar ao campo. Mede separadamente o tempo antes do som, o tempo após o som e o total até a abertura do editor.

O teste de menu envia T e Escape com um intervalo de aproximadamente 24 ms em cinco ciclos e mede a exibição do campo e o encerramento do editor nativo. Também aguarda o pedido de endereço completo e verifica um caminho digitado durante o aviso. O teste exige a conclusão de WBDESIST ao desistir de T e de WBQUALOP ao voltar ao menu, sem fala sintetizada entre as gravações. Também verifica WBQUALOP ao fechar a lista de opções, cancelar a confirmação de saída e voltar da leitura, sem enviar outra tecla.

Os testes de campos enviam Ctrl+S e Ctrl+D no meio de uma linha, verificam o conteúdo restante na página, apagam com Ctrl+Y e confirmam o valor vazio. Em área de texto, o teste confere a passagem por Enter a uma linha existente, a limpeza de uma única linha, F7, a criação de uma linha final e os valores recebidos pelo formulário.

Para repetir os ensaios a partir de `webvox`, execute cada linha após a anterior terminar. O argumento `--google` consulta a página pública e sai do campo sem enviar a pesquisa. O teste de F4 guarda os ajustes em um arquivo temporário.

```powershell
$python32 = Join-Path (scoop prefix webvox-python-x86) python.exe
python -X utf8 testes/validar_sequencia.py $python32
python -X utf8 testes/validar_menu.py
python -X utf8 testes/validar_campos.py
python -X utf8 testes/validar_campos.py --google
python -X utf8 testes/validar_executavel.py --areas-de-texto
python -X utf8 testes/validar_margeador_dvcs.py $python32
```

## Cobertura da rodada anterior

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

Após gerar o portátil, execute os ensaios adicionais. O primeiro grava a cobertura do lançador em `pesquisa/cobertura-lancador.txt`. O segundo prepara o OpenCover, executa o conector com o WebView2 e a janela DVCS e grava `pesquisa/cobertura-webview2.json`. Cada linha C# entra na medição quando contém o início de um ponto executável dos símbolos PDB. O comando retorna 1 quando algum dos quatro arquivos fica em 90% ou menos.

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

O ensaio `--perfis-de-leitura` soletra o elo com Home e confere F1, Ctrl+F1, soletração, Home, End e os bipes de limite no endereço aberto com F3. Também abre o bloco nativo com F9 e confere o próximo item após Escape. Em Normal, Detalhado e Resumido, verifica que Esquerda repete a linha na mesma posição sem iniciar avisos sonoros. A suíte da janela DVCS percorre itens dentro de Home, confere o rótulo e o som dos botões e aciona um formulário JavaScript por Enter e S. O ensaio `--marcas-de-formulario` confere os estados das caixas e opções exclusivas e verifica no servidor os dados enviados com Enter nos dois motores.

O ensaio `--atalhos-web` verifica os saltos entre cabeçalhos na Wikipédia e entre botões no Google, incluindo o retorno com Shift. O ensaio `--controles-web` alterna as duas configurações de reprodução automática, reprodução e pausa, e o volume em um vídeo HTML público. Também encontra, marca e desmarca uma caixa em uma página pública e confere os avisos de áudio do Dosvox. Os ensaios do YouTube exercitam o controle do próximo vídeo quando o player o disponibiliza.

O ensaio portátil inicia `Webvox.exe` com o PATH limitado ao System32. Verifica a arquitetura x86, as versões emparelhadas de Chrome e ChromeDriver, a leitura com DVCS, os sons e a busca contra um servidor local. O ensaio do instalador exige um perfil sem Webvox instalado. Ele instala em uma pasta temporária e desinstala depois da verificação. `--envio-webview2` envia o mesmo arquivo no documento principal e em um quadro aninhado, confirma o evento nativo e compara os bytes recebidos.

Os ensaios do executável enviam seis séries de 24 setas a cada 10 ms. Cada série verifica média até 0,5 ms e pico até 4 ms entre o envio da tecla e a aceitação do áudio pela API do Windows. O ensaio de rede usa GOV.BR, Portal da Câmara e UOL Notícias. Ele registra bloqueios HTTP como falhas de acesso ao site. O ensaio dinâmico do UOL mede o intervalo até o DVCS receber a tecla, o avanço do cursor e a aceitação dos avisos de marca pelo WinMM.

Nos registros de áudio, `queue_ms` mede do enfileiramento até a chamada ao WinMM. `winmm_ms` mede a chamada e o retorno ao Python. Os dois valores são relatados separadamente para o Google e o UOL.

O interpretador isolado registra o instante em que o WinMM aceita o aviso. A publicação posterior no arquivo de diagnóstico usa esse horário. Os ensaios comparam a aceitação pelo WinMM. O dispositivo de áudio acrescenta sua própria latência.

No ChromeDriver, a janela DVCS e o decodificador do registro de desempenho têm GILs próprios. O decodificador devolve apenas as informações de tipo, nome, estado e progresso necessárias para receber arquivos. O ensaio do instalador percorre a interface e confere os bytes do anexo salvo. [Interpretadores isolados do Python](https://docs.python.org/3.15/library/concurrent.interpreters.html)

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
- Mini FTP e cartas. O teste da janela DVCS recebe um arquivo binário e compara os bytes gravados. Entre a confirmação do destino e a chegada dos dados, verifica que o primeiro som é o clique nativo e que não há instruções faladas. A listagem de diretório, a preservação do destino ao cancelar e o envio do anexo original foram conferidos em servidores locais. No menu E da janela real, duas cartas foram recebidas pelo SMTP local após confirmar o assunto e o remetente. A primeira omitiu só a linha do arquivo de exclusões. A segunda apresentou o WAV original de lista indisponível e manteve o texto. As variantes TLS e STARTTLS foram exercitadas com clientes simulados.
- ChromeDriver. Ordem estática, exclusão de conteúdo oculto, edição e limpeza de campo, valores de senha ausentes da leitura, envio de arquivo, checkbox, lista, submissão por JavaScript, aba nova, referência de elemento obsoleta, recuperação do cursor em âncoras e navegação em quadros aninhados e removidos dinamicamente.
- Extração JavaScript. Rótulos HTML e ARIA, papéis ARIA, conteúdo condicional e Shadow DOM aberto, além de documento sem título.
- Exportação. O ChromeDriver devolveu o corpo original de documentos externos e quadros incorporados depois de mudanças feitas por JavaScript. Os testes unitários verificaram a cópia do texto por uma interface de área de transferência simulada, a confirmação de substituição e o acréscimo a arquivos legados em CP1252.
- Sons no fluxo. O registro liga `Plon.wav` ao negrito, `Tchi.wav` aos elos nos modos normal e detalhado, `Blimblom.wav` ao início do formulário, `Digitar.wav` ao campo, `Wmsubmet.wav` à confirmação de envio, `Wbqualtx.wav` ao pedido do texto de busca, `WBCATCRI.wav` à criação do catálogo e `Wbcombmk.wav` ao pedido do comentário sobre a página selecionada. O catálogo de sons tocou a primeira gravação em resposta a Enter.
- Inventário. Os **243 WAV** têm SHA-256 idêntico ao ZIP original. Todos passaram na decodificação pelo FFmpeg e todos foram reproduzidos via WinMM. [Resultado individual](teste-sons.csv)

O parâmetro opcional `-Registro` grava eventos e textos de leitura em JSONL para diagnosticar a ordem. O horário registra quando o evento ocorre. Uma fila entrega os eventos à rotina que escreve o arquivo, fora do ciclo de teclado. Os avisos que precedem uma operação de espera do DVCS são publicados antes de a janela esperar a resposta. As entradas digitadas no prompt de senha ficam fora desses registros.
