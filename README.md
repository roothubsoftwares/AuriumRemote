# Aurium Remote

(Antes chamado M5Remote.)

Acesso remoto ao **M5Stack Cardputer** (Aurium OS) pela internet, no estilo do AnyDesk. Cada
instalação (o Cardputer com o Aurium e este programa no Windows) tem um **ID de 9 dígitos**.
No Cardputer, o app **Aurium Remote** mostra o ID; no PC, digitar esse ID e aceitar o pedido no
aparelho abre uma janela com o Cardputer desenhado e a tela dele ao vivo, e o teclado e o mouse
do PC apertam as teclas. Também funciona ao contrário: o Cardputer digita o ID do PC e, com o
aceite no PC, vê a tela dele e controla o mouse e o teclado.

> **Atenção:** todo acesso precisa ser aceito no lado acessado, e a ligação com o servidor é
> criptografada (`wss://`), mas **não há criptografia de ponta a ponta**: o servidor
> intermediário vê a tela e as teclas. Ferramenta de desenvolvimento; rever antes de qualquer
> versão pública.

## Como usar

1. No Cardputer, com o Wi-Fi conectado, abra o app **Aurium Remote** e espere
   "Pronto: digite este ID no PC".
2. No PC (Windows, Python 3 com `pip install pillow numpy websockets`):

   ```powershell
   python pc\aurium_remote.py
   ```

3. Digite o ID do Cardputer e clique em **Conectar** (ou clique num cartão de "Recentes").
4. No Cardputer, aceite o pedido (**Sim**). Fechar a janela do Cardputer no PC encerra a sessão.

O ID do PC e as conexões recentes ficam em `%APPDATA%\Aurium Remote\config.json`.

### O Cardputer acessando o PC

1. Deixe o `aurium_remote.py` aberto no PC.
2. No Cardputer, no Aurium Remote, Enter em **Acessar um PC** e digite o ID do PC (os números
   grandes da janela do Aurium Remote).
3. No PC, aceite o pedido. Enquanto durar, uma faixa vermelha "Controlado por…" fica no alto da
   tela, com **Encerrar**.

No Cardputer a tela do PC aparece em tela cheia. Começa no modo **mouse**; um toque no **Opt**
troca para o modo **teclado** (as teclas digitam no PC, inclusive setas, Enter, Del, Tab e Esc).

| Modo mouse | No PC |
|---|---|
| `;` `.` `,` `/` (ou as setas) | movem o ponteiro (segurando, acelera) |
| Enter / segurar Enter / Espaço | clique / botão direito / duplo clique |
| G | segura o botão esquerdo (arrastar); G de novo solta |
| W / S | rolam |
| `=` / `-` | zoom de 1x a 8x em volta do ponteiro |

**Opt + I** mostra os controles e **Opt + Q** encerra.

### O Cardputer como teclado e mouse do PC

Depois de escolher o PC, o Cardputer pergunta: **Acessar a tela do PC** (acima) ou **Controlar
mouse e teclado**. No segundo, o PC não manda a tela nem muda de resolução; o Cardputer mostra um
desenho com o que está sendo apertado e, embaixo, a qualidade da conexão. Um toque no **Opt** troca
entre teclado e mouse.

| Mouse | No PC |
|---|---|
| `;` `.` `,` `/` | movem o ponteiro (duas juntas = diagonal; segurando, acelera) |
| A ou Enter / D / E | botão esquerdo / direito / da rodinha (segurar a tecla segura o botão) |
| Espaço / G | duplo clique / prende o botão esquerdo, para arrastar |
| W / S | rolam |

**Opt + H** minimiza sem encerrar e **Opt + Q** encerra. Quando uma sessão começa, a janela do
programa no PC (ou o app no Cardputer, quando é o PC que acessa) se minimiza sozinha.

### Controle (com a janela do Cardputer em foco)

