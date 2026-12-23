# Baixador de vídeos

Site local para baixar vídeos de:

- **Instagram**: reels e stories (stories exigem login, veja abaixo)
- **TikTok**: sem marca d'água
- **YouTube**
- **Twitter / X**
- **Medal** (Microsoft Edge no Windows). Cole https://medal.tv/games/valorant/clips/jTBFnLKdLy15K ou um link /clips/ e escolha **MP4 do Medal**. O programa usa uma sessão temporária sem login e mantém o arquivo oferecido pelo [menu oficial](https://support.medal.tv/support/solutions/articles/48000922113), inclusive marcas do autor. Se o menu não oferecer download, a operação para.

**Medal sem marca:** o downloader não remove marcas do vídeo. No painel **Sem marca d’água**, copie o original que você gravou, direto do PC, sem enviá-lo ao servidor. Se só tiver o link, abra o clipe no Medal para usar a exportação oficial sem marca (somente o autor com Premium). [Regras de marca d’água do Medal](https://support.medal.tv/support/solutions/articles/48000959998/).

Formatos disponíveis nas demais plataformas:

| Opção | O que faz |
|---|---|
| **1080p** | Alta definição. Só fica liberado quando o vídeo tem versão 1080p. |
| **720p** | Boa resolução. Usa a melhor versão de até 720p. |
| **480p** | Baixa resolução. Usa a melhor versão de até 480p (se não houver, a menor disponível). |
| **MP3** | Apenas o áudio, em MP3 de 192 kbps. |

Vídeos verticais (reels, TikTok) são classificados pelo lado menor: 1080×1920 conta como 1080p.
Exceto no Medal, todos os vídeos saem em MP4 com **H.264 (yuv420p) + AAC-LC**, o formato aceito pelo Twitter/X, WhatsApp, Instagram e qualquer player. Quando a plataforma entrega outro codec (VP9, AV1 ou HEVC no vídeo; HE-AAC ou Opus no áudio), o site converte só a parte incompatível e copia o resto sem perda.

## Como usar

Requisitos: Python 3.10 ou superior, **ffmpeg** no PATH e Node.js ou Deno (o YouTube exige um runtime JavaScript).

Dê dois cliques em `iniciar.bat`. Ele instala tudo na primeira vez, atualiza o yt-dlp e abre http://127.0.0.1:8765.

Ou inicie manualmente:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

Variáveis de ambiente opcionais: `PORT` (padrão 8765), `HOST` (padrão 127.0.0.1; use `0.0.0.0` para abrir na rede local) e `COOKIES_FROM_BROWSER`.

## Stories do Instagram e conteúdos que exigem login

Stories, e às vezes reels, só podem ser baixados com uma conta logada. Há duas formas:

1. **cookies.txt** (recomendado): instale uma extensão como "Get cookies.txt LOCALLY", entre no instagram.com, exporte os cookies e salve o arquivo como `cookies.txt` na pasta do projeto. O mesmo arquivo serve para o YouTube, quando ele pedir "confirme que você não é um robô".
2. **Direto do navegador**: rode `set COOKIES_FROM_BROWSER=firefox` antes de iniciar. No Chrome e no Edge, o Windows bloqueia a leitura dos cookies, então prefira o Firefox ou o cookies.txt.

O `cookies.txt` dá acesso à sua conta. Não compartilhe esse arquivo.

## Manutenção

As plataformas mudam com frequência. Quando um site parar de funcionar, atualize o yt-dlp:

```
.venv\Scripts\python -m pip install -U "yt-dlp[default]"
```

Os arquivos baixados ficam temporariamente em `downloads/` e são apagados depois de 30 minutos ou quando o servidor reinicia.

## Versão online (Vercel)

O container mantém FFmpeg, Node e Chromium disponíveis, mas não mantém trabalhos
em segundo plano entre requisições. O download é processado em uma única
requisição e enviado em streaming, com limpeza do arquivo temporário ao final.
A versão online aceita links diretos de vídeos públicos de até 12 minutos e
100 MB; clipes do Medal continuam passando pelo menu oficial. Não são importados
cookies ou sessões de navegadores, e conteúdo que requer login ou não tem
download permitido deve ser aberto na plataforma original. Use apenas conteúdo
para o qual você tem autorização.

A execução local continua usando `iniciar.bat` e o fluxo anterior, sem as
limitações específicas da hospedagem.
