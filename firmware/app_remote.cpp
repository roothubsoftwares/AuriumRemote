#include "app_remote.h"

#include <Arduino.h>
#include "../core/config.h"
#include "../core/idioma.h"
#include "../core/m5remote.h"
#include "../core/sistema.h"
#include "../core/wifi.h"
#include "../hal/hal.h"
#include "../hal/teclado.h"
#include "barra.h"
#include "campo.h"
#include "popup.h"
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
    if (!strcmp(m, "offline")) return L("Esse PC não está disponível. Abra o M5Remote nele.", "That PC is not available. Open M5Remote on it.", "Ese PC no está disponible. Abre M5Remote en él.");
    if (!strcmp(m, "ocupado")) return L("Esse PC já está numa sessão.", "That PC is already in a session.", "Ese PC ya está en una sesión.");
    if (!strcmp(m, "voce_mesmo")) return L("Esse é o ID deste aparelho.", "That is this device's ID.", "Ese es el ID de este dispositivo.");
    if (!strcmp(m, "sem_ram")) return L("Sem memória para mostrar a tela do PC.", "Not enough memory to show the PC screen.", "Sin memoria para mostrar la pantalla del PC.");
    return L("Não foi possível conectar a esse ID.", "Could not connect to that ID.", "No se pudo conectar a ese ID.");
}

// Entradas para o PC (core/m5remote.h). Teclas do Windows (VK_*).
constexpr uint8_t VK_BACK = 0x08, VK_TAB = 0x09, VK_RETURN = 0x0D, VK_ESCAPE = 0x1B, VK_LEFT = 0x25, VK_UP = 0x26,
                  VK_RIGHT = 0x27, VK_DOWN = 0x28;

void mandarTecla(uint8_t vk, bool ctrl = false, bool alt = false) {
    const uint8_t m[4] = {'V', vk, (uint8_t)ctrl, (uint8_t)alt};
    m5remote::mandarEntrada(m, 4);
}

void mandarTexto(char c) {
    const uint8_t m[2] = {'C', (uint8_t)c};
    m5remote::mandarEntrada(m, 2);
}

void mandarMouse(int dx, int dy) {
    const int16_t x = dx, y = dy;
    uint8_t m[5] = {'M'};
    memcpy(m + 1, &x, 2);
    memcpy(m + 3, &y, 2);
    m5remote::mandarEntrada(m, 5);
}

