"""M5Remote: espelho da tela e controle do Cardputer pela Wi-Fi (ferramenta de desenvolvimento do Aurium OS).

Mostra o Cardputer desenhado (cardputer.png) com a tela de verdade dentro, ao vivo.
O aparelho precisa estar na mesma rede Wi-Fi que o PC e com o M5Remote ligado
(firmware com -DAURIUM_M5REMOTE=1, ou "m5remote on" no shell da serial).

Uso:
    python m5remote.py                 acha o aparelho sozinho (anúncio UDP na porta 5150)
    python m5remote.py 192.168.0.42    conecta direto no IP (se o firewall barrar o anúncio)
    python m5remote.py --escala 2.5    tamanho fixo (1 = a imagem no tamanho original)

Controle (a janela precisa estar em foco):
    - o teclado do PC digita no Cardputer (letras, números, símbolos, Enter, Backspace, Tab, Espaço);
    - setas = Fn + ; . , /   ·   Esc = Fn + `   ·   Ctrl = ctrl;
    - F1 = fn   ·   Alt esquerdo ou F2 = opt   ·   F3 = alt;
    - clicar numa tecla da imagem aperta a tecla (segurar o clique = segurar a tecla).
      Aa, ctrl, opt e alt ficam presos com um clique (ficam marcados) e soltam com o
      próximo clique nelas ou depois da próxima tecla. Dois cliques no opt = toque no Opt.
Roda do mouse muda o tamanho; Home volta ao tamanho de 2 polegadas.

ATENÇÃO: o protocolo não tem senha nem criptografia (só para desenvolvimento).
Requer: Pillow e numpy (pip install pillow numpy).
"""

from __future__ import annotations

import argparse
import ctypes
import queue
import socket
import struct
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np
from PIL import Image, ImageTk

AQUI = Path(__file__).resolve().parent
MOLDURA = AQUI / "cardputer.png"
PORTA_UDP = 5150
PORTA_TCP = 5151

# Retângulo preto da tela dentro de cardputer.png (medido pelos pixels; 763x487).
TELA_X, TELA_Y, TELA_W, TELA_H = 188, 27, 237, 133
# A tela de verdade: 1,14" de diagonal, 240x135. Aqui ela aparece com 2".
DIAGONAL_POL = 2.0
FUNDO = "#1e1e1e"
COR_APERTADA = "#FF8A00"

# --- Teclado: posições na matriz do Cardputer (x = coluna 0 a 13, y = linha 0 a 3), as mesmas
# do _key_value_map da M5Cardputer e de firmware/src/hal/teclado.cpp.
FN, SHIFT, CTRL, OPT, ALT = (0, 2), (1, 2), (0, 3), (1, 3), (2, 3)
ENTER, DEL, TAB, ESPACO, ESC = (13, 2), (13, 0), (0, 1), (13, 3), (0, 0)
PRESAS = {SHIFT, CTRL, OPT, ALT}  # com o mouse: um clique prende, outro solta
_LINHAS = [("`1234567890-=", "~!@#$%^&*()_+", 0, 0), ("qwertyuiop[]\\", "QWERTYUIOP{}|", 1, 1),
           ("asdfghjkl;'", "ASDFGHJKL:\"", 2, 2), ("zxcvbnm,./", "ZXCVBNM<>?", 3, 3)]
CARACTERES: dict[str, tuple[tuple[int, int], bool]] = {}  # caractere -> (posição, precisa do Shift)
for _base, _shift, _y, _x0 in _LINHAS:
    for _i, (_a, _b) in enumerate(zip(_base, _shift)):
        CARACTERES[_a] = ((_x0 + _i, _y), False)
        CARACTERES[_b] = ((_x0 + _i, _y), True)
