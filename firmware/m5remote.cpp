#include "m5remote.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <WiFiUDP.h>
#include "mbedtls/base64.h"
#include "rom/crc.h"
#include "../hal/hal.h"
#include "../hal/teclado.h"
#include "config.h"
#include "memoria.h"
#include "wifi.h"

namespace m5remote {

namespace {

// --- Servidor --------------------------------------------------------------------------
// Cloudflare Workers (servidor/ no repositório do Aurium Remote (roothubsoftwares/AuriumRemote)).
constexpr const char* SERVIDOR_PADRAO = "aurium-remote.roothubsoftwares.workers.dev";
// Outro servidor (teste com o "wrangler dev" no PC, ou o domínio próprio no futuro):
// "remote servidor <host[:porta]> [ws]" na serial, guardado na NVS ("ws" = sem TLS).
char g_host[64] = "";
uint16_t g_porta = 443;
bool g_semTls = false;

void carregarServidor() {
    if (g_host[0]) return;
    Preferences p;
    p.begin("remote", true);
    String h = p.isKey("srv") ? p.getString("srv") : String();
    g_porta = p.getUShort("porta", 443);
    g_semTls = p.getBool("ws", false);
    p.end();
    strlcpy(g_host, h.length() ? h.c_str() : SERVIDOR_PADRAO, sizeof(g_host));
    if (!h.length()) { g_porta = 443; g_semTls = false; }
}
constexpr const char* CAMINHO = "/ws";

// --- PCs recentes (NVS "remote", chave "pcs": "id\tnome\n", o mais novo primeiro) ---------
void lembrarPc(const char* id, const char* nome) {
    if (strlen(id) != 9) return;
    Preferences p;
    p.begin("remote", false);
    String antes = p.isKey("pcs") ? p.getString("pcs") : String();
    String novo = String(id) + "\t" + String(nome).substring(0, 32) + "\n";
    int n = 1, i = 0;
    while (i < (int)antes.length() && n < MAX_RECENTES) {
        int fim = antes.indexOf('\n', i);
        if (fim < 0) break;
        String linha = antes.substring(i, fim + 1);
        if (!linha.startsWith(String(id) + "\t")) { novo += linha; n++; }
        i = fim + 1;
    }
    p.putString("pcs", novo);
    p.end();
}

// --- Aviso na rede local ----------------------------------------------------------------
// Com o app aberto e conectado ao servidor, o aparelho manda a cada 2 s, por broadcast UDP na
// rede do Wi-Fi, o ID e o nome dele, para o PC da mesma rede oferecer a conexão. É só envio:
// o aparelho não abre porta nenhuma (6.1), e o acesso continua passando pelo servidor e pelo
// pop-up de Decisão.
constexpr uint16_t PORTA_AVISO = 41930;
constexpr uint32_t AVISO_MS = 2000;
WiFiUDP g_udp;
uint32_t g_avisoEm = 0;

// Raízes em que o aparelho confia para o servidor (a Cloudflare usa a Google Trust
// Services e a Let's Encrypt). Só estas: um servidor com outro certificado é recusado.
// Tiradas do certifi (pacote Python com as raízes da Mozilla), não digitadas à mão.
const char RAIZES[] PROGMEM =
    // GTS Root R1
    "-----BEGIN CERTIFICATE-----\n"
    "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\n"
    "bP6MvPJwNQzcmRk13NfIRmPVNnGuV/u3gm3c\n"
    "-----END CERTIFICATE-----\n"
    // GTS Root R4
    "-----BEGIN CERTIFICATE-----\n"
    "MIICCTCCAY6gAwIBAgINAgPlwGjvYxqccpBQUjAKBggqhkjOPQQDAzBHMQswCQYD\n"
    "VQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIG\n"
    "A1UEAxMLR1RTIFJvb3QgUjQwHhcNMTYwNjIyMDAwMDAwWhcNMzYwNjIyMDAwMDAw\n"
    "WjBHMQswCQYDVQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2Vz\n"
    "IExMQzEUMBIGA1UEAxMLR1RTIFJvb3QgUjQwdjAQBgcqhkjOPQIBBgUrgQQAIgNi\n"
    "AATzdHOnaItgrkO4NcWBMHtLSZ37wWHO5t5GvWvVYRg1rkDdc/eJkTBa6zzuhXyi\n"
    "QHY7qca4R9gq55KRanPpsXI5nymfopjTX15YhmUPoYRlBtHci8nHc8iMai/lxKvR\n"
    "HYqjQjBAMA4GA1UdDwEB/wQEAwIBhjAPBgNVHRMBAf8EBTADAQH/MB0GA1UdDgQW\n"
    "BBSATNbrdP9JNqPV2Py1PsVq8JQdjDAKBggqhkjOPQQDAwNpADBmAjEA6ED/g94D\n"
    "9J+uHXqnLrmvT/aDHQ4thQEd0dlq7A/Cr8deVl5c1RxYIigL9zC2L7F8AjEA8GE8\n"
    "p/SgguMh1YQdc4acLa/KNJvxn7kjNuK8YAOdgLOaVsjh4rsUecrNIdSUtUlD\n"
    "-----END CERTIFICATE-----\n"
    // ISRG Root X1
    "-----BEGIN CERTIFICATE-----\n"
    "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\n"
    "-----END CERTIFICATE-----\n"
    // ISRG Root X2
    "-----BEGIN CERTIFICATE-----\n"
    "MIICGzCCAaGgAwIBAgIQQdKd0XLq7qeAwSxs6S+HUjAKBggqhkjOPQQDAzBPMQsw\n"
    "CQYDVQQGEwJVUzEpMCcGA1UEChMgSW50ZXJuZXQgU2VjdXJpdHkgUmVzZWFyY2gg\n"
    "R3JvdXAxFTATBgNVBAMTDElTUkcgUm9vdCBYMjAeFw0yMDA5MDQwMDAwMDBaFw00\n"
    "MDA5MTcxNjAwMDBaME8xCzAJBgNVBAYTAlVTMSkwJwYDVQQKEyBJbnRlcm5ldCBT\n"
    "ZWN1cml0eSBSZXNlYXJjaCBHcm91cDEVMBMGA1UEAxMMSVNSRyBSb290IFgyMHYw\n"
    "EAYHKoZIzj0CAQYFK4EEACIDYgAEzZvVn4CDCuwJSvMWSj5cz3es3mcFDR0HttwW\n"
    "+1qLFNvicWDEukWVEYmO6gbf9yoWHKS5xcUy4APgHoIYOIvXRdgKam7mAHf7AlF9\n"
    "ItgKbppbd9/w+kHsOdx1ymgHDB/qo0IwQDAOBgNVHQ8BAf8EBAMCAQYwDwYDVR0T\n"
    "AQH/BAUwAwEB/zAdBgNVHQ4EFgQUfEKWrt5LSDv6kviejM9ti6lyN5UwCgYIKoZI\n"
    "zj0EAwMDaAAwZQIwe3lORlCEwkSHRhtFcP9Ymd70/aTSVaYgLXTWNLxBo1BfASdW\n"
    "tL4ndQavEi51mI38AjEAi/V3bNTIZargCyzuFJ0nN6T5U6VR5CmD1/iQMVtCnwr1\n"
    "/q4AaOeMSQ+2b1tbFfLn\n"
    "-----END CERTIFICATE-----\n";

constexpr int FAIXA = 8;
constexpr int MAX_FAIXAS = 32;
constexpr int FAIXAS_POR_TICK = 2;
constexpr uint32_t VOLTA_MIN_MS = 150;      // pela internet, ~6 voltas por segundo no máximo
constexpr uint32_t PING_MS = 25000;         // mantém a conexão viva atrás do roteador
constexpr uint32_t RECONECTAR_MS = 8000;
constexpr size_t MAX_RECEBIDA = 768;

// --- Estado ------------------------------------------------------------------------------
bool g_ligado = false;
Estado g_estado = Estado::Desligado;
char g_id[10] = "";
char g_segredo[33] = "";
char g_pedidoDe[10] = "", g_pedidoNome[33] = "";
char g_comId[10] = "", g_comNome[33] = "";
char g_erro[48] = "";
uint32_t g_proximaTentativa = 0;
uint32_t g_ultimoEnvio = 0;

WiFiClient* g_tls = nullptr;  // WiFiClientSecure, ou WiFiClient no teste sem TLS

// Recepção de quadros WebSocket (o servidor não mascara).
uint8_t g_cab[14];
int g_cabTam = 0, g_cabPreciso = 2;
uint8_t g_opcode = 0;
uint64_t g_falta = 0;
uint8_t g_rec[MAX_RECEBIDA];
size_t g_recTam = 0;
bool g_recGrande = false;   // passou do buffer: descarta até o fim
uint8_t g_recOpcode = 0;    // opcode da mensagem (para continuações)
bool g_fin = false;         // FIN do quadro atual

// Vendo um PC: o JPEG recebido.
constexpr size_t QUADRO_MAX = 32 * 1024;
uint8_t* g_jpg = nullptr;
size_t g_jpgTam = 0;
bool g_jpgPronto = false;   // chegou inteiro e falta desenhar
bool g_jpgDestino = false;  // a mensagem binária atual vai para o g_jpg
char g_resultado[16] = "";

// Captura da tela.
uint16_t* g_buf = nullptr;
uint32_t g_crc[MAX_FAIXAS];
bool g_crcValido[MAX_FAIXAS];
int g_proxima = 0;
uint32_t g_inicioVolta = 0;
bool g_mensagemAberta = false;  // já mandou o primeiro fragmento desta volta
bool g_mandarInfo = false;

// --- ID ----------------------------------------------------------------------------------
void carregarId() {
    if (g_id[0]) return;
    Preferences p;
    p.begin("remote", false);
    if (p.isKey("id") && p.isKey("seg")) {
        p.getString("id", g_id, sizeof(g_id));
        p.getString("seg", g_segredo, sizeof(g_segredo));
    }
    if (strlen(g_id) != 9 || strlen(g_segredo) != 32) {
        // 9 dígitos, sem começar por 0 (fica mais fácil de ler e ditar).
        snprintf(g_id, sizeof(g_id), "%09lu", (unsigned long)(100000000UL + esp_random() % 900000000UL));
        for (int i = 0; i < 16; i++) snprintf(g_segredo + i * 2, 3, "%02x", (unsigned)(esp_random() & 0xFF));
        p.putString("id", g_id);
        p.putString("seg", g_segredo);
        Serial.printf("[remote] novo ID: %s\n", g_id);
    }
    p.end();
}

void novoId() {  // o servidor disse que o ID é de outro aparelho
    Preferences p;
    p.begin("remote", false);
    p.clear();
    p.end();
    g_id[0] = 0;
    carregarId();
}

// --- WebSocket: envio --------------------------------------------------------------------
bool escreverTudo(const uint8_t* p, size_t n) {
    const uint32_t t0 = millis();
    while (n) {
        int k = g_tls->write(p, n);
        if (k <= 0) {
            if (!g_tls->connected() || millis() - t0 > 3000) return false;
            delay(1);
            continue;
        }
        p += k;
        n -= k;
    }
    return true;
}

// Um quadro (ou fragmento) mascarado. 'partes' são pedaços do payload, escritos em sequência.
struct Parte { const uint8_t* p; size_t n; };

bool mandarQuadro(uint8_t opcode, bool fin, const Parte* partes, int nPartes) {
    if (!g_tls) return false;
    size_t total = 0;
    for (int i = 0; i < nPartes; i++) total += partes[i].n;
    uint8_t cab[14];
    int c = 0;
    cab[c++] = (fin ? 0x80 : 0) | opcode;
    if (total < 126) cab[c++] = 0x80 | total;
    else if (total < 65536) { cab[c++] = 0x80 | 126; cab[c++] = total >> 8; cab[c++] = total & 0xFF; }
    else {
        cab[c++] = 0x80 | 127;
        for (int i = 7; i >= 0; i--) cab[c++] = (uint64_t)total >> (8 * i) & 0xFF;
    }
    uint32_t m = esp_random();
    uint8_t mascara[4] = {(uint8_t)m, (uint8_t)(m >> 8), (uint8_t)(m >> 16), (uint8_t)(m >> 24)};
    memcpy(cab + c, mascara, 4);
    c += 4;
    if (!escreverTudo(cab, c)) return false;
    uint8_t tmp[256];
    size_t pos = 0;
    for (int i = 0; i < nPartes; i++) {
        const uint8_t* p = partes[i].p;
        size_t n = partes[i].n;
        while (n) {
            size_t k = n < sizeof(tmp) ? n : sizeof(tmp);
            for (size_t j = 0; j < k; j++) tmp[j] = p[j] ^ mascara[(pos + j) & 3];
            if (!escreverTudo(tmp, k)) return false;
            p += k; n -= k; pos += k;
        }
    }
    g_ultimoEnvio = millis();
    return true;
}

bool mandarTexto(const char* s) {
    Parte p{(const uint8_t*)s, strlen(s)};
    return mandarQuadro(0x1, true, &p, 1);
}

bool mandarJson(JsonDocument& d) {
    char buf[200];
    serializeJson(d, buf, sizeof(buf));
    return mandarTexto(buf);
}

// --- Conexão -----------------------------------------------------------------------------
void soltarCaptura() {
    if (g_buf) { free(g_buf); g_buf = nullptr; }
    g_mensagemAberta = false;
    if (g_jpg) { free(g_jpg); g_jpg = nullptr; }
    g_jpgPronto = g_jpgDestino = false;
}

void fecharConexao(const char* motivo) {
    teclado::soltarRemotas();
    soltarCaptura();
    if (g_tls) {
        g_tls->stop();
        delete g_tls;
        g_tls = nullptr;
        Serial.printf("[remote] desconectado (%s)\n", motivo);
        memoria::imprimir("remote fim");
    }
    g_comId[0] = g_pedidoDe[0] = 0;
}

void falhar(const char* motivo) {
    strlcpy(g_erro, motivo, sizeof(g_erro));
    fecharConexao(motivo);
    g_estado = Estado::Erro;
    g_proximaTentativa = millis() + RECONECTAR_MS;
}

bool conectar() {
    carregarId();
    g_estado = Estado::Conectando;
    memoria::imprimir("remote antes");
    carregarServidor();
    if (g_semTls) {
        g_tls = new WiFiClient();
    } else {
        WiFiClientSecure* s = new WiFiClientSecure();
        if (s) s->setCACert(RAIZES);
        g_tls = s;
    }
    if (!g_tls) { falhar("sem RAM"); return false; }
    g_tls->setTimeout(6);
    Serial.printf("[remote] conectando em %s:%u%s...\n", g_host, g_porta, g_semTls ? " (SEM TLS: teste)" : "");
    if (!g_tls->connect(g_host, g_porta)) { falhar("servidor inacessivel"); return false; }

    uint8_t chave[16];
    for (int i = 0; i < 16; i++) chave[i] = esp_random();
    unsigned char chave64[32];
    size_t n = 0;
    mbedtls_base64_encode(chave64, sizeof(chave64), &n, chave, 16);
    chave64[n] = 0;
    char req[300];
    int k = snprintf(req, sizeof(req),
                     "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nUser-Agent: Aurium/%s\r\n\r\n",
                     CAMINHO, g_host, chave64, AURIUM_VERSAO);
    if (!escreverTudo((const uint8_t*)req, k)) { falhar("falha no envio"); return false; }

    // Resposta: "HTTP/1.1 101 ..." até a linha em branco.
    char linha[128];
    size_t ln = 0;
    bool primeira = true, ok = false;
    const uint32_t t0 = millis();
    for (;;) {
        if (millis() - t0 > 6000) { falhar("servidor nao respondeu"); return false; }
        if (!g_tls->available()) { delay(2); continue; }
        int c = g_tls->read();
        if (c < 0) continue;
        if (c == '\n') {
            linha[ln] = 0;
            if (ln && linha[ln - 1] == '\r') linha[--ln] = 0;
            if (primeira) { ok = strstr(linha, " 101") != nullptr; primeira = false; }
            else if (ln == 0) break;
            ln = 0;
        } else if (ln < sizeof(linha) - 1) linha[ln++] = (char)c;
    }
    if (!ok) { falhar("servidor recusou"); return false; }

    g_cabTam = 0; g_cabPreciso = 2; g_falta = 0; g_recTam = 0; g_recGrande = false;
    JsonDocument d;
    d["t"] = "ola";
    d["id"] = g_id;
    d["segredo"] = g_segredo;
    d["tipo"] = "m5";
    d["nome"] = config::aparelho().nome;
    if (!mandarJson(d)) { falhar("falha no envio"); return false; }
    memoria::imprimir("remote tls");
    return true;
}

// --- Sessão: captura da tela -------------------------------------------------------------
void iniciarSessao() {
    if (!g_buf) g_buf = (uint16_t*)malloc(240 * FAIXA * 2);
    if (!g_buf) {
        Serial.println("[remote] sem RAM para a faixa; encerrando a sessao");
        mandarTexto("{\"t\":\"fim\"}");
        return;
    }
    for (int i = 0; i < MAX_FAIXAS; i++) g_crcValido[i] = false;
    g_proxima = 0;
    g_inicioVolta = 0;
    g_mensagemAberta = false;
    g_mandarInfo = true;
    g_estado = Estado::EmSessao;
    Serial.printf("[remote] sessao com %s (%s)\n", g_comId, g_comNome);
    memoria::imprimir("remote sessao");
}

// Tamanho do RLE de n pixels (3 bytes por sequência de até 255 iguais).
size_t tamanhoRle(const uint16_t* px, size_t n) {
    size_t t = 0;
    for (size_t i = 0; i < n;) {
        size_t j = i + 1;
        while (j < n && j - i < 255 && px[j] == px[i]) j++;
        t += 3;
        i = j;
    }
    return t;
}

// Manda uma faixa como fragmento da mensagem desta volta. O RLE é montado em pedaços,
// num buffer pequeno, porque o fragmento precisa do tamanho antes dos dados.
bool mandarFaixa(int y, int h, const uint16_t* px, size_t n) {
    const size_t cru = n * 2;
    const size_t rle = tamanhoRle(px, n);
    const bool usarRle = rle < cru;
    const size_t dados = usarRle ? rle : cru;
    const uint8_t opcode = g_mensagemAberta ? 0x0 : 0x2;
    uint8_t cab[10];
    int c = 0;
    if (g_mandarInfo) {
        auto& t = hal::tela();
        const uint16_t w = t.width(), hh = t.height();
        cab[c++] = 'I';
        memcpy(cab + c, &w, 2); c += 2;
        memcpy(cab + c, &hh, 2); c += 2;
    }
    cab[c++] = 'S';
    cab[c++] = (uint8_t)y;
    cab[c++] = (uint8_t)h;
    cab[c++] = usarRle ? 1 : 0;
    const uint16_t nn = (uint16_t)dados;
    memcpy(cab + c, &nn, 2); c += 2;
    if (!usarRle) {
        Parte p[2] = {{cab, (size_t)c}, {(const uint8_t*)px, cru}};
        if (!mandarQuadro(opcode, false, p, 2)) return false;
    } else {
        // O RLE vai num buffer à parte, menor que a faixa crua (rle < cru).
        uint8_t* out = (uint8_t*)malloc(dados);
        if (!out) return false;
        size_t o = 0;
        for (size_t i = 0; i < n;) {
            size_t j = i + 1;
            while (j < n && j - i < 255 && px[j] == px[i]) j++;
            out[o++] = (uint8_t)(j - i);
            memcpy(out + o, &px[i], 2);  // já em big-endian (swap565)
            o += 2;
            i = j;
        }
        Parte p[2] = {{cab, (size_t)c}, {out, o}};
        const bool ok = mandarQuadro(opcode, false, p, 2);
        free(out);
        if (!ok) return false;
    }
    g_mandarInfo = false;
    g_mensagemAberta = true;
    return true;
}

void transmitir() {
    auto& t = hal::tela();
    const int W = t.width(), H = t.height();
    const int nFaixas = (H + FAIXA - 1) / FAIXA;
    if (g_proxima == 0) {
        if (millis() - g_inicioVolta < VOLTA_MIN_MS) return;
        g_inicioVolta = millis();
    }
    for (int k = 0; k < FAIXAS_POR_TICK && g_proxima < nFaixas && g_proxima < MAX_FAIXAS; k++) {
        const int i = g_proxima++;
        const int y = i * FAIXA;
        const int h = (H - y) < FAIXA ? (H - y) : FAIXA;
        const size_t n = (size_t)W * h;
        t.readRect(0, y, W, h, g_buf);  // swap565 = RGB565 big-endian
        const uint32_t crc = crc32_le(0, (const uint8_t*)g_buf, n * 2);
        if (g_crcValido[i] && g_crc[i] == crc) continue;
        if (!mandarFaixa(y, h, g_buf, n)) { falhar("falha no envio"); return; }
        g_crc[i] = crc;
        g_crcValido[i] = true;
    }
    if (g_proxima >= nFaixas) {
        g_proxima = 0;
        if (g_mensagemAberta) {
            const uint8_t fim = 'F';
            Parte p{&fim, 1};
            if (!mandarQuadro(0x0, true, &p, 1)) { falhar("falha no envio"); return; }
            g_mensagemAberta = false;
        }
    }
}

// --- Recepção ----------------------------------------------------------------------------
void tratarTexto(const char* s) {
    JsonDocument d;
    if (deserializeJson(d, s)) return;
    const char* t = d["t"] | "";
    if (!strcmp(t, "registrado")) {
        g_estado = Estado::Pronto;
        g_erro[0] = 0;
        Serial.printf("[remote] pronto: ID %s\n", g_id);
    } else if (!strcmp(t, "pedido")) {
        strlcpy(g_pedidoDe, d["de"] | "", sizeof(g_pedidoDe));
        strlcpy(g_pedidoNome, d["nome"] | "", sizeof(g_pedidoNome));
        g_estado = Estado::Pedido;
        Serial.printf("[remote] pedido de acesso de %s (%s)\n", g_pedidoDe, g_pedidoNome);
    } else if (!strcmp(t, "sessao")) {
        strlcpy(g_comId, d["com"] | "", sizeof(g_comId));
        strlcpy(g_comNome, d["nome"] | "", sizeof(g_comNome));
        g_pedidoDe[0] = 0;
        // PC que se conectou (nos dois sentidos) entra na lista de recentes do app.
        if (!strcmp(d["tipo"] | "", "pc")) lembrarPc(g_comId, g_comNome);
        if (!strcmp(d["papel"] | "", "controla")) {
            // Este aparelho vai ver o PC.
            if (g_estado != Estado::Pedindo) { mandarTexto("{\"t\":\"fim\"}"); return; }
            g_jpg = (uint8_t*)malloc(QUADRO_MAX);
            if (!g_jpg) {
                Serial.println("[remote] sem RAM para o quadro; encerrando");
                strlcpy(g_resultado, "sem_ram", sizeof(g_resultado));
                g_estado = Estado::Pronto;
                mandarTexto("{\"t\":\"fim\"}");
                return;
            }
            g_jpgTam = 0;
            g_jpgPronto = false;
            g_resultado[0] = 0;
            g_estado = Estado::Vendo;
            Serial.printf("[remote] vendo o PC %s (%s)\n", g_comId, g_comNome);
            memoria::imprimir("remote vendo");
            return;
        }
        iniciarSessao();
    } else if (!strcmp(t, "fim")) {
        Serial.printf("[remote] sessao encerrada (%s)\n", (const char*)(d["motivo"] | ""));
        teclado::soltarRemotas();
        if (g_estado == Estado::Pedindo) strlcpy(g_resultado, "recusado", sizeof(g_resultado));
        soltarCaptura();
        g_comId[0] = 0;
        g_estado = Estado::Pronto;
    } else if (!strcmp(t, "recusado")) {
        Serial.println("[remote] o PC recusou o acesso");
        strlcpy(g_resultado, "recusado", sizeof(g_resultado));
        if (g_estado == Estado::Pedindo) g_estado = Estado::Pronto;
    } else if (!strcmp(t, "erro")) {
        const char* m = d["motivo"] | "";
        Serial.printf("[remote] erro do servidor: %s\n", m);
        if (g_estado == Estado::Pedindo) { strlcpy(g_resultado, m, sizeof(g_resultado)); g_estado = Estado::Pronto; }
        if (!strcmp(m, "id_em_uso")) { novoId(); falhar("ID trocado"); g_proximaTentativa = millis() + 500; }
    }
}

void tratarBinario(const uint8_t* p, size_t n) {
    if (g_estado != Estado::EmSessao) return;
    for (size_t i = 0; i < n;) {
        if (p[i] == 'K' && i + 4 <= n) { teclado::remota(p[i + 1], p[i + 2], p[i + 3] != 0); i += 4; }
        else if (p[i] == 'R') { teclado::soltarRemotas(); i++; }
        else break;
    }
}

void fimDaMensagem() {
    if (g_jpgDestino) {
        // 'J' + JPEG inteiro: fica para o app desenhar. Grande demais: descarta e pede outro.
        g_jpgDestino = false;
        if (!g_recGrande && g_jpgTam > 1 && g_jpg[0] == 'J') g_jpgPronto = true;
        else { const uint8_t a = 'A'; Parte p{&a, 1}; mandarQuadro(0x2, true, &p, 1); }
        g_recTam = 0;
        g_recGrande = false;
        return;
    }
    if (!g_recGrande) {
        if (g_recOpcode == 0x1) {
            g_rec[g_recTam < MAX_RECEBIDA ? g_recTam : MAX_RECEBIDA - 1] = 0;
            if (strcmp((const char*)g_rec, "pong")) tratarTexto((const char*)g_rec);
        } else if (g_recOpcode == 0x2) {
            tratarBinario(g_rec, g_recTam);
        }
    }
    g_recTam = 0;
    g_recGrande = false;
}

void receber() {
    uint8_t buf[128];
    while (g_tls && g_tls->available()) {
        int n = g_tls->read(buf, sizeof(buf));
        if (n <= 0) break;
        for (int i = 0; i < n; i++) {
            const uint8_t b = buf[i];
            if (g_falta == 0 && g_cabTam < g_cabPreciso) {
                g_cab[g_cabTam++] = b;
                if (g_cabTam == 2) {
                    const uint8_t len = g_cab[1] & 0x7F;
                    g_cabPreciso = 2 + (len == 126 ? 2 : len == 127 ? 8 : 0) + ((g_cab[1] & 0x80) ? 4 : 0);
                }
                if (g_cabTam < g_cabPreciso) continue;
                // Cabeçalho completo.
                g_opcode = g_cab[0] & 0x0F;
                uint64_t len = g_cab[1] & 0x7F;
                if (len == 126) len = (g_cab[2] << 8) | g_cab[3];
                else if (len == 127) { len = 0; for (int j = 0; j < 8; j++) len = (len << 8) | g_cab[2 + j]; }
                g_falta = len;
                g_cabTam = 0;
                g_cabPreciso = 2;
                if (g_opcode == 0x1 || g_opcode == 0x2) {
                    g_recOpcode = g_opcode; g_recTam = 0; g_recGrande = false;
                    // Quadro do PC: direto para o buffer do JPEG (se o anterior já foi desenhado).
                    g_jpgDestino = g_opcode == 0x2 && g_estado == Estado::Vendo && g_jpg && !g_jpgPronto;
                    if (g_jpgDestino) g_jpgTam = 0;
                }
                if (g_opcode == 0x8) { falhar("servidor fechou"); return; }
                if (len == 0) {
                    if (g_opcode == 0x9) { Parte p{nullptr, 0}; mandarQuadro(0xA, true, &p, 0); }
                    if ((g_cab[0] & 0x80) && g_opcode != 0x9 && g_opcode != 0xA) fimDaMensagem();
                }
                g_fin = (g_cab[0] & 0x80) != 0;  // para quando o payload acabar
                continue;
            }
            // Payload.
            if (g_opcode <= 0x2) {
                if (g_jpgDestino && g_recOpcode == 0x2) {
                    if (g_jpgTam < QUADRO_MAX) g_jpg[g_jpgTam++] = b;
                    else g_recGrande = true;
                } else if (g_recTam < MAX_RECEBIDA - 1) g_rec[g_recTam++] = b;
                else g_recGrande = true;
            }
            if (--g_falta == 0) {
                if (g_opcode == 0x9) { Parte p{nullptr, 0}; mandarQuadro(0xA, true, &p, 0); }
                else if (g_opcode <= 0x2 && g_fin) fimDaMensagem();
            }
        }
    }
}

}  // namespace

// ==========================================================================================

void ligar(bool sim) {
    if (sim == g_ligado) return;
    g_ligado = sim;
    Serial.printf("[remote] %s\n", sim ? "ligado" : "desligado");
    if (sim) { g_proximaTentativa = 0; carregarId(); }
}

bool ligado() { return g_ligado; }
Estado estado() { return g_estado; }

const char* id() { carregarId(); return g_id; }

void idFormatado(char* out) {
    carregarId();
    snprintf(out, 12, "%.3s %.3s %.3s", g_id, g_id + 3, g_id + 6);
}

const char* pedidoDe() { return g_pedidoDe; }
const char* pedidoNome() { return g_pedidoNome; }
const char* sessaoCom() { return g_comId; }
const char* sessaoNome() { return g_comNome; }
const char* ultimoErro() { return g_erro; }

void responder(bool aceitar) {
    if (g_estado != Estado::Pedido || !g_tls) return;
    JsonDocument d;
    d["t"] = "resposta";
    d["de"] = g_pedidoDe;
    d["aceito"] = aceitar;
    Serial.printf("[remote] pedido de %s %s\n", g_pedidoDe, aceitar ? "ACEITO" : "recusado");
    g_estado = Estado::Pronto;  // se aceito, o servidor manda "sessao"
    g_pedidoDe[0] = 0;
    if (!mandarJson(d)) falhar("falha no envio");
}

void encerrarSessao() {
    if (g_estado == Estado::Pedindo) {  // desistiu de esperar o PC
        g_estado = Estado::Pronto;
        mandarTexto("{\"t\":\"fim\"}");
        return;
    }
    if (g_estado != Estado::EmSessao && g_estado != Estado::Vendo) return;
    mandarTexto("{\"t\":\"fim\"}");
}

bool pedir(const char* id9) {
    if (g_estado != Estado::Pronto || !g_tls || strlen(id9) != 9) return false;
    JsonDocument d;
    d["t"] = "pedir";
    d["para"] = id9;
    g_resultado[0] = 0;
    strlcpy(g_comId, id9, sizeof(g_comId));
    g_comNome[0] = 0;
    if (!mandarJson(d)) { falhar("falha no envio"); return false; }
    g_estado = Estado::Pedindo;
    Serial.printf("[remote] pedindo acesso a %s\n", id9);
    return true;
}

const char* resultadoPedido() { return g_resultado; }

bool quadro(const uint8_t*& jpg, size_t& n) {
    if (g_estado != Estado::Vendo || !g_jpgPronto) return false;
    jpg = g_jpg + 1;
    n = g_jpgTam - 1;
    return true;
}

void quadroDesenhado() {
    if (!g_jpgPronto) return;
    g_jpgPronto = false;
    const uint8_t a = 'A';
    Parte p{&a, 1};
    if (!mandarQuadro(0x2, true, &p, 1)) falhar("falha no envio");
}

void mandarEntrada(const uint8_t* dados, size_t n) {
    if (g_estado != Estado::Vendo || !n) return;
    Parte p{dados, n};
    if (!mandarQuadro(0x2, true, &p, 1)) falhar("falha no envio");
}

static void avisarNaRede() {
    if (g_estado != Estado::Pronto || millis() - g_avisoEm < AVISO_MS) return;
    g_avisoEm = millis();
    const IPAddress ip = WiFi.localIP(), mask = WiFi.subnetMask();
    IPAddress bc;
    for (int i = 0; i < 4; i++) bc[i] = ip[i] | (uint8_t)~mask[i];
    JsonDocument d;
    d["aurium_remote"] = 1;
    d["id"] = g_id;
    d["nome"] = config::aparelho().nome;
    char buf[96];
    const size_t n = serializeJson(d, buf, sizeof(buf));
    if (g_udp.beginPacket(bc, PORTA_AVISO)) {
        g_udp.write((const uint8_t*)buf, n);
        g_udp.endPacket();
    }
}

int recentes(Recente* out, int max) {
    Preferences p;
    p.begin("remote", true);
    String s = p.isKey("pcs") ? p.getString("pcs") : String();
    p.end();
    int n = 0, i = 0;
    while (n < max && i < (int)s.length()) {
        int tab = s.indexOf('\t', i), fim = s.indexOf('\n', i);
        if (tab < 0 || fim < 0 || tab > fim) break;
        strlcpy(out[n].id, s.substring(i, tab).c_str(), sizeof(out[n].id));
        strlcpy(out[n].nome, s.substring(tab + 1, fim).c_str(), sizeof(out[n].nome));
        if (strlen(out[n].id) == 9) n++;
        i = fim + 1;
    }
    return n;
}

void esquecerPc(const char* id) {
    Recente r[MAX_RECENTES];
    const int n = recentes(r, MAX_RECENTES);
    String novo;
    for (int i = 0; i < n; i++)
        if (strcmp(r[i].id, id)) novo += String(r[i].id) + "\t" + r[i].nome + "\n";
    Preferences p;
    p.begin("remote", false);
    p.putString("pcs", novo);
    p.end();
}

void atualizar() {
    const bool querConectado = g_ligado || g_estado == Estado::EmSessao || g_estado == Estado::Vendo;
    if (!querConectado) {
        if (g_tls) fecharConexao("app fechado");
        g_estado = Estado::Desligado;
        return;
    }
    if (wifi::estado() != wifi::Estado::Conectado) {
        if (g_tls) fecharConexao("sem Wi-Fi");
        g_estado = Estado::SemWifi;
        return;
    }
    if (!g_tls) {
        if (g_estado == Estado::Erro && (int32_t)(millis() - g_proximaTentativa) < 0) return;
        conectar();
        return;
    }
    if (!g_tls->connected()) { falhar("conexao caiu"); return; }
    receber();
    if (!g_tls) return;
    if (g_estado == Estado::EmSessao && g_buf) transmitir();
    if (!g_tls) return;
    if (!g_mensagemAberta && millis() - g_ultimoEnvio > PING_MS) mandarTexto("ping");
    if (g_ligado) avisarNaRede();
}

void definirServidor(const char* hostPorta, bool semTls) {
    Preferences p;
    p.begin("remote", false);
    if (!hostPorta || !*hostPorta || !strcmp(hostPorta, "padrao")) {
        p.remove("srv"); p.remove("porta"); p.remove("ws");
    } else {
        char h[64];
        strlcpy(h, hostPorta, sizeof(h));
        uint16_t porta = semTls ? 80 : 443;
        if (char* c = strchr(h, ':')) { *c = 0; porta = (uint16_t)atoi(c + 1); }
        p.putString("srv", h);
        p.putUShort("porta", porta);
        p.putBool("ws", semTls);
    }
    p.end();
    g_host[0] = 0;
    if (g_tls) fecharConexao("servidor trocado");
    g_estado = g_ligado ? Estado::Erro : Estado::Desligado;
    g_proximaTentativa = 0;
}

void imprimirEstado() {
    static const char* const NOMES[] = {"desligado", "sem wi-fi", "conectando", "pronto", "pedido pendente",
                                        "em sessao", "pedindo acesso", "vendo um PC", "erro"};
    char f[12];
    idFormatado(f);
    carregarServidor();
    Serial.printf("remote: %s, ID %s, servidor %s:%u%s", NOMES[(int)g_estado], f, g_host, g_porta, g_semTls ? " sem TLS" : "");
    if (g_estado == Estado::Pedido) Serial.printf(", pedido de %s (%s)", g_pedidoDe, g_pedidoNome);
    if (g_estado == Estado::EmSessao) Serial.printf(", com %s (%s)", g_comId, g_comNome);
    if (g_erro[0]) Serial.printf(", ultimo erro: %s", g_erro);
    Serial.println();
}

}  // namespace m5remote
