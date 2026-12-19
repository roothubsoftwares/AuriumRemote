#pragma once
// Aurium Remote: acesso a este aparelho pela internet, estilo AnyDesk (2026-12-19).
//
// Cada instalação tem um ID de 9 dígitos (e um segredo que prende o ID ao aparelho), na
// NVS. Com o app Aurium Remote aberto, o aparelho se conecta ao servidor intermediário
// (Cloudflare Workers, wss://, só a raiz de confiança gravada aqui) e fica esperando. Um
// PC com o M5Remote digita o ID, a pessoa aceita no pop-up, e o PC passa a ver a tela e
// apertar as teclas. Sem o "Aceitar", ninguém entra.
//
// Tela: lida pela SPI (sem framebuffer, seção 6), 2 faixas de 8 linhas por volta do loop;
// só as faixas que mudaram vão, cada uma crua ou em RLE (o que for menor). Uma volta pela
// tela inteira vira UMA mensagem WebSocket, mandada em fragmentos (uma faixa por vez), para
// gastar pouca RAM e poucas mensagens no servidor:
//   'S' y(u8) h(u8) modo(u8: 0 cru, 1 RLE) n(u16 LE) dados[n]   ... repetido ...   'F'
//   cru: w*h pixels RGB565 big-endian; RLE: (repetições u8, pixel u16 big-endian)...
// No começo da sessão vai antes 'I' w(u16 LE) h(u16 LE). Do PC chegam 'K' x y estado
// (tecla da matriz apertada/solta) e 'R' (soltar todas).
//
// RAM: ~45 KB do TLS enquanto conectado ao servidor, mais 3,8 KB da faixa na sessão. Fica
// conectado só com o app aberto ou durante uma sessão.

#include <stdint.h>

namespace m5remote {

enum class Estado : uint8_t {
    Desligado,
    SemWifi,       // quer conectar, mas o Wi-Fi não está conectado
    Conectando,
    Pronto,        // registrado no servidor, esperando pedidos
    Pedido,        // alguém pediu para acessar: falta aceitar ou recusar
    EmSessao,
    Erro,          // falhou; tenta de novo sozinho
};

// O app (ou o shell) quer o aparelho disponível. Desligar fecha a conexão, a não ser
// que haja uma sessão (aí desliga quando a sessão acabar).
void ligar(bool sim);
bool ligado();

Estado estado();
const char* id();          // "482913057"
void idFormatado(char* out12);  // "482 913 057"

// Pedido pendente (Estado::Pedido): quem quer acessar.
const char* pedidoDe();    // ID
const char* pedidoNome();  // nome do equipamento de quem pediu
void responder(bool aceitar);

const char* sessaoCom();   // ID do outro lado durante a sessão
const char* sessaoNome();
void encerrarSessao();

const char* ultimoErro();

// Chamado pelo sistema::tick().
void atualizar();
void imprimirEstado();

// Teste: outro servidor ("10.0.0.200:8787", semTls para o "wrangler dev"), ou "padrao".
void definirServidor(const char* hostPorta, bool semTls);

}  // namespace m5remote
