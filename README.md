# M5Remote

Espelho da tela e controle remoto do **M5Stack Cardputer** pela Wi-Fi, para desenvolvimento do
Aurium OS. Funciona como um TeamViewer: o PC mostra o Cardputer desenhado com a tela de verdade
dentro, ao vivo, e o teclado e o mouse do PC apertam as teclas do aparelho.

> **Atenção:** o protocolo não tem senha nem criptografia. Qualquer um na mesma rede vê a tela
> e controla o aparelho. É uma ferramenta de desenvolvimento: tire do firmware (ou ponha
> autenticação) antes de qualquer versão pública.

## Como usar

1. Grave o firmware do Aurium com `-DAURIUM_M5REMOTE=1` (ou digite `m5remote on` no shell da serial).
2. Deixe o Cardputer e o PC na mesma rede Wi-Fi.
3. No PC (Windows, Python 3 com `pip install pillow numpy`):

   ```powershell
   python pc\m5remote.py              # acha o aparelho sozinho (anúncio UDP)
   python pc\m5remote.py 10.0.0.22    # direto pelo IP, se o firewall barrar o anúncio
   ```

   O comando `m5remote` na serial do Cardputer mostra o IP e o estado.

### Controle (com a janela em foco)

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

- Aa, ctrl, opt e alt clicados na imagem ficam presos e soltam depois da próxima tecla (ou com outro clique neles). Dois cliques no opt = toque no Opt.
- A roda do mouse muda o tamanho; **Home** volta à tela com ~2" de diagonal. A janela fecha só pelo X (o Esc vai para o aparelho).
- Alt + Espaço pode abrir o menu da janela do Windows; use F2 + Espaço.

## Como funciona

**No Cardputer** (`firmware/m5remote.cpp`): o aparelho não tem framebuffer (falta RAM), mas o
ST7789 devolve os pixels pela SPI. A cada volta do loop o serviço lê 2 faixas de 8 linhas
(3,8 KB de RAM, só enquanto o PC está conectado), compara o CRC com o da leitura anterior e
manda só as faixas que mudaram. Tela parada não gasta rede. No máximo ~12 voltas pela tela por
segundo: serve para acompanhar o trabalho, não é vídeo fluido.

As teclas do PC entram na **matriz do teclado** como se fossem apertadas no aparelho
(`teclado::remota`), então o Fn fixado, o toque no Opt, o Enter segurado e a repetição
funcionam iguais. Uma tecla apertada e solta antes de uma varredura ainda é vista uma vez. Se o
PC desconectar, todas as teclas são soltas.

**No PC** (`pc/m5remote.py`): Tkinter + Pillow. Desenha `cardputer.png` e põe a tela recebida no
retângulo preto (x 188, y 27, 237×133 na imagem original). O tamanho inicial é calculado pelas
polegadas reais do monitor, para a tela ficar com ~2" de diagonal.

### Protocolo

- **UDP 5150** (broadcast da sub-rede, a cada 2 s): `AURIUM 5151 <nome do equipamento>`
- **TCP 5151**, um cliente por vez (um novo toma o lugar do anterior).
  - Aparelho → PC:
    - `"AUR1"` `w` (u16 LE) `h` (u16 LE) `nome` (24 bytes): ao conectar
    - `'S'` `y` (u8) `h` (u8) `pixels` (w × h × 2, RGB565 big-endian): uma faixa
    - `'F'`: fim de uma volta pela tela (só quando algo mudou)
  - PC → aparelho:
    - `'K'` `x` `y` `estado`: aperta (1) ou solta (0) a tecla na posição da matriz (x = coluna 0 a 13, y = linha 0 a 3)
    - `'R'`: solta todas

## Arquivos

| Arquivo | O que é |
|---|---|
| `pc/m5remote.py` | programa do PC |
| `pc/cardputer.png` | desenho do Cardputer (763×487) |
| `firmware/m5remote.h`, `firmware/m5remote.cpp` | serviço do firmware (no Aurium: `firmware/src/core/`) |
| `firmware/integracao-aurium.diff` | o que muda no resto do Aurium: `teclado::remota` / `soltarRemotas`, a chamada em `sistema::tick()`, o comando `m5remote` do shell e a opção `AURIUM_M5REMOTE` |