CARACTERES[" "] = (ESPACO, False)
ESPECIAIS = {
    "Return": [ENTER], "KP_Enter": [ENTER], "BackSpace": [DEL], "Delete": [DEL], "Tab": [TAB],
    "space": [ESPACO], "Escape": [FN, ESC],
    "Up": [FN, (11, 2)], "Down": [FN, (11, 3)], "Left": [FN, (10, 3)], "Right": [FN, (12, 3)],
    "F1": [FN], "F2": [OPT], "Alt_L": [OPT], "F3": [ALT], "Control_L": [CTRL], "Control_R": [CTRL],
}
IGNORAR = {"Shift_L", "Shift_R", "Caps_Lock", "Alt_R", "Win_L", "Win_R", "Num_Lock"}

# Onde ficam as teclas em cardputer.png (as "bolinhas" pretas, medidas pelos pixels).
TECLA_X0, TECLA_PASSO, TECLA_W = 21, 52.75, 34
TECLA_Y = (241, 309, 377, 445)
TECLA_H = 20


def tecla_em(x: float, y: float) -> tuple[int, int] | None:
    """Posição da matriz sob o ponto (x, y) da imagem original, ou None."""
    for linha, ty in enumerate(TECLA_Y):
        if ty - 40 <= y <= ty + TECLA_H + 6:
            col = int((x - TECLA_X0 + 9) // TECLA_PASSO)
            if 0 <= col < 14:
                return col, linha
    return None


def dpi_fisico() -> float:
    """Pixels por polegada reais do monitor principal (Windows); 96 se não der para ler."""
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        hdc = ctypes.windll.user32.GetDC(0)
        mm = ctypes.windll.gdi32.GetDeviceCaps(hdc, 4)    # HORZSIZE
        px = ctypes.windll.gdi32.GetDeviceCaps(hdc, 118)  # DESKTOPHORZRES
        ctypes.windll.user32.ReleaseDC(0, hdc)
        if mm > 0 and px > 0:
            return px / (mm / 25.4)
    except Exception:
        pass
    return 96.0


def escala_padrao() -> float:
    diag_px = (TELA_W ** 2 + TELA_H ** 2) ** 0.5
    return max(1.0, min(4.0, DIAGONAL_POL * dpi_fisico() / diag_px))


# --------------------------------------------------------------------------------------------
# Rede
# --------------------------------------------------------------------------------------------

class Receptor(threading.Thread):
    """Acha o aparelho, conecta e monta os quadros. Manda para a janela pela fila."""

    def __init__(self, ip_fixo: str | None, fila: queue.Queue):
        super().__init__(daemon=True)
        self.ip_fixo = ip_fixo
        self.fila = fila
        self.parar = False
        self.sock: socket.socket | None = None
        self.trava = threading.Lock()

    def enviar(self, dados: bytes) -> None:
        with self.trava:
            s = self.sock
        if s is None:
            return
        try:
            s.sendall(dados)
        except OSError:
            pass

    def status(self, texto: str) -> None:
        self.fila.put(("status", texto))

    def procurar(self) -> tuple[str, int, str] | None:
        if self.ip_fixo:
            return self.ip_fixo, PORTA_TCP, self.ip_fixo
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", PORTA_UDP))
        s.settimeout(1.0)
        self.status("Procurando o Cardputer na rede (UDP 5150)...")
        try:
            while not self.parar:
                try:
                    dados, (ip, _) = s.recvfrom(256)
                except socket.timeout:
                    continue
                partes = dados.decode("utf-8", "replace").split(" ", 2)
                if len(partes) >= 2 and partes[0] == "AURIUM":
                    return ip, int(partes[1]), partes[2] if len(partes) > 2 else ip
        finally:
            s.close()
        return None

    def run(self) -> None:
        while not self.parar:
            alvo = self.procurar()
            if not alvo:
                return
            ip, porta, nome = alvo
            self.status(f"Conectando em {nome} ({ip})...")
            try:
                self.sessao(ip, porta)
            except (OSError, ConnectionError) as e:
                self.status(f"Conexão perdida ({e}). Tentando de novo...")
            with self.trava:
                self.sock = None
            time.sleep(1.5)

    def sessao(self, ip: str, porta: int) -> None:
        with socket.create_connection((ip, porta), timeout=5) as s:
            s.settimeout(10)
            with self.trava:
                self.sock = s
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            arq = s.makefile("rb", buffering=65536)

            def ler(n: int) -> bytes:
                b = arq.read(n)
                if not b or len(b) < n:
                    raise ConnectionError("o aparelho fechou a conexão")
                return b

            ola = ler(32)
            if ola[:4] != b"AUR1":
                raise ConnectionError("resposta desconhecida")
            w, h = struct.unpack("<HH", ola[4:8])
            nome = ola[8:32].split(b"\0")[0].decode("utf-8", "replace")
            tela = np.zeros((h, w), dtype=">u2")
            self.fila.put(("conectado", f"{nome} ({ip})", w, h))
            quadros, t0 = 0, time.time()
            while not self.parar:
                tipo = ler(1)
                if tipo == b"S":
                    y, fh = ler(2)
                    tela[y:y + fh] = np.frombuffer(ler(w * fh * 2), dtype=">u2").reshape(fh, w)
                elif tipo == b"F":
                    self.fila.put(("quadro", tela.copy()))
                    quadros += 1
                    if time.time() - t0 >= 2:
                        self.fila.put(("fps", quadros / (time.time() - t0)))
                        quadros, t0 = 0, time.time()
                else:
                    raise ConnectionError(f"byte inesperado {tipo!r}")


def rgb565_para_rgb(px: np.ndarray) -> np.ndarray:
    v = px.astype(np.uint16)
    r = ((v >> 11) & 0x1F).astype(np.uint8)
    g = ((v >> 5) & 0x3F).astype(np.uint8)
    b = (v & 0x1F).astype(np.uint8)
    return np.dstack(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))


