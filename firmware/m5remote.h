#pragma once
// M5Remote: espelho da tela e controle pela Wi-Fi (ferramenta de desenvolvimento, estilo TeamViewer).
//
// ATENÇÃO: sem senha nem criptografia. Qualquer um na mesma rede vê a tela. Existe só para
// acelerar o desenvolvimento; tem de sair (ou ganhar autenticação) antes de uma versão pública.
// Liga com -DAURIUM_M5REMOTE=1 no platformio.ini e pelo comando "m5remote on|off" na serial.
//
// Como funciona (sem framebuffer, seção 6): a tela devolve os pixels pela SPI. A cada volta
// do loop o serviço lê 2 faixas de 8 linhas (3,8 KB, o mesmo buffer de sempre), compara o
// CRC com o da última leitura e manda pela rede só as faixas que mudaram.
//
// Rede:
//   - UDP 5150 (broadcast, a cada 2 s): "AURIUM 5151 <nome do equipamento>"
//   - TCP 5151 (um cliente por vez). Aparelho -> PC:
//       "AUR1" w(u16 LE) h(u16 LE) nome(24 bytes)   ao conectar
//       'S' y(u8) h(u8) pixels(w*h*2, RGB565 big-endian)   uma faixa
//       'F'                                         fim de uma volta pela tela
//     PC -> aparelho (controle remoto): 'K' x y estado  aperta (1) ou solta (0) a tecla na
//       posição da matriz (x = coluna 0 a 13, y = linha 0 a 3); 'R' solta todas.

namespace m5remote {

void ligar(bool sim);
bool ligado();
bool clienteConectado();

// Chamado pelo sistema::tick(), no mesmo laço que desenha (a SPI não é dividida entre tarefas).
void atualizar();

void imprimirEstado();

}  // namespace m5remote
