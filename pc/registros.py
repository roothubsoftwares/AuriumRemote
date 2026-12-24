"""A página Registros do Aurium Remote: o que aconteceu no Cardputer, para achar defeitos.

Só aparece quando o Cardputer está no modo desenvolvedor. O registro é o de
firmware/src/core/registro.h: linhas com TAB entre as colunas, em partes numeradas que só
crescem. O PC guarda (só na memória) o que já leu, então cada leitura traz só o que é novo.
O que a pessoa digita nunca entra no registro.
"""

from __future__ import annotations

import re
import time
import tkinter as tk
from tkinter import filedialog, ttk

AUTOMATICO_S = 15  # com a página aberta, lê de novo sozinho

COLUNAS = (("quando", "Quando", 128, False), ("onde", "Onde", 112, False), ("texto", "O que aconteceu", 280, True),
           ("ram", "RAM livre", 72, False), ("ligado", "Ligado há", 78, False))
CABECALHO = ("Data", "Hora", "Usuário", "Onde", "O que aconteceu", "RAM livre (KB)", "Ligado há (s)")

GRAVE = re.compile(r"TRAVOU|REINICIOU|^Travamento|^O travamento|^Backtrace|^Antes de parar|^Tela azul|RAM falhou|com erro|^Apps ao ligar: pulados")
ATENCAO = re.compile(r"^Lento:|^Pouca memória|motivo desconhecido|desligou logo depois|falhou|inválid|alterado|danificad", re.I)
FALHAS = re.compile(r"falhas: (\d+)")


def gravidade(texto: str) -> str:
    """"grave", "atencao" ou "" (uso normal)."""
    if GRAVE.search(texto):
        return "grave"
    m = FALHAS.search(texto)
    if (m and int(m.group(1))) or (not m and ATENCAO.search(texto)):
        return "atencao"
    return ""


def ler_linhas(partes: dict[int, bytes]) -> list[tuple]:
    """(data, hora, usuário, onde, texto, ram, segundos), da mais nova para a mais antiga."""
    saida = []
    for n in sorted(partes):
        for l in bytes(partes[n]).decode("utf-8", "replace").split("\n"):
            c = l.rstrip("\r").split("\t")
            if len(c) == 7:
                saida.append(tuple(c))
            elif l.strip():  # uma linha estragada também conta a história
                saida.append(("?", "", "-", "-", l.replace("\t", "  "), "", ""))
    saida.reverse()
    return saida


def duracao(seg: str) -> str:
    if not seg.isdigit():
        return seg
    s = int(seg)
    if s < 60:
        return f"{s} s"
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d}"


def juntar(guardado: dict[int, bytes], lista: list, novo: dict[int, tuple[int, bytes]]) -> dict[int, bytes]:
    """O que o Cardputer tem agora: as partes da lista, com os pedaços novos no lugar."""
    saida = {}
    for n, _ in lista:
        pos, dados = novo.get(n, (len(guardado.get(n, b"")), b""))
        saida[n] = guardado.get(n, b"")[:pos] + dados
    return saida


def planilha(linhas: list[tuple]) -> bytes:
    """O mesmo formato do "Salvar registro de uso": abre no Excel com dois cliques."""
    def celula(v: str) -> str:
        return "'" + v if v[:1] in "=+@" and v else v
    texto = "\r\n".join("\t".join(map(celula, l)) for l in (CABECALHO, *linhas)) + "\r\n"
    return b"\xff\xfe" + texto.encode("utf-16-le")


