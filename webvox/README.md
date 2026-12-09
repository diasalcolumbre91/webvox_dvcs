# Webvox

Leitor de páginas para Windows com teclado, síntese de voz e edição pelo DVCS. O WebView2 do Windows renderiza as páginas e executa JavaScript. O ChromeDriver está disponível como modo alternativo. A leitura segue a ordem do documento renderizado.

## Instalar e abrir

No Windows, execute **Webvox-Setup.exe** e abra **Webvox** no menu Iniciar. Para usar a edição portátil, abra **Webvox.exe** na pasta **Webvox** e mantenha as pastas do pacote junto dele.

O instalador e o ZIP portátil incluem o CPython x86, o DVCS v0.3, os 243 WAV e o conector x86 do WebView2. O motor é o WebView2 Evergreen instalado no Windows. Se o Webvox indicar que ele está ausente, use o instalador Evergreen da Microsoft. [Baixar WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)

A voz Liane usa a instalação do Dosvox. O DVCS lê o `dosvox.ini` para configurar a voz e aplicar a velocidade e o perfil do Webvox às gravações. [Configuração da voz e dos avisos gravados](docs/voz.md)

Tecle **T**, digite um endereço e pressione **Enter**. Também é possível passar a página ao iniciar. Use `--chrome-padrao` para iniciar com ChromeDriver, `--mostrar-chrome` para abrir a janela do Chrome ou `--ocultar-chrome` para executá-lo sem janela.

