"""As telas da central do Aurium Remote: Início, Loja de apps e Atualização do sistema.

O Cardputer aparece aqui quando está no cabo USB ou na mesma rede. As ligações são curtas
(SessaoCentral, em aurium_remote.py): abrem, leem ou instalam, e fecham. Nada é instalado sem
o "Sim" no próprio Cardputer.
"""

from __future__ import annotations

import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk

import loja
import registros

AZUL, AZUL_ESCURO = "#008EB5", "#007090"
BRANCO, LATERAL, LINHA = "#FFFFFF", "#F1F4F6", "#DDE2E6"
TEXTO, SUAVE, VERMELHO, VERDE = "#222B30", "#6B757C", "#B00020", "#2E7D32"
F, FS = "Segoe UI", "Segoe UI Semibold"
RENOVAR_S = 120  # lê o aparelho de novo de tempos em tempos

CATEGORIAS = {"jogos": "Jogos", "ferramentas": "Ferramentas", "produtividade": "Produtividade",
              "educacao": "Educação", "midia": "Mídia", "comunicacao": "Comunicação"}
PERMISSOES = {"net": "Internet", "sd": "Cartão SD", "docs": "Documentos", "audio": "Som", "mic": "Microfone",
              "bt": "Bluetooth", "ir": "Infravermelho"}
MOTIVOS = {
    "entre_na_conta": "Entre na sua conta no Cardputer e tente de novo.",
    "nao_admin": "Só um administrador instala. Entre no Cardputer com uma conta de administrador.",
    "bloqueado": "O Cardputer está bloqueado ou com a tela apagada. Desbloqueie e tente de novo.",
    "aviso_aberto": "Há um aviso aberto no Cardputer. Responda a ele e tente de novo.",
    "em_sessao": "O Cardputer está numa sessão de acesso remoto. Encerre e tente de novo.",
    "ocupado": "O Cardputer ainda está terminando outra instalação.",
    "sem_disco": "O disco escolhido não está disponível no Cardputer.",
    "sem_espaco": "Não há espaço livre suficiente no disco do Cardputer. Apague algo e tente de novo.",
    "semcartao": "A atualização do sistema precisa do cartão SD. Coloque um cartão no Cardputer e tente de novo.",
    "pendrive": "O cartão do Cardputer está em uso como pendrive. Termine o modo pendrive e tente de novo.",
    "gravacao": "O Cardputer não conseguiu gravar. Nada mudou.",
    "danificado": "O pacote está danificado.",
    "assinatura": "O Cardputer recusou o pacote: a assinatura não vale.",
    "nao_assinado": "O pacote não é assinado. Só com o modo desenvolvedor ligado.",
    "sistema_antigo": "Este app precisa de um Aurium OS mais novo. Atualize o sistema antes.",
    "sem_memoria": "O Cardputer está sem memória livre. Feche algum app e tente de novo.",
    "app_aberto": "Este app está aberto no Cardputer. Feche-o e tente de novo.",
    "recusado": "Recusado no Cardputer. Nada mudou.",
    "tempo": "A transferência parou no meio. Nada mudou.",
    "cancelado": "Cancelado. Nada mudou.",
    "antigo": "O Aurium OS deste Cardputer é anterior à central. O acesso remoto continua funcionando.",
}


def tamanho(b: float) -> str:
    for un, k in (("GB", 1 << 30), ("MB", 1 << 20)):
        if b >= k:
            return f"{b / k:.1f} {un}".replace(".", ",")
    return f"{b / 1024:.0f} KB"


