#pragma once
// App nativo Aurium Remote (2026-12-19): mostra o ID deste aparelho e o deixa disponível
// para acesso pela internet enquanto está aberto (core/m5remote.h). Cada pedido de acesso
// passa por um pop-up de Decisão. A sessão continua depois de fechar o app, até o PC sair
// ou alguém encerrar.

namespace app_remote {

enum class Saida { Fechar, Bloquear };

Saida executar();

}  // namespace app_remote
