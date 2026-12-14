# Webvox 7.0

Leitor de páginas para Windows com teclado, síntese de voz e edição pelo DVCS. O WebView2 do Windows renderiza as páginas e executa JavaScript. O ChromeDriver está disponível como modo alternativo. A leitura segue a ordem do documento renderizado.

## Instalar e abrir

No Windows, execute **Webvox-Setup.exe** e abra **Webvox** no menu Iniciar. Para usar a edição portátil, abra **Webvox.exe** na pasta **Webvox** e mantenha as pastas do pacote junto dele.

O instalador e o ZIP portátil incluem o CPython x86, o DVCS v0.3, os 243 WAV originais, os três sinais novos e o conector x86 do WebView2. O motor é o WebView2 Evergreen instalado no Windows. Se o Webvox indicar que ele está ausente, use o instalador Evergreen da Microsoft. [Baixar WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)

A voz Liane usa a instalação do Dosvox. O DVCS lê o `dosvox.ini` para configurar a voz e aplicar a velocidade e o perfil do Webvox às gravações. [Configuração da voz e dos avisos gravados](docs/voz.md)

Tecle **T**, digite um endereço e pressione **Enter**. O Webvox ecoa a letra da opção antes do pedido de endereço se `ECOAROPCAO` na seção `[DOSVOX]` estiver em `SIM` ou em branco. Com `NÃO`, o pedido toca diretamente. Você já pode digitar durante a gravação do pedido de endereço. A primeira tecla interrompe o aviso e fica disponível para a edição. Também é possível passar a página ao iniciar. Use `--chrome-padrao` para iniciar com ChromeDriver, `--mostrar-chrome` para abrir a janela do Chrome ou `--ocultar-chrome` para executá-lo sem janela.