class Central:
    def __init__(self, principal, pai: tk.Frame, moldura):
        self.p, self.raiz, self.moldura = principal, principal.raiz, moldura
        self.esc = self.raiz.winfo_fpixels("1i") / 96
        self.atual = ""                       # id do Cardputer mostrado
        self.lidos: dict[str, dict] = {}      # id -> {"info", "apps", "erro", "quando"}
        self.sessao = None                    # SessaoCentral aberta
        self.trabalho = ""                    # nome do que está sendo instalado ("" = só lendo)
        self.preparando = False               # baixando no PC, antes da ligação
        self.sistema_novo = ""                # versão que o Cardputer deve ter ao voltar
        self.catalogo: dict | None = None
        self.catalogo_erro = ""
        self.da_internet = True
        self.publicado: dict | None = None
        self.publicado_erro = "procurando"
        self.fotos: dict = {}
        self.app_aberto = ""                  # página de um app na Loja
        self.colunas = 0
        self.esperando_foto: list = []

        self.pag_inicio = tk.Frame(pai, bg=BRANCO)
        self.pag_loja = tk.Frame(pai, bg=BRANCO)
        self.pag_sistema = tk.Frame(pai, bg=BRANCO)
        self.registros = registros.Pagina(self, pai, sys.modules[__name__])
        self._montar_loja()
        self.carregar_loja()
        self.raiz.after(5000, self._renovar)

    def e(self, v: float) -> int:
        return round(v * self.esc)

    # --- peças ------------------------------------------------------------------------------

    def rotulo(self, pai, texto, fonte=(F, 10), cor=TEXTO, **k) -> tk.Label:
        return tk.Label(pai, text=texto, font=fonte, fg=cor, bg=pai["bg"], anchor="w", justify="left", bd=0, padx=0, **k)

    def botao(self, pai, texto, acao, claro=False, ativo=True) -> tk.Button:
        return tk.Button(pai, text=texto, command=acao, relief="flat", bd=0, font=(FS, 10), padx=self.e(14), pady=self.e(4),
                         bg=("#E7EEF1" if claro else AZUL) if ativo else "#E3E6E8", fg=AZUL_ESCURO if claro else BRANCO,
                         activebackground="#D6E4E9" if claro else AZUL_ESCURO, activeforeground=AZUL_ESCURO if claro else BRANCO,
                         disabledforeground="#8A949A", state="normal" if ativo else "disabled",
                         cursor="hand2" if ativo else "arrow")

    def cartao(self, pai) -> tk.Frame:
        return tk.Frame(pai, bg=BRANCO, highlightthickness=1, highlightbackground=LINHA)

    def clicavel(self, w, acao) -> None:
        if not isinstance(w, tk.Button):
            w.bind("<Button-1>", lambda e: acao())
            w.config(cursor="hand2")
            for f in w.winfo_children():
                self.clicavel(f, acao)

    def foto(self, chave: str, lado: int | tuple, fazer) -> ImageTk.PhotoImage | None:
        """Uma imagem da Loja já no tamanho; baixa em segundo plano na primeira vez."""
        k = (chave, lado)
        if k in self.fotos:
            return self.fotos[k]
        self.fotos[k] = None

        def baixar():
            try:
                im = fazer(chave)
                im = im.resize(lado if isinstance(lado, tuple) else (lado, lado), Image.LANCZOS)
            except Exception:
                return
            self.p.fila.put(("ui", lambda: self._foto_pronta(k, im)))
        threading.Thread(target=baixar, daemon=True).start()
        return None

    def _foto_pronta(self, k, im) -> None:
        f = self.fotos[k] = ImageTk.PhotoImage(im)
        for w, chave in list(self.esperando_foto):
            if chave == k:
                try:
                    w.config(image=f)
                except tk.TclError:
                    pass  # a tela já mudou
                self.esperando_foto.remove((w, chave))

    def imagem(self, pai, chave, lado, fazer) -> tk.Label:
        """O lugar fica reservado com o tamanho certo até a imagem chegar."""
        w, h = lado if isinstance(lado, tuple) else (lado, lado)
        vazio = self.fotos.setdefault(("vazio", w, h), None) or ImageTk.PhotoImage(Image.new("RGBA", (w, h), (0, 0, 0, 0)))
        self.fotos[("vazio", w, h)] = vazio
        f = self.foto(chave, lado, fazer)
        l = tk.Label(pai, image=f or vazio, bg=pai["bg"], bd=0)
        if f is None:
            self.esperando_foto.append((l, (chave, lado)))
        return l

    # --- o Cardputer ------------------------------------------------------------------------

    @property
    def lido(self) -> dict:
        return self.lidos.get(self.atual, {})

    @property
    def info(self) -> dict:
        return self.lido.get("info", {})

    @property
    def apps(self) -> dict:
        return self.lido.get("apps", {})

    def alcance(self, ident: str) -> dict | None:
        """Como falar com ele direto: lan ou usb. None = longe, ou a rede sem autorização."""
        a = self.p.perto().get(ident)
        chave = self.p.cfg["chaves"].get(ident)
        if a and a["usb"]:
            return {"usb": a["usb"], "chave": chave}
        if a and a["lan"] and chave:
            return {"lan": a["lan"], "chave": chave}
        return None

    def perto_mudou(self) -> None:
        perto = self.p.perto()
        if self.atual not in perto and not self.trabalho:
            autorizados = [i for i in perto if i in self.p.cfg["chaves"]]
            self.atual = next(iter(autorizados or perto), "")
        if self.atual and not self.lido.get("quando") and self.p.cfg["chaves"].get(self.atual) and self.alcance(self.atual):
            self.ler()
        self.redesenhar()

    def escolher(self, ident: str) -> None:
        self.atual = ident
        if self.p.cfg["chaves"].get(ident):
            self.ler()
        self.redesenhar()

    def esquecer_leitura(self, ident: str) -> None:
        """Saiu do cabo ou reiniciou: ler de novo quando voltar."""
        if ident in self.lidos:
            self.lidos[ident]["quando"] = 0

    def ocupado(self) -> bool:
        return bool(self.sessao or self.preparando)

    def ler(self) -> None:
        if self.ocupado() or self.p.local or self.p.visor or not self.alcance(self.atual):
            return
        self.lidos.setdefault(self.atual, {})["quando"] = time.time()
        self._abrir(None)

    def _abrir(self, trabalho: dict | None) -> None:
        a = self.alcance(self.atual)
        if not a:
            self.fim_do_trabalho("O Cardputer saiu do alcance. Ligue o cabo ou o Wi-Fi dele e tente de novo.", False)
            return
        self.sessao = self.p.nova_central(self.atual, a.get("chave"), a.get("lan"), a.get("usb"), trabalho)
        self.sessao.start()

    def _renovar(self) -> None:
        if self.raiz.state() != "iconic" and self.atual and not self.p.compartilhado and self.p.cfg["chaves"].get(self.atual) \
                and time.time() - self.lido.get("quando", 0) > RENOVAR_S:
            self.ler()
        self.raiz.after(5000, self._renovar)

    def evento(self, s, tipo: str, d) -> None:
        if s is not self.sessao:
            return
        if tipo == "info":
            info, apps = d
            antes = self.lidos.get(s.m5, {})
            mudou = antes.get("info") != info or antes.get("apps") != apps or antes.get("erro")
            self.lidos[s.m5] = {"info": info, "apps": apps, "erro": "", "quando": time.time()}
            if self.sistema_novo and not self.trabalho:
                v, self.sistema_novo = self.sistema_novo, ""
                self.p.faixa_fim(f"O Cardputer já está com o Aurium OS {v}." if info.get("versao") == v else
                                 f"O Cardputer continua com o Aurium OS {info.get('versao')}: a versão {v} não foi gravada.",
                                 info.get("versao") == v)
            if mudou:
                self.redesenhar()
        elif tipo == "log":
            self.registros.chegou(s.m5, d)
        elif tipo == "enviando":
            self.p.faixa(f"Enviando {self.trabalho}…", d[0] / d[1], self.cancelar)
        elif tipo == "confirme":
            self.p.faixa(f"{self.trabalho}: responda Sim ou Não no Cardputer.", None, None)
        elif tipo == "instalando":
            self.p.faixa(f"O Cardputer está conferindo e instalando {self.trabalho}…", d[0] / max(1, d[1]), None)
        elif tipo == "feito":
            if s.trabalho and s.trabalho["tipo"] == "sistema":
                self.sistema_novo = d
                self.esquecer_leitura(s.m5)
                self.fim_do_trabalho(f"Conferido. O Cardputer vai reiniciar e gravar o Aurium OS {d}. Não desligue. Depois, entre na conta para confirmar a versão nova.", True)
            else:
                self.fim_do_trabalho(f"{self.trabalho} {d} instalado no Cardputer.", True)
        elif tipo == "nao":
            self.fim_do_trabalho(MOTIVOS.get(d, f"O Cardputer recusou ({d})."), False)

    def fim_sessao(self, s, motivo: str) -> None:
        if s is not self.sessao:
            return
        self.sessao = None
        self.registros.terminou("" if motivo == "encerrada" else MOTIVOS.get(motivo) or f"A ligação com o Cardputer caiu ({motivo}).")
        if self.trabalho:
            self.fim_do_trabalho(MOTIVOS.get(motivo) or f"A ligação com o Cardputer caiu ({motivo}). Nada foi instalado.", False)
        elif motivo != "encerrada":
            self.lidos.setdefault(s.m5, {})["erro"] = MOTIVOS.get(motivo, motivo[:1].upper() + motivo[1:] + ".")
            self.redesenhar()

    def fim_do_trabalho(self, texto: str, bom: bool) -> None:
        self.trabalho = ""
        self.preparando = False
        self.p.faixa_fim(texto, bom)
        self.redesenhar()

    def cancelar(self) -> None:
        if self.sessao:
            self.sessao.mandar_json({"t": "cancelar"})

    def _pode_instalar(self) -> bool:
        if self.ocupado() and self.trabalho:
            return False
        if self.p.local or self.p.visor:
            self.p.faixa_fim("Feche a janela do acesso remoto antes de instalar.", False)
            return False
        if not self.atual or not self.alcance(self.atual):
            self.p.faixa_fim("Ligue o Cardputer no cabo USB ou na mesma rede Wi-Fi.", False)
            return False
        return True

    def _trabalhar(self, nome: str, preparar) -> None:
        """preparar(progresso) roda numa thread (baixa e confere) e devolve o trabalho."""
        self.trabalho, self.preparando = nome, True
        self.p.faixa(f"Baixando {nome}…", 0, None)
        self.redesenhar()

        def progresso(feito, total):
            self.p.fila.put(("ui", lambda: self.preparando and self.p.faixa(f"Baixando {nome}…", feito / total, None)))

        def fazer():
            try:
                w = preparar(progresso)
                self.p.fila.put(("ui", lambda: self._mandar(w)))
            except loja.Erro as e:
                m = str(e)
                self.p.fila.put(("ui", lambda: self.fim_do_trabalho(m, False)))
            except Exception as e:
                m = f"Não deu certo: {e}"
                self.p.fila.put(("ui", lambda: self.fim_do_trabalho(m, False)))
        threading.Thread(target=fazer, daemon=True).start()

    def _mandar(self, w: dict) -> None:
        if self.sessao:  # uma leitura de um instante: espera ela fechar
            self.raiz.after(200, self._mandar, w)
            return
        self.preparando = False
        self.p.faixa(f"Conectando para enviar {self.trabalho}…", None, None)
        self._abrir(w)

    # --- a Loja -----------------------------------------------------------------------------

    def carregar_loja(self) -> None:
        self.catalogo_erro = ""
        self.publicado_erro = "procurando"

        def fazer():
            try:
                c, net = loja.catalogo()
                self.p.fila.put(("ui", lambda: self._catalogo_pronto(c, net, "")))
            except Exception as e:
                m = str(e) or "Não foi possível abrir a Loja."
                self.p.fila.put(("ui", lambda: self._catalogo_pronto(None, False, m)))
            try:
                s, erro = loja.sistema_publicado(), ""
            except Exception as e:
                s, erro = None, str(e)
            self.p.fila.put(("ui", lambda: self._sistema_pronto(s, erro)))
        threading.Thread(target=fazer, daemon=True).start()

    def _catalogo_pronto(self, c, net, erro) -> None:
        self.catalogo, self.da_internet, self.catalogo_erro = c or self.catalogo, net, erro
        self.redesenhar()

    def _sistema_pronto(self, s, erro) -> None:
        self.publicado, self.publicado_erro = s, erro
        self.redesenhar()

    def estado_do_app(self, a: dict) -> tuple[str, str, bool]:
        """(texto do botão, por que não dá, tem ação)."""
        tem = self.apps.get(a["id"])
        if tem and loja.versao(tem.get("versao", "")) >= loja.versao(a["versao"]):
            return "Instalado", "", False
        if self.info:
            if self.info.get("aparelho") not in a["aparelhos"]:
                return "Indisponível", "Não foi feito para este Cardputer.", False
            if loja.versao(a["aurium_min"]) > loja.versao(self.info.get("versao", "")):
                return "Indisponível", f"Precisa do Aurium OS {a['aurium_min']}.", False
        return "Atualizar" if tem else "Instalar", "", True

    def atualizacoes(self) -> int:
        return sum(self.estado_do_app(a)[0] == "Atualizar" for a in (self.catalogo or {}).get("apps", []))

    def instalar_app(self, a: dict) -> None:
        if not self._pode_instalar():
            return
        noc = False
        if a["id"] not in self.apps:
            noc = self.perguntar_disco(a["nome"]["pt"])
            if noc is None:
                return
        self._trabalhar(a["nome"]["pt"], lambda prog: {"tipo": "app", "dados": loja.pacote_app(a, prog), "c": noc})

    def perguntar_disco(self, nome: str) -> bool | None:
        """True = C:, False = D:, None = desistiu. Com um disco só, nem pergunta."""
        discos = [(k == "c", r, self.info[k]) for k, r in (("d", "Cartão SD (D:)"), ("c", "Memória interna (C:)")) if k in self.info]
        if len(discos) < 2:
            return discos[0][0] if discos else False
        w = tk.Toplevel(self.raiz, bg=BRANCO)
        w.title("Instalar " + nome)
        w.resizable(False, False)
        w.transient(self.raiz)
        resposta: list = [None]
        self.rotulo(w, "Onde você quer instalar?", (FS, 13)).pack(anchor="w", padx=self.e(24), pady=(self.e(20), self.e(10)))
        for noc, rot, (usado, total) in discos:
            c = self.cartao(w)
            c.pack(fill="x", padx=self.e(24), pady=self.e(4), ipadx=self.e(10), ipady=self.e(8))
            self.rotulo(c, rot, (FS, 11)).pack(side="left", padx=self.e(10))
            self.rotulo(c, tamanho(total - usado) + " livres", cor=SUAVE).pack(side="right", padx=self.e(10))

            def escolher(n=noc):
                resposta[0] = n
                w.destroy()
            self.clicavel(c, escolher)
        self.botao(w, "Cancelar", w.destroy, claro=True).pack(anchor="e", padx=self.e(24), pady=self.e(16))
        w.bind("<Escape>", lambda e: w.destroy())
        w.update_idletasks()
        w.geometry(f"+{self.raiz.winfo_rootx() + (self.raiz.winfo_width() - w.winfo_reqwidth()) // 2}"
                   f"+{self.raiz.winfo_rooty() + self.e(120)}")
        w.grab_set()
        self.raiz.wait_window(w)
        return resposta[0]

    def _montar_loja(self) -> None:
        self.tela = tk.Canvas(self.pag_loja, bg=BRANCO, highlightthickness=0)
        barra = tk.Scrollbar(self.pag_loja, command=self.tela.yview)
        self.tela.config(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.tela.pack(side="left", fill="both", expand=True)
        self.dentro = tk.Frame(self.tela, bg=BRANCO)
        jan = self.tela.create_window(0, 0, anchor="nw", window=self.dentro)

        def largura(ev):
            self.tela.itemconfig(jan, width=ev.width)
            n = self._n_colunas(ev.width)
            if n != self.colunas and not self.app_aberto:
                self.desenhar_loja()
        self.tela.bind("<Configure>", largura)
        self.dentro.bind("<Configure>", lambda ev: self.tela.config(scrollregion=(0, 0, 1, ev.height)))

        def roda(ev):
            if self.pag_loja.winfo_ismapped() and self.dentro.winfo_height() > self.tela.winfo_height():
                self.tela.yview_scroll(-1 if ev.delta > 0 else 1, "units")
        self.tela.config(yscrollincrement=self.e(40))
        self.raiz.bind("<MouseWheel>", roda, add="+")

    def _n_colunas(self, largura: int) -> int:
        return max(1, (largura - self.e(56)) // self.e(300))

    def botao_app(self, pai, a) -> tk.Button:
        texto, _, ativo = self.estado_do_app(a)
        if self.trabalho == a["nome"]["pt"]:
            texto, ativo = "Instalando…", False
        return self.botao(pai, texto, lambda: self.instalar_app(a), ativo=ativo and not self.trabalho)

    def desenhar_loja(self) -> None:
        for w in self.dentro.winfo_children():
            w.destroy()
        m = self.e(28)
        self.colunas = self._n_colunas(self.tela.winfo_width())
        apps = (self.catalogo or {}).get("apps", [])
        a = next((x for x in apps if x["id"] == self.app_aberto), None)
        if a:
            self._pagina_do_app(a)
            return
        topo = tk.Frame(self.dentro, bg=BRANCO)
        topo.pack(fill="x", padx=m, pady=(self.e(24), self.e(4)))
        self.rotulo(topo, "Loja de apps", (FS, 20)).pack(side="left")
        self.botao(topo, "Atualizar lista", self.carregar_loja, claro=True).pack(side="right")
        if self.atual:
            dica = f"Os apps vão para {self.nome()}. Você confirma na tela dele."
        else:
            dica = "Ligue um Cardputer no cabo USB ou na mesma rede para instalar."
        if self.catalogo and not self.da_internet:
            dica = "Sem internet: esta é a última lista baixada."
        self.rotulo(self.dentro, dica, cor=SUAVE).pack(fill="x", padx=m, pady=(0, self.e(14)))
        if not self.catalogo:
            self.rotulo(self.dentro, self.catalogo_erro or "Abrindo a Loja…", (F, 12), VERMELHO if self.catalogo_erro else SUAVE).pack(padx=m, pady=self.e(40))
            return
        grade = tk.Frame(self.dentro, bg=BRANCO)
        grade.pack(fill="x", padx=m - self.e(6))
        for i, a in enumerate(apps):
            c = self.cartao(grade)
            c.grid(row=i // self.colunas, column=i % self.colunas, sticky="nsew", padx=self.e(6), pady=self.e(6))
            self.imagem(c, a["icone"], self.e(64), loja.icone).pack(side="left", padx=self.e(12), pady=self.e(12), anchor="n")
            d = tk.Frame(c, bg=BRANCO)
            d.pack(side="left", fill="both", expand=True, pady=self.e(10), padx=(0, self.e(10)))
            self.rotulo(d, a["nome"]["pt"], (FS, 12)).pack(fill="x")
            self.rotulo(d, CATEGORIAS.get(a["categoria"], ""), (F, 9), SUAVE).pack(fill="x")
            self.rotulo(d, a["descricao"]["pt"], (F, 9), wraplength=self.e(190)).pack(fill="x", pady=self.e(4))
            self.clicavel(c, lambda i=a["id"]: self.abrir_app(i))
            self.botao_app(d, a).pack(anchor="w", side="bottom")
        for i in range(self.colunas):
            grade.columnconfigure(i, weight=1, uniform="c")
        tk.Frame(self.dentro, bg=BRANCO, height=self.e(20)).pack()

    def abrir_app(self, ident: str) -> None:
        self.app_aberto = ident
        self.tela.yview_moveto(0)
        self.desenhar_loja()

    def _pagina_do_app(self, a: dict) -> None:
        m = self.e(28)
        v = self.rotulo(self.dentro, "‹  Loja de apps", (FS, 10), AZUL, cursor="hand2")
        v.pack(anchor="w", padx=m, pady=(self.e(18), self.e(10)))
        v.bind("<Button-1>", lambda e: self.abrir_app(""))
        topo = tk.Frame(self.dentro, bg=BRANCO)
        topo.pack(fill="x", padx=m)
        self.imagem(topo, a["icone"], self.e(96), loja.icone).pack(side="left", padx=(0, self.e(18)))
        d = tk.Frame(topo, bg=BRANCO)
        d.pack(side="left", fill="x", expand=True)
        self.rotulo(d, a["nome"]["pt"], (FS, 20)).pack(fill="x")
        self.rotulo(d, f"{a['autor']}  ·  {CATEGORIAS.get(a['categoria'], '')}  ·  {tamanho(a['tamanho'])}", cor=SUAVE).pack(fill="x", pady=(0, self.e(8)))
        l = tk.Frame(d, bg=BRANCO)
        l.pack(fill="x")
        self.botao_app(l, a).pack(side="left")
        porque = self.estado_do_app(a)[1]
        if porque:
            self.rotulo(l, porque, cor=SUAVE).pack(side="left", padx=self.e(10))
        fila = tk.Frame(self.dentro, bg=BRANCO)
        fila.pack(fill="x", padx=m, pady=self.e(18))
        for nome in a["prints"]:
            self.imagem(fila, nome, (self.e(200), self.e(112)), loja.imagem).pack(side="left", padx=(0, self.e(10)))
        self.rotulo(self.dentro, a["sobre"]["pt"], (F, 11), wraplength=self.e(620)).pack(fill="x", padx=m)
        tk.Frame(self.dentro, bg=LINHA, height=1).pack(fill="x", padx=m, pady=self.e(14))
        tab = tk.Frame(self.dentro, bg=BRANCO)
        tab.pack(fill="x", padx=m, pady=(0, self.e(24)))
        ano, mes, dia = a["atualizado"].split("-")
        tem = self.apps.get(a["id"])
        for i, (k, val) in enumerate((
                ("Versão", a["versao"] + (f"  (no Cardputer: {tem['versao']})" if tem else "")), ("Última atualização", f"{dia}/{mes}/{ano}"),
                ("Precisa do", f"Aurium OS {a['aurium_min']} ou mais novo"),
                ("Permissões", ", ".join(PERMISSOES.get(x, x) for x in a["permissoes"]) or "Nenhuma"))):
            self.rotulo(tab, k, cor=SUAVE).grid(row=i, column=0, sticky="w", pady=self.e(2), padx=(0, self.e(24)))
            self.rotulo(tab, val).grid(row=i, column=1, sticky="w")

    # --- Início -----------------------------------------------------------------------------

    def nome(self, ident: str = "") -> str:
        ident = ident or self.atual
        return self.lidos.get(ident, {}).get("info", {}).get("nome") or self.p.perto().get(ident, {}).get("nome") or "Cardputer"

    def sistema_disponivel(self) -> bool:
        return bool(self.publicado and self.info and loja.versao(self.publicado["versao"]) > loja.versao(self.info["versao"]))

    def redesenhar(self) -> None:
        self.p.atualizar_menu()
        self.registros.atualizar()
        for w, chave in list(self.esperando_foto):
            if not w.winfo_exists():
                self.esperando_foto.remove((w, chave))
        self.desenhar_inicio()
        self.desenhar_sistema()
        self.desenhar_loja()

    def desenhar_inicio(self) -> None:
        pg = self.pag_inicio
        for w in pg.winfo_children():
            w.destroy()
        m = self.e(28)
        if not self.atual:
            c = tk.Frame(pg, bg=BRANCO)
            c.place(relx=0.5, rely=0.45, anchor="center")
            self._aparelho(c, 190, True).pack()
            self.rotulo(c, "Conecte um Cardputer", (FS, 18)).pack(pady=(self.e(18), self.e(4)))
            tk.Label(c, text="Ligue o cabo USB, ou deixe o Cardputer na mesma rede Wi-Fi com o app Aurium Remote aberto.\n"
                             "Pela internet, use o Acesso remoto.", font=(F, 10), fg=SUAVE, bg=BRANCO).pack()
            return
        i, alc = self.info, self.alcance(self.atual)
        perto = self.p.perto()
        topo = tk.Frame(pg, bg=BRANCO)
        topo.pack(fill="x", padx=m, pady=(self.e(24), self.e(14)))
        self._aparelho(topo, 200, False).pack(side="left", padx=(0, self.e(24)))
        d = tk.Frame(topo, bg=BRANCO)
        d.pack(side="left", fill="both", expand=True)
        self.rotulo(d, self.nome(), (FS, 22)).pack(fill="x")
        a = perto.get(self.atual, {})
        onde = " e ".join(x for x in ("cabo USB" if a.get("usb") else "", "Wi-Fi" if self.atual in self.p.vizinhos else "") if x)
        linhas = [i.get("modelo", ""), f"Aurium OS {i['versao']}" if i else "", ("Conectado por " + onde) if onde else ""]
        if i and i.get("bateria", -1) >= 0:
            linhas.append(f"Bateria {i['bateria']}%" + (" · carregando" if i.get("carregando") else ""))
        self.rotulo(d, "\n".join(x for x in linhas if x), (F, 11), SUAVE).pack(fill="x", pady=(self.e(2), self.e(8)))
        l = tk.Frame(d, bg=BRANCO)
        l.pack(fill="x")
        if not self.p.cfg["chaves"].get(self.atual):
            if alc:  # no cabo: o próprio Cardputer pergunta
                self.botao(l, "Conectar este Cardputer", self.ler, ativo=not self.ocupado()).pack(side="left")
                self.rotulo(l, "Aceite na tela dele." if self.sessao else "Na primeira vez, você aceita na tela dele.", cor=SUAVE).pack(side="left", padx=self.e(10))
            else:
                self.botao(l, "Pedir acesso", lambda: self.p.conectar(self.atual)).pack(side="left")
                self.rotulo(l, "Aceite na tela dele. Depois, a Loja e a atualização também funcionam.", cor=SUAVE).pack(side="left", padx=self.e(10))
        else:
            self.botao(l, "Ler de novo", self.ler, claro=True).pack(side="left")
        if self.lido.get("erro"):
            self.rotulo(d, self.lido["erro"], cor=VERMELHO, wraplength=self.e(420)).pack(fill="x", pady=(self.e(6), 0))
        if len(perto) > 1:
            o = tk.Frame(pg, bg=BRANCO)
            o.pack(fill="x", padx=m, pady=(0, self.e(8)))
            self.rotulo(o, "Outros por perto:", cor=SUAVE).pack(side="left")
            for x in sorted(perto):
                if x != self.atual:
                    self.botao(o, self.nome(x), lambda x=x: self.escolher(x), claro=True).pack(side="left", padx=(self.e(8), 0))

        tres = tk.Frame(pg, bg=BRANCO)
        tres.pack(fill="x", padx=m - self.e(6))
        for n in range(3):
            tres.columnconfigure(n, weight=1, uniform="t")

        def cartao(n, titulo, texto, pagina, acao, cor=SUAVE):
            c = self.cartao(tres)
            c.grid(row=0, column=n, sticky="nsew", padx=self.e(6))
            self.rotulo(c, titulo, (FS, 13)).pack(fill="x", padx=self.e(16), pady=(self.e(14), self.e(2)))
            meio = tk.Frame(c, bg=BRANCO)
            meio.pack(fill="x", padx=self.e(16))
            self.rotulo(c, texto, (F, 10), cor, wraplength=self.e(190)).pack(fill="x", padx=self.e(16), pady=(self.e(4), self.e(10)))
            self.rotulo(c, acao + "  ›", (FS, 10), AZUL).pack(side="bottom", anchor="w", padx=self.e(16), pady=(0, self.e(14)))
            self.clicavel(c, lambda: self.p.abrir_pagina(pagina))
            return meio

        apps = (self.catalogo or {}).get("apps", [])
        n = self.atualizacoes() if i else 0
        t = f"{n} atualização disponível." if n == 1 else f"{n} atualizações disponíveis." if n else \
            f"{len(apps)} apps para o seu Cardputer." if apps else \
            (self.catalogo_erro or "Abrindo a Loja…")
        meio = cartao(0, "Loja de apps", t, "loja", "Abrir a Loja", AZUL_ESCURO if n else SUAVE)
        for a in apps[:5]:
            w = self.imagem(meio, a["icone"], self.e(32), loja.icone)
            w.pack(side="left", padx=(0, self.e(6)), pady=(self.e(4), 0))
            self.clicavel(w, lambda: self.p.abrir_pagina("loja"))
        nova = self.sistema_disponivel()
        cartao(1, "Aurium OS", f"Versão {self.publicado['versao']} disponível." if nova else
               f"Versão {i['versao']} instalada." if i else "Veja a versão do sistema.", "sistema",
               "Atualizar" if nova else "Ver atualização", AZUL_ESCURO if nova else SUAVE)
        cartao(2, "Acesso remoto", "Veja a tela do Cardputer aqui e use o teclado e o mouse do PC nele.", "remoto", "Abrir")

        # A barra de espaço, como a do iTunes.
        for k, rot in (("d", "Cartão SD (D:)"), ("c", "Memória interna (C:)")):
            if k not in i:
                continue
            usado, total = i[k]
            f = tk.Frame(pg, bg=BRANCO)
            f.pack(side="bottom", fill="x", padx=m, pady=(0, self.e(16)))
            c = tk.Frame(f, bg=BRANCO)
            c.pack(fill="x")
            self.rotulo(c, rot, (FS, 9)).pack(side="left")
            self.rotulo(c, f"{tamanho(usado)} usados · {tamanho(total - usado)} livres", (F, 9), SUAVE).pack(side="right")
            trilho = tk.Frame(f, bg="#E6EAED", height=self.e(8))
            trilho.pack(fill="x", pady=(self.e(3), 0))
            tk.Frame(trilho, bg=AZUL).place(relx=0, rely=0, relheight=1, relwidth=max(0.004, usado / max(1, total)))

    def _aparelho(self, pai, larg: int, apagado: bool) -> tk.Label:
        k = ("aparelho", larg, apagado)
        if not self.fotos.get(k):
            im = Image.open(self.moldura).convert("RGBA")
            w = self.e(larg)
            im = im.resize((w, w * im.height // im.width), Image.LANCZOS)
            if apagado:
                im.putalpha(im.getchannel("A").point(lambda v: v * 45 // 100))
            self.fotos[k] = ImageTk.PhotoImage(im)
        return tk.Label(pai, image=self.fotos[k], bg=pai["bg"], bd=0)

    # --- Atualização do sistema --------------------------------------------------------------

    def desenhar_sistema(self) -> None:
        pg = self.pag_sistema
        for w in pg.winfo_children():
            w.destroy()
        m = self.e(28)
        self.rotulo(pg, "Atualização do sistema", (FS, 20)).pack(fill="x", padx=m, pady=(self.e(24), self.e(12)))
        c = self.cartao(pg)
        c.pack(fill="x", padx=m)
        self._aparelho(c, 120, not self.info).pack(side="left", padx=self.e(18), pady=self.e(18))
        d = tk.Frame(c, bg=BRANCO)
        d.pack(side="left", fill="both", expand=True, pady=self.e(16))
        i, pub = self.info, self.publicado
        self.rotulo(d, f"{self.nome()} está com o Aurium OS {i['versao']}" if i else "Nenhum Cardputer conectado", (FS, 13)).pack(fill="x")
        nova = self.sistema_disponivel()
        if self.publicado_erro == "procurando":
            t = "Procurando uma versão nova…"
        elif self.publicado_erro:
            t = "Não deu para procurar uma versão nova: " + self.publicado_erro
        elif not pub:
            t = "Ainda não há versões publicadas na internet."
        elif nova:
            t = f"O Aurium OS {pub['versao']} está disponível ({tamanho(pub['tamanho'])})."
        else:
            t = "O sistema está atualizado." if i else f"A versão mais nova é a {pub['versao']}."
        self.rotulo(d, t, (F, 11), AZUL_ESCURO if nova else SUAVE, wraplength=self.e(420)).pack(fill="x", pady=(self.e(2), self.e(10)))
        l = tk.Frame(d, bg=BRANCO)
        l.pack(fill="x")
        if nova:
            self.botao(l, "Baixar e instalar", self.instalar_sistema, ativo=not self.trabalho).pack(side="left", padx=(0, self.e(8)))
        self.botao(l, "Procurar de novo", self.carregar_loja, claro=True).pack(side="left")
        c = self.cartao(pg)
        c.pack(fill="x", padx=m, pady=self.e(14))
        self.rotulo(c, "Instalar de um arquivo", (FS, 12)).pack(fill="x", padx=self.e(18), pady=(self.e(14), 0))
        self.rotulo(c, "Um aurium.bin assinado deste PC, com o aurium.bin.sig na mesma pasta.", cor=SUAVE).pack(fill="x", padx=self.e(18))
        self.botao(c, "Escolher arquivo…", self.escolher_sistema, claro=True, ativo=bool(i) and not self.trabalho).pack(anchor="w", padx=self.e(18), pady=self.e(14))
        self.rotulo(pg, "Antes de instalar, o Cardputer pergunta na tela dele e confere a assinatura. A atualização precisa do cartão SD, "
                        "onde a versão atual fica guardada. Se a nova não ligar, o Cardputer abre a tela de manutenção.", cor=SUAVE, wraplength=self.e(640)).pack(fill="x", padx=m)

    def instalar_sistema(self) -> None:
        m = self.publicado
        if m and self._pode_instalar():
            self._trabalhar(f"Aurium OS {m['versao']}", lambda prog: {"tipo": "sistema", "dados": loja.baixar_sistema(m, prog), "sig": m["sig"]})

    def escolher_sistema(self) -> None:
        if not self._pode_instalar():
            return
        arq = filedialog.askopenfilename(parent=self.raiz, title="Escolha o aurium.bin assinado", filetypes=[("Aurium OS", "*.bin")])
        if not arq:
            return
        try:
            m, dados = loja.sistema_de_arquivo(arq)
        except (loja.Erro, OSError) as e:
            self.p.faixa_fim(str(e), False)
            return
        atual = self.info.get("versao", "")
        if loja.versao(m["versao"]) <= loja.versao(atual) and not messagebox.askyesno(
                "Atualização do sistema", f"O arquivo é o Aurium OS {m['versao']}, e o Cardputer já está com o {atual}.\n\nInstalar mesmo assim?",
                default="no", parent=self.raiz):
            return
        self._trabalhar(f"Aurium OS {m['versao']}", lambda prog: {"tipo": "sistema", "dados": dados, "sig": m["sig"]})
