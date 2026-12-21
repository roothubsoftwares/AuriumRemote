#include "app_remote.h"

#include <Arduino.h>
#include "../core/arquivos.h"
#include "../core/config.h"
#include "../core/drives.h"
#include "../core/idioma.h"
#include "../core/m5remote.h"
#include "../core/sistema.h"
#include "../core/tarefas.h"
#include "../core/wifi.h"
#include "../hal/hal.h"
#include "../hal/teclado.h"
#include "barra.h"
#include "campo.h"
#include "popup.h"
#include "remote_controle.h"
#include "seletor.h"
#include "texto.h"

namespace app_remote {

namespace {

using m5remote::Estado;
using teclado::Tecla;
using texto::Alinha;
using texto::Fonte;

const char* L(const char* pt, const char* en, const char* es) {
    switch (idioma::atual()) {
        case idioma::Lingua::Pt: return pt;
        case idioma::Lingua::Es: return es;
        default: return en;
    }
}

// Cores das Configurações (seção 9), pelo tema da conta.
constexpr uint16_t AZUL = 0x0476;
bool escuro() { return config::conta().temaEscuro; }
uint16_t corFundo() { return escuro() ? 0x3186 : 0xE73C; }
uint16_t corTexto() { return escuro() ? 0xE73C : 0x3186; }
uint16_t corValor() { return escuro() ? 0xA514 : 0x83EF; }

constexpr int X = 10;
constexpr int Y_TITULO = 20, Y_ROTULO = 44, Y_ID = 58, Y_STATUS = 88, Y_ITEM = 110;

texto::Caixa g_status, g_item;

void textoStatus(char* out, size_t n) {
    switch (m5remote::estado()) {
        case Estado::SemWifi: strlcpy(out, L("Sem Wi-Fi: conecte nas Configurações", "No Wi-Fi: connect in Settings", "Sin Wi-Fi: conéctate en Ajustes"), n); break;
        case Estado::Conectando: strlcpy(out, L("Conectando ao servidor…", "Connecting to the server…", "Conectando al servidor…"), n); break;
        case Estado::Pronto:
        case Estado::Pedido: strlcpy(out, L("Pronto: digite este ID no PC", "Ready: type this ID on the PC", "Listo: escribe este ID en el PC"), n); break;
        case Estado::EmSessao:
            snprintf(out, n, L("Acessado por %s", "Accessed by %s", "Accedido por %s"),
                     m5remote::sessaoNome()[0] ? m5remote::sessaoNome() : m5remote::sessaoCom());
            break;
        case Estado::Pedindo: strlcpy(out, L("Esperando o PC aceitar…", "Waiting for the PC to accept…", "Esperando que el PC acepte…"), n); break;
        case Estado::Vendo: strlcpy(out, L("Vendo um PC", "Viewing a PC", "Viendo un PC"), n); break;
        case Estado::Erro:
            snprintf(out, n, L("Sem servidor (%s); tentando…", "No server (%s); retrying…", "Sin servidor (%s); reintentando…"),
                     m5remote::ultimoErro());
            break;
        default: out[0] = 0; break;
    }
}

const char* textoItem() {
    return m5remote::estado() == Estado::EmSessao ? L("Encerrar sessão", "End session", "Terminar sesión")
                                                  : L("Acessar um PC", "Access a PC", "Acceder a un PC");
}

void desenharDinamico() {
    const Fundo f = Fundo::cor(corFundo());
    char s[64];
    textoStatus(s, sizeof(s));
    const uint16_t cor = m5remote::estado() == Estado::Erro || m5remote::estado() == Estado::SemWifi ? 0xB800 : corTexto();
    g_status = texto::trocar(f, g_status, Fonte::R12, s, X, Y_STATUS, cor);
    g_item = texto::trocar(f, g_item, Fonte::R14, textoItem(), 24, Y_ITEM, corTexto());
    seletor::desenhar(24, Y_ITEM, Fonte::R14, true, corFundo());
}

void desenharTudo() {
    hal::tela().fillRect(0, 15, 240, 120, corFundo());
    barra::desenhar();
    const Fundo f = Fundo::cor(corFundo());
    texto::desenhar(f, Fonte::R18, "Aurium Remote", X, Y_TITULO, corTexto());
    texto::desenhar(f, Fonte::R12, L("Seu ID", "Your ID", "Tu ID"), X, Y_ROTULO, corValor());
    char idf[12];
    m5remote::idFormatado(idf);
    texto::desenhar(f, Fonte::R22, idf, X, Y_ID, AZUL);
    g_status = {};
    g_item = {};
    desenharDinamico();
}

void perguntar() {
    char msg[160];
    char de[12];
    snprintf(de, sizeof(de), "%.3s %.3s %.3s", m5remote::pedidoDe(), m5remote::pedidoDe() + 3, m5remote::pedidoDe() + 6);
    snprintf(msg, sizeof(msg),
             L("%s (ID %s) quer ver e controlar este aparelho.\nAceitar?",
               "%s (ID %s) wants to see and control this device.\nAccept?",
               "%s (ID %s) quiere ver y controlar este dispositivo.\n¿Aceptar?"),
             m5remote::pedidoNome()[0] ? m5remote::pedidoNome() : "PC", de);
    const auto r = popup::mostrar(popup::Categoria::Decisao, L("Pedido de acesso", "Access request", "Solicitud de acceso"),
                                  msg, true);
    m5remote::responder(r == popup::Escolha::Sim);
    desenharTudo();
}


// --- Acessar um PC ---------------------------------------------------------------------------

void formatarId(const char* in, char* out) {
    size_t o = 0;
    for (size_t i = 0; in[i] && o < 14; i++) {
        if (i == 3 || i == 6) out[o++] = ' ';
        out[o++] = in[i];
    }
    out[o] = 0;
}

const char* motivoTexto(const char* m) {
    if (!strcmp(m, "recusado")) return L("O PC recusou o acesso.", "The PC refused the access.", "El PC rechazó el acceso.");
    if (!strcmp(m, "offline")) return L("Esse PC não está disponível. Abra o Aurium Remote nele.", "That PC is not available. Open Aurium Remote on it.", "Ese PC no está disponible. Abre Aurium Remote en él.");
    if (!strcmp(m, "ocupado")) return L("Esse PC já está numa sessão.", "That PC is already in a session.", "Ese PC ya está en una sesión.");
    if (!strcmp(m, "voce_mesmo")) return L("Esse é o ID deste aparelho.", "That is this device's ID.", "Ese es el ID de este dispositivo.");
    if (!strcmp(m, "sem_ram")) return L("Sem memória para mostrar a tela do PC.", "Not enough memory to show the PC screen.", "Sin memoria para mostrar la pantalla del PC.");
    return L("Não foi possível conectar a esse ID.", "Could not connect to that ID.", "No se pudo conectar a ese ID.");
}

using namespace remote_controle;  // as entradas para o PC

void aviso(const char* s) {  // faixa escura no alto, por cima da imagem (o próximo quadro apaga)
    auto& t = hal::tela();
    const int w = texto::largura(Fonte::M12, s) + 12;
    t.fillRect(0, 0, w, 17, 0x0000);
    texto::desenhar(Fundo::cor(0x0000), Fonte::M12, s, 6, 2, 0xFFFF);
}

const char* textoAjudaPc() {
    return L("Opt (toque): troca entre mouse e teclado.\n"
             "Mouse: ; . , / (ou as setas) movem o ponteiro; Enter clica; segurar Enter = botão direito; Espaço = duplo clique; G segura o botão (arrastar); W e S rolam; = e - aproximam e afastam.\n"
             "Teclado: as teclas digitam no PC; as setas, Enter, Del, Tab e Esc também vão.\n"
             "Opt + Q encerra.",
             "Opt (tap): switches between mouse and keyboard.\n"
             "Mouse: ; . , / (or the arrows) move the pointer; Enter clicks; hold Enter = right button; Space = double click; G holds the button (drag); W and S scroll; = and - zoom in and out.\n"
             "Keyboard: keys type on the PC; arrows, Enter, Del, Tab and Esc too.\n"
             "Opt + Q ends.",
             "Opt (toque): cambia entre ratón y teclado.\n"
             "Ratón: ; . , / (o las flechas) mueven el puntero; Enter hace clic; mantener Enter = botón derecho; Espacio = doble clic; G mantiene el botón (arrastrar); W y S desplazan; = y - acercan y alejan.\n"
             "Teclado: las teclas escriben en el PC; flechas, Enter, Del, Tab y Esc también.\n"
             "Opt + Q termina.");
}

// Tela cheia com a tela do PC. Volta quando a sessão acaba. true = pediram para bloquear.
bool visualizar() {
    auto& t = hal::tela();
    t.fillScreen(0x0000);
    char s[64];
    snprintf(s, sizeof(s), L("Conectado a %s", "Connected to %s", "Conectado a %s"),
             m5remote::sessaoNome()[0] ? m5remote::sessaoNome() : m5remote::sessaoCom());
    texto::desenhar(Fundo::cor(0x0000), Fonte::R12, s, 120, 50, 0xFFFF, Alinha::Centro);
    texto::desenhar(Fundo::cor(0x0000), Fonte::R12, L("Opt + I: como usar", "Opt + I: how to use", "Opt + I: cómo usar"), 120, 70, 0xA514, Alinha::Centro);

    bool modoMouse = true;
    int zoom = 2;          // 0 = tela inteira; 1, 2, 3 = 2x, 4x, 8x com o ponteiro no meio (o PC começa em 4x)
    bool segurando = false;
    uint32_t avisoAte = millis() + 2500;
    const char* textoAviso = L("Mouse", "Mouse", "Ratón");
    bool bloquear = false;
    int passos = 0;        // repetições seguidas da mesma seta (acelera o ponteiro)

    while (m5remote::estado() == Estado::Vendo) {
        sistema::tick();
        if (sistema::bloqueioPendente()) { bloquear = true; m5remote::encerrarSessao(); break; }
        const uint8_t* jpg;
        size_t n;
        if (m5remote::quadro(jpg, n)) {
            t.drawJpg(jpg, n, 0, 0);
            m5remote::quadroDesenhado();
            if ((int32_t)(avisoAte - millis()) > 0) aviso(textoAviso);
        }
        teclado::Evento ev;
        while (teclado::proximo(ev)) {
            if (ev.tipo == teclado::Tipo::Atalho) {
                if (ev.c == 'q' || ev.c == 'h' || ev.c == 'l') {
                    bloquear = ev.c == 'l';
                    m5remote::encerrarSessao();
                } else if (ev.c == 'i') {
                    popup::mostrar(popup::Categoria::Info, L("Acessar um PC", "Access a PC", "Acceder a un PC"), textoAjudaPc());
                }
                continue;
            }
            if (ev.tipo == teclado::Tipo::ToqueOpt) {
                modoMouse = !modoMouse;
                textoAviso = modoMouse ? L("Mouse", "Mouse", "Ratón") : L("Teclado", "Keyboard", "Teclado");
                avisoAte = millis() + 1500;
                aviso(textoAviso);
                continue;
            }
            if (!modoMouse) { digitar(ev); continue; }
            if (ev.tipo == teclado::Tipo::MenuOpcoes) { mandarBotao(2, 2); continue; }
            // Setas com ou sem o Fn (; . , /).
            int dx = 0, dy = 0;
            switch (ev.tecla) {
                case Tecla::Cima: dy = -1; break;
                case Tecla::Baixo: dy = 1; break;
                case Tecla::Esquerda: dx = -1; break;
                case Tecla::Direita: dx = 1; break;
                case Tecla::Caractere:
                    if (ev.c == ';') dy = -1;
                    else if (ev.c == '.') dy = 1;
                    else if (ev.c == ',') dx = -1;
                    else if (ev.c == '/') dx = 1;
                    break;
                default: break;
            }
            if (dx || dy) {
                passos = ev.repeticao ? passos + 1 : 0;
                // Começa fino (2 px) e acelera segurando, até 32 px por repetição.
                const int passo = passos < 2 ? 2 : passos < 12 ? 2 + passos * 2 : 32;
                mandarMouse(dx * passo, dy * passo);
                continue;
            }
            switch (ev.tecla) {
                case Tecla::Enter: mandarBotao(1, 2); continue;
                case Tecla::Espaco: mandarBotao(1, 3); continue;
                case Tecla::Del:
                case Tecla::Tab:
                case Tecla::Esc: digitar(ev); continue;
                default: break;
            }
            if (ev.tecla != Tecla::Caractere) continue;
            const char c = ev.c | 0x20;  // minúscula
            if (c == 'g') {
                segurando = !segurando;
                mandarBotao(1, segurando ? 1 : 0);
                textoAviso = segurando ? L("Segurando", "Holding", "Manteniendo") : L("Mouse", "Mouse", "Ratón");
                avisoAte = millis() + 1500;
                aviso(textoAviso);
            } else if (c == 'w' || c == 's') {
                mandarRolagem(c == 'w' ? 1 : -1);
            } else if (ev.c == '=' || ev.c == '+' || ev.c == '-' || ev.c == '_') {
                zoom += (ev.c == '-' || ev.c == '_') ? -1 : 1;
                zoom = zoom < 0 ? 0 : zoom > 3 ? 3 : zoom;
                const uint8_t m[2] = {'Z', (uint8_t)zoom};
                m5remote::mandarEntrada(m, 2);
                static const char* const NOMES[] = {"1x", "2x", "4x", "8x"};
                textoAviso = NOMES[zoom];
                avisoAte = millis() + 1200;
                aviso(textoAviso);
            } else if (ev.ehEsc()) {
                mandarTecla(0x1B);
            }
        }
    }
    return bloquear;
}

// Setas com ou sem o Fn (a caixa só aceita números, então ; e . ficam livres).
Tecla seta(const teclado::Evento& ev) {
    if (ev.tecla == Tecla::Caractere) {
        if (ev.c == ';' || ev.c == ':') return Tecla::Cima;
        if (ev.c == '.' || ev.c == '>') return Tecla::Baixo;
    }
    return ev.tecla;
}

// Como uma tela de dentro do app terminou.
enum class Sub { Voltar, Minimizar, Bloquear };

const char* nomeSessao() { return m5remote::sessaoNome()[0] ? m5remote::sessaoNome() : m5remote::sessaoCom(); }

// Sessão de teclado e mouse (também ao reabrir o app minimizado no meio dela).
Sub controlar() {
    switch (remote_controle::executar()) {
        case remote_controle::Fim::Bloquear: return Sub::Bloquear;
        case remote_controle::Fim::Minimizar: return Sub::Minimizar;
        default: break;
    }
    popup::mostrar(popup::Categoria::Info, L("Teclado e mouse", "Keyboard and mouse", "Teclado y ratón"),
                   L("Sessão encerrada.", "Session ended.", "Sesión terminada."));
    return Sub::Voltar;
}

// Corta o texto com "…" para caber em `larg` pixels.
void cortar(Fonte f, const char* in, char* out, size_t tam, int larg) {
    strlcpy(out, in, tam);
    if (texto::largura(f, out) <= larg) return;
    size_t n = strlen(out);
    while (n > 0) {
        do { n--; } while (n > 0 && ((uint8_t)out[n] & 0xC0) == 0x80);  // não corta no meio de um caractere
        out[n] = 0;
        char t[48];
        snprintf(t, sizeof(t), "%s…", out);
        if (texto::largura(f, t) <= larg) { strlcpy(out, t, tam); return; }
    }
}

// O que fazer com o PC: ver a tela dele ou só usar este aparelho como teclado e mouse.
// 0 = a tela, 1 = teclado e mouse, -1 = voltar, -2 = minimizar, -3 = bloquear.
int perguntarModo() {
    constexpr int XL = 24, Y0 = 68, PASSO = 21;
    const Fundo f = Fundo::cor(corFundo());
    static int sel = 0;  // lembra a última escolha
    auto desenharItens = [&]() {
        const char* const itens[2] = {
            L("Acessar a tela do PC", "Access the PC screen", "Acceder a la pantalla del PC"),
            L("Controlar mouse e teclado", "Control mouse and keyboard", "Controlar ratón y teclado")};
        for (int i = 0; i < 2; i++) {
            texto::desenhar(f, Fonte::R14, itens[i], XL, Y0 + i * PASSO, corTexto());
            seletor::desenhar(XL, Y0 + i * PASSO, Fonte::R14, i == sel, corFundo());
        }
    };
    hal::tela().fillRect(0, 15, 240, 120, corFundo());
    texto::desenhar(f, Fonte::R18, L("Acessar um PC", "Access a PC", "Acceder a un PC"), X, Y_TITULO - 2, corTexto());
    texto::desenhar(f, Fonte::R12, L("O que você quer fazer?", "What do you want to do?", "¿Qué quieres hacer?"), X, 45, corValor());
    texto::desenhar(f, Fonte::R12, L("Enter escolhe · Esc volta", "Enter chooses · Esc goes back", "Enter elige · Esc vuelve"), X, 118, corValor());
    desenharItens();
    for (;;) {
        sistema::tick();
        if (sistema::bloqueioPendente()) return -3;
        barra::atualizar();
        teclado::Evento ev;
        while (teclado::proximo(ev)) {
            if (ev.tipo == teclado::Tipo::Atalho) {
                if (ev.c == 'l') return -3;
                if (ev.c == 'h') return -2;
                if (ev.c == 'q') return -1;
                continue;
            }
            if (ev.tipo != teclado::Tipo::Tecla) continue;
            if (ev.ehEsc() || ev.tecla == Tecla::Del) return -1;
            const Tecla t = seta(ev);
            if (t == Tecla::Enter) return sel;
            if (t == Tecla::Cima || t == Tecla::Baixo || t == Tecla::Tab) {
                sel = t == Tecla::Cima ? 0 : t == Tecla::Baixo ? 1 : !sel;
                desenharItens();
            }
        }
    }
}

// Pergunta o que fazer, pede o acesso ao PC `id`, espera ele aceitar e abre a tela da sessão.
Sub conectarPc(const char* id, const Fundo& f) {
    const int modo = perguntarModo();
    if (modo < 0) return modo == -3 ? Sub::Bloquear : modo == -2 ? Sub::Minimizar : Sub::Voltar;
    if (!m5remote::pedir(id, modo == 1)) {
        popup::mostrar(popup::Categoria::Erro, L("Acessar um PC", "Access a PC", "Acceder a un PC"), motivoTexto(""));
        return Sub::Voltar;
    }
    hal::tela().fillRect(0, 40, 240, 95, corFundo());
    texto::desenhar(f, Fonte::R12, L("Esperando o PC aceitar… (Esc cancela)", "Waiting for the PC to accept… (Esc cancels)", "Esperando que el PC acepte… (Esc cancela)"), X, 70, corTexto());
    while (m5remote::estado() == Estado::Pedindo) {
        sistema::tick();
        barra::atualizar();
        teclado::Evento e2;
        while (teclado::proximo(e2))
            if (e2.tipo == teclado::Tipo::Tecla && (e2.ehEsc() || e2.tecla == Tecla::Del)) m5remote::encerrarSessao();
    }
    if (m5remote::estado() == Estado::Vendo) {
        if (m5remote::soEntrada()) return controlar();
        if (visualizar()) return Sub::Bloquear;
        popup::mostrar(popup::Categoria::Info, L("Acessar um PC", "Access a PC", "Acceder a un PC"),
                       L("Sessão encerrada.", "Session ended.", "Sesión terminada."));
        return Sub::Voltar;
    }
    const char* m = m5remote::resultadoPedido();
    if (m[0]) popup::mostrar(popup::Categoria::Erro, L("Acessar um PC", "Access a PC", "Acceder a un PC"), motivoTexto(m));
    return Sub::Voltar;
}

// Escolher o PC: a caixa para um ID novo e, embaixo, os PCs que já se conectaram.
Sub acessarPc() {
    if (m5remote::estado() != Estado::Pronto) {
        popup::mostrar(popup::Categoria::Erro, L("Acessar um PC", "Access a PC", "Acceder a un PC"),
                       L("Espere aparecer \"Pronto\" (conectado ao servidor).", "Wait for \"Ready\" (connected to the server).", "Espera a que aparezca \"Listo\" (conectado al servidor)."));
        return Sub::Voltar;
    }
    constexpr int XL = 24;                    // texto da caixa e da lista (o seletor fica antes)
    constexpr int Y_CAIXA = 42, H_CAIXA = 24;
    constexpr int Y_LISTA = 72, PASSO = 15, VISIVEIS = 3;
    const Fundo f = Fundo::cor(corFundo());

    m5remote::Recente rec[m5remote::MAX_RECENTES];
    int n = m5remote::recentes(rec, m5remote::MAX_RECENTES);
    int sel = 0;      // 0 = caixa; 1..n = PC recente
    int topo = 0;     // primeiro recente visível

    campo::Campo c;
    c.soNumeros = true;
    c.max = 9;
    c.formatar = formatarId;
    c.xFixo = XL;
    c.y = Y_CAIXA;
    c.largura = 130;
    c.altura = H_CAIXA;
    c.fonte = Fonte::R18;
    c.fundo = f;

    auto desenharLista = [&]() {
        hal::tela().fillRect(0, Y_LISTA - 2, 240, 135 - Y_LISTA + 2, corFundo());
        seletor::desenharEm(XL, Y_CAIXA + H_CAIXA / 2, sel == 0, corFundo());
        if (!n) {
            texto::desenhar(f, Fonte::R12, L("Os PCs que se conectarem aparecem aqui.", "PCs that connect show up here.", "Los PC que se conecten aparecen aquí."), X, Y_LISTA, corValor());
        }
        for (int k = 0; k < VISIVEIS && topo + k < n; k++) {
            const auto& r = rec[topo + k];
            const int y = Y_LISTA + k * PASSO;
            char idf[12], nome[40];
            formatarId(r.id, idf);
            cortar(Fonte::R12, r.nome[0] ? r.nome : "PC", nome, sizeof(nome), 120);
            texto::desenhar(f, Fonte::R12, nome, XL, y, corTexto());
            texto::desenhar(f, Fonte::R12, idf, 230, y, corValor(), Alinha::Direita);
            if (sel == topo + k + 1) seletor::desenhar(XL, y, Fonte::R12, true, corFundo());
        }
        texto::desenhar(f, Fonte::R12,
                        n ? L("Enter conecta · Del esquece · Esc volta", "Enter connects · Del forgets · Esc back", "Enter conecta · Del olvida · Esc vuelve")
                          : L("Enter conecta · Esc volta", "Enter connects · Esc goes back", "Enter conecta · Esc vuelve"),
                        X, 120, corValor());
    };
    auto desenharTela = [&]() {
        hal::tela().fillRect(0, 15, 240, 120, corFundo());
        barra::desenhar();
        texto::desenhar(f, Fonte::R18, L("Acessar um PC", "Access a PC", "Acceder a un PC"), X, Y_TITULO - 2, corTexto());
        texto::desenhar(f, Fonte::R12, L("ID novo", "New ID", "ID nuevo"), XL + c.largura + 8, Y_CAIXA + 5, corValor());
        c.ativo = sel == 0;
        campo::desenharCampo(c);
        desenharLista();
    };
    desenharTela();

    for (;;) {
        sistema::tick();
        if (sistema::bloqueioPendente()) return Sub::Bloquear;
        // Um PC pediu acesso (ou já entrou, pela rede local) enquanto isso: a tela do app cuida.
        if (m5remote::estado() == Estado::Pedido || m5remote::estado() == Estado::EmSessao) return Sub::Voltar;
        barra::atualizar();
        if (sel == 0) campo::piscar(c);
        teclado::Evento ev;
        while (teclado::proximo(ev)) {
            if (ev.tipo == teclado::Tipo::Atalho) {
                if (ev.c == 'l') return Sub::Bloquear;
                if (ev.c == 'h') return Sub::Minimizar;
                if (ev.c == 'q') return Sub::Voltar;
                continue;
            }
            if (ev.tipo != teclado::Tipo::Tecla) continue;
            if (ev.ehEsc()) return Sub::Voltar;
            const Tecla t = seta(ev);
            if ((t == Tecla::Cima || t == Tecla::Baixo || t == Tecla::Tab) && (n || sel)) {
                const int antes = sel;
                if (t == Tecla::Cima) sel = sel > 0 ? sel - 1 : 0;
                else if (t == Tecla::Baixo) sel = sel < n ? sel + 1 : n;
                else sel = (sel + 1) % (n + 1);
                if (sel == antes) continue;
                if (sel > 0 && sel - 1 < topo) topo = sel - 1;
                if (sel > 0 && sel - 1 >= topo + VISIVEIS) topo = sel - VISIVEIS;
                if (sel == 0) topo = 0;
                c.ativo = sel == 0;
                campo::desenharConteudo(c);
                desenharLista();
                continue;
            }
            if (ev.tecla == Tecla::Enter) {
                if (sel == 0 && c.tam != 9) continue;
                char id[10];
                strlcpy(id, sel == 0 ? c.buf : rec[sel - 1].id, sizeof(id));
                const Sub r = conectarPc(id, f);
                if (r != Sub::Voltar) return r;
                n = m5remote::recentes(rec, m5remote::MAX_RECENTES);  // pode ter entrado um PC novo
                if (sel > n) sel = n;
                if (topo > (n > VISIVEIS ? n - VISIVEIS : 0)) topo = 0;
                desenharTela();
                continue;
            }
            if (ev.tecla == Tecla::Del && sel > 0) {
                const auto& r = rec[sel - 1];
                char msg[96], idf[12];
                formatarId(r.id, idf);
                snprintf(msg, sizeof(msg), L("Tirar \"%s\" (%s) da lista?", "Remove \"%s\" (%s) from the list?", "¿Quitar \"%s\" (%s) de la lista?"),
                         r.nome[0] ? r.nome : "PC", idf);
                if (popup::mostrar(popup::Categoria::Decisao, L("Esquecer PC", "Forget PC", "Olvidar PC"), msg) == popup::Escolha::Sim) {
                    m5remote::esquecerPc(r.id);
                    n = m5remote::recentes(rec, m5remote::MAX_RECENTES);
                    if (sel > n) sel = n;
                    topo = 0;
                    if (sel > VISIVEIS) topo = sel - VISIVEIS;
                }
                desenharTela();
                continue;
            }
            if (ev.tecla == Tecla::Del && c.tam == 0) return Sub::Voltar;
            // Digitar com o foco na lista volta para a caixa.
            if (sel != 0 && ev.tecla == Tecla::Caractere && ev.c >= '0' && ev.c <= '9') {
                sel = 0;
                topo = 0;
                c.ativo = true;
                desenharLista();
            }
            if (sel == 0 && campo::editar(c, ev)) campo::desenharConteudo(c);
        }
    }
}

// --- Minimizar (seção 7) --------------------------------------------------------------------
// O app não tem o que guardar: o state.json só diz que ele está aberto (barra e Visão de
// tarefas). A sessão em si fica no serviço (core/m5remote).

void salvarMinimizado() {
    if (!config::idConta()[0]) return;
    char pasta[80], arq[96], resumo[64];
    snprintf(pasta, sizeof(pasta), "/usuarios/%s/tmp/remote", config::idConta());
    snprintf(arq, sizeof(arq), "%s/state.json", pasta);
    arquivos::criarPastas(pasta);
    File f = drives::de(arq).open(arq, FILE_WRITE);
    if (!f) { Serial.println("[remote] nao gravou o estado"); return; }
    f.print("{}");
    f.close();
    const Estado e = m5remote::estado();
    if (e == Estado::EmSessao) snprintf(resumo, sizeof(resumo), L("Acessado por %s", "Accessed by %s", "Accedido por %s"), nomeSessao());
    else if (e == Estado::Vendo) snprintf(resumo, sizeof(resumo), L("Controlando %s", "Controlling %s", "Controlando %s"), nomeSessao());
    else resumo[0] = 0;
    tarefas::registrar(config::idConta(), "remote", resumo);
}

void apagarMinimizado() {
    if (!config::idConta()[0]) return;
    char pasta[80];
    snprintf(pasta, sizeof(pasta), "/usuarios/%s/tmp/remote", config::idConta());
    if (drives::montado(pasta) && drives::existe(pasta)) arquivos::apagarRecursivo(pasta);
    tarefas::remover(config::idConta(), "remote");
}

}  // namespace

Saida executar() {
    apagarMinimizado();
    m5remote::ligar(true);
    barra::definirJanela(true);
    int foco = 0;  // 0 = a opção da tela, 1 = Minimizar, 2 = Fechar
    auto focar = [&](int n) {
        foco = n;
        barra::Foco b;
        b.item = n == 1 ? barra::Item::Minimizar : n == 2 ? barra::Item::Fechar : barra::Item::Nenhum;
        barra::definirFoco(b);
        seletor::desenhar(24, Y_ITEM, Fonte::R14, n == 0, corFundo());
    };
    enum class Fim { Nao, Fechar, Minimizar, Bloquear } fim = Fim::Nao;
    auto depois = [&](Sub r) {  // de volta de uma tela de dentro
        if (r == Sub::Bloquear) fim = Fim::Bloquear;
        else if (r == Sub::Minimizar) fim = Fim::Minimizar;
        else desenharTudo();
    };
    bool eraSessao = m5remote::estado() == Estado::EmSessao;
    if (m5remote::estado() == Estado::Vendo && m5remote::soEntrada()) depois(controlar());
    else desenharTudo();
    Estado antes = m5remote::estado();
    char errAntes[48] = "";
    while (fim == Fim::Nao) {
        sistema::tick();
        if (sistema::bloqueioPendente()) { fim = Fim::Bloquear; break; }
        barra::atualizar();
        const Estado agora = m5remote::estado();
        // Um PC começou a acessar o aparelho: o app sai da frente sozinho.
        if (agora == Estado::EmSessao && !eraSessao) { fim = Fim::Minimizar; break; }
        eraSessao = agora == Estado::EmSessao;
        if (agora == Estado::Pedido) { perguntar(); focar(0); antes = m5remote::estado(); continue; }
        if (agora != antes || strcmp(errAntes, m5remote::ultimoErro())) {
            antes = agora;
            strlcpy(errAntes, m5remote::ultimoErro(), sizeof(errAntes));
            desenharDinamico();
            focar(foco);
        }
        teclado::Evento ev;
        while (fim == Fim::Nao && teclado::proximo(ev)) {
            if (ev.tipo == teclado::Tipo::Atalho) {
                if (ev.c == 'l') fim = Fim::Bloquear;
                else if (ev.c == 'h') fim = Fim::Minimizar;
                else if (ev.c == 'q') fim = Fim::Fechar;
                continue;
            }
            if (ev.tipo != teclado::Tipo::Tecla) continue;
            const Tecla t = seta(ev);
            if (ev.ehEsc() || ev.tecla == Tecla::Del) {
                if (foco) focar(0);
                else fim = Fim::Fechar;
            } else if (t == Tecla::Tab) focar((foco + 1) % 3);
            else if (t == Tecla::Cima && !foco) focar(1);
            else if (t == Tecla::Baixo && foco) focar(0);
            else if (foco && (t == Tecla::Esquerda || t == Tecla::Direita || ev.c == ',' || ev.c == '/')) focar(foco == 1 ? 2 : 1);
            else if (t == Tecla::Enter) {
                if (foco == 1) fim = Fim::Minimizar;
                else if (foco == 2) fim = Fim::Fechar;
                else if (m5remote::estado() == Estado::EmSessao) m5remote::encerrarSessao();
                else depois(acessarPc());
            }
        }
    }
    barra::definirFoco({});
    barra::definirJanela(false);
    if (fim == Fim::Minimizar) salvarMinimizado();
    Serial.printf("[remote] app %s\n", fim == Fim::Minimizar ? "minimizado" : fim == Fim::Bloquear ? "fechado (bloquear)" : "fechado");
    // Sem sessão, sai do servidor e devolve a RAM do TLS. Com sessão, ela continua.
    m5remote::ligar(false);
    return fim == Fim::Bloquear ? Saida::Bloquear : Saida::Fechar;
}

}  // namespace app_remote
