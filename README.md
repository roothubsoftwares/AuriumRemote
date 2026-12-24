# Aurium Remote

Liga o **M5Stack Cardputer** ao seu computador, nos dois sentidos. Faz parte do [**Aurium OS**](https://github.com/roothubsoftwares/Aurium), o sistema operacional do Cardputer.

| | |
|:---:|:---:|
| ![Tela inicial no Cardputer](docs/imagens/aurium-remote.png) | ![O Cardputer como mouse](docs/imagens/teclado-e-mouse.png) |
| O app no Cardputer | O Cardputer como mouse do PC |

## O que dá para fazer

- **Usar o Cardputer pelo computador.** A tela dele aparece no PC, e o seu teclado e mouse apertam as teclas dele.
- **Usar o computador pelo Cardputer.** Ver a tela do PC na mão, com zoom, e mexer o ponteiro.
- **Teclado e mouse sem fio.** Controlar o PC sem ver a tela dele, bom para apresentações e para o sofá.
- **Cuidar do aparelho.** Ver a bateria e o espaço, instalar apps da [Aurium Store](https://github.com/roothubsoftwares/AuriumStore) e atualizar o sistema.

Funciona pelo cabo USB, na mesma rede Wi-Fi ou pela internet, com um ID de 9 dígitos para cada lado.

> **Antes de usar:** todo acesso é aceito por quem está sendo acessado, e a ligação com o servidor é criptografada. Mas **não há criptografia de ponta a ponta**: pela internet, o servidor intermediário consegue ver a tela e as teclas. Não use para senhas, banco ou dados sigilosos. É uma ferramenta em fase de testes.

## Instalar no Windows

Você precisa do [Python 3](https://www.python.org/downloads/) (marque **Add python.exe to PATH**) e do [Git](https://git-scm.com/downloads). No PowerShell:

```powershell
git clone https://github.com/roothubsoftwares/AuriumRemote.git
cd AuriumRemote
pip install pillow numpy websockets pyserial esptool cryptography
python pc\aurium_remote.py
```

Das próximas vezes, basta o último comando. Um instalador comum, sem o Python, ainda não existe.

No Cardputer não há nada para instalar: o app já vem no [Aurium OS](https://github.com/roothubsoftwares/Aurium/blob/main/docs/INSTALAR.md).

**Só quer o teclado e o mouse pelo cabo, ou o cartão como pendrive?** Isso não precisa deste programa. Abra o Aurium Remote no Cardputer com o cabo ligado e escolha a opção.

## Acessar o Cardputer pelo computador

1. No Cardputer, conecte o Wi-Fi e abra o **Aurium Remote**. Ele mostra o ID.
2. No PC, abra **Acesso remoto**, digite o ID e clique em **Conectar**.
3. No Cardputer, responda **Sim**.

Depois do Sim, ele pergunta se aquele é um **computador seguro**. Se for, o PC passa a entrar **sem perguntar, de qualquer lugar**. Marque só o seu próprio computador. Para tirar, use **Del** na lista de PCs do Cardputer.

| No teclado do PC | No Cardputer |
|---|---|
| letras, números, Enter, Backspace, Tab, Espaço | as mesmas teclas |
| setas e Esc | setas e Esc |
| Alt esquerdo ou F2 | Opt |
| F1 | Fn (um toque trava, outro destrava) |
| F3 | Alt |

**O mouse também funciona:** passe por cima da tela do Cardputer e use como no computador. O botão esquerdo abre, o direito mostra as opções do item (ou volta, num lugar vazio) e a roda rola as listas. Os jogos e a instalação continuam só no teclado. Precisa do Aurium com essa função no aparelho.

Também dá para clicar nas teclas do desenho. Fora da tela, a roda do mouse muda o tamanho, e **Home** volta ao tamanho inicial. Fechar a janela encerra o acesso.

## Acessar o computador pelo Cardputer

1. Deixe o programa aberto no PC. O ID dele aparece em **Acesso remoto**.
2. No Cardputer, abra o **Aurium Remote** e escolha **Ver a tela de um PC** ou **Teclado e mouse**.
3. Digite o ID do PC, ou escolha um que já conectou antes.
4. No PC, aceite o pedido. Uma faixa vermelha com **Encerrar** fica na tela enquanto durar.

**Opt + M** troca entre mouse e teclado, **Opt + X** encerra e **Opt + I** mostra a ajuda.

| No modo mouse | O que faz |
|---|---|
| `;` `.` `,` `/` | movem o ponteiro |
| Enter | clica |
| Espaço | duplo clique |
| G | prende o botão, para arrastar. Outro G solta |
| W e S | rolam a página |
| D | botão direito (vendo a tela do PC, segure o Enter) |
| `=` e `-` | aproximam e afastam (vendo a tela do PC) |

## Cuidar do aparelho pelo computador

Com o Cardputer no cabo USB ou na mesma rede, o programa abre no **Início**, com o aparelho, a bateria e o espaço livre. Dali você abre a **Loja de apps** e a **Atualização**.

Na primeira vez, clique em **Conectar este Cardputer** (cabo) ou **Pedir acesso** (rede) e aceite no aparelho. Para instalar, o Cardputer precisa estar com uma conta de administrador aberta. Ele pergunta antes de cada instalação e confere a assinatura do pacote.

### Registros, para achar defeitos

Com o **modo desenvolvedor** ligado no Cardputer (Configurações, Personalizar), o menu ganha a guia **Registros**: o que aconteceu no aparelho, do mais novo para o mais antigo. Travamentos aparecem em vermelho; lentidão e pouca memória, em laranja. **Só problemas** filtra a lista, e **Salvar para o Excel** guarda tudo num arquivo. O que é digitado no Cardputer nunca entra no registro, mas nomes de contas, redes Wi-Fi e pastas entram: confira antes de mandar a alguém.

## Se não conectar

| O que acontece | O que fazer |
|---|---|
| O PC diz que o aparelho não está disponível | Abra o Aurium Remote no Cardputer e espere **Pronto para conectar** |
| O Cardputer não aparece pelo cabo | Use um cabo de dados e feche outros programas que usam a porta, como o monitor serial |
| O PC pergunta se quer ligar o M5 | O aparelho está no modo de gravação. Responda que sim e ele reinicia |
| Este PC não está mais autorizado | Ele saiu da lista do Cardputer. Use **Pedir acesso** de novo |

Algo mais? Abra uma [issue](https://github.com/roothubsoftwares/AuriumRemote/issues).

## Para quem programa

O servidor é um Cloudflare Worker, e o protocolo é WebSocket. Está tudo em **[Como funciona](docs/COMO-FUNCIONA.md)**, inclusive como rodar o seu próprio servidor.

## Os outros projetos

- [**Aurium OS**](https://github.com/roothubsoftwares/Aurium): o sistema do Cardputer.
- [**Aurium Store**](https://github.com/roothubsoftwares/AuriumStore): a loja de apps.

O Aurium é independente e não é um produto da M5Stack.
