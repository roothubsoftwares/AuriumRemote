#include "remote_controle.h"

#include <Arduino.h>
#include <M5GFX.h>
#include <math.h>
#include "../core/config.h"
#include "../core/idioma.h"
#include "../core/m5remote.h"
#include "../core/sistema.h"
#include "../hal/hal.h"
#include "barra.h"
#include "popup.h"
#include "seletor.h"
#include "texto.h"

namespace remote_controle {

using teclado::Tecla;
using teclado::Tipo;
using texto::Fonte;

namespace {

const char* L(const char* pt, const char* en, const char* es) {
    switch (idioma::atual()) {
        case idioma::Lingua::Pt: return pt;
        case idioma::Lingua::Es: return es;
        default: return en;
    }
}

// Teclas do Windows (VK_*).
constexpr uint8_t VK_BACK = 0x08, VK_TAB = 0x09, VK_RETURN = 0x0D, VK_ESCAPE = 0x1B, VK_LEFT = 0x25, VK_UP = 0x26,
                  VK_RIGHT = 0x27, VK_DOWN = 0x28;

// --- Cores -------------------------------------------------------------------------------

struct Cores {
    uint16_t fundo, texto, apagado;
    uint16_t normal;    // o desenho: a cor de destaque da conta
    uint16_t apertado;  // a mesma cor, com mais claridade
};

float luminancia(uint16_t c) {
    auto lin = [](float v) { return v <= 0.04045f ? v / 12.92f : powf((v + 0.055f) / 1.055f, 2.4f); };
    return 0.2126f * lin(((c >> 11) & 0x1F) / 31.0f) + 0.7152f * lin(((c >> 5) & 0x3F) / 63.0f) +
           0.0722f * lin((c & 0x1F) / 31.0f);
}

float contraste(uint16_t a, uint16_t b) {
    const float la = luminancia(a) + 0.05f, lb = luminancia(b) + 0.05f;
    return la > lb ? la / lb : lb / la;
}

// Muda a claridade (HSL) mantendo o matiz e a saturação: f > 0 anda essa parte do caminho até
// o branco; f < 0, até o preto.
uint16_t claridade(uint16_t c, float f) {
    float r = ((c >> 11) & 0x1F) / 31.0f, g = ((c >> 5) & 0x3F) / 63.0f, b = (c & 0x1F) / 31.0f;
    const float mx = fmaxf(r, fmaxf(g, b)), mn = fminf(r, fminf(g, b));
    const float l = (mx + mn) / 2;
    const float croma = mx - mn;
    const float s = croma < 0.03f ? 0 : croma / (1 - fabsf(2 * l - 1));
    const float l2 = f >= 0 ? l + (1 - l) * f : l * (1 + f);
    const float croma2 = s * (1 - fabsf(2 * l2 - 1));
    const float k = croma < 0.03f ? 0 : croma2 / croma;  // a distância de cada canal ao meio
    auto canal = [&](float v, int max) {
        const float n = l2 + (v - l) * k;
        return (uint16_t)lroundf((n < 0 ? 0 : n > 1 ? 1 : n) * max);
    };
    return (canal(r, 31) << 11) | (canal(g, 63) << 5) | canal(b, 31);
}

// Nos desenhos, #008EB5 apertado vira #0FCBFF: o mesmo matiz e 27% do caminho até o branco.
constexpr float SUBIDA = 0.27f;

Cores cores() {
    Cores c;
    const bool escuro = config::conta().temaEscuro;
    c.fundo = escuro ? 0x3186 : 0xE73C;
    c.texto = escuro ? 0xE73C : 0x3186;
    c.apagado = escuro ? 0xA514 : 0x83EF;
    c.normal = config::conta().corBarra;
    // Cor que some no fundo (o branco no tema claro): #505050; no escuro, #808080.
    if (contraste(c.normal, c.fundo) < 1.3f) c.normal = escuro ? 0x8410 : 0x528A;
    c.apertado = claridade(c.normal, SUBIDA);
    // Uma cor já clara não tem para onde subir: escurece a mesma parte.
    if (contraste(c.apertado, c.normal) < 1.2f || contraste(c.apertado, c.fundo) < 1.2f)
        c.apertado = claridade(c.normal, -SUBIDA * 1.5f);
    return c;
}

// --- Desenhos ----------------------------------------------------------------------------
// img/keyboard.svg e img/mouse.svg (24x24) a 3,17 px por unidade, com as medidas ajustadas
// para pixels inteiros. Montados num buffer do tamanho do desenho (~7 KB, só na hora).

constexpr int TEC_X = 85, TEC_Y = 50, TEC_W = 70, TEC_H = 51;
constexpr int MOU_X = 98, MOU_Y = 44, MOU_W = 44, MOU_H = 63;
constexpr int BARRA_ESPACO = 8;  // índice da barra; 0 a 7 = teclinhas

struct Quadro {
    bool teclado = true;
    int8_t tecla = -1;                              // teclinha acesa
    bool esquerdo = false, direito = false, meio = false;
    int8_t setaX = 0, setaY = 0, rolagem = 0;       // direção: -1, 0, 1
    bool operator==(const Quadro& o) const {
        return teclado == o.teclado && tecla == o.tecla && esquerdo == o.esquerdo && direito == o.direito &&
               meio == o.meio && setaX == o.setaX && setaY == o.setaY && rolagem == o.rolagem;
    }
};

// Desenha numa área pequena fora da tela e manda de uma vez (sem RAM, direto na tela).
template <typename F>
void montar(int x, int y, int w, int h, uint16_t fundo, F f) {
    LGFX_Sprite s(&hal::tela());
    s.setColorDepth(16);
    if (s.createSprite(w, h)) {
        s.fillScreen(fundo);
        f(static_cast<LovyanGFX&>(s), 0, 0);
        s.pushSprite(x, y);
        s.deleteSprite();
    } else {
        hal::tela().fillRect(x, y, w, h, fundo);
        f(static_cast<LovyanGFX&>(hal::tela()), x, y);
    }
}

void pintarTecla(LovyanGFX& t, int x, int y, int i, uint16_t cor) {
    if (i == BARRA_ESPACO) { t.fillRect(x + 22, y + 34, 26, 7, cor); return; }
    static const uint8_t COL[4] = {13, 25, 38, 50};
    t.fillRect(x + COL[i % 4], y + (i < 4 ? 12 : 23), 7, 7, cor);
}

void desenharTeclado(const Cores& c, int acesa) {
    montar(TEC_X, TEC_Y, TEC_W, TEC_H, c.fundo, [&](LovyanGFX& t, int x, int y) {
        t.fillSmoothRoundRect(x, y, TEC_W, TEC_H, 7, c.normal);
        t.fillRect(x + 7, y + 7, TEC_W - 14, TEC_H - 14, c.fundo);
        for (int i = 0; i <= BARRA_ESPACO; i++) pintarTecla(t, x, y, i, i == acesa ? c.apertado : c.normal);
    });
}

void desenharMouse(const Cores& c, const Quadro& q) {
    montar(MOU_X, MOU_Y, MOU_W, MOU_H, c.fundo, [&](LovyanGFX& t, int x, int y) {
        t.fillSmoothRoundRect(x, y, MOU_W, MOU_H, 22, c.normal);
        // O miolo em três recortes: botão esquerdo, botão direito e o corpo.
        auto miolo = [&](int rx, int ry, int rw, int rh, uint16_t cor) {
            t.setClipRect(x + rx, y + ry, rw, rh);
            t.fillSmoothRoundRect(x + 7, y + 7, 30, 49, 15, cor);
            t.clearClipRect();
        };
        miolo(7, 7, 12, 15, q.esquerdo ? c.apertado : c.fundo);
        miolo(25, 7, 12, 15, q.direito ? c.apertado : c.fundo);
        miolo(7, 29, 30, 27, c.fundo);
        t.fillRect(x + 19, y + 6, 6, 17, q.meio ? c.apertado : c.normal);
    });
}

// Setas em volta do mouse (direção do ponteiro) e ao lado da rodinha (rolagem).
void desenharSetas(const Cores& c, const Quadro& q) {
    auto& t = hal::tela();
    t.startWrite();
    t.fillTriangle(114, 33, 126, 33, 120, 23, q.setaY < 0 ? c.apertado : c.fundo);
    t.fillTriangle(114, 117, 126, 117, 120, 127, q.setaY > 0 ? c.apertado : c.fundo);
    t.fillTriangle(84, 67, 84, 79, 74, 73, q.setaX < 0 ? c.apertado : c.fundo);
    t.fillTriangle(158, 67, 158, 79, 168, 73, q.setaX > 0 ? c.apertado : c.fundo);
    t.fillRect(148, 53, 13, 11, c.fundo);
    if (q.rolagem > 0) t.fillTriangle(148, 63, 160, 63, 154, 53, c.apertado);
    if (q.rolagem < 0) t.fillTriangle(148, 53, 160, 53, 154, 63, c.apertado);
    t.endWrite();
}

// --- Estado da conexão -------------------------------------------------------------------

texto::Caixa g_rotulo;

void desenharConexao(const Cores& c, m5remote::Conexao e) {
    using m5remote::Conexao;
    uint16_t cor = c.apagado;
    const char* s = L("Medindo…", "Checking…", "Midiendo…");
    switch (e) {
        case Conexao::Estavel: cor = 0x366C; s = L("Conexão estável", "Stable connection", "Conexión estable"); break;      // #33CC66
        case Conexao::Instavel: cor = 0xFD40; s = L("Conexão instável", "Unstable", "Conexión inestable"); break;          // #FFAA00
        case Conexao::Ruim: cor = 0xF9E7; s = L("Conexão ruim", "Poor connection", "Conexión mala"); break;               // #FF3B3B
        case Conexao::SemResposta: cor = 0xF9E7; s = L("Sem resposta", "No response", "Sin respuesta"); break;
        default: break;
    }
    hal::tela().fillRect(3, 123, 7, 7, c.fundo);
    hal::tela().fillSmoothCircle(6, 126, 2, cor);
    g_rotulo = texto::trocar(Fundo::cor(c.fundo), g_rotulo, Fonte::R12, s, 12, 118, c.texto);
}

void desenharQuadro(const Cores& c, const Quadro& q) {
    if (q.teclado) desenharTeclado(c, q.tecla);
    else { desenharMouse(c, q); desenharSetas(c, q); }
}

const char* textoAjuda() {
    return L("Opt (toque): troca entre teclado e mouse.\n"
             "Teclado: as teclas digitam no PC. Trave o Fn (um toque) para usar as setas e o Esc.\n"
             "Mouse: ; . , / movem o ponteiro (duas juntas = diagonal). A ou Enter = botão esquerdo, D = botão direito, E = botão da rodinha; segurar a tecla segura o botão. W e S rolam. Espaço = duplo clique. G prende o botão esquerdo, para arrastar.\n"
             "Opt + H minimiza sem desconectar. Opt + Q encerra.",
             "Opt (tap): switches between keyboard and mouse.\n"
             "Keyboard: keys type on the PC. Lock Fn (one tap) to use the arrows and Esc.\n"
             "Mouse: ; . , / move the pointer (two together = diagonal). A or Enter = left button, D = right button, E = wheel button; holding the key holds the button. W and S scroll. Space = double click. G locks the left button, for dragging.\n"
             "Opt + H minimizes and stays connected. Opt + Q ends.",
             "Opt (toque): cambia entre teclado y ratón.\n"
             "Teclado: las teclas escriben en el PC. Fija el Fn (un toque) para usar las flechas y Esc.\n"
             "Ratón: ; . , / mueven el puntero (dos juntas = diagonal). A o Enter = botón izquierdo, D = botón derecho, E = botón de la rueda; mantener la tecla mantiene el botón. W y S desplazan. Espacio = doble clic. G fija el botón izquierdo, para arrastrar.\n"
             "Opt + H minimiza sin desconectar. Opt + Q termina.");
}

// --- Mouse -------------------------------------------------------------------------------

// Posições na matriz do teclado (coluna, linha).
struct Pos { uint8_t x, y; };
constexpr Pos K_CIMA{11, 2}, K_BAIXO{11, 3}, K_ESQ{10, 3}, K_DIR{12, 3};
constexpr Pos K_ENTER{13, 2}, K_A{2, 2}, K_D{4, 2}, K_E{3, 1}, K_W{2, 1}, K_S{3, 2}, K_OPT{1, 3}, K_ESPACO{13, 3};
bool aperta(Pos p) { return teclado::apertada(p.x, p.y); }

// Um eixo do ponteiro: começa devagar e acelera enquanto a tecla está segurada. Cada eixo
// acelera sozinho, então quem aperta a segunda tecla depois anda mais num sentido.
struct Eixo {
    int8_t dir = 0;
    float tempo = 0, resto = 0, recente = 0;  // recente: o que andou há pouco (para a seta)
    void andar(int8_t d, float dt) {
        if (d != dir) { tempo = 0; if (d) resto = d * 2; }  // um toque anda 2 px
        dir = d;
        recente *= expf(-dt / 0.12f);
        if (!d) return;
        tempo += dt;
        float a = (tempo - 0.2f) / 1.0f;
        a = a < 0 ? 0 : a > 1 ? 1 : a;
        const float passo = d * (120 + 1300 * a * sqrtf(a)) * dt;  // 120 a 1420 px/s
        resto += passo;
        recente += passo;
    }
    int tirar() { const int n = (int)resto; resto -= n; return n; }
};

// Ninguém move o ponteiro numa linha perfeita: só é diagonal quando o eixo menor passa de
// 20% do movimento. Senão, vale só o eixo maior.
void direcao(float dx, float dy, int8_t& sx, int8_t& sy) {
    const float ax = fabsf(dx), ay = fabsf(dy), total = ax + ay;
    sx = sy = 0;
    if (total < 0.5f) return;
    if (ax / total > 0.20f) sx = dx < 0 ? -1 : 1;
    if (ay / total > 0.20f) sy = dy < 0 ? -1 : 1;
}

// Botão do PC que acompanha a tecla: apertou, aperta; soltou, solta.
struct Botao {
    uint8_t id;
    explicit Botao(uint8_t n) : id(n) {}
    bool preso = false;
    uint32_t acesoAte = 0;  // um toque rápido ainda aparece por um instante
    void seguir(bool sim, uint32_t agora) {
        if (sim != preso) { preso = sim; mandarBotao(id, sim ? 1 : 0); }
        if (sim) acesoAte = agora + 130;
    }
    bool aceso(uint32_t agora) const { return preso || (int32_t)(acesoAte - agora) > 0; }
};

}  // namespace

// --- Entradas ----------------------------------------------------------------------------

void mandarTecla(uint8_t vk, bool ctrl, bool alt) {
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

void mandarBotao(uint8_t botao, uint8_t acao) {
    const uint8_t m[3] = {'B', botao, acao};
    m5remote::mandarEntrada(m, 3);
}

void mandarRolagem(int8_t n) {
    const uint8_t m[2] = {'W', (uint8_t)n};
    m5remote::mandarEntrada(m, 2);
}

void digitar(const teclado::Evento& ev) {
    if (ev.tipo == Tipo::MenuOpcoes) { mandarTecla(VK_RETURN); return; }
    if (ev.tipo != Tipo::Tecla) return;
    switch (ev.tecla) {
        case Tecla::Cima: mandarTecla(VK_UP); return;
        case Tecla::Baixo: mandarTecla(VK_DOWN); return;
        case Tecla::Esquerda: mandarTecla(VK_LEFT); return;
        case Tecla::Direita: mandarTecla(VK_RIGHT); return;
        case Tecla::Enter: mandarTecla(VK_RETURN); return;
        case Tecla::Espaco: mandarTexto(' '); return;
        case Tecla::Del: mandarTecla(VK_BACK); return;
        case Tecla::Tab: mandarTecla(VK_TAB, ev.ctrl, ev.alt); return;
        case Tecla::Esc: mandarTecla(VK_ESCAPE); return;
        case Tecla::Caractere: break;
        default: return;
    }
    if (ev.ctrl || ev.alt) {
        char c = ev.c;
        if (c >= 'a' && c <= 'z') c -= 32;
        mandarTecla((uint8_t)c, ev.ctrl, ev.alt);
    } else {
        mandarTexto(ev.c);
    }
}

// --- Tela --------------------------------------------------------------------------------

Fim executar() {
    const Cores c = cores();
    Quadro q, antes;
    m5remote::Conexao con = m5remote::conexao();
    texto::Caixa dica;
    uint32_t dicaAte = millis() + 5000;

    auto desenharTudo = [&]() {
        hal::tela().fillRect(0, 15, 240, 120, c.fundo);
        barra::desenhar();
        g_rotulo = {};
        desenharConexao(c, con);
        desenharQuadro(c, q);
        antes = q;
        dica = {};
        if ((int32_t)(dicaAte - millis()) > 0)
            dica = texto::desenhar(Fundo::cor(c.fundo), Fonte::R12, L("Opt + I: ajuda", "Opt + I: help", "Opt + I: ayuda"),
                                   236, 118, c.apagado, texto::Alinha::Direita);
    };
    desenharTudo();

    Eixo ex, ey;
    Botao esq{1}, dir{2}, meio{3};
    bool travado = false;          // G: botão esquerdo preso
    int8_t rolando = 0;
    uint32_t rolarEm = 0, rolagemAte = 0, mandouEm = 0;
    uint8_t vistas[56] = {};       // teclas apertadas na volta anterior
    int fisica = -1;               // a tecla que acendeu o desenho
    int ultimaAcesa = 0;
    uint32_t teclaAte = 0, ultima = micros();
    Fim fim = Fim::Acabou;

    auto soltarTudo = [&]() {
        const uint32_t agora = millis();
        travado = false;
        esq.seguir(false, agora);
        dir.seguir(false, agora);
        meio.seguir(false, agora);
        ex = {};
        ey = {};
        rolando = 0;
    };

    while (m5remote::estado() == m5remote::Estado::Vendo) {
        sistema::tick();
        barra::atualizar();
        if (sistema::bloqueioPendente()) { fim = Fim::Bloquear; m5remote::encerrarSessao(); break; }
        const uint32_t agora = millis(), us = micros();
        const float dt = fminf((us - ultima) / 1e6f, 0.1f);
        ultima = us;
        const bool comOpt = aperta(K_OPT);  // Opt + tecla é atalho do sistema

        // Teclado: qualquer tecla acende uma teclinha qualquer; o espaço acende a barra.
        for (int k = 0; k < 56; k++) {
            const Pos p{(uint8_t)(k % 14), (uint8_t)(k / 14)};
            const bool sim = aperta(p);
            if (sim && !vistas[k] && q.teclado && !comOpt) {
                fisica = k;
                teclaAte = agora + 130;
                if (p.x == K_ESPACO.x && p.y == K_ESPACO.y) q.tecla = BARRA_ESPACO;
                else {
                    int n = random(BARRA_ESPACO - 1);  // diferente da última que acendeu
                    if (n >= ultimaAcesa) n++;
                    q.tecla = ultimaAcesa = n;
                }
            }
            vistas[k] = sim;
        }
        if (fisica >= 0 && vistas[fisica]) teclaAte = teclaAte > agora + 40 ? teclaAte : agora + 40;
        if (q.tecla >= 0 && (int32_t)(agora - teclaAte) >= 0) { q.tecla = -1; fisica = -1; }

        teclado::Evento ev;
        while (teclado::proximo(ev)) {
            if (ev.tipo == Tipo::Atalho) {
                if (ev.c == 'q') m5remote::encerrarSessao();
                else if (ev.c == 'l') { fim = Fim::Bloquear; m5remote::encerrarSessao(); }
                else if (ev.c == 'h') { soltarTudo(); return Fim::Minimizar; }
                else if (ev.c == 'i') {
                    soltarTudo();
                    popup::mostrar(popup::Categoria::Info, L("Teclado e mouse", "Keyboard and mouse", "Teclado y ratón"), textoAjuda());
                    dicaAte = millis();
                    desenharTudo();
                }
                continue;
            }
            if (ev.tipo == Tipo::ToqueOpt) {
                soltarTudo();
                const bool tec = !q.teclado;
                q = Quadro{};
                q.teclado = tec;
                hal::tela().fillRect(70, 20, 100, 98, c.fundo);
                hal::tela().fillRect(112, 117, 16, 11, c.fundo);
                desenharQuadro(c, q);
                antes = q;
                continue;
            }
            if (q.teclado) { digitar(ev); continue; }
            // Mouse: os botões, a rodinha e o movimento são lidos segurados, embaixo.
            if (ev.tipo != Tipo::Tecla || ev.repeticao) continue;
            if (ev.tecla == Tecla::Espaco) { mandarBotao(1, 3); esq.acesoAte = agora + 200; }
            else if (ev.tecla == Tecla::Del) mandarTecla(VK_BACK);
            else if (ev.tecla == Tecla::Tab) mandarTecla(VK_TAB, ev.ctrl, ev.alt);
            else if (ev.ehEsc()) mandarTecla(VK_ESCAPE);
            else if (ev.tecla == Tecla::Caractere && (ev.c | 0x20) == 'g') travado = !travado;
        }

        if (!q.teclado) {
            esq.seguir(travado || (!comOpt && (aperta(K_ENTER) || aperta(K_A))), agora);
            dir.seguir(!comOpt && aperta(K_D), agora);
            meio.seguir(!comOpt && aperta(K_E), agora);

            ex.andar(comOpt ? 0 : (int8_t)aperta(K_DIR) - (int8_t)aperta(K_ESQ), dt);
            ey.andar(comOpt ? 0 : (int8_t)aperta(K_BAIXO) - (int8_t)aperta(K_CIMA), dt);
            if (agora - mandouEm >= 25) {  // até 40 mensagens por segundo
                const int dx = ex.tirar(), dy = ey.tirar();
                if (dx || dy) { mandarMouse(dx, dy); mandouEm = agora; }
            }
            direcao(ex.recente, ey.recente, q.setaX, q.setaY);

            const int8_t r = comOpt ? 0 : (int8_t)aperta(K_W) - (int8_t)aperta(K_S);
            if (r && (r != rolando || (int32_t)(agora - rolarEm) >= 0)) {
                mandarRolagem(r);
                rolarEm = agora + (r != rolando ? 350 : 70);
                q.rolagem = r;
            }
            rolando = r;
            if (r) rolagemAte = agora + 150;
            else if ((int32_t)(agora - rolagemAte) >= 0) q.rolagem = 0;

            q.esquerdo = esq.aceso(agora);
            q.direito = dir.aceso(agora);
            q.meio = meio.aceso(agora) || q.rolagem;
        }

        if (!(q == antes)) {
            if (q.teclado) {  // só as teclas que mudaram
                if (antes.tecla >= 0) pintarTecla(hal::tela(), TEC_X, TEC_Y, antes.tecla, c.normal);
                if (q.tecla >= 0) pintarTecla(hal::tela(), TEC_X, TEC_Y, q.tecla, c.apertado);
            } else {
                if (q.esquerdo != antes.esquerdo || q.direito != antes.direito || q.meio != antes.meio) desenharMouse(c, q);
                desenharSetas(c, q);
            }
            antes = q;
        }
        const m5remote::Conexao nova = m5remote::conexao();
        if (nova != con) { con = nova; desenharConexao(c, con); }
        if (dica.w && (int32_t)(agora - dicaAte) >= 0) {
            hal::tela().fillRect(dica.x, dica.y, dica.w, dica.h, c.fundo);
            dica = {};
        }
    }
    return fim;
}

}  // namespace remote_controle