class Pagina:
    def __init__(self, central, pai: tk.Frame, cores):
        self.c, self.k = central, cores
        self.partes: dict[str, dict[int, bytes]] = {}  # id do Cardputer -> parte -> o que já chegou
        self.lido_em: dict[str, float] = {}
        self.ultimo = ""
        self.erro = ""
        self.lendo = False
        self.pedido = False      # pedido com a ligação ocupada: abre assim que der
        self.tentou = 0.0
        self.mostrado = None     # para não refazer a lista à toa (e perder a rolagem)
        self.linhas: list[tuple] = []
        e = self.e = central.e
        F, FS = cores.F, cores.FS

        self.quadro = tk.Frame(pai, bg=cores.BRANCO)
        m = e(28)
        topo = tk.Frame(self.quadro, bg=cores.BRANCO)
        topo.pack(fill="x", padx=m, pady=(e(24), 0))
        central.rotulo(topo, "Registros", (FS, 20)).pack(side="left")
        self.b_salvar = central.botao(topo, "Salvar para o Excel…", self.salvar, claro=True)
        self.b_salvar.pack(side="right")
        self.b_ler = central.botao(topo, "Atualizar", self.ler, claro=True)
        self.b_ler.pack(side="right", padx=e(8))
        self.situacao = central.rotulo(self.quadro, "", (F, 10), cores.SUAVE)
        self.situacao.pack(fill="x", padx=m, pady=(e(2), e(10)))

        filtro = tk.Frame(self.quadro, bg=cores.BRANCO)
        filtro.pack(fill="x", padx=m, pady=(0, e(8)))
        self.so_problemas = tk.BooleanVar(value=False)
        self.b_problemas = tk.Checkbutton(filtro, text="Só problemas", variable=self.so_problemas, command=self.filtrar, bg=cores.BRANCO,
                                          activebackground=cores.BRANCO, fg=cores.TEXTO, font=(F, 10), bd=0, highlightthickness=0)
        self.b_problemas.pack(side="left")
        self.busca = tk.StringVar()
        self.busca.trace_add("write", lambda *_: self.filtrar())
        tk.Entry(filtro, textvariable=self.busca, font=(F, 10), relief="solid", bd=1, width=28).pack(side="right", ipady=e(2))
        central.rotulo(filtro, "Procurar", (F, 10), cores.SUAVE).pack(side="right", padx=e(8))

        # Embaixo, a linha escolhida por inteiro: um travamento não cabe na coluna.
        baixo = tk.Frame(self.quadro, bg=cores.LATERAL)
        baixo.pack(side="bottom", fill="x", padx=m, pady=(e(8), e(18)))
        self.b_copiar = central.botao(baixo, "Copiar", self.copiar, claro=True)
        self.b_copiar.pack(side="right", padx=e(10), pady=e(8), anchor="n")
        self.detalhe = tk.Text(baixo, height=4, wrap="word", font=(F, 10), bg=cores.LATERAL, fg=cores.TEXTO, relief="flat", bd=0,
                               padx=e(10), pady=e(8), state="disabled")
        self.detalhe.pack(side="left", fill="both", expand=True)

        est = ttk.Style(self.quadro)
        est.configure("Reg.Treeview", font=(F, 10), rowheight=e(23), borderwidth=0)
        est.configure("Reg.Treeview.Heading", font=(FS, 9))
        meio = tk.Frame(self.quadro, bg=cores.BRANCO)
        meio.pack(fill="both", expand=True, padx=m)
        self.lista = ttk.Treeview(meio, columns=[c[0] for c in COLUNAS], show="headings", style="Reg.Treeview", selectmode="extended")
        for nome, tit, larg, estica in COLUNAS:
            self.lista.heading(nome, text=tit, anchor="w")
            self.lista.column(nome, width=e(larg), minwidth=e(50), stretch=estica, anchor="w")
        rol = ttk.Scrollbar(meio, command=self.lista.yview)
        self.lista.config(yscrollcommand=rol.set)
        rol.pack(side="right", fill="y")
        self.lista.pack(side="left", fill="both", expand=True)
        self.lista.tag_configure("grave", foreground=cores.VERMELHO, font=(FS, 10))
        self.lista.tag_configure("atencao", foreground="#9A5B00")
        self.lista.bind("<<TreeviewSelect>>", lambda ev: self.escolheu())
        self.lista.bind("<Control-c>", lambda ev: self.copiar())
        self.escolheu()
        self.atualizar()
        self.quadro.after(1000, self._relogio)

    # --- a leitura --------------------------------------------------------------------------

    @property
    def ident(self) -> str:
        """O Cardputer da central ou, se ele sumiu (travou, reiniciou, tirou o cabo), o último lido."""
        return self.c.atual or self.ultimo

    @property
    def info(self) -> dict:
        return self.c.lidos.get(self.ident, {}).get("info", {})

    def aparece(self) -> bool:
        """A guia só existe com o modo desenvolvedor ligado no Cardputer (na última leitura)."""
        return bool(self.ident and self.info.get("dev"))

    def visivel(self) -> bool:
        return bool(self.quadro.winfo_ismapped() and self.c.raiz.state() != "iconic")

    def abriu(self) -> None:
        self.atualizar()
        self.ler()

    def ler(self) -> None:
        self.pedido = True
        self._tentar()

    def _impedimento(self) -> str:
        if self.c.p.local or self.c.p.visor:
            return "Feche a janela do acesso remoto para ler os registros."
        if not self.c.alcance(self.ident):
            return "O Cardputer não está por perto. Ligue o cabo USB ou deixe-o na mesma rede Wi-Fi."
        if not self.info.get("log"):
            return "O Aurium OS deste Cardputer ainda não envia os registros. Atualize o sistema dele."
        return ""

    def _tentar(self) -> None:
        if not self.pedido or self.lendo:
            return
        self.erro = self._impedimento()
        if self.erro or self.c.trabalho:
            self.pedido = False
        elif not self.c.ocupado():
            self.pedido, self.lendo, self.tentou = False, True, time.time()
            self.c._abrir({"tipo": "log", "tem": {n: len(b) for n, b in self.partes.get(self.ident, {}).items()}})
        self.atualizar()

    def _relogio(self) -> None:
        if self.pedido:
            self._tentar()
        elif self.visivel() and self.c.atual and self.aparece() and not self.lendo and not self.c.trabalho and self.c.p.cfg["chaves"].get(self.ident) \
                and time.time() - self.tentou > AUTOMATICO_S and not self.c.p.compartilhado:
            self.ler()
        self.quadro.after(1000, self._relogio)

    def chegou(self, ident: str, d: dict) -> None:
        """Da SessaoCentral: {"partes": [[n, bytes]], "novo": {n: (pos, bytes)}} ou {"impede": ...}."""
        if "impede" in d:
            self.erro = "Ligue o modo desenvolvedor no Cardputer: Configurações, Personalizar." if d["impede"] == "dev" else \
                "O Cardputer não terminou de mandar os registros. Tente de novo."
        else:
            self.erro = ""
            self.partes[ident] = juntar(self.partes.get(ident, {}), d["partes"], d["novo"])
            self.lido_em[ident] = time.time()
            self.ultimo = ident
        self.atualizar()

    def terminou(self, erro: str = "") -> None:
        if self.lendo:
            self.lendo = False
            self.erro = erro or self.erro
            self.atualizar()

    # --- a tela -----------------------------------------------------------------------------

    def atualizar(self) -> None:
        ident = self.ident
        partes = self.partes.get(ident, {})
        marca = (ident, tuple((n, len(b)) for n, b in sorted(partes.items())))
        if marca != self.mostrado:
            self.mostrado = marca
            self.linhas = ler_linhas(partes)
            self.filtrar()
        n = sum(gravidade(l[4]) == "grave" for l in self.linhas)
        self.b_problemas.config(text=f"Só problemas ({sum(bool(gravidade(l[4])) for l in self.linhas)})")
        quando = self.lido_em.get(ident)
        if self.erro:
            t = self.erro
        elif self.lendo and not self.linhas:
            t = "Lendo os registros do Cardputer…"
        elif quando:
            t = f"{len(self.linhas)} registros de {self.c.nome(ident)}, do mais novo para o mais antigo. Lido às {time.strftime('%H:%M:%S', time.localtime(quando))}."
        else:
            t = "O que aconteceu no Cardputer. O que é digitado nunca aparece aqui."
        self.situacao.config(text=t, fg=self.k.VERMELHO if self.erro else self.k.SUAVE)
        self.b_ler.config(state="disabled" if self.lendo else "normal")
        self.b_salvar.config(state="normal" if self.linhas else "disabled")

    def filtrar(self) -> None:
        procura = self.busca.get().strip().casefold()
        alto = self.lista.yview()[0] <= 0.0
        antes = {self.lista.item(i, "text") for i in self.lista.selection()}
        topo = self.lista.identify_row(self.e(40))
        topo = self.lista.item(topo, "text") if topo else ""
        self.lista.delete(*self.lista.get_children())
        self.itens: dict[str, tuple] = {}
        escolhidos, volta, total = [], "", len(self.linhas)
        for i, l in enumerate(self.linhas):
            g = gravidade(l[4])
            if (self.so_problemas.get() and not g) or (procura and procura not in " ".join(l).casefold()):
                continue
            chave = str(total - i)  # contada do mais antigo: não muda quando chegam linhas novas
            it = self.lista.insert("", "end", text=chave, tags=(g,) if g else (),
                                   values=(f"{l[0]} {l[1]}".strip(), l[3], l[4], f"{l[5]} KB" if l[5] else "", duracao(l[6])))
            self.itens[it] = l
            if chave in antes:
                escolhidos.append(it)
            if chave == topo:
                volta = it
        if escolhidos:
            self.lista.selection_set(escolhidos)
        if volta and not alto:  # continua no lugar que a pessoa estava lendo
            self.lista.yview_moveto(self.lista.index(volta) / max(1, len(self.itens)))
        self.escolheu()

    def escolheu(self) -> None:
        sel = [self.itens[i] for i in self.lista.selection() if i in getattr(self, "itens", {})]
        if not sel:
            t = "Clique numa linha para ver tudo o que ela diz." if self.linhas else ""
        elif len(sel) == 1:
            d, h, u, o, x, r, s = sel[0]
            t = f"{x}\n{d} {h} · usuário {u} · em {o} · {r} KB de RAM livre · ligado há {duracao(s)}"
        else:
            t = f"{len(sel)} linhas escolhidas."
        self.detalhe.config(state="normal")
        self.detalhe.delete("1.0", "end")
        self.detalhe.insert("1.0", t)
        self.detalhe.config(state="disabled")
        self.b_copiar.config(state="normal" if sel else "disabled")

    def copiar(self) -> None:
        sel = [self.itens[i] for i in self.lista.selection() if i in self.itens]
        if sel:
            self.c.raiz.clipboard_clear()
            self.c.raiz.clipboard_append("\n".join("\t".join(l) for l in sel))

    def salvar(self) -> None:
        arq = filedialog.asksaveasfilename(parent=self.c.raiz, title="Salvar os registros", defaultextension=".csv",
                                           initialfile=time.strftime("registro-%Y-%m-%d-%H%M.csv"), filetypes=[("Planilha", "*.csv")])
        if not arq:
            return
        try:
            with open(arq, "wb") as f:
                f.write(planilha(self.linhas))
        except OSError as e:
            self.c.p.faixa_fim(f"Não deu para salvar: {e}", False)
            return
        self.c.p.faixa_fim(f"Salvo em {arq}.", True)