| No PC | No Cardputer |
|---|---|
| letras, números, símbolos, Enter, Backspace, Tab, Espaço | as mesmas teclas (o Shift do PC vale para maiúsculas e símbolos) |
| setas | Fn + `;` `.` `,` `/` |
| Esc | Fn + `` ` `` |
| F1 | Fn (um toque fixa, outro destrava) |
| Alt esquerdo ou F2 | Opt |
| F3 | Alt |
| Ctrl | ctrl |
| clique numa tecla da imagem | aperta a tecla (segurar o clique = segurar a tecla) |

- Aa, ctrl, opt e alt clicados na imagem ficam presos e soltam depois da próxima tecla.
- A roda do mouse muda o tamanho; **Home** volta à tela com ~2" de diagonal. A janela fecha só pelo X.

## Como funciona

**Servidor** (`servidor/`, Cloudflare Workers, plano grátis): um Durable Object guarda quem está
on-line pelo ID e repassa as mensagens entre os dois lados de uma sessão. Cada ID fica preso ao
primeiro aparelho que o usou (o servidor guarda o SHA-256 de um segredo sorteado na instalação),
então outro aparelho não toma o ID. Publicado em `https://aurium-remote.roothubsoftwares.workers.dev`.

```powershell
cd servidor; npx.cmd wrangler deploy     # publicar
cd servidor; npx.cmd wrangler dev        # rodar no PC para testes (ws://127.0.0.1:8787/ws)
```

**No Cardputer** (`firmware/m5remote.cpp`, no Aurium em `firmware/src/core/`): sem framebuffer, o
serviço lê a tela pela SPI em faixas de 8 linhas e manda só as que mudaram (crua ou RLE), uma
mensagem WebSocket fragmentada por volta, no máximo ~6 voltas por segundo. Só fica conectado com
o app aberto ou numa sessão (o TLS custa ~45 KB de RAM). As teclas recebidas entram na matriz do
teclado (`teclado::remota`). O app é `firmware/app_remote.cpp`.

### Protocolo (WebSocket em `/ws`)

Controle em JSON (texto):

| De | Mensagem |
|---|---|
| os dois | `{"t":"ola","id","segredo","tipo":"m5"\|"pc","nome"}` → `registrado` ou `erro id_em_uso` |
| quem quer acessar | `{"t":"pedir","para":"<id>"}` → o outro recebe `pedido {de,nome,tipo}`; erros `offline`, `ocupado`, `invalido`, `voce_mesmo` |
| quem foi pedido | `{"t":"resposta","de","aceito"}` → `recusado`, ou `sessao {com,nome,tipo,papel}` para os dois (`controla` / `controlado`) |
| os dois | `{"t":"fim"}` → os dois recebem `fim {motivo}` |

Dados em binário, repassados ao outro lado da sessão:
- aparelho → PC, uma mensagem por volta: `'I'` w h (u16 LE, só na primeira), faixas
  `'S'` y h modo (0 cru, 1 RLE) n (u16 LE) dados, e `'F'`. RGB565 big-endian; RLE = (repetições u8, pixel u16 BE).
- PC → aparelho: `'K'` x y estado (tecla na matriz, x = coluna 0 a 13, y = linha 0 a 3) e `'R'` (solta todas).

Com o Cardputer vendo o PC (papel `controla` no aparelho):
- PC → aparelho: `'J'` + JPEG de 240×135 (até 30 KB). O próximo só vai depois do `'A'`.
- aparelho → PC, a primeira da sessão: `'E'` modo (0 = quer a tela, 1 = só teclado e mouse). No modo 1
  o PC não manda `'J'`, e devolve igual cada `'P'` + 4 bytes (mede a ida e volta, a cada 2 s).
- aparelho → PC: `'A'` (desenhou), `'C'` texto UTF-8, `'V'` tecla do Windows (VK) ctrl alt,
  `'M'` dx dy (i16 LE, em pixels da tela do Cardputer), `'B'` botão (1 esquerdo, 2 direito, 3 rodinha) ação
  (0 solta, 1 aperta, 2 clique, 3 duplo), `'W'` rolagem (i8), `'Z'` zoom (0 a 3).

## Arquivos

| Arquivo | O que é |
|---|---|
| `pc/aurium_remote.py`, `pc/cardputer.png` | programa do PC e desenho do Cardputer (763×487) |
| `servidor/` | Worker + Durable Object (`src/index.js`, `wrangler.toml`) |
| `firmware/` | cópia do lado do Cardputer (`m5remote.*` e o app `app_remote.*`) |
