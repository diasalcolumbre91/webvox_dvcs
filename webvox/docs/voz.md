# Voz Liane no Webvox

O Webvox lê o `dosvox.ini` pelo DVCS v0.3. Na instalação testada, o tradutor usa `%APPDATA%\Dosvox\dosvox.ini`. O DVTradutor também procura o arquivo no diretório do Windows para instalações antigas. As seções `TRADUTOR` e `SERVFALA` fornecem o tipo de síntese, a voz, as velocidades e o tom. O tipo `3` seleciona a Liane pelo motor Serpro do Dosvox. [Código do DVTradutor](https://github.com/thgcode/dvtradutor/tree/main/src)

## Diagnóstico

No TNetvox fornecido para comparação, `ambiente_dosvox.py` consulta essas seções e `aplicativo.py` inicializa a fala pela ponte DVCS. O registro de testes do projeto descreve a correção usada na distribuição. `mbrola.dll` e a base `br4` passavam a estar disponíveis no diretório de onde o programa era executado.

O DVTradutor abre `mbrola.dll` pelo nome e consulta o Registro para resolver a base MBROLA. Nesta máquina, a entrada da base está ausente na visão de 32 bits do Registro, enquanto os arquivos estão em `C:\Winvox\lianetts`. O `dosvox.ini` já fornecia `SAPI=SIM`, `TIPOSAPI=3`, `VOZ=1` e o diretório correto. [Carregamento do MBROLA](https://github.com/thgcode/dvtradutor/blob/main/src/lianetts/mbrola.pas) · [Inicialização da Liane](https://github.com/thgcode/dvtradutor/blob/main/src/lianetts/uttsLiane.pas)

| Ensaio com o DVCS oficial x86 | `SAPIPresente()` | Síntese ativa |
| --- | --- | --- |
| Processo iniciado na pasta do projeto | Falso | Falso |
| DLL carregada pelo caminho absoluto, processo na pasta do projeto | Falso | Falso |
| Inicialização na pasta da Liane, seguida da restauração da pasta anterior | Verdadeiro | Verdadeiro |

O Webvox agora entra temporariamente na pasta `[LIANETTS] DIR` durante `sintInic` e também durante `sintReinic` quando a primeira tentativa falha. Isso permite ao motor encontrar os arquivos da instalação do Dosvox. O diretório de partida é restaurado antes de navegar e lidar com arquivos do Webvox. O teste nativo registrou o MBROLA carregado de `C:\Winvox\lianetts\mbrola.dll` e o DVCS sinalizou síntese ativa ao falar a frase de teste. O SHA-256 do `dosvox.ini` permaneceu o mesmo durante a verificação.

## Conferir a instalação

Com o Dosvox e a Liane instalados, confirme os campos do seu perfil. Exemplo da instalação validada.

```ini
[TRADUTOR]
SAPI=SIM
VELOCIDADE=4

[SERVFALA]
TIPOSAPI=3
VOZ=1
VELOCIDADE=7
TOM=0

[LIANETTS]
DIR=C:\Winvox\lianetts
MBROLA_DB=br4
BASE=portug
```

Para testar a síntese na pasta do Webvox, execute em PowerShell.

```powershell
$pythonX86 = Join-Path (scoop prefix webvox-python-x86) 'python.exe'
& $pythonX86 -X utf8 .\testes\validar_voz.py
```

O registro opcional do Webvox inclui um evento `speech` com o tipo configurado, a voz e o resultado da inicialização.

Na leitura de páginas, a versão x86 pode sintetizar a Liane em outro processo e tocar a fala pela fila WinMM do Webvox. Uma tecla pode descartar a frase pendente ou interromper a fala em reprodução. A leitura contínua aguarda a duração da frase antes de avançar. A aceleração é ativada para a biblioteca x86 validada da instalação local do Dosvox. O DVCS continua responsável pelos menus e editores e fornece a fala quando a biblioteca ou o ajuste configurado não for compatível com essa aceleração.

A janela DVCS mostra um trecho dos itens muito longos para manter a resposta do teclado. A fala usa o texto inteiro. A Liane divide parágrafos longos em trechos de até 320 caracteres, de preferência no fim de uma frase, e prepara o próximo trecho durante a reprodução. Quando uma tecla muda a seleção, o Webvox descarta os trechos restantes.

Enquanto fala, o Webvox pode preparar o primeiro trecho de até duas linhas seguintes. Assim, quem pula um parágrafo logo no início já pode ouvir o próximo. A preparação respeita a margem, mantém o cursor no lugar e para ao encontrar um campo de formulário. Só a seleção de um trecho com o mesmo texto e os mesmos parâmetros de voz permite tocar o áudio preparado. Se o site alterar o trecho ou a pessoa mudar a voz, o Webvox gera a nova fala. Uma seta isolada pode iniciar a fala assim que o áudio fica pronto. Durante uma sequência rápida sem avisos sonoros, o leitor espera uma pausa de 35 ms nas teclas para dizer o último item.

O ensaio `testes/validar_liane_pcm.py` usa o Python x86 para comparar a duração da mesma frase pelo DVCS e em PCM. Os ajustes de velocidade e tom são convertidos para os inteiros aceitos pela biblioteca. A comparação encontrou uma diferença máxima de duração de 1,83% nos cinco ajustes testados. Os três valores de tom produziram amostras diferentes. A equivalência acústica exata de tom ainda está por verificar. O ensaio mantém os ajustes em memória, e o `dosvox.ini` permanece intacto.

## Áudio da seção WEBVOX

O Webvox lê as opções de áudio ao iniciar. Reinicie o programa depois de ajustar o perfil no Dosvox.

| Chave | Efeito |
| --- | --- |
| `VELOCIDADE` | Seleciona o nível de 1 a 5. Vazio ou zero usa `[TRADUTOR] VELOCIDADE`. O DVCS aplica `CORTAFALA<n>` e `RAPIDINHO<n>` de `[SINTETIZADOR]` aos WAVs PCM. |
| `MODOFALA` | `N` usa os marcadores normais, `D` usa os detalhados, `R` lê a página sem os toques automáticos e `T` seleciona o modo texto. |
| `BIPAREMLINKS` | Ativa ou desativa o sinal de elo. |
| `FALARCARREGAMENTO` | Ativa ou desativa a fala dos avisos de carregamento. |
| `CLEK` | `S` mantém os cliques enquanto a página carrega. `N` silencia os cliques. |
| `FALANDOPONTUACAO` | Define a verbalização da pontuação no sintetizador gravado do DVCS. A leitura por SAPI segue o comportamento de pontuação da própria voz. |
| `DIRWEBVOX`, `DIRSOMTAGS` | Indicam as pastas de avisos e de sons das tags. A edição portátil traz cópias dos WAVs originais para quando o arquivo configurado estiver ausente. |
| `AMBWEBTAGS`, `AMBWEBTAGS2` | Indicam as tabelas INI de sons normal e detalhado. |
| `TIPOSAPI`, `VOZSAPI`, `VELOCSAPI`, `TOMSAPI` | Configuram a voz alternativa. Use Ctrl+F4 na leitura para alternar entre ela e a voz de `[SERVFALA]`. |

Os menus nativos e os avisos comuns usam `sintSom`. Os WAV interrompíveis ficam em memória e seguem para uma fila WinMM em outro interpretador. O bipe pode começar em um segundo canal enquanto o Windows devolve o buffer do aviso interrompido. A fila aplica a compactação mono do legado e acelera os WAV a 1,5 vez com `RAPIDINHO<n>=SIM`. O catálogo inclui a gravação ADPCM `Pucc.wav`. O evento `audio_profile` informa o nível e os ajustes aplicados. `audio_started` registra o pedido de reprodução e `audio_device` registra a aceitação pela API do Windows.
