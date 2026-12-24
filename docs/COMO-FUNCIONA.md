# Aurium Remote por dentro

[Voltar ao início](../README.md)

Para quem vai mexer no código: o servidor, o protocolo e os arquivos.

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
o app aberto, numa sessão ou, se houver um computador seguro na lista, sempre que há Wi-Fi (o TLS custa ~45 KB de RAM). As teclas recebidas entram na matriz do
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
- PC → aparelho: `'K'` x y estado (tecla na matriz, x = coluna 0 a 13, y = linha 0 a 3), `'R'` (solta todas)
  e `'U'` x y botões rodinha (i8): o mouse por cima da tela, no ponto exato (240×135; botões 1 = esquerdo,
  2 = direito; x = 255: saiu de cima). A imagem que volta vem sem a seta, para não aparecerem duas.

Com o Cardputer vendo o PC (papel `controla` no aparelho):
- PC → aparelho: `'J'` + JPEG de 240×135 (até 30 KB). O próximo só vai depois do `'A'`.
- aparelho → PC, a primeira da sessão: `'E'` modo (0 = quer a tela, 1 = só teclado e mouse). No modo 1
  o PC não manda `'J'`, e devolve igual cada `'P'` + 4 bytes (mede a ida e volta, a cada 2 s).
- aparelho → PC: `'A'` (desenhou), `'C'` texto UTF-8, `'V'` tecla do Windows (VK) ctrl alt,
  `'M'` dx dy (i16 LE, em pixels da tela do Cardputer), `'B'` botão (1 esquerdo, 2 direito, 3 rodinha) ação
  (0 solta, 1 aperta, 2 clique, 3 duplo), `'W'` rolagem (i8), `'Z'` zoom (0 a 3).

### Modo central (cabo ou rede local)

A ligação local do `m5remote.cpp`, com `"modo":"central"` no `auth` e `hmac(K, "pc-central"+nA+nP)`.
As mensagens estão em `firmware/src/core/central.h` do Aurium. O arquivo vai em pedaços de 512 bytes
(`'D'` posição dados), confirmados com `'a'` posição; o que se perde é mandado de novo. O PC procura
a versão publicada do sistema em `sistema/aurium.bin.sig` do AuriumStore.

O registro (`{"t":"log"}`) só vem com o modo desenvolvedor ligado no aparelho. O PC pede um pedaço de
1 KB por vez e repete o que se perder. As partes só crescem, então a leitura seguinte traz só o que é novo.

## Arquivos

| Arquivo | O que é |
|---|---|
| `pc/aurium_remote.py`, `pc/cardputer.png` | programa do PC e desenho do Cardputer (763×487) |
| `pc/inicio.py`, `pc/loja.py` | telas da central; catálogo, assinaturas e downloads |
| `pc/registros.py` | a guia Registros |
| `servidor/` | Worker + Durable Object (`src/index.js`, `wrangler.toml`) |
| `firmware/` | cópia do lado do Cardputer (`m5remote.*` e o app `app_remote.*`) |

## Detalhes do programa do PC

- O ID do PC, as conexões recentes e as chaves dos aparelhos ficam em `%APPDATA%\Aurium Remote\config.json`.
- Na imagem do Cardputer, Aa, ctrl, opt e alt clicados ficam presos e soltam depois da próxima tecla. Segurar o clique segura a tecla.
- Quando uma sessão começa, a janela do lado acessado se minimiza sozinha.
- O projeto já se chamou M5Remote, nome que continua em alguns arquivos.
