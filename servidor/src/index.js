// Aurium Remote: servidor intermediário (Cloudflare Workers + Durable Object).
//
// Cada aparelho (Cardputer com o Aurium ou PC com o Aurium Remote) abre um WebSocket em /ws e
// se registra pelo ID de 9 dígitos. Quem digita um ID pede a conexão; o outro lado aceita
// ou recusa. Aceito, o servidor só repassa as mensagens binárias de um para o outro, sem
// guardar nada. Um só Durable Object ("central") atende todos: basta para o uso de agora.
//
// Mensagens de controle (texto, JSON):
//   cliente -> servidor
//     {"t":"ola","id":"482913057","segredo":"<32+ hex>","tipo":"m5"|"pc","nome":"..."}
//     {"t":"pedir","para":"<id>"}                 pede para acessar <id>
//     {"t":"resposta","de":"<id>","aceito":bool}  resposta ao pedido de <id>
//     {"t":"fim"}                                 encerra a sessão
//   servidor -> cliente
//     {"t":"registrado","id":"..."}
//     {"t":"pedido","de":"<id>","nome":"...","tipo":"m5"|"pc"}  alguém quer acessar você
//     {"t":"sessao","com":"<id>","nome":"...","tipo":"...","papel":"controla"|"controlado"}
//     {"t":"recusado","por":"<id>"}
//     {"t":"fim","motivo":"..."}
//     {"t":"erro","motivo":"id_em_uso"|"offline"|"ocupado"|"invalido"|"nao_registrado"|"voce_mesmo"}
// Mensagens binárias: só depois de "sessao", repassadas para o par.
//
// O "segredo" prende o ID ao aparelho: o primeiro registro de um ID grava o SHA-256 do
// segredo, e só quem tiver o mesmo segredo usa aquele ID depois. "ping" (texto) recebe
// "pong" sem acordar o objeto (mantém a conexão viva atrás do roteador).

const ID_RE = /^\d{9}$/;
const PEDIDO_MS = 60_000;  // um pedido sem resposta expira

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname === "/") return new Response("Aurium Remote\n");
    if (url.pathname !== "/ws") return new Response("nao encontrado\n", { status: 404 });
    if (req.headers.get("Upgrade") !== "websocket") return new Response("use WebSocket\n", { status: 426 });
    const central = env.CENTRAL.get(env.CENTRAL.idFromName("central"));
    return central.fetch(req);
  },
};

async function sha256(texto) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(texto));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}

export class Central {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  async fetch(req) {
    const par = new WebSocketPair();
    this.ctx.acceptWebSocket(par[1]);
    par[1].serializeAttachment({});
    return new Response(null, { status: 101, webSocket: par[0] });
  }

  // --- ajudantes -------------------------------------------------------------------------

  dados(ws) { return ws.deserializeAttachment() || {}; }
  guardar(ws, d) { ws.serializeAttachment(d); }

  porId(id) {
    for (const ws of this.ctx.getWebSockets()) if (this.dados(ws).id === id) return ws;
    return null;
  }

  mandar(ws, obj) {
    try { ws.send(JSON.stringify(obj)); } catch (_) { /* já fechou */ }
  }

  encerrar(ws, motivo, avisarEste = true) {
    const d = this.dados(ws);
    if (!d.par) return;
    const outro = this.porId(d.par);
    if (outro) {
      const o = this.dados(outro);
      if (o.par === d.id) { delete o.par; this.guardar(outro, o); this.mandar(outro, { t: "fim", motivo }); }
    }
    delete d.par;
    this.guardar(ws, d);
    if (avisarEste) this.mandar(ws, { t: "fim", motivo });
  }

  // --- WebSocket -------------------------------------------------------------------------