Abra **Webvox** no menu Iniciar ou **Webvox.exe** na pasta portátil. Após a gravação de abertura, o sintetizador anuncia “sete ponto zero”. O Webvox abre a página inicial configurada ou aguarda um comando no menu. **F1** toca a ajuda original. Para pesquisar no WebView2, pressione **T**, digite os termos e confirme com **Enter**. Pelo formulário, alcance **Pesquisar** com as setas, confirme o texto com **Enter** e use **Enter** ou **S** no botão **Pesquisa Google**. A voz, o teclado e a leitura são os mesmos do Webvox. **V** recupera a posição anterior. **Enter** abre o quadro incorporado selecionado, e a leitura continua nele. O DVCS lê as confirmações de JavaScript e aceita **S** ou **N**. A janela do WebView2 permanece oculta. Use **Ctrl+Enter** sobre um elo ou quadro para abrir o endereço no aplicativo associado do Windows. **O**, no menu, grava a fonte original do documento principal ou do quadro em leitura quando a resposta está disponível. Em um campo de arquivo da página principal ou de um quadro, informe o caminho completo e confirme com **Enter**. Selecione o botão de envio e pressione **Enter** ou **S**. [Documentação do WebView2](https://learn.microsoft.com/pt-br/microsoft-edge/webview2/)

Se o Google pedir verificação, pressione **Ctrl+Page Up** e **Enter** para abrir o quadro **reCAPTCHA**. O Webvox procura a caixa **Não sou um robô** e a anuncia. Pressione **Enter** para marcá-la. Se o Google abrir uma segunda etapa, use **V**, **Ctrl+Page Up** e **Enter**. Quando o quadro oferece um botão de áudio, o Webvox posiciona o cursor nele. Depois que o Google liberar os resultados, o Webvox retoma a leitura. [Ajuda da Pesquisa Google](https://support.google.com/websearch/answer/86640?hl=pt-BR) · [Opções de acessibilidade do reCAPTCHA](https://support.google.com/recaptcha/answer/6175971?hl=pt-BR)

### Entrar no Facebook e em outros sites

1. Abra o endereço por **T**. No Facebook, use **E** para chegar a “Email ou número de celular”. Digite o e-mail e confirme com **Enter**.
2. Se ouvir o rótulo do campo anterior, use **E** para ir ao próximo campo. Aguarde o anúncio de **Senha**, digite a senha e confirme com **Enter**. Você também pode usar **Tab** ao terminar de digitar para ir ao próximo controle.
3. Pressione **B** até ouvir **Entrar**. Alguns formulários oferecem **Mostrar senha** antes desse botão. Em **Entrar**, pressione **Enter** ou **S** uma vez e aguarde a resposta.

O Webvox confirma cada campo separadamente. O envio ocorre no botão. Se o site mantiver a tela de acesso, o Webvox anuncia o primeiro alerta novo que a página sinalizar em até 30 segundos. A seleção permanece no mesmo item quando ele continua disponível. Pressionar outra tecla encerra a espera pelo aviso.

Se o site pedir uma verificação adicional, siga as instruções da página. Para ler um quadro de verificação, selecione-o e pressione **Enter**. Use **V** para voltar. Para digitar um código recebido no celular, localize o campo com **E**, digite o código e confirme com **Enter**. Selecione o botão de confirmação e pressione **Enter**. Os campos identificados pelo site com `autocomplete="one-time-code"` usam a edição protegida, como as senhas.

### Se o navegador parar de responder

- Se um script demorar durante a leitura, as setas continuam percorrendo o conteúdo já recebido. Durante a transferência de um elo, pressione **Escape** e confirme com **S** para voltar à origem.
- Se o processo do WebView2 fechar ou deixar de responder repetidamente, o Webvox tenta reabrir o último endereço lido e o quadro selecionado. Quando o item reaparece, a leitura conserva a posição mais recente, inclusive se você tiver usado as setas durante a espera. Uma leitura pausada permanece em pausa. Use **V** para voltar à página anterior.
- **Confira os campos antes de enviar.** A reabertura pode perder alterações locais do formulário. O Webvox não repete cliques nem reenvia formulários na recuperação. Se o site remover ou trocar o campo seguinte enquanto você já digita nele, o Webvox descarta as teclas reservadas e avisa.
- Se a página continuar com problemas, use **R** para recarregar ou **Escape** e **T** para abrir outro endereço.

Para preparar um perfil separado no Chrome, execute o primeiro comando, entre na conta na janela do Chrome e feche essa janela. O segundo comando abre o Webvox com o perfil preparado.

```powershell
.\Webvox.exe --preparar-perfil-chrome
.\Webvox.exe --perfil-chrome
```

O perfil dedicado fica em `perfil-chrome` dentro da pasta de dados do Webvox e usa o Chrome instalado quando disponível. Se indicar `--dados` ou `--chrome`, use o mesmo valor nos dois comandos. O modo `--chrome-padrao` usa uma sessão temporária. [Perfis do ChromeDriver](https://developer.chrome.com/docs/chromedriver/capabilities#use-a-custom-profile)

Se um site ou proxy pedir autenticação HTTP, o Webvox informa quem solicitou as credenciais. Digite a conta, pressione Enter e digite a senha no campo oculto. Escape cancela a edição. Em caso de recusa, o Webvox anuncia o resultado e oferece uma nova tentativa.

Os catálogos do Dosvox são importados no primeiro encontro de cada arquivo. Para definir a página inicial, volte ao menu com **Escape**, tecle **P**, edite o endereço e confirme com **Enter**. O Webvox sugere a página em leitura. Para iniciar pelo menu, apague o endereço e confirme. **Escape** cancela a edição. O comando **P** também atualiza a sugestão em **T** e **N**. A opção **Página inicial** em **F4** altera a mesma configuração de abertura. Um endereço passado na linha de comando tem prioridade. `--sem-importar-dosvox` usa apenas os dados da edição moderna.

A leitura começa automaticamente ao abrir uma página ou um quadro. Ao pressionar uma tecla, a fala para no item atual e o Webvox executa o comando a partir dele. Use Espaço para pausar ou seguir em leitura contínua. S repete o item selecionado durante a leitura.

Ao voltar da leitura ou fechar a lista de comandos, você ouve a gravação “Qual a sua opção?”. Ao cancelar **T**, ouve “Desistiu” e logo depois “Qual a sua opção?”. No menu principal, **Escape** pede confirmação para sair. **N** ou outro **Escape** volta ao menu. **S** ou **Enter** encerra o programa.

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
| S durante a leitura | Marque uma caixa, selecione uma opção, envie ou limpe um formulário no botão correspondente. Também aciona botões de acesso reconhecidos, como Entrar em um formulário de senha. Nos demais itens, repita a leitura. |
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
| S e P | No menu, abra os catálogos de páginas selecionadas ou defina a página inicial. |
| G, O e X | No menu, grave o texto, grave a fonte do documento ou quadro em leitura ou copie o texto da página. |
| H e E | No menu, abra o texto no editor ou prepare o envio da página por e-mail. |
| B | No menu, carregue em lote as páginas do Buscador. Durante a leitura, vá ao próximo botão. |
| C ou F4 | Configure áudio, proxy, editor e pastas do Webvox. |
| Ctrl+Enter | Abra o elo ou quadro no aplicativo associado do Windows. |
| Ctrl+C | Copie o endereço do último elo lido, mesmo depois de avançar para outro item. |
| K, J e ponto | Reproduza ou pause a mídia, volte 10 segundos ou avance 10 segundos. |
| +, - e U | Aumente ou diminua o volume em 10 pontos ou alterne o mudo. |
| Z | Ligue ou desligue a reprodução automática do vídeo atual. No YouTube, alterne a reprodução automática do próximo vídeo quando o player oferecer essa opção. |
| V e R | Volte à página ou ao quadro anterior ou recarregue a página. |
| F1, F2, F5 e F6 | Ajuda, sinal de elos, busca por texto e progresso. |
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

Ao chegar a um campo de linha única com as setas ou **E**, digite diretamente. **Cima** ou **Baixo** gravam o valor e passam ao item vizinho. **Enter** grava o valor e avança ao próximo item da leitura, mesmo quando o valor ficou igual. O envio do formulário continua no botão de envio. **Escape** cancela a edição. Para reeditar o campo selecionado, pressione **Enter**. Esse fluxo também vale nas buscas compactas e nos blocos HTML editáveis identificados pelo site como de linha única.

No perfil Normal, **um toque** de digitação indica um campo de linha única e **dois toques** indicam um campo de várias linhas. O Webvox continua lendo o nome do campo e o valor, quando disponíveis. No perfil Detalhado, você ouve “Campo de edição” e, se houver várias linhas, “Tecle Enter para editar”. Um campo de linha única vazio recebe ainda dois cliques curtos nos dois perfis. Senhas ficam ocultas e dispensam os cliques de campo vazio.

Durante a edição, use os comandos abaixo. O cursor começa no fim da linha. Para ouvir a primeira palavra, pressione **Home** e depois **F1**.

| Teclas | Ação |
| --- | --- |
| **F1** | Lê uma palavra a partir do cursor e avança. No fim, emite um bipe. |
| **Ctrl+F1** | Relê a linha atual, inclusive o que acabou de digitar, sem mover o cursor. |
| **Ctrl+K** | Informa a coluna, contando a partir de um. |
| **Ctrl+Esquerda** e **Ctrl+Direita** | Saltam por palavras. |
| **Shift** com setas laterais, saltos por palavra, **Home** ou **End** | Estende a seleção na linha. **Ctrl+A** seleciona a linha inteira. |
| **Ctrl+C** ou **Ctrl+Insert**, **Ctrl+X** | Copiam ou recortam a seleção. Sem seleção, usam a linha inteira. |
| **Ctrl+V** ou **Shift+Insert** | Colam texto. Em campos de linha única, as quebras viram espaços. |
| **Ctrl+Backspace** | Apaga a seleção ou a palavra na posição do cursor. |
| **Ctrl+U** | Restaura a linha como estava ao entrar nela e volta ao início. |
| **Ctrl+Y** | Limpa o conteúdo da linha e conserva a linha vazia. |
| **F7** | Em várias linhas, remove a linha atual e lê a que ficou no lugar. Ao remover a última, volta à anterior. Se havia só uma, ela fica vazia. |
| **Ctrl+B** ou **Ctrl+Enter** | Concluem a edição sem enviar o formulário. |
| **Alt+F1** | Conclui a edição e abre a ajuda. |

**F4** alterna o eco de digitação. **Ctrl+F4** ajusta a velocidade da voz atual de 1 a 5 na sessão. **F8** diz a hora, **Ctrl+F8** diz a data e **Ctrl+F11** consulta a bateria. **Ctrl+F9** sai da edição e alterna o modo de texto. **Ctrl+Alt+F9** aciona o leitor de tela do DVCS. Com as gravações de letras do Dosvox, **Alt+Direita** usa o alfabeto fonético e `Ctrl+\` reproduz os tons dos dígitos da linha, sem fazer uma ligação.

**F12** pede confirmação para abrir um endereço ou um documento local compatível sob o cursor. Use um caminho absoluto sem espaços. Programas e comandos ficam bloqueados. Em senhas, a revisão em voz alta, a cópia, o recorte, os tons e a abertura externa ficam desativados.

Nos campos da página, **Ctrl+S** apaga do início da linha até a posição do cursor, mantendo o texto à direita. **Ctrl+D** apaga do cursor até o fim da linha. **Ctrl+Y** limpa o campo de linha única ou a linha atual da área de texto. Por exemplo, com o cursor entre “abc” e “def”, **Ctrl+S** deixa “def” e **Ctrl+D** deixa “abc”. Em senhas e códigos de uso único identificados pelo site, o conteúdo anterior permanece oculto. Para apagá-lo, use **Ctrl+Y** e confirme.

Durante a edição, **Home** e **End** levam ao início e ao fim da linha e tocam um bipe. As setas laterais soletram o caractere percorrido. Se você tentar passar do limite, ouvirá o bipe. Em uma linha vazia, as duas setas dão esse aviso na posição zero. Ao digitar ou apagar, o fim acompanha o tamanho do texto, inclusive os espaços finais.

Ao chegar a um campo de várias linhas, pressione **Enter** para editar. **Cima** e **Baixo** percorrem as linhas. Ao entrar no editor, mudar de linha ou teclar **Enter**, você ouve apenas o texto da linha, sem o número. Dois cliques indicam uma linha vazia ou só com espaços. Um bipe indica que a seta chegou ao limite da área. **F7** remove a linha atual. **Escape** ou **Tab** conclui a edição e deixa o texto na página. Para enviar, procure o botão com **B** e ative-o com **Enter**.

Nos editores de mensagens de várias linhas feitos com blocos HTML editáveis, cada **Enter** insere uma quebra no cursor. Para deixar uma linha em branco, pressione **Enter** duas vezes. Volte a pressionar **Enter** depois de sair com **Escape** para revisar o texto. O Webvox trabalha com texto simples. Ao alterar o conteúdo, a formatação especial do site pode se perder.

Nas áreas de texto tradicionais, **Enter** avança para a próxima linha existente ou cria uma linha vazia no final. O editor cresce com a digitação, respeitando o limite definido pela página. A janela do DVCS mostra o trecho ao redor do cursor. Em senhas, mostra asteriscos e omite o eco.

Em **F4**, **Margeador em caracteres** controla o tamanho máximo de cada linha de leitura em parágrafos. Com **200**, as setas percorrem até 200 caracteres de cada vez. A quebra ocorre entre palavras, exceto quando uma palavra sozinha excede a margem. A mudança vale após salvar. Use **0** para ler o parágrafo inteiro. A página no navegador e o texto exportado permanecem intactos.

**Enter** ativa o botão selecionado. Nos botões de envio e limpeza, **S** também funciona. Se o navegador bloquear o envio por causa de um campo, o Webvox anuncia a mensagem de validação.

Ao limpar o formulário com **Enter** ou **S**, o Webvox anuncia a restauração e volta ao início do formulário quando o navegador confirma a ação.

Na leitura contínua, o Webvox espera ao chegar a uma caixa de seleção ou a uma opção exclusiva desmarcada. Use **S** ou **N** para responder, as setas para continuar pelo teclado ou **Espaço** para retomar a leitura contínua.

Ao repetir uma seta, cada tecla interrompe a fala ou o aviso em curso. O aviso começa de novo se o novo comando o acionar. Ao soltar a seta, o último aviso e a leitura correspondente seguem até o fim.

Ao confirmar um endereço da Web em **T** ou **N** ou abrir um elo HTTP ou HTTPS com **Enter**, você ouvirá cliques durante a espera. **Espaço** dá um bipe e silencia ou reativa os cliques só nessa transferência. **Escape** pede confirmação. **S** cancela e **N** continua. Qualquer outra tecla, inclusive **Backspace**, consulta o progresso sem sair do carregamento.

O Webvox anuncia a porcentagem do documento principal quando o servidor informa o tamanho. Antes dos primeiros dados, pode dizer “0 por cento”. Sem tamanho total, anuncia a quantidade recebida. Mesmo após 100%, o navegador pode precisar de mais tempo para preparar a página.

Se o navegador passar a baixar um arquivo, **Espaço** e as teclas de consulta continuam funcionando. Se você já tiver silenciado os cliques, eles permanecem desligados. Quando o arquivo chegar, escolha se deseja salvá-lo. Ao cancelar o carregamento de um elo, o Webvox conserva a posição de leitura. **V** anuncia a volta à página anterior e restaura a posição guardada. Para silenciar os cliques, ajuste **Sonorizar carregamento** na configuração ou use `CLEK=N` na seção `[WEBVOX]` do `dosvox.ini`.

A leitura começa quando o documento fica pronto. Imagens e scripts assíncronos podem continuar carregando. Se esses recursos alterarem o conteúdo, o Webvox atualiza a leitura e mantém a posição quando o item ainda está disponível.

O perfil **Normal (N)** usa os sons da estrutura e lê o texto dos itens. O **Resumido (R)** lê elos e controles com a voz, sem toques automáticos da página. O **Detalhado (D)** usa as gravações do perfil detalhado, e o **Texto (T)** verbaliza tipos de item, como títulos e quadros. A configuração por **F4** mostra o perfil ativo e permite gravar a escolha no `dosvox.ini`. `--perfil-sonoro normal` seleciona o perfil só para a execução atual.

No Normal, **F** vai ao início do próximo formulário, onde toca Blimblom. **Shift+F** volta ao anterior. Os elos têm bipe, os botões usam button.wav e as caixas usam boxchecked.wav ou boxunchecked.wav conforme o estado. A voz lê o rótulo após o sinal. No Detalhado, a voz também diz “Botão”, “Marcado” ou “Desmarcado”. As instruções gravadas de envio e limpeza ficam na ajuda da leitura, aberta com **F1**. Use **F2** para alternar o bipe durante a sessão ou **F4** para gravar a opção **Sinal nos elos**.

A navegação por letras e níveis segue a convenção do NVDA nas teclas disponíveis. Os comandos já usados pelo Webvox continuam valendo. Por exemplo, **T** lê o título da página e **K** reproduz ou pausa a mídia. [Guia do NVDA sobre navegação rápida](https://download.nvaccess.org/releases/stable/documentation/pt_BR/userGuide.html#SingleLetterNavigation)

Ao repetir as setas no perfil normal, o cursor e os avisos sonoros avançam a cada tecla. A fala do último item começa depois de uma breve pausa nas teclas.

## Busca, transferências e cartas

- Digite palavras em T ou N para pesquisar, ou digite `?` para ouvir ajuda de endereços. O padrão é a interface HTML do DuckDuckGo. A opção `--buscador` aceita a URL de um serviço que recebe o parâmetro `q`. O provedor padrão devolveu um desafio visual no teste público com o Chrome oculto. [Modo HTML do DuckDuckGo](https://duckduckgo.com/duckduckgo-help-pages/features/non-javascript)
- B usa a lista de páginas do `Buscador.ini`. Escolha Original ou Texto. Ao gravar texto, decida se quer incluir as referências. Os caminhos vêm de `ARQBUSCADOR` e `DIRBUSCADOR` no Dosvox. `--lista-buscador` e `--saida-buscador` permitem indicar outros caminhos. Se a pasta de saída não estiver configurada, o Webvox usa a subpasta `Webvox` em Downloads.
- Ao receber um anexo, o Webvox guarda a posição na página e usa as teclas para consultar a transferência. Quando o arquivo chega, o Webvox oferece salvar os bytes originais ou abrir no leitor configurado. Para definir um leitor, indique o executável na seção `[WEBVOX]` do `dosvox.ini`, com uma chave por tipo, como `audio/x-wav` ou `application/pdf`. A pasta sugerida vem de `DIRDOWNLOAD` ou de `--downloads`.
- O WebView2 usa o proxy definido no Windows. Em C ou F4, `COMPROXY`, `ENDERPROXY` e `PORTAPROXY` configuram um proxy próprio para navegação no modo Chrome e para o Buscador. Com esse proxy ativo, o Buscador usa o ChromeDriver. `SITESSEMPROXY` aponta para um arquivo com um endereço ou regra de exclusão do Chrome por linha. Caminhos relativos desse arquivo partem da pasta de configuração do Dosvox. Alterações de rede e diretórios valem na próxima abertura. [Configuração de proxy do WebDriver](https://www.w3.org/TR/webdriver/#proxy)
- Em **C** ou **F4**, o campo **Idiomas pedidos aos sites** grava `ACCEPTLANGUAGE` na seção `[WEBVOX]` do `dosvox.ini`. Ao reabrir, o Webvox envia essa lista ao carregar páginas e quadros. O padrão é `pt-BR,pt;q=0.9,en;q=0.8`. A lista indica a preferência de idioma ao site. A voz continua seguindo a configuração de síntese do Dosvox. [Especificação de Accept-Language](https://www.rfc-editor.org/rfc/rfc9110.html#name-accept-language)
- Um elo ou endereço `ftp://` ativa o Mini FTP. Um caminho terminado em barra recebe a listagem do diretório. Escolha o destino no DVCS. Na recepção de um arquivo, o clique sinaliza a chegada dos dados. Escape cancela, Espaço alterna os cliques e outra tecla informa o total recebido em bytes. O modo FTP passivo usa o protocolo sem criptografia. A pasta inicial vem de `WEBVOX/DIRDOWNLOAD`, com ajuste em `--downloads`.
- Um elo `mailto:` permite compor uma carta. No menu, E envia a página como texto ou com os bytes originais em anexo. Na escolha do assunto sugerido, S mantém, N abre um assunto em branco e Escape cancela. O envio usa o servidor da seção `CARTAVOX` do Dosvox e exige confirmação. Para SMTP com senha, configure TLS ou STARTTLS. A edição opcional usa o editor configurado no Cartavox.
- Para excluir linhas ao enviar em texto, salve um `webitens.ini` na mesma pasta do `dosvox.ini`, com uma linha inteira por exclusão. Depois de confirmar o remetente, tecle **N** na escolha da conversão. A comparação segue as regras do Pascal para espaços, letras maiúsculas e acentos. Tecle **S** ou **Escape** para manter a conversão padrão.
- Abra um elo do YouTube com **Enter**. Os atalhos de mídia funcionam no áudio ou vídeo do documento em leitura. Para um player incorporado em um quadro, abra primeiro o quadro com **Enter**. **K** pausa ou retoma a reprodução, **J** volta 10 segundos, **ponto** avança 10 segundos, **+** e **-** ajustam o volume, e **U** alterna o mudo. O navegador informa se a mídia ainda não permite buscar uma posição.

Para reconstruir os executáveis a partir da pasta de código, use PowerShell. O script usa o Scoop para preparar as ferramentas de compilação.

```powershell
.\instalacao\empacotar-exe.ps1 -Preparar
```

Use `-IncluirChrome` para embutir também o Chrome for Testing e o ChromeDriver.

## Páginas selecionadas

Volte ao menu com **Escape** e tecle **S**. Com apenas o `webselec.ini` e sem índice, você ouve “Folhear ou adicionar?”. Se houver um índice de catálogos, use **Baixo** para ouvir o primeiro nome. Escolha com **Cima** ou **Baixo** e tecle **Enter** para ouvir a mesma pergunta.

- **F** inicia a consulta. Pressione **Baixo** para ouvir o primeiro comentário.
- **A** adiciona a página carregada. Se nenhuma estiver aberta, informe o endereço. Depois digite um comentário. Deixe em branco para desistir.
- **Escape** sai. Ao voltar de uma página aberta pelo índice, a seleção do catálogo é mantida.

**Atenção ao contexto de A.** Na pergunta inicial, adiciona. Enquanto você folheia as páginas, pede confirmação para apagar a página selecionada. Só **S** confirma a exclusão.

| Ao folhear | Ação |
| --- | --- |
| **Cima** e **Baixo** | Dizem o comentário. Um bipe marca o limite e a seta oposta volta ao item da ponta. |
| **Page Up** e **Page Down** | Vão à primeira e à última página da lista. |
| **Esquerda** e **Direita** | Repetem o comentário ou dizem o endereço. Com **Ctrl**, soletram. |
| **I** | Informa o endereço. |
| **G** | Pede o número da página, a partir de 1. |
| **F5** e **Ctrl+F5** | Procuram no comentário a partir da posição atual e repetem a busca a partir da próxima. |
| **Enter** ou **T** | Abrem a página no Webvox. |
| **Ctrl+Enter** | Solicita a abertura no aplicativo associado do Windows. |
| **A**, **R** ou **F7** | Pedem confirmação para remover. |

No campo de endereço de **T** ou **N**, **Baixo** abre diretamente a lista ativa. Na primeira vez, usa a seleção padrão.

### Índice de catálogos

**Ctrl+S** no menu principal dá acesso ao índice mesmo quando há só a seleção padrão. Use **F1** para ouvir as opções. **C** cria um catálogo, **E** abre uma cópia no editor, **T** informa o total e **A** ou **R** pede confirmação para apagar. Ao editar, salve e feche o editor. O Webvox só incorpora alterações se o catálogo ainda corresponder à cópia enviada. Um arquivo vazio exige confirmação antes de limpar a lista.

Use **Insert** no índice para importar um arquivo de páginas em CP1252 ou UTF-8 com BOM. **F2** renomeia o catálogo selecionado. A lista inicial vem do Webvox 6.4. A consulta usa blocos de 128 registros, sem o limite de 25 catálogos do Pascal. A edição moderna guarda os dados em `%LOCALAPPDATA%\WebvoxModerno`. Use `-Dados` para escolher outra pasta.

## Documentação e testes

- [Comportamentos do legado, decisões de integração e limitações](docs/legado.md)
- [Relação de cada WAV com o código ou perfil original](docs/mapa-sons.csv)
- [Resultado individual de integridade, decodificação e reprodução](docs/teste-sons.csv)
- [Comandos e resultados dos testes](docs/validacao.md)

O pacote inclui o DVCS v0.3 original, a licença e os fontes publicados na versão. As gravações de áudio vieram do ZIP oficial do Webvox 6.4. [DVCS v0.3](https://github.com/thgcode/dvcs/releases/tag/v0.3) · [Pacote oficial do Webvox](https://intervox.nce.ufrj.br/dosvox/upgrade/download/webvox.zip)
