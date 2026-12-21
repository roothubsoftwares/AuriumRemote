#pragma once
// Aurium Remote: o Cardputer como teclado e mouse de um PC (2026-12-21), sem ver a tela
// dele. Um desenho no meio da tela mostra o que está sendo apertado, e embaixo fica a
// qualidade da conexão. Também guarda o envio das entradas, usado pela tela cheia do PC
// (app_remote.cpp).

#include <stdint.h>
#include "../hal/teclado.h"

namespace remote_controle {

// Entradas para o PC (formato em core/m5remote.h).
void mandarTecla(uint8_t vk, bool ctrl = false, bool alt = false);
void mandarTexto(char c);
void mandarMouse(int dx, int dy);
void mandarBotao(uint8_t botao, uint8_t acao);  // 1 esquerdo, 2 direito, 3 rodinha; 0 solta, 1 aperta, 2 clique, 3 duplo
void mandarRolagem(int8_t n);                   // 1 sobe, -1 desce
void digitar(const teclado::Evento& ev);        // um evento do teclado vira a tecla do PC

enum class Fim {
    Acabou,     // a sessão terminou (daqui, do PC ou da rede)
    Minimizar,  // Opt + H: a sessão continua
    Bloquear,   // Opt + L ou tempo sem uso (a sessão foi encerrada)
};

// Roda enquanto a sessão de teclado e mouse estiver aberta (Estado::Vendo).
Fim executar();

}  // namespace remote_controle