  async webSocketMessage(ws, msg) {
    const d = this.dados(ws);
    if (typeof msg !== "string") {
      // Dados da sessão: repassa para o par, sem olhar o conteúdo.
      if (!d.par) return;
      const outro = this.porId(d.par);
      if (!outro) { this.encerrar(ws, "par_saiu"); return; }
      try { outro.send(msg); } catch (_) { this.encerrar(ws, "par_saiu"); }
      return;
    }
    let m;
    try { m = JSON.parse(msg); } catch (_) { this.mandar(ws, { t: "erro", motivo: "invalido" }); return; }

    if (m.t === "ola") {
      if (!ID_RE.test(m.id || "") || typeof m.segredo !== "string" || m.segredo.length < 32) {
        this.mandar(ws, { t: "erro", motivo: "invalido" });
        return;
      }
      const hash = await sha256(m.segredo);
      const chave = "id:" + m.id;
      const gravado = await this.ctx.storage.get(chave);
      if (gravado && gravado !== hash) { this.mandar(ws, { t: "erro", motivo: "id_em_uso" }); return; }
      if (!gravado) await this.ctx.storage.put(chave, hash);
      // O mesmo ID conectado de novo (o aparelho reconectou): o antigo sai.
      const antigo = this.porId(m.id);
      if (antigo && antigo !== ws) {
        this.encerrar(antigo, "reconectou");
        this.guardar(antigo, {});
        try { antigo.close(4000, "reconectou"); } catch (_) {}
      }
      this.guardar(ws, {
        id: m.id,
        tipo: m.tipo === "pc" ? "pc" : "m5",
        nome: String(m.nome || "").slice(0, 32),
      });
      this.mandar(ws, { t: "registrado", id: m.id });
      return;
    }

    if (!d.id) { this.mandar(ws, { t: "erro", motivo: "nao_registrado" }); return; }

    if (m.t === "pedir") {
      const para = String(m.para || "").replace(/\D/g, "");
      if (!ID_RE.test(para)) { this.mandar(ws, { t: "erro", motivo: "invalido" }); return; }
      if (para === d.id) { this.mandar(ws, { t: "erro", motivo: "voce_mesmo" }); return; }
      const alvo = this.porId(para);
      if (!alvo) { this.mandar(ws, { t: "erro", motivo: "offline" }); return; }
      const a = this.dados(alvo);
      if (a.par) { this.mandar(ws, { t: "erro", motivo: "ocupado" }); return; }
      if (d.par) this.encerrar(ws, "nova_sessao", false);
      a.pedidos = { ...(a.pedidos || {}), [d.id]: Date.now() };
      this.guardar(alvo, a);
      this.mandar(alvo, { t: "pedido", de: d.id, nome: d.nome, tipo: d.tipo });
      return;
    }

    if (m.t === "resposta") {
      const de = String(m.de || "");
      const quando = (d.pedidos || {})[de];
      if (d.pedidos) { delete d.pedidos[de]; this.guardar(ws, d); }
      if (!quando || Date.now() - quando > PEDIDO_MS) { this.mandar(ws, { t: "erro", motivo: "invalido" }); return; }
      const quem = this.porId(de);
      if (!quem) { this.mandar(ws, { t: "erro", motivo: "offline" }); return; }
      if (!m.aceito) { this.mandar(quem, { t: "recusado", por: d.id }); return; }
      const q = this.dados(quem);
      if (d.par) this.encerrar(ws, "nova_sessao", false);
      if (q.par) this.encerrar(quem, "nova_sessao", false);
      const d2 = this.dados(ws), q2 = this.dados(quem);
      d2.par = de; q2.par = d.id;
      this.guardar(ws, d2); this.guardar(quem, q2);
      this.mandar(quem, { t: "sessao", com: d.id, nome: d.nome, tipo: d.tipo, papel: "controla" });
      this.mandar(ws, { t: "sessao", com: de, nome: q.nome, tipo: q.tipo, papel: "controlado" });
      return;
    }

    if (m.t === "fim") { this.encerrar(ws, "encerrada"); return; }
  }

  async webSocketClose(ws, code) {
    this.encerrar(ws, "par_saiu", false);
    try { ws.close(code === 1005 ? 1000 : code, "fim"); } catch (_) {}
  }

  async webSocketError(ws) {
    this.encerrar(ws, "par_saiu", false);
  }
}
