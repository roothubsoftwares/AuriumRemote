#include "m5remote.h"

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include "rom/crc.h"
#include "../hal/hal.h"
#include "../hal/teclado.h"
#include "config.h"
#include "memoria.h"
#include "wifi.h"

#ifndef AURIUM_M5REMOTE
#define AURIUM_M5REMOTE 0
#endif

namespace m5remote {

namespace {

constexpr uint16_t PORTA_UDP = 5150;
constexpr uint16_t PORTA_TCP = 5151;
constexpr int FAIXA = 8;
constexpr int MAX_FAIXAS = 32;          // 240 / 8 = 30 no pior caso (tela em pé)
constexpr int FAIXAS_POR_TICK = 2;      // ~7 ms por volta do loop
constexpr uint32_t ANUNCIO_MS = 2000;
constexpr uint32_t VOLTA_MIN_MS = 80;   // no máximo ~12 voltas pela tela por segundo

bool g_ligado = AURIUM_M5REMOTE;
bool g_servidorAberto = false;
WiFiServer g_servidor(PORTA_TCP);
WiFiClient g_cliente;
WiFiUDP g_udp;
uint32_t g_ultimoAnuncio = 0;

uint16_t* g_buf = nullptr;
uint32_t g_crc[MAX_FAIXAS];
bool g_crcValido[MAX_FAIXAS];
int g_proxima = 0;
bool g_mudouNaVolta = false;
uint32_t g_inicioVolta = 0;
uint32_t g_quadros = 0;

uint8_t g_cmd[4];
int g_cmdTam = 0;

void soltarCliente() {
    teclado::soltarRemotas();
    g_cmdTam = 0;
    if (g_cliente) g_cliente.stop();
    if (g_buf) { free(g_buf); g_buf = nullptr; }
    Serial.println("[m5remote] cliente desconectou");
    memoria::imprimir("m5remote fim");
}

void fecharServidor() {
    if (g_cliente) soltarCliente();
    if (g_servidorAberto) { g_servidor.end(); g_udp.stop(); }
    g_servidorAberto = false;
}

bool enviar(const void* dados, size_t n) {
    const uint8_t* p = (const uint8_t*)dados;
    size_t falta = n;
    const uint32_t t0 = millis();
    while (falta) {
        size_t k = g_cliente.write(p, falta);
        if (k == 0) {
            if (!g_cliente.connected() || millis() - t0 > 1500) return false;
            delay(1);
            continue;
        }
        p += k;
        falta -= k;
    }
    return true;
}

void aceitarCliente() {
    WiFiClient novo = g_servidor.available();
    if (!novo) return;
    if (g_cliente && g_cliente.connected()) {  // um por vez: o novo toma o lugar
        Serial.println("[m5remote] outro cliente chegou; trocando");
        g_cliente.stop();
    }
    if (!g_buf) g_buf = (uint16_t*)malloc(240 * FAIXA * 2);
    if (!g_buf) {
        Serial.println("[m5remote] sem RAM para a faixa; recusando");
        novo.stop();
        return;
    }
    g_cliente = novo;
    g_cliente.setNoDelay(true);
    auto& t = hal::tela();
    uint8_t ola[4 + 2 + 2 + 24] = {'A', 'U', 'R', '1'};
    const uint16_t w = t.width(), h = t.height();
    memcpy(ola + 4, &w, 2);
    memcpy(ola + 6, &h, 2);
    strlcpy((char*)ola + 8, config::aparelho().nome, 24);
    if (!enviar(ola, sizeof(ola))) { soltarCliente(); return; }
    for (int i = 0; i < MAX_FAIXAS; i++) g_crcValido[i] = false;  // manda a tela inteira
    g_proxima = 0;
    g_mudouNaVolta = true;
    g_inicioVolta = millis();
    Serial.printf("[m5remote] cliente conectado: %s\n", g_cliente.remoteIP().toString().c_str());
    memoria::imprimir("m5remote");
}

void anunciar() {
    const uint32_t agora = millis();
    if (agora - g_ultimoAnuncio < ANUNCIO_MS) return;
    g_ultimoAnuncio = agora;
    char msg[48];
    int n = snprintf(msg, sizeof(msg), "AURIUM %u %s", PORTA_TCP, config::aparelho().nome);
    // Broadcast da sub-rede (o 255.255.255.255 às vezes não passa do roteador).
    IPAddress ip = WiFi.localIP(), mascara = WiFi.subnetMask();
    IPAddress bc(ip[0] | ~mascara[0], ip[1] | ~mascara[1], ip[2] | ~mascara[2], ip[3] | ~mascara[3]);
    g_udp.beginPacket(bc, PORTA_UDP);
    g_udp.write((const uint8_t*)msg, n);
    g_udp.endPacket();
}

// PC -> aparelho: 'K' x y estado (1 = apertada, 0 = solta) e 'R' (soltar todas).
void receberTeclas() {
    while (g_cliente.available()) {
        const int c = g_cliente.read();
        if (c < 0) break;
        if (g_cmdTam == 0) {
            if (c == 'R') { teclado::soltarRemotas(); continue; }
            if (c != 'K') continue;  // desconhecido: ignora
        }
        g_cmd[g_cmdTam++] = (uint8_t)c;
        if (g_cmdTam == 4) {
            g_cmdTam = 0;
            teclado::remota(g_cmd[1], g_cmd[2], g_cmd[3] != 0);
        }
    }
}

// Lê e manda (se mudou) algumas faixas. No fim de uma volta pela tela manda 'F'.
void transmitir() {
    receberTeclas();

    auto& t = hal::tela();
    const int W = t.width(), H = t.height();
    const int nFaixas = (H + FAIXA - 1) / FAIXA;
    if (g_proxima == 0 && millis() - g_inicioVolta < VOLTA_MIN_MS) return;
    if (g_proxima == 0) g_inicioVolta = millis();

    for (int k = 0; k < FAIXAS_POR_TICK && g_proxima < nFaixas && g_proxima < MAX_FAIXAS; k++) {
        const int i = g_proxima++;
        const int y = i * FAIXA;
        const int h = (H - y) < FAIXA ? (H - y) : FAIXA;
        const size_t bytes = (size_t)W * h * 2;
        t.readRect(0, y, W, h, g_buf);  // vem em swap565 = RGB565 big-endian
        const uint32_t crc = crc32_le(0, (const uint8_t*)g_buf, bytes);
        if (g_crcValido[i] && g_crc[i] == crc) continue;
        g_crc[i] = crc;
        g_crcValido[i] = true;
        const uint8_t cab[3] = {'S', (uint8_t)y, (uint8_t)h};
        if (!enviar(cab, 3) || !enviar(g_buf, bytes)) { soltarCliente(); return; }
        g_mudouNaVolta = true;
    }
    if (g_proxima >= nFaixas) {
        g_proxima = 0;
        if (g_mudouNaVolta) {
            const uint8_t fim = 'F';
            if (!enviar(&fim, 1)) { soltarCliente(); return; }
            g_quadros++;
        }
        g_mudouNaVolta = false;
    }
}

}  // namespace

void ligar(bool sim) {
    g_ligado = sim;
    if (!sim) fecharServidor();
    Serial.printf("[m5remote] %s\n", sim ? "ligado" : "desligado");
}

bool ligado() { return g_ligado; }
bool clienteConectado() { return g_cliente && g_cliente.connected(); }

void atualizar() {
    if (!g_ligado) return;
    if (wifi::estado() != wifi::Estado::Conectado) {
        if (g_servidorAberto) fecharServidor();
        return;
    }
    if (!g_servidorAberto) {
        g_servidor.begin();
        g_udp.begin(PORTA_UDP);
        g_servidorAberto = true;
        Serial.printf("[m5remote] aguardando o PC em %s:%u (SEM SENHA: so para desenvolvimento)\n",
                      WiFi.localIP().toString().c_str(), PORTA_TCP);
    }
    anunciar();
    aceitarCliente();
    if (g_cliente) {
        if (!g_cliente.connected()) soltarCliente();
        else transmitir();
    }
}

void imprimirEstado() {
    Serial.printf("m5remote: %s", g_ligado ? "ligado" : "desligado");
    if (g_servidorAberto) Serial.printf(", %s:%u", WiFi.localIP().toString().c_str(), PORTA_TCP);
    else if (g_ligado) Serial.print(", esperando o Wi-Fi conectar");
    if (clienteConectado()) Serial.printf(", cliente %s, %u quadros", g_cliente.remoteIP().toString().c_str(), (unsigned)g_quadros);
    Serial.println();
}

}  // namespace m5remote