void mandarBotao(uint8_t botao, uint8_t acao) {  // botão 1 esquerdo, 2 direito; ação 0 solta, 1 aperta, 2 clique, 3 duplo
    const uint8_t m[3] = {'B', botao, acao};
    m5remote::mandarEntrada(m, 3);
}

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
    int zoom = 0;          // 0 = tela inteira; 1, 2, 3 = 2x, 4x, 8x em volta do ponteiro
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
            if (ev.tipo == teclado::Tipo::MenuOpcoes) {
                if (modoMouse) mandarBotao(2, 2);
                else mandarTecla(VK_RETURN);
                continue;
            }
            // Setas: no modo mouse também sem o Fn (; . , /).
            int dx = 0, dy = 0;
            uint8_t vk = 0;
            switch (ev.tecla) {
                case Tecla::Cima: dy = -1; vk = VK_UP; break;
                case Tecla::Baixo: dy = 1; vk = VK_DOWN; break;
                case Tecla::Esquerda: dx = -1; vk = VK_LEFT; break;
                case Tecla::Direita: dx = 1; vk = VK_RIGHT; break;
                case Tecla::Caractere:
                    if (modoMouse) {
                        if (ev.c == ';') dy = -1;
                        else if (ev.c == '.') dy = 1;
                        else if (ev.c == ',') dx = -1;
                        else if (ev.c == '/') dx = 1;
                    }
                    break;
                default: break;
            }
            if (dx || dy) {
                if (!modoMouse) { mandarTecla(vk); continue; }
                passos = ev.repeticao ? passos + 1 : 0;
                const int passo = passos < 2 ? 2 : passos < 12 ? 2 + passos : 14;
                mandarMouse(dx * passo, dy * passo);
                continue;
            }
            switch (ev.tecla) {
                case Tecla::Enter: if (modoMouse) mandarBotao(1, 2); else mandarTecla(VK_RETURN); continue;
                case Tecla::Espaco: if (modoMouse) mandarBotao(1, 3); else mandarTexto(' '); continue;
                case Tecla::Del: mandarTecla(VK_BACK); continue;
                case Tecla::Tab: mandarTecla(VK_TAB, ev.ctrl, ev.alt); continue;
                case Tecla::Esc: mandarTecla(VK_ESCAPE); continue;
                default: break;
            }
            if (ev.tecla != Tecla::Caractere) continue;
            if (modoMouse) {
                const char c = ev.c | 0x20;  // minúscula
                if (c == 'g') { segurando = !segurando; mandarBotao(1, segurando ? 1 : 0);
                    textoAviso = segurando ? L("Segurando", "Holding", "Manteniendo") : L("Mouse", "Mouse", "Ratón");
                    avisoAte = millis() + 1500; aviso(textoAviso); }
                else if (c == 'w' || c == 's') { const uint8_t m[2] = {'W', (uint8_t)(int8_t)(c == 'w' ? 1 : -1)}; m5remote::mandarEntrada(m, 2); }
                else if (ev.c == '=' || ev.c == '+' || ev.c == '-' || ev.c == '_') {
                    zoom += (ev.c == '-' || ev.c == '_') ? -1 : 1;
                    zoom = zoom < 0 ? 0 : zoom > 3 ? 3 : zoom;
                    const uint8_t m[2] = {'Z', (uint8_t)zoom};
                    m5remote::mandarEntrada(m, 2);
                    static const char* const NOMES[] = {"1x", "2x", "4x", "8x"};
                    textoAviso = NOMES[zoom];
                    avisoAte = millis() + 1200;
                    aviso(textoAviso);
                } else if (ev.ehEsc()) mandarTecla(VK_ESCAPE);
                continue;
            }
            if (ev.ctrl || ev.alt) {
                char c = ev.c;
                if (c >= 'a' && c <= 'z') c -= 32;
                mandarTecla((uint8_t)c, ev.ctrl, ev.alt);
            } else {
                mandarTexto(ev.c);
            }
        }
    }
    if (segurando) segurando = false;
    return bloquear;
}