# --------------------------------------------------------------------------------------------
# Janela
# --------------------------------------------------------------------------------------------

class Janela:
    def __init__(self, raiz: tk.Tk, ip: str | None, escala: float | None):
        self.raiz = raiz
        self.escala_inicial = escala or escala_padrao()
        self.escala = self.escala_inicial
        self.moldura_orig = Image.open(MOLDURA).convert("RGBA")
        self.tela = Image.new("RGB", (240, 135), "black")
        self.conectado_em = ""
        self.fps = 0.0

        raiz.title("M5Remote - Cardputer")
        raiz.configure(bg=FUNDO)
        self.canvas = tk.Canvas(raiz, bg=FUNDO, highlightthickness=0)
        self.canvas.pack()
        self.rotulo = tk.Label(raiz, bg=FUNDO, fg="#cccccc", font=("Segoe UI", 10), anchor="w")
        self.rotulo.pack(fill="x", padx=8, pady=(0, 6))
        self.id_moldura = self.canvas.create_image(0, 0, anchor="nw")
        self.id_tela = self.canvas.create_image(0, 0, anchor="nw")
        self.refazer_moldura()

        # Controle: contagem por posição (o Fn pode vir da seta e do F1 ao mesmo tempo).
        self.apertadas: dict[tuple[int, int], int] = {}
        self.por_codigo: dict[int, list[tuple[int, int]]] = {}  # tecla do PC -> posições
        self.presas: set[tuple[int, int]] = set()               # modificadores presos pelo mouse
        self.clique: list[tuple[int, int]] = []
        self.marcas: dict[tuple[int, int], int] = {}
        raiz.bind("<KeyPress>", self.tecla_pc)
        raiz.bind("<KeyRelease>", self.tecla_pc_solta)
        raiz.bind("<FocusOut>", lambda e: self.soltar_tudo())
        raiz.bind("<MouseWheel>", lambda e: self.mudar_escala(1.1 if e.delta > 0 else 1 / 1.1))
        raiz.bind("<Home>", lambda e: (self.mudar_escala(None), "break")[1])
        self.canvas.bind("<ButtonPress-1>", self.clique_aperta)
        self.canvas.bind("<ButtonRelease-1>", self.clique_solta)
        raiz.protocol("WM_DELETE_WINDOW", self.fechar)

        self.fila: queue.Queue = queue.Queue()
        self.receptor = Receptor(ip, self.fila)
        self.receptor.start()
        raiz.after(15, self.consumir)

    # --- Controle ---------------------------------------------------------------------------

    def apertar(self, pos: tuple[int, int]) -> None:
        n = self.apertadas.get(pos, 0)
        self.apertadas[pos] = n + 1
        if n == 0:
            self.receptor.enviar(bytes((ord("K"), pos[0], pos[1], 1)))
            self.marcar(pos, True)

    def soltar(self, pos: tuple[int, int]) -> None:
        n = self.apertadas.get(pos, 0)
        if n <= 0:
            return
        if n == 1:
            del self.apertadas[pos]
            self.receptor.enviar(bytes((ord("K"), pos[0], pos[1], 0)))
            self.marcar(pos, False)
        else:
            self.apertadas[pos] = n - 1

    def soltar_presas(self) -> None:
        for p in list(self.presas):
            self.presas.discard(p)
            self.soltar(p)

    def soltar_tudo(self) -> None:
        for codigo in list(self.por_codigo):
            for p in reversed(self.por_codigo.pop(codigo)):
                self.soltar(p)
        for p in reversed(self.clique):
            self.soltar(p)
        self.clique = []
        self.soltar_presas()
        for p in list(self.apertadas):
            self.apertadas[p] = 1
            self.soltar(p)
        self.receptor.enviar(b"R")

    def posicoes_do_evento(self, e: tk.Event) -> list[tuple[int, int]] | None:
        if e.keysym in IGNORAR:
            return None
        if e.keysym in ESPECIAIS:
            return list(ESPECIAIS[e.keysym])
        c = e.char if e.char and e.char.isprintable() else ""
        if not c and len(e.keysym) == 1:  # Ctrl/Alt + letra: o char vem como controle
            c = e.keysym
        if c in CARACTERES:
            pos, shift = CARACTERES[c]
            return [SHIFT, pos] if shift else [pos]
        return None

    def tecla_pc(self, e: tk.Event) -> str | None:
        if e.keysym == "Home":
            return None
        if e.keycode in self.por_codigo:  # repetição automática do Windows: o aparelho repete sozinho
            return "break"
        pos = self.posicoes_do_evento(e)
        if not pos:
            return None
        self.por_codigo[e.keycode] = pos
        for p in pos:
            self.apertar(p)
        return "break"

    def tecla_pc_solta(self, e: tk.Event) -> str | None:
        pos = self.por_codigo.pop(e.keycode, None)
        if not pos:
            return None
        for p in reversed(pos):
            self.soltar(p)
        if any(p not in (FN, SHIFT, CTRL, OPT, ALT) for p in pos):
            self.soltar_presas()  # o modificador preso pelo mouse vale para uma tecla só
        return "break"

    def clique_aperta(self, e: tk.Event) -> None:
        self.raiz.focus_set()
        pos = tecla_em(e.x / self.escala, e.y / self.escala)
        if pos is None:
            return
        if pos in PRESAS:
            if pos in self.presas:
                self.presas.discard(pos)
                self.soltar(pos)
            else:
                self.presas.add(pos)
                self.apertar(pos)
            return
        self.clique = [pos]
        self.apertar(pos)

    def clique_solta(self, e: tk.Event) -> None:
        if not self.clique:
            return
        for p in reversed(self.clique):
            self.soltar(p)
        self.clique = []
        self.soltar_presas()

    def marcar(self, pos: tuple[int, int], sim: bool) -> None:
        if not sim:
            i = self.marcas.pop(pos, None)
            if i:
                self.canvas.delete(i)
            return
        if pos in self.marcas:
            return
        e = self.escala
        x = TECLA_X0 + pos[0] * TECLA_PASSO
        y = TECLA_Y[pos[1]]
        self.marcas[pos] = self.canvas.create_rectangle(
            round((x - 3) * e), round((y - 3) * e), round((x + TECLA_W + 3) * e), round((y + TECLA_H + 3) * e),
            outline=COR_APERTADA, width=max(2, round(2 * e)))

    def fechar(self) -> None:
        self.soltar_tudo()
        self.receptor.parar = True
        self.raiz.after(100, self.raiz.destroy)

    def mudar_escala(self, fator: float | None) -> None:
        self.escala = self.escala_inicial if fator is None else max(0.6, min(5.0, self.escala * fator))
        self.refazer_moldura()

    def refazer_moldura(self) -> None:
        e = self.escala
        w, h = self.moldura_orig.size
        tam = (round(w * e), round(h * e))
        fundo = Image.new("RGBA", tam, FUNDO)
        fundo.alpha_composite(self.moldura_orig.resize(tam, Image.Resampling.LANCZOS))
        self.img_moldura = ImageTk.PhotoImage(fundo.convert("RGB"))
        self.canvas.config(width=tam[0], height=tam[1])
        self.canvas.itemconfig(self.id_moldura, image=self.img_moldura)
        self.canvas.coords(self.id_tela, round(TELA_X * e), round(TELA_Y * e))
        self.desenhar_tela()
        self.atualizar_rotulo()
        for p in list(getattr(self, "marcas", {})):  # redesenha as marcas das teclas no tamanho novo
            self.marcar(p, False)
            self.marcar(p, True)

    def desenhar_tela(self) -> None:
        e = self.escala
        tam = (round(TELA_W * e), round(TELA_H * e))
        self.img_tela = ImageTk.PhotoImage(self.tela.resize(tam, Image.Resampling.BILINEAR))
        self.canvas.itemconfig(self.id_tela, image=self.img_tela)

    def atualizar_rotulo(self, status: str | None = None) -> None:
        if status is not None:
            self.status = status
        diag = DIAGONAL_POL * self.escala / self.escala_inicial
        partes = [getattr(self, "status", "")]
        if self.conectado_em:
            partes.append(f"{self.fps:.1f} quadros/s")
        partes.append(f"tela ~{diag:.1f}\" (roda do mouse muda, Home volta)")
        partes.append("F1 fn · Alt/F2 opt · F3 alt")
        self.rotulo.config(text="   ·   ".join(p for p in partes if p))

    def consumir(self) -> None:
        ultimo = None
        try:
            while True:
                msg = self.fila.get_nowait()
                if msg[0] == "quadro":
                    ultimo = msg[1]  # só o mais novo vale a pena desenhar
                elif msg[0] == "status":
                    self.conectado_em = ""
                    self.atualizar_rotulo(msg[1])
                elif msg[0] == "conectado":
                    self.conectado_em = msg[1]
                    self.atualizar_rotulo(f"Conectado: {msg[1]}")
                elif msg[0] == "fps":
                    self.fps = msg[1]
                    self.atualizar_rotulo()
        except queue.Empty:
            pass
        if ultimo is not None:
            self.tela = Image.fromarray(rgb565_para_rgb(ultimo), "RGB")
            self.desenhar_tela()
        self.raiz.after(15, self.consumir)


def main() -> int:
    ap = argparse.ArgumentParser(description="M5Remote: espelho da tela e controle do Cardputer (Aurium OS) pela Wi-Fi")
    ap.add_argument("ip", nargs="?", help="IP do Cardputer (sem ele, acha pelo anúncio UDP)")
    ap.add_argument("--escala", type=float, help="tamanho da imagem (1 = original)")
    a = ap.parse_args()
    if not MOLDURA.exists():
        print(f"falta a imagem {MOLDURA}", file=sys.stderr)
        return 1
    escala_padrao()  # liga o DPI-aware antes de criar a janela
    raiz = tk.Tk()
    Janela(raiz, a.ip, a.escala)
    raiz.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
