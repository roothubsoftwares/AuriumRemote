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
                    popup::mostrar(popup::Categoria::Info, L("Acessar um PC", "Access a PC", "Acceder a un PC"),
                                   L("Em breve: ver e controlar um PC com o M5Remote a partir deste aparelho.",
                                     "Coming soon: see and control a PC running M5Remote from this device.",
                                     "Próximamente: ver y controlar un PC con M5Remote desde este dispositivo."));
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