// Pede o ID do PC, espera ele aceitar e mostra a tela. true = pediram para bloquear.
bool acessarPc() {
    if (m5remote::estado() != Estado::Pronto) {
        popup::mostrar(popup::Categoria::Erro, L("Acessar um PC", "Access a PC", "Acceder a un PC"),
                       L("Espere aparecer \"Pronto\" (conectado ao servidor).", "Wait for \"Ready\" (connected to the server).", "Espera a que aparezca \"Listo\" (conectado al servidor)."));
        return false;
    }
    const Fundo f = Fundo::cor(corFundo());
    hal::tela().fillRect(0, 15, 240, 120, corFundo());
    barra::desenhar();
    texto::desenhar(f, Fonte::R18, L("Acessar um PC", "Access a PC", "Acceder a un PC"), X, Y_TITULO, corTexto());
    texto::desenhar(f, Fonte::R12, L("ID do PC (no programa M5Remote)", "PC ID (in the M5Remote program)", "ID del PC (en el programa M5Remote)"), X, Y_ROTULO, corValor());
    texto::desenhar(f, Fonte::R12, L("Enter conecta · Esc volta", "Enter connects · Esc goes back", "Enter conecta · Esc vuelve"), X, 113, corValor());

    campo::Campo c;
    c.soNumeros = true;
    c.max = 9;
    c.formatar = formatarId;
    c.xFixo = X;
    c.y = 62;
    c.largura = 140;
    c.altura = 26;
    c.fonte = Fonte::R18;
    c.fundo = f;
    campo::desenharCampo(c);

    for (;;) {
        sistema::tick();
        if (sistema::bloqueioPendente()) return true;
        barra::atualizar();
        campo::piscar(c);
        teclado::Evento ev;
        while (teclado::proximo(ev)) {
            if (ev.tipo == teclado::Tipo::Atalho) {
                if (ev.c == 'l') return true;
                if (ev.c == 'q' || ev.c == 'h') return false;
                continue;
            }
            if (ev.tipo != teclado::Tipo::Tecla) continue;
            if (ev.ehEsc()) return false;
            if (ev.tecla == Tecla::Del && c.tam == 0) return false;
            if (ev.tecla == Tecla::Enter) {
                if (c.tam != 9) continue;
                if (!m5remote::pedir(c.buf)) {
                    popup::mostrar(popup::Categoria::Erro, L("Acessar um PC", "Access a PC", "Acceder a un PC"), motivoTexto(""));
                    return false;
                }
                // Espera o PC aceitar.
                hal::tela().fillRect(0, 100, 240, 35, corFundo());
                texto::desenhar(f, Fonte::R12, L("Esperando o PC aceitar… (Esc cancela)", "Waiting for the PC to accept… (Esc cancels)", "Esperando que el PC acepte… (Esc cancela)"), X, 100, corTexto());
                while (m5remote::estado() == Estado::Pedindo) {
                    sistema::tick();
                    barra::atualizar();
                    teclado::Evento e2;
                    while (teclado::proximo(e2))
                        if (e2.tipo == teclado::Tipo::Tecla && (e2.ehEsc() || e2.tecla == Tecla::Del)) m5remote::encerrarSessao();
                }
                if (m5remote::estado() == Estado::Vendo) {
                    const bool b = visualizar();
                    if (!b) popup::mostrar(popup::Categoria::Info, L("Acessar um PC", "Access a PC", "Acceder a un PC"),
                                           L("Sessão encerrada.", "Session ended.", "Sesión terminada."));
                    return b;
                }
                const char* m = m5remote::resultadoPedido();
                if (m[0]) popup::mostrar(popup::Categoria::Erro, L("Acessar um PC", "Access a PC", "Acceder a un PC"), motivoTexto(m));
                return false;
            }
            if (campo::editar(c, ev)) campo::desenharConteudo(c);
        }
    }
}

}  // namespace

Saida executar() {
    m5remote::ligar(true);
    desenharTudo();
    Estado antes = m5remote::estado();
    char errAntes[48] = "";
    Saida saida = Saida::Fechar;
    for (;;) {
        sistema::tick();
        if (sistema::bloqueioPendente()) { saida = Saida::Bloquear; break; }
        barra::atualizar();
        const Estado agora = m5remote::estado();
        if (agora == Estado::Pedido) { perguntar(); antes = m5remote::estado(); continue; }
        if (agora != antes || strcmp(errAntes, m5remote::ultimoErro())) {
            antes = agora;
            strlcpy(errAntes, m5remote::ultimoErro(), sizeof(errAntes));
            desenharDinamico();
        }
        teclado::Evento ev;
        bool sair = false;
        while (teclado::proximo(ev)) {
            if (ev.tipo == teclado::Tipo::Atalho) {
                if (ev.c == 'l') { saida = Saida::Bloquear; sair = true; break; }
                if (ev.c == 'h' || ev.c == 'q') { sair = true; break; }
                continue;
            }
            if (ev.tipo != teclado::Tipo::Tecla) continue;
            if (ev.ehEsc() || ev.tecla == Tecla::Del) { sair = true; break; }
            if (ev.tecla == Tecla::Enter) {
                if (m5remote::estado() == Estado::EmSessao) {
                    m5remote::encerrarSessao();
                } else {
                    if (acessarPc()) { saida = Saida::Bloquear; sair = true; break; }
                    desenharTudo();
                }
            }
        }
        if (sair) break;
    }
    // Sem sessão, sai do servidor e devolve a RAM do TLS. Com sessão, ela continua.
    m5remote::ligar(false);
    return saida;
}

}  // namespace app_remote