Abra **Webvox** no menu Iniciar ou **Webvox.exe** na pasta portátil. O executável inicia a Pesquisa Google no WebView2. A conta Google é opcional. Para pesquisar, pressione **Escape**, depois **T**, digite os termos e confirme com **Enter**. Pelo formulário, alcance **Pesquisar** com as setas, confirme o texto com **Enter** e use **Enter** ou **S** no botão **Pesquisa Google**. A voz, o teclado e a leitura são os mesmos do Webvox. **V** recupera a posição anterior. **Enter** abre o quadro incorporado selecionado, e a leitura continua nele. O DVCS lê as confirmações de JavaScript e aceita **S** ou **N**. **F11** mostra a janela do WebView2. Use **Alt+Tab** para voltar à leitura. **O**, no menu, grava a fonte original do documento principal ou do quadro em leitura quando a resposta está disponível. Em um campo de arquivo da página principal ou de um quadro, informe o caminho completo e confirme com **Enter**. Selecione o botão de envio e pressione **Enter** ou **S**. [Documentação do WebView2](https://learn.microsoft.com/pt-br/microsoft-edge/webview2/)

Se o Google pedir verificação, pressione **Ctrl+Page Up** e **Enter** para abrir o quadro **reCAPTCHA**. O Webvox procura a caixa **Não sou um robô** e a anuncia. Pressione **Enter** para marcá-la. Se o Google abrir uma segunda etapa, use **V**, **Ctrl+Page Up** e **Enter**. Quando o quadro oferece um botão de áudio, o Webvox posiciona o cursor nele. **F11** abre a janela do navegador se precisar interagir com a página por lá. Depois que o Google liberar os resultados, o Webvox retoma a leitura. [Ajuda da Pesquisa Google](https://support.google.com/websearch/answer/86640?hl=pt-BR) · [Opções de acessibilidade do reCAPTCHA](https://support.google.com/recaptcha/answer/6175971?hl=pt-BR)

Para preparar um perfil separado no Chrome, execute o primeiro comando, entre na conta na janela do Chrome e feche essa janela. O segundo comando abre o Webvox com o perfil preparado.

```powershell
.\Webvox.exe --preparar-perfil-chrome
.\Webvox.exe --perfil-chrome
```

O perfil dedicado fica em `perfil-chrome` dentro da pasta de dados do Webvox e usa o Chrome instalado quando disponível. Se indicar `--dados` ou `--chrome`, use o mesmo valor nos dois comandos. O modo `--chrome-padrao` usa uma sessão temporária. [Perfis do ChromeDriver](https://developer.chrome.com/docs/chromedriver/capabilities#use-a-custom-profile)

Se um site ou proxy pedir autenticação HTTP, o Webvox informa quem solicitou as credenciais. Digite a conta, pressione Enter e digite a senha no campo oculto. Escape cancela a edição. Em caso de recusa, o Webvox anuncia o resultado e oferece uma nova tentativa.

Os catálogos do Dosvox são importados no primeiro encontro de cada arquivo. No modo ChromeDriver, a página preferida é aberta se nenhum endereço for passado ao iniciar. `--sem-importar-dosvox` usa apenas os dados da edição moderna.

A leitura começa automaticamente ao abrir uma página ou um quadro. Ao pressionar uma tecla, a fala para no item atual e o Webvox executa o comando a partir dele. Use Espaço para pausar ou seguir em leitura contínua. S repete o item selecionado durante a leitura.

No menu principal, pressione Cima ou Baixo para abrir a lista de comandos. Nas listas, Cima e Baixo percorrem as opções, Esquerda repete, Direita soletra, Enter confirma e Escape volta.

```powershell
.\Webvox.exe 'https://www.example.com/'
.\Webvox.exe --ouvir-sons
.\Webvox.exe --mostrar-chrome
```

Para usar o modo Chrome com o pacote padrão, instale o Chrome e um ChromeDriver compatível. Coloque o ChromeDriver no PATH ou indique seu caminho com `--driver`. A opção `--chrome` também aceita um caminho explícito. O pacote gerado com `-IncluirChrome` inclui o par compatível definido no manifesto. [Seleção de versões do ChromeDriver](https://developer.chrome.com/docs/chromedriver/downloads/version-selection)

## Controles

| Tecla | Ação |
| --- | --- |
| Cima ou Baixo | Leia o item anterior ou seguinte. |
| Esquerda | Repita a fala da linha atual sem bipes ou outros avisos sonoros. |
| Shift+Tab ou Backspace | Vá para o elo ou controle anterior. |
| Direita ou Tab | Vá para o próximo elo ou controle. |
| Enter | Abra um elo ou quadro, ative um controle ou edite um campo. |
| Espaço ou Ctrl+F1 | Inicie ou pause a leitura contínua. |
| S durante a leitura | Marque uma caixa, selecione uma opção, envie ou limpe um formulário no botão correspondente. Nos demais itens, repita a leitura. |
| N durante a leitura | Desmarque uma caixa de seleção ou deixe a opção exclusiva como está. |
| F, E, B, H | Vá ao próximo formulário, campo editável, botão ou título. Com Shift, volte ao anterior. |
| 1 a 6 | Vá ao próximo cabeçalho do nível correspondente. Com Shift, volte ao anterior do mesmo nível. |
| A, C, D, G, O, P, W, X | Vá à próxima anotação, lista de seleção, marco, imagem, mídia ou objeto incorporado, parágrafo, palavra marcada com erro ou caixa de seleção. Com Shift, volte ao anterior. |
| Alt + letra indicada pelo site | Posicione o cursor no elo marcado pelo site. Enter abre o elo. |
| Ctrl+Page Up e Ctrl+Page Down | Vá ao início e ao fim da página. End também vai ao fim. |
| Page Up e Page Down | Recue ou avance em grupos de parágrafos. |
| Home ou I | Detalhe o item atual. Esquerda e Direita soletram, Cima e Baixo percorrem os itens e Escape volta à leitura. |
| T | No menu, abra um endereço. Durante a leitura, ouça o título. |
| N e A | No menu, carregue um endereço ou um arquivo local. Tecle L para ler. |
| S e P | No menu, abra os catálogos de páginas selecionadas ou guarde o endereço preferido. |
| G, O e X | No menu, grave o texto, grave a fonte do documento ou quadro em leitura ou copie o texto da página. |
| H e E | No menu, abra o texto no editor ou prepare o envio da página por e-mail. |
| B | No menu, carregue em lote as páginas do Buscador. Durante a leitura, vá ao próximo botão. |
| C ou F4 | Configure áudio, proxy, editor e pastas do Webvox. |
| F11 | Mostre a aba atual na janela do Chrome. |
| Ctrl+Enter | Abra o elo ou quadro no aplicativo associado do Windows. |
| Ctrl+C | Copie o endereço do último elo lido, mesmo depois de avançar para outro item. |
| K, J e ponto | Reproduza ou pause a mídia, volte 10 segundos ou avance 10 segundos. |
| +, - e U | Aumente ou diminua o volume em 10 pontos ou alterne o mudo. |
| Z | Ligue ou desligue a reprodução automática do vídeo atual. No YouTube, alterne a reprodução automática do próximo vídeo quando o player oferecer essa opção. |
| V e R | Volte à página ou ao quadro anterior ou recarregue a página. |
| F1, F2, F5 e F6 | Ajuda, sinal de elos e botões, busca por texto e progresso. |
| F3 | Confira o endereço da página em um campo de leitura. No menu, F3 permite editar o endereço. |
| Ctrl+F4 | Alterne entre a voz original e a alternativa configurada no Dosvox. |
| Ctrl+F5 | Procure a próxima ocorrência a partir da posição atual. |
| F8 e Ctrl+F8 | Ouça a hora e a data. |
| Escape, L e Q | Volte ao menu, retome a leitura ou encerre o programa. |
| M | Alterne entre os perfis normal, detalhado, resumido e texto. |
| F9 | Revise um bloco de texto a partir do item atual. Cima e Baixo percorrem as linhas, Espaço lê a linha atual, Esquerda e Direita soletram. Escape retoma a leitura contínua no próximo item. |
| Ctrl+F9 | Alterne temporariamente para o modo texto ou retome o perfil anterior. |
| F12 | Abra o catálogo de WAV. Use setas ou G para localizar um som. Enter reproduz. |

Nos campos de leitura abertos por **F3**, **Home** ou **I**, as setas laterais soletram, **F1** lê a palavra e avança, **Ctrl+Esquerda** e **Ctrl+Direita** saltam por palavras e **Ctrl+F1** lê a linha. **Home** e **End** posicionam no início e no fim do texto. Eles tocam um bipe, assim como uma tentativa de ultrapassar um limite. **Ctrl+K** informa a coluna e **Ctrl+C** copia a linha. **Escape** volta à leitura da página.

Ao avançar até um campo de texto, senha ou arquivo, o Webvox abre o editor falado do DVCS. Nesses campos, **Enter** confirma e **Escape** cancela. Em uma área de texto, **Enter** abre o editor por linhas. **Cima** e **Baixo** percorrem as linhas, **Enter** avança ou acrescenta uma linha, **F7** remove a linha atual e **Escape** ou **Tab** conclui. Use a janela do navegador para editar uma linha longa demais ou com caracteres fora da página de códigos do DVCS. O anúncio dos botões usa “Botão” seguido do rótulo. **Enter** ativa o botão selecionado. Nos botões de envio e limpeza, **S** também funciona. Se o navegador bloquear o envio por causa de um campo, o Webvox anuncia a mensagem de validação.

Ao limpar o formulário com **Enter** ou **S**, o Webvox anuncia a restauração e volta ao início do formulário quando o navegador confirma a ação.

Na leitura contínua, o Webvox espera ao chegar a uma caixa de seleção ou a uma opção exclusiva desmarcada. Use **S** ou **N** para responder, as setas para continuar pelo teclado ou **Espaço** para retomar a leitura contínua.

Ao repetir uma seta, cada tecla interrompe a fala ou o aviso em curso. O aviso começa de novo se o novo comando o acionar. Ao soltar a seta, o último aviso e a leitura correspondente seguem até o fim.

Ao abrir um endereço pelo menu, use L para retomar a leitura da página já recebida enquanto o Chrome carrega o novo endereço.

Depois de acionar um elo com **Enter**, o Webvox toca cliques enquanto o navegador prepara a página. Durante a espera, as teclas de navegação dizem **0** quando o carregamento não fornece um total. **Escape** oferece cancelar. **S** interrompe a recepção e devolve a leitura ao elo. **N** continua o carregamento. **V** anuncia a volta à página anterior e restaura a posição guardada. Para silenciar os cliques, ajuste **Sonorizar carregamento** na configuração ou use `CLEK=N` na seção `[WEBVOX]` do `dosvox.ini`.

A leitura começa quando o documento fica pronto. Imagens e scripts assíncronos podem continuar carregando. Se esses recursos alterarem o conteúdo, o Webvox atualiza a leitura e mantém a posição quando o item ainda está disponível.

O perfil **Normal (N)** usa os sons da estrutura e lê o texto dos itens. O **Resumido (R)** lê elos e controles com a voz, sem toques automáticos da página. O **Detalhado (D)** usa as gravações do perfil detalhado, e o **Texto (T)** verbaliza tipos de item, como títulos e quadros. Nos quatro perfis a voz lê o rótulo do elo sem prefixo e anuncia “Botão” antes do nome dos botões. A configuração por **F4** mostra o perfil ativo e permite gravar a escolha no `dosvox.ini`. `--perfil-sonoro normal` seleciona o perfil só para a execução atual.

No Normal, o bipe do Dosvox sinaliza elos e botões comuns. Nos perfis Normal e Detalhado, o toque de formulário antecede o rótulo de um botão de envio. As caixas de seleção têm seu próprio WAV, seguido pelo aviso de marcada ou desmarcada. As instruções gravadas de envio e limpeza ficam na ajuda da leitura, aberta com **F1**. Use **F2** para alternar o bipe durante a sessão ou **F4** para gravar a opção **Sinal nos elos**.

A navegação por letras e níveis segue a convenção do NVDA nas teclas disponíveis. Os comandos já usados pelo Webvox continuam valendo. Por exemplo, **T** lê o título da página e **K** reproduz ou pausa a mídia. [Guia do NVDA sobre navegação rápida](https://download.nvaccess.org/releases/stable/documentation/pt_BR/userGuide.html#SingleLetterNavigation)

Ao repetir as setas no perfil normal, o cursor e os avisos sonoros avançam a cada tecla. A fala do último item começa depois de uma breve pausa nas teclas.

## Busca, transferências e cartas

- Digite palavras em T ou N para pesquisar, ou digite `?` para ouvir ajuda de endereços. O padrão é a interface HTML do DuckDuckGo. A opção `--buscador` aceita a URL de um serviço que recebe o parâmetro `q`. O provedor padrão devolveu um desafio visual no teste público com o Chrome oculto. [Modo HTML do DuckDuckGo](https://duckduckgo.com/duckduckgo-help-pages/features/non-javascript)
- B usa a lista de páginas do `Buscador.ini`. Escolha Original ou Texto. Ao gravar texto, decida se quer incluir as referências. Os caminhos vêm de `ARQBUSCADOR` e `DIRBUSCADOR` no Dosvox. `--lista-buscador` e `--saida-buscador` permitem indicar outros caminhos. Se a pasta de saída não estiver configurada, o Webvox usa a subpasta `Webvox` em Downloads.
- A sessão padrão e o modo Google mantêm a página em leitura durante o recebimento de um anexo. Quando o arquivo chega, o Webvox oferece salvar os bytes originais ou abrir no leitor configurado. Para definir um leitor, indique o executável na seção `[WEBVOX]` do `dosvox.ini`, com uma chave por tipo, como `audio/x-wav` ou `application/pdf`. A pasta sugerida vem de `DIRDOWNLOAD` ou de `--downloads`.
- O WebView2 usa o proxy definido no Windows. Em C ou F4, `COMPROXY`, `ENDERPROXY` e `PORTAPROXY` configuram um proxy próprio para navegação no modo Chrome e para o Buscador. Com esse proxy ativo, o Buscador usa o ChromeDriver. `SITESSEMPROXY` aponta para um arquivo com um endereço ou regra de exclusão do Chrome por linha. Caminhos relativos desse arquivo partem da pasta de configuração do Dosvox. Alterações de rede e diretórios valem na próxima abertura. [Configuração de proxy do WebDriver](https://www.w3.org/TR/webdriver/#proxy)
- Em **C** ou **F4**, o campo **Idiomas pedidos aos sites** grava `ACCEPTLANGUAGE` na seção `[WEBVOX]` do `dosvox.ini`. Ao reabrir, o Webvox envia essa lista ao carregar páginas e quadros. O padrão é `pt-BR,pt;q=0.9,en;q=0.8`. A lista indica a preferência de idioma ao site. A voz continua seguindo a configuração de síntese do Dosvox. [Especificação de Accept-Language](https://www.rfc-editor.org/rfc/rfc9110.html#name-accept-language)
- Um elo ou endereço `ftp://` ativa o Mini FTP. Um caminho terminado em barra recebe a listagem do diretório. Escolha o destino no DVCS. Durante o recebimento de dados, Escape cancela, Espaço alterna o sinal e outra tecla informa o total em bytes. O modo FTP passivo usa o protocolo sem criptografia. A pasta inicial vem de `WEBVOX/DIRDOWNLOAD`, com ajuste em `--downloads`.
- Um elo `mailto:` permite compor uma carta. No menu, E envia a página como texto ou com os bytes originais em anexo. Na escolha do assunto sugerido, S mantém, N abre um assunto em branco e Escape cancela. O envio usa o servidor da seção `CARTAVOX` do Dosvox e exige confirmação. Para SMTP com senha, configure TLS ou STARTTLS. A edição opcional usa o editor configurado no Cartavox.
- Para excluir linhas ao enviar em texto, salve um `webitens.ini` na mesma pasta do `dosvox.ini`, com uma linha inteira por exclusão. Depois de confirmar o remetente, tecle **N** na escolha da conversão. A comparação segue as regras do Pascal para espaços, letras maiúsculas e acentos. Tecle **S** ou **Escape** para manter a conversão padrão.
- Abra um elo do YouTube com **Enter**. Os atalhos de mídia funcionam no áudio ou vídeo do documento em leitura. Para um player incorporado em um quadro, abra primeiro o quadro com **Enter**. **K** pausa ou retoma a reprodução, **J** volta 10 segundos, **ponto** avança 10 segundos, **+** e **-** ajustam o volume, e **U** alterna o mudo. O navegador informa se a mídia ainda não permite buscar uma posição.

Para reconstruir os executáveis a partir da pasta de código, use PowerShell. O script usa o Scoop para preparar as ferramentas de compilação.

```powershell
.\instalacao\empacotar-exe.ps1 -Preparar
```

Use `-IncluirChrome` para embutir também o Chrome for Testing e o ChromeDriver.

## Páginas selecionadas

Volte ao menu com Escape e tecle **S**. Escolha um catálogo com as setas e pressione Enter. Dentro dele, Enter abre a página selecionada, Ctrl+Enter abre no aplicativo do Windows, I lê o endereço e F7 pede confirmação para remover. Use A para adicionar a página em leitura ou digitar um endereço. Na lista de catálogos, C cria, E abre uma cópia no editor, F2 renomeia e R exclui após confirmação. Ao usar E, salve o arquivo, feche o editor e confirme no Webvox.

Na lista de páginas selecionadas, Esquerda repete o comentário e Direita lê o endereço. Ctrl+Esquerda soletra o comentário e Ctrl+Direita soletra o endereço. G seleciona pelo número, F5 busca nos comentários e Ctrl+F5 avança até a próxima ocorrência. Na lista de catálogos, T informa a quantidade.

O catálogo inicial vem do Webvox 6.4. Para trazer sua lista antiga, escolha **Importar páginas de um arquivo do Webvox 6.4** e informe o caminho do `webselec.ini` ou de outro arquivo de páginas selecionadas em CP1252. Os catálogos e o endereço preferido ficam em `%LOCALAPPDATA%\WebvoxModerno`. Use `-Dados` para escolher outra pasta.

## Documentação e testes

- [Comportamentos do legado, decisões de integração e limitações](docs/legado.md)
- [Relação de cada WAV com o código ou perfil original](docs/mapa-sons.csv)
- [Resultado individual de integridade, decodificação e reprodução](docs/teste-sons.csv)
- [Comandos e resultados dos testes](docs/validacao.md)
- [Histórico da implementação](status.txt)

O pacote inclui o DVCS v0.3 original, a licença e os fontes publicados na versão. As gravações de áudio vieram do ZIP oficial do Webvox 6.4. [DVCS v0.3](https://github.com/thgcode/dvcs/releases/tag/v0.3) · [Pacote oficial do Webvox](https://intervox.nce.ufrj.br/dosvox/upgrade/download/webvox.zip)
