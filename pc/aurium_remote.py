"""Aurium Remote: acesso ao Cardputer (Aurium OS) pela internet, estilo AnyDesk.

Cada instalação (o Cardputer com o Aurium, este programa no Windows) tem um ID de 9 dígitos.
No Cardputer, abra o app Aurium Remote: ele mostra o ID e fica esperando. Aqui, digite esse
ID e clique em Conectar; no Cardputer, aceite o pedido. A janela mostra o Cardputer desenhado
com a tela dele ao vivo, e o teclado e o mouse do PC apertam as teclas.

Ao contrário: no Cardputer, "Acessar um PC" com o ID deste PC; aqui aparece o pedido, e
aceito, o Cardputer vê esta tela e controla o mouse e o teclado (faixa vermelha com Encerrar).

Tudo passa pelo servidor intermediário (servidor/, Cloudflare Workers), por wss://.

Uso:
    python aurium_remote.py                       abre a janela principal
    python aurium_remote.py --servidor URL        outro servidor (ex.: ws://127.0.0.1:8787/ws para testes)

Controle (com a janela do Cardputer em foco):
    - o teclado do PC digita no Cardputer (letras, números, símbolos, Enter, Backspace, Tab, Espaço);
    - setas = Fn + ; . , /   ·   Esc = Fn + `   ·   Ctrl = ctrl;
    - F1 = fn   ·   Alt esquerdo ou F2 = opt   ·   F3 = alt;
    - clicar numa tecla da imagem aperta a tecla (segurar o clique = segurar a tecla).
      Aa, ctrl, opt e alt ficam presos com um clique e soltam depois da próxima tecla.
    - o mouse por cima da tela do Cardputer é o mouse dele: esquerdo abre, direito mostra as opções
      ou volta, a roda rola as listas.
Fora da tela, a roda do mouse muda o tamanho; Home volta ao tamanho de 2 polegadas.

Com um Cardputer no cabo USB ou na mesma rede, o programa abre no Início, com a Loja de apps e a
Atualização do sistema (inicio.py e loja.py).

Requer: pip install pillow numpy websockets pyserial esptool cryptography.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import queue
import secrets
import socket
import subprocess
import struct
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import ctypes.wintypes as wt
import hashlib
import hmac
import zlib
import io

import numpy as np
import websockets

import inicio
from PIL import Image, ImageDraw, ImageGrab, ImageTk

SERVIDOR = "wss://aurium-remote.roothubsoftwares.workers.dev/ws"
_APPDATA = Path(os.environ.get("APPDATA", Path.home()))
CONFIG = _APPDATA / "Aurium Remote" / "config.json"
CONFIG_ANTIGA = _APPDATA / "M5Remote" / "config.json"  # nome antigo do programa
AZUL = "#008EB5"

AQUI = Path(__file__).resolve().parent
MOLDURA = AQUI / "cardputer.png"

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



def rgb565_para_rgb(px: np.ndarray) -> np.ndarray:
    v = px.astype(np.uint16)
    r = ((v >> 11) & 0x1F).astype(np.uint8)
    g = ((v >> 5) & 0x3F).astype(np.uint8)
    b = (v & 0x1F).astype(np.uint8)
    return np.dstack(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))


def formatar_id(i: str) -> str:
    return f"{i[0:3]} {i[3:6]} {i[6:9]}" if len(i) == 9 else i


# --------------------------------------------------------------------------------------------
# Configuração: ID deste PC (com o segredo que prende o ID a ele) e as conexões recentes
# --------------------------------------------------------------------------------------------

def carregar_config() -> dict:
    if not CONFIG.exists() and CONFIG_ANTIGA.exists():
        # Leva o ID e as conexões recentes da pasta antiga (M5Remote) para a nova.
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_bytes(CONFIG_ANTIGA.read_bytes())
        try:
            CONFIG_ANTIGA.unlink()
            CONFIG_ANTIGA.parent.rmdir()
        except OSError:
            pass
    try:
        c = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    if not (isinstance(c.get("id"), str) and len(c["id"]) == 9 and c["id"].isdigit() and len(c.get("segredo", "")) >= 32):
        c["id"] = str(100_000_000 + secrets.randbelow(900_000_000))
        c["segredo"] = secrets.token_hex(16)
    c.setdefault("recentes", [])
    c.setdefault("chaves", {})  # id do Cardputer -> chave (ele aceitou este PC uma vez)
    salvar_config(c)
    return c


def salvar_config(c: dict) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(c, indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------------------------
# Rede: WebSocket com o servidor, numa thread com o asyncio. Fala com a janela por filas.
# --------------------------------------------------------------------------------------------

class Rede(threading.Thread):
    def __init__(self, url: str, cfg: dict, fila: queue.Queue):
        super().__init__(daemon=True)
        self.url, self.cfg, self.fila = url, cfg, fila
        self.loop: asyncio.AbstractEventLoop | None = None
        self.ws = None
        self.tela: np.ndarray | None = None
        self.compartilhar: "Compartilhamento | None" = None  # este PC sendo visto pelo Cardputer
        self.com = ""  # o Cardputer que este PC está acessando agora

    # chamadas da janela (outra thread)
    def mandar_json(self, obj: dict) -> None:
        self._mandar(json.dumps(obj))

    def mandar_bytes(self, b: bytes) -> None:
        self._mandar(b)

    def _mandar(self, m) -> None:
        if self.loop and self.ws:
            asyncio.run_coroutine_threadsafe(self._enviar(m), self.loop)

    async def _enviar(self, m) -> None:
        try:
            if self.ws:
                await self.ws.send(m)
        except Exception:
            pass

    def run(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.loop.run_until_complete(self.principal())

    async def principal(self) -> None:
        espera = 1
        while True:
            self.fila.put(("rede", "conectando"))
            try:
                async with websockets.connect(self.url, ping_interval=20, max_size=4 * 1024 * 1024) as ws:
                    self.ws = ws
                    await ws.send(json.dumps({"t": "ola", "id": self.cfg["id"], "segredo": self.cfg["segredo"],
                                              "tipo": "pc", "nome": os.environ.get("COMPUTERNAME", "PC")[:32]}))
                    espera = 1
                    async for m in ws:
                        if isinstance(m, bytes):
                            c = self.compartilhar
                            if c is not None:
                                c.entrada(m)
                            else:
                                self.binario(m)
                        else:
                            try:
                                d = json.loads(m)
                            except ValueError:
                                continue
                            if d.get("t") == "erro" and d.get("motivo") == "id_em_uso":
                                # O ID sorteado já é de outro aparelho: sorteia outro.
                                self.cfg["id"] = str(100_000_000 + secrets.randbelow(900_000_000))
                                self.cfg["segredo"] = secrets.token_hex(16)
                                salvar_config(self.cfg)
                                break
                            if d.get("t") in ("sessao", "fim"):
                                self.com = str(d.get("com", "")) if d.get("papel") == "controla" else ""
                            if d.get("t") == "sessao" and d.get("papel") != "controla":
                                # Já aqui, e não na janela: o 'E' do Cardputer vem logo em seguida.
                                d["_c"] = self.compartilhar = Compartilhamento(
                                    self, lambda: self.fila.put(("esgotado",)))
                            self.fila.put(("msg", d))
            except Exception as e:
                self.fila.put(("rede", f"erro: {e}"))
            self.ws = None
            await asyncio.sleep(espera)
            espera = min(espera * 2, 15)

    def binario(self, m: bytes) -> None:
        """Uma volta pela tela: 'I' w h (opcional), faixas 'S' y h modo n dados, e 'F'."""
        i, n = 0, len(m)
        while i < n:
            c = m[i]
            if c == ord("I"):
                w, h = struct.unpack_from("<HH", m, i + 1)
                self.tela = np.zeros((h, w), dtype=">u2")
                i += 5
            elif c == ord("S"):
                y, fh, modo = m[i + 1], m[i + 2], m[i + 3]
                (tam,) = struct.unpack_from("<H", m, i + 4)
                dados = m[i + 6:i + 6 + tam]
                i += 6 + tam
                if self.tela is None:
                    continue
                w = self.tela.shape[1]
                if modo == 0:
                    px = np.frombuffer(dados, dtype=">u2")
                else:
                    r = np.frombuffer(dados, dtype=np.uint8).reshape(-1, 3)
                    px = np.repeat(r[:, 1:].copy().view(">u2").reshape(-1), r[:, 0])
                if px.size == w * fh:
                    self.tela[y:y + fh] = px.reshape(fh, w)
            elif c == ord("F"):
                if self.tela is not None:
                    self.fila.put(("quadro", self.tela.copy()))
                i += 1
            elif c == ord("N") and n == 17:
                # Computador seguro: o Cardputer pede a prova da chave antes de mostrar a tela.
                # Sem a chave (32 zeros), ele pergunta à pessoa.
                chave = self.cfg["chaves"].get(self.com)
                prova = hmac.new(bytes.fromhex(chave), ("pc-net" + m[1:].hex() + self.com).encode(),
                                 hashlib.sha256).digest() if chave else bytes(32)
                self.mandar_bytes(b"H" + prova)
                break
            elif c == ord("P") and n - i >= 33:
                # O Cardputer marcou este PC como seguro: a chave para entrar depois sem o
                # pop-up, pela rede local, pelo cabo USB ou pela internet.
                self.fila.put(("chave", m[i + 1:i + 33].hex()))
                i += 33
            else:
                break


# --------------------------------------------------------------------------------------------
# Este PC visto pelo Cardputer: tela em JPEG de 240x135 e entradas pelo SendInput
# --------------------------------------------------------------------------------------------

user32 = ctypes.windll.user32
ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _UNION)]


def _enviar_entradas(*entradas: _INPUT) -> None:
    arr = (_INPUT * len(entradas))(*entradas)
    user32.SendInput(len(entradas), arr, ctypes.sizeof(_INPUT))


def _tecla(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    i = _INPUT(type=1)
    i.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def _mouse(flags: int, dados: int = 0) -> _INPUT:
    i = _INPUT(type=0)
    i.u.mi = _MOUSEINPUT(0, 0, ctypes.c_uint32(dados).value, flags, 0, 0)
    return i


KEYUP, UNICODE, EXTENDED = 0x2, 0x4, 0x1
ESTENDIDAS = {0x25, 0x26, 0x27, 0x28, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x2D}
BOTOES = {1: (0x2, 0x4), 2: (0x8, 0x10), 3: (0x20, 0x40)}  # esquerdo, direito, rodinha: (aperta, solta)


class _DEVMODEW(ctypes.Structure):
    _fields_ = [("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
                ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
                ("dmPositionX", wt.LONG), ("dmPositionY", wt.LONG), ("dmDisplayOrientation", wt.DWORD),
                ("dmDisplayFixedOutput", wt.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                ("dmFormName", wt.WCHAR * 32), ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD),
                ("dmPelsWidth", wt.DWORD), ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD),
                ("dmDisplayFrequency", wt.DWORD), ("dmICMMethod", wt.DWORD), ("dmICMIntent", wt.DWORD),
                ("dmMediaType", wt.DWORD), ("dmDitherType", wt.DWORD), ("dmReserved1", wt.DWORD),
                ("dmReserved2", wt.DWORD), ("dmPanningWidth", wt.DWORD), ("dmPanningHeight", wt.DWORD)]


def _modo(i: int) -> _DEVMODEW | None:
    dm = _DEVMODEW()
    dm.dmSize = ctypes.sizeof(_DEVMODEW)
    return dm if user32.EnumDisplaySettingsW(None, ctypes.c_uint32(i).value, ctypes.byref(dm)) else None


def escolher_resolucao() -> _DEVMODEW | None:
    """O modo de vídeo para o Cardputer ver este PC: 16:9 como a tela dele (240x135), perto
    de 1280x720; sem nenhum 16:9, perto de 1280x800. Só se for menor que o de agora."""
    atual = _modo(-1)  # ENUM_CURRENT_SETTINGS
    if atual is None:
        return None
    modos, i = [], 0
    while (m := _modo(i)) is not None:
        i += 1
        if m.dmBitsPerPel == atual.dmBitsPerPel and m.dmPelsWidth < atual.dmPelsWidth and m.dmPelsWidth >= 1024:
            modos.append(m)
    def nota(m: _DEVMODEW, w: int, h: int):
        return (abs(m.dmPelsWidth - w), m.dmDisplayFrequency != atual.dmDisplayFrequency, -m.dmDisplayFrequency)
    for w, h in ((1280, 720), (1280, 800)):
        ok = [m for m in modos if m.dmPelsWidth * h == m.dmPelsHeight * w]
        if ok:
            return min(ok, key=lambda m: nota(m, w, h))
    return None


def trocar_resolucao(dm: _DEVMODEW) -> bool:
    dm.dmFields = 0x40000 | 0x80000 | 0x100000 | 0x400000  # bits, largura, altura, frequência
    # CDS_FULLSCREEN: troca só enquanto este programa estiver aberto. Se ele fechar ou cair,
    # o Windows volta sozinho para a resolução de antes.
    return user32.ChangeDisplaySettingsW(ctypes.byref(dm), 4) == 0


def voltar_resolucao() -> None:
    user32.ChangeDisplaySettingsW(None, 0)


class Compartilhamento:
    """Manda a tela deste PC ao Cardputer e aplica o que vem dele (core/m5remote.h)."""

    W, H = 240, 135

    ESPERA_MAX = 60  # segundos sem nada do Cardputer: encerra e devolve a tela do PC
    MANTER = 5       # manda um quadro pelo menos a cada 5 s, para o Cardputer responder
    ESPERA_MODO = 3  # segundos à espera do 'E'; sem ele (Aurium antigo), manda a tela
    SOLTAR = 6       # só teclado e mouse: sem notícia por esse tempo, solta os botões

    def __init__(self, rede: Rede, ao_esgotar):
        self.rede = rede
        self.ao_esgotar = ao_esgotar
        self.zoom = 2               # 4x, com o ponteiro no meio (o Cardputer começa igual)
        self.visto_em = time.time() # última mensagem do Cardputer
        self.so_entrada: bool | None = None  # 'E' do Cardputer: True = só teclado e mouse
        self.modo_dito = threading.Event()
        self.trava = threading.Lock()
        self.resolucao_trocada = False
        self.liberado = True        # o Cardputer desenhou o último quadro ('A')
        self.enviado_em = 0.0
        self.ultimo = b""
        self.parar = False
        self.segurando: set[int] = set()
        self.escala = 1.0           # pixels da tela do M5 por pixel do PC (último quadro)
        threading.Thread(target=self.laco, daemon=True).start()

    def encerrar(self) -> None:
        with self.trava:
            self.parar = True
            if self.resolucao_trocada:
                self.resolucao_trocada = False
                voltar_resolucao()
        self.modo_dito.set()
        self.soltar_botoes()  # não deixa botão preso

    # --- tela --------------------------------------------------------------------------
    def capturar(self) -> bytes:
        img = ImageGrab.grab()
        sw, sh = img.size
        cur = wt.POINT()
        user32.GetCursorPos(ctypes.byref(cur))
        px, py = cur.x, cur.y
        base = min(self.W / sw, self.H / sh)
        esc = base * (2 ** self.zoom)
        if self.zoom == 0:  # a tela inteira
            rw, rh = min(sw, self.W / esc), min(sh, self.H / esc)
            x0 = min(max(px - rw / 2, 0), sw - rw)
            y0 = min(max(py - rh / 2, 0), sh - rh)
        else:  # o ponteiro fica no meio e a tela anda por trás (fora dela, preto)
            rw, rh = self.W / esc, self.H / esc
            x0, y0 = px - rw / 2, py - rh / 2
        recorte = img.crop((round(x0), round(y0), round(x0 + rw), round(y0 + rh)))
        ow, oh = round(rw * esc), round(rh * esc)
        recorte = recorte.resize((max(1, ow), max(1, oh)), Image.Resampling.LANCZOS)
        quadro = Image.new("RGB", (self.W, self.H), "black")
        ox, oy = (self.W - ow) // 2, (self.H - oh) // 2
        quadro.paste(recorte, (ox, oy))
        # Ponteiro (a captura do Windows não traz o cursor).
        mx, my = ox + (px - x0) * esc, oy + (py - y0) * esc
        seta = [(mx, my), (mx, my + 11), (mx + 3, my + 8), (mx + 6, my + 13), (mx + 8, my + 12), (mx + 5, my + 7), (mx + 9, my + 7)]
        d = ImageDraw.Draw(quadro)
        d.polygon(seta, fill="white", outline="black")
        self.escala = esc
        for q in (70, 55, 40, 25):
            buf = io.BytesIO()
            quadro.save(buf, "JPEG", quality=q, optimize=True)
            if buf.tell() < 30000:
                return buf.getvalue()
        return buf.getvalue()

    def so_teclado_e_mouse(self) -> None:
        """Nada de captura nem de trocar a resolução: só vigia se o Cardputer continua ali."""
        self.escala = 1080 / max(1080, user32.GetSystemMetrics(1))  # monitor maior, ponteiro mais rápido
        while not self.parar:
            calado = time.time() - self.visto_em
            if calado > self.SOLTAR:
                self.soltar_botoes()
            if calado > self.ESPERA_MAX:
                self.ao_esgotar()
                return
            time.sleep(0.5)

    def soltar_botoes(self) -> None:
        for b in list(self.segurando):
            self.segurando.discard(b)
            _enviar_entradas(_mouse(BOTOES[b][1]))

    def laco(self) -> None:
        self.modo_dito.wait(self.ESPERA_MODO)
        if self.so_entrada:
            self.so_teclado_e_mouse()
            return
        dm = escolher_resolucao()
        with self.trava:
            if self.parar:
                return
            self.resolucao_trocada = dm is not None and trocar_resolucao(dm)
        if self.resolucao_trocada:
            time.sleep(1.0)  # o monitor leva um tempo para trocar
        while not self.parar:
            if not self.liberado and time.time() - self.enviado_em > 3:
                self.liberado = True  # o 'A' se perdeu
            if not self.liberado:
                time.sleep(0.01)
                continue
            t0 = time.time()
            try:
                jpg = self.capturar()
            except Exception:
                time.sleep(0.5)
                continue
            if time.time() - self.visto_em > self.ESPERA_MAX:
                self.ao_esgotar()
                return
            h = hashlib.sha1(jpg).digest()
            if h != self.ultimo or time.time() - self.enviado_em > self.MANTER:
                self.ultimo = h
                self.liberado = False
                self.enviado_em = time.time()
                self.rede.mandar_bytes(b"J" + jpg)
            time.sleep(max(0.0, 0.12 - (time.time() - t0)))  # até ~8 quadros por segundo

    # --- entradas ----------------------------------------------------------------------
    def entrada(self, m: bytes) -> None:
        if self.parar or not m:
            return
        self.visto_em = time.time()
        c = m[0]
        if c == ord("A"):
            self.liberado = True
        elif c == ord("P"):  # o Cardputer mede a ida e volta da conexão
            self.rede.mandar_bytes(m)
        elif c == ord("E") and len(m) >= 2:
            if not self.modo_dito.is_set():
                self.so_entrada = m[1] == 1
                self.modo_dito.set()
        elif c == ord("C") and len(m) >= 2:
            for ch in m[1:].decode("utf-8", "replace"):
                _enviar_entradas(_tecla(scan=ord(ch), flags=UNICODE), _tecla(scan=ord(ch), flags=UNICODE | KEYUP))
        elif c == ord("V") and len(m) >= 4:
            vk, ctrl, alt = m[1], m[2], m[3]
            ext = EXTENDED if vk in ESTENDIDAS else 0
            seq = []
            if ctrl:
                seq.append(_tecla(0x11))
            if alt:
                seq.append(_tecla(0x12))
            seq += [_tecla(vk, flags=ext), _tecla(vk, flags=ext | KEYUP)]
            if alt:
                seq.append(_tecla(0x12, flags=KEYUP))
            if ctrl:
                seq.append(_tecla(0x11, flags=KEYUP))
            _enviar_entradas(*seq)
        elif c == ord("M") and len(m) >= 5:
            dx, dy = struct.unpack_from("<hh", m, 1)
            p = wt.POINT()
            user32.GetCursorPos(ctypes.byref(p))
            e = max(self.escala, 1e-3)
            user32.SetCursorPos(round(p.x + dx / e), round(p.y + dy / e))
        elif c == ord("B") and len(m) >= 3:
            b, acao = m[1], m[2]
            if b not in BOTOES:
                return
            down, up = BOTOES[b]
            if acao == 1:
                self.segurando.add(b)
                _enviar_entradas(_mouse(down))
            elif acao == 0:
                self.segurando.discard(b)
                _enviar_entradas(_mouse(up))
            else:
                for _ in range(2 if acao == 3 else 1):
                    _enviar_entradas(_mouse(down), _mouse(up))
        elif c == ord("W") and len(m) >= 2:
            n = struct.unpack_from("<b", m, 1)[0]
            _enviar_entradas(_mouse(0x800, 120 * n))
        elif c == ord("Z") and len(m) >= 2:
            self.zoom = max(0, min(3, m[1]))


# --------------------------------------------------------------------------------------------
# Janela do Cardputer
# --------------------------------------------------------------------------------------------

class Visualizador:
    """Janela com o desenho do Cardputer e a tela dele ao vivo; teclado e mouse controlam."""

    def __init__(self, mestre: tk.Tk, titulo: str, enviar, ao_fechar):
        self.enviar = enviar          # manda bytes ao aparelho (pela sessão)
        self.ao_fechar = ao_fechar
        self.raiz = raiz = tk.Toplevel(mestre)
        self.escala_inicial = escala_padrao()
        self.escala = self.escala_inicial
        self.moldura_orig = Image.open(MOLDURA).convert("RGBA")
        self.tela = Image.new("RGB", (240, 135), "black")
        self.conectado_em = ""
        self.fps = 0.0

        raiz.title(f"Aurium Remote - {titulo}")
        raiz.configure(bg=FUNDO)
        self.canvas = tk.Canvas(raiz, bg=FUNDO, highlightthickness=0)
        self.ox = self.oy = 0         # canto do desenho no canvas (ele fica centralizado)
        self.titulo = f"Aurium Remote - {titulo}"
        self.maximizada = False
        self.ajuste = None            # "after" do ajuste ao tamanho da janela
        self.rotulo = tk.Label(raiz, bg=FUNDO, fg="#cccccc", font=("Segoe UI", 10), anchor="w")
        self.rotulo.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        self.canvas.pack(fill="both", expand=True)
        self.id_moldura = self.canvas.create_image(0, 0, anchor="nw")
        self.id_tela = self.canvas.create_image(0, 0, anchor="nw")
        w, h = self.moldura_orig.size
        self.canvas.config(width=round(w * self.escala), height=round(h * self.escala))
        raiz.minsize(round(w * 0.5), round(h * 0.5))
        self.refazer_moldura()
        # O desenho sempre ocupa a janela toda, sem distorcer (arrastando a borda ou maximizando).
        self.canvas.bind("<Configure>", self.janela_mudou)

        # Controle: contagem por posição (o Fn pode vir da seta e do F1 ao mesmo tempo).
        self.apertadas: dict[tuple[int, int], int] = {}
        self.por_codigo: dict[int, list[tuple[int, int]]] = {}  # tecla do PC -> posições
        self.presas: set[tuple[int, int]] = set()               # modificadores presos pelo mouse
        self.clique: list[tuple[int, int]] = []
        self.marcas: dict[tuple[int, int], int] = {}
        raiz.bind("<KeyPress>", self.tecla_pc)
        raiz.bind("<KeyRelease>", self.tecla_pc_solta)
        raiz.bind("<FocusOut>", lambda e: self.soltar_tudo())
        raiz.bind("<MouseWheel>", self.roda)
        raiz.bind("<Home>", lambda e: (self.mudar_escala(None), "break")[1])
        self.canvas.bind("<ButtonPress-1>", self.clique_aperta)
        self.canvas.bind("<ButtonRelease-1>", self.clique_solta)
        # O mouse por cima da tela é o mouse do Cardputer.
        self.rato: tuple[int, int] | None = None   # onde ele está na tela do Cardputer
        self.rato_enviado: tuple[int, int] | None = None
        self.rato_botoes = 0                       # 1 esquerdo, 2 direito
        self.rato_espera = None                    # "after" do próximo aviso de movimento
        self.canvas.bind("<Motion>", self.rato_move)
        self.canvas.bind("<Leave>", self.rato_sai)
        self.canvas.bind("<ButtonPress-3>", lambda e: self.rato_botao(e, 2, True))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self.rato_botao(e, 2, False))
        raiz.protocol("WM_DELETE_WINDOW", self.fechar)
        self.status = "Conectado: " + titulo
        self.conectado_em = titulo
        self.quadros, self.t_fps = 0, time.time()
        self.atualizar_rotulo()
        raiz.focus_force()

    # --- Controle ---------------------------------------------------------------------------

    def apertar(self, pos: tuple[int, int]) -> None:
        n = self.apertadas.get(pos, 0)
        self.apertadas[pos] = n + 1
        if n == 0:
            self.enviar(bytes((ord("K"), pos[0], pos[1], 1)))
            self.marcar(pos, True)

    def soltar(self, pos: tuple[int, int]) -> None:
        n = self.apertadas.get(pos, 0)
        if n <= 0:
            return
        if n == 1:
            del self.apertadas[pos]
            self.enviar(bytes((ord("K"), pos[0], pos[1], 0)))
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
        if self.rato_botoes:
            self.rato_botoes = 0
            self.rato_manda()
        self.enviar(b"R")

    # --- O mouse na tela do Cardputer -------------------------------------------------------

    RATO_MS = 40  # no máximo um aviso de movimento a cada tanto

    def ponto_na_tela(self, x: float, y: float, prender: bool = False) -> tuple[int, int] | None:
        """O ponto da tela do Cardputer (240x135) sob o mouse; fora dela, None ou a beirada."""
        e = self.escala  # as mesmas contas de refazer_moldura e desenhar_tela
        px = int((x - self.ox - round(TELA_X * e)) * 240 // round(TELA_W * e))
        py = int((y - self.oy - round(TELA_Y * e)) * 135 // round(TELA_H * e))
        if 0 <= px < 240 and 0 <= py < 135:
            return px, py
        return (min(max(px, 0), 239), min(max(py, 0), 134)) if prender else None

    def rato_manda(self, roda: int = 0) -> None:
        if self.rato_espera is not None:
            self.raiz.after_cancel(self.rato_espera)
            self.rato_espera = None
        x, y = self.rato or (255, 255)
        self.rato_enviado = self.rato
        self.enviar(struct.pack("<cBBBb", b"U", x, y, self.rato_botoes, roda))

    def rato_atrasado(self) -> None:
        self.rato_espera = None
        if self.rato != self.rato_enviado:
            self.rato_manda()

    def rato_move(self, e: tk.Event) -> None:
        if self.clique:
            return  # segurando uma tecla do desenho
        self.rato = self.ponto_na_tela(e.x, e.y, bool(self.rato_botoes))
        if self.rato is None:
            if self.rato_enviado is not None:
                self.rato_manda()
        elif self.rato != self.rato_enviado and self.rato_espera is None:
            self.rato_espera = self.raiz.after(self.RATO_MS, self.rato_atrasado)

    def rato_sai(self, _=None) -> None:
        if not self.rato_botoes:
            self.rato = None
            if self.rato_enviado is not None:
                self.rato_manda()

    def rato_botao(self, e: tk.Event, botao: int, aperta: bool) -> bool:
        """Um botão por cima da tela do Cardputer. False: o clique não é dela."""
        if aperta:
            ponto = self.ponto_na_tela(e.x, e.y)
            if ponto is None:
                return False
            self.raiz.focus_set()
            self.rato = ponto
            self.rato_botoes |= botao
        else:
            if not self.rato_botoes & botao:
                return False
            self.rato = self.ponto_na_tela(e.x, e.y, True)
            self.rato_botoes &= ~botao
        self.rato_manda()
        if not aperta:
            self.rato_move(e)  # soltou fora da tela: o mouse saiu dela
        return True

    def roda(self, e: tk.Event) -> None:
        ponto = self.ponto_na_tela(e.x_root - self.canvas.winfo_rootx(), e.y_root - self.canvas.winfo_rooty())
        if ponto is None:
            self.mudar_escala(1.1 if e.delta > 0 else 1 / 1.1)
            return
        self.rato = ponto
        self.rato_manda(max(-4, min(4, round(e.delta / 120) or (1 if e.delta > 0 else -1))))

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
        if self.rato_botao(e, 1, True):
            return
        pos = tecla_em((e.x - self.ox) / self.escala, (e.y - self.oy) / self.escala)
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
        if self.rato_botao(e, 1, False):
            return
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
            self.ox + round((x - 3) * e), self.oy + round((y - 3) * e),
            self.ox + round((x + TECLA_W + 3) * e), self.oy + round((y + TECLA_H + 3) * e),
            outline=COR_APERTADA, width=max(2, round(2 * e)))

    def fechar(self) -> None:
        self.soltar_tudo()
        self.ao_fechar()
        self.raiz.destroy()

    def mudar_escala(self, fator: float | None) -> None:
        """Muda o tamanho da janela; o desenho acompanha (janela_mudou). None = tamanho real."""
        if self.raiz.state() == "zoomed":
            if fator is not None:
                return  # maximizada, o desenho já ocupa tudo
            self.raiz.state("normal")
            self.raiz.update_idletasks()
        w, h = self.moldura_orig.size
        extra = self.rotulo.winfo_reqheight() + 6
        e = self.escala_inicial if fator is None else max(0.6, self.escala * fator)
        e = min(e, self.raiz.winfo_screenwidth() / w, (self.raiz.winfo_screenheight() - extra - 90) / h)
        self.raiz.geometry(f"{round(w * e)}x{round(h * e) + extra}")

    def janela_mudou(self, _=None) -> None:
        if self.ajuste is None:  # junta os avisos de quem está arrastando a borda
            self.ajuste = self.raiz.after(40, self.ajustar)

    def ajustar(self) -> None:
        self.ajuste = None
        cheia = self.raiz.state() == "zoomed"
        if cheia != self.maximizada:
            self.maximizada = cheia
            if cheia:  # maximizada: a linha de baixo some e o status vai para o título
                self.rotulo.pack_forget()
            else:
                self.rotulo.pack(side="bottom", fill="x", padx=8, pady=(0, 6), before=self.canvas)
            self.raiz.update_idletasks()
        w, h = self.moldura_orig.size
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 50 or ch < 50:
            return
        self.escala = min(cw / w, ch / h)
        self.ox = (cw - round(w * self.escala)) // 2
        self.oy = (ch - round(h * self.escala)) // 2
        self.refazer_moldura()

    def refazer_moldura(self) -> None:
        e = self.escala
        w, h = self.moldura_orig.size
        tam = (round(w * e), round(h * e))
        fundo = Image.new("RGBA", tam, FUNDO)
        fundo.alpha_composite(self.moldura_orig.resize(tam, Image.Resampling.LANCZOS))
        self.img_moldura = ImageTk.PhotoImage(fundo.convert("RGB"))
        self.canvas.itemconfig(self.id_moldura, image=self.img_moldura)
        self.canvas.coords(self.id_moldura, self.ox, self.oy)
        self.canvas.coords(self.id_tela, self.ox + round(TELA_X * e), self.oy + round(TELA_Y * e))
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
        partes.append(f"tela ~{diag:.1f}\" (roda fora da tela muda, Home volta)")
        partes.append("F1 fn · Alt/F2 opt · F3 alt")
        self.rotulo.config(text="   ·   ".join(p for p in partes if p))
        self.raiz.title(self.titulo + (f" - {self.fps:.1f} quadros/s" if self.maximizada else ""))

    def quadro(self, tela: np.ndarray) -> None:
        self.tela = Image.fromarray(rgb565_para_rgb(tela), "RGB")
        self.desenhar_tela()
        self.quadros += 1
        if time.time() - self.t_fps >= 2:
            self.fps = self.quadros / (time.time() - self.t_fps)
            self.quadros, self.t_fps = 0, time.time()
            self.atualizar_rotulo()


# --------------------------------------------------------------------------------------------
# Janela principal (estilo AnyDesk)
# --------------------------------------------------------------------------------------------

MOTIVOS = {
    "offline": "Esse aparelho não está disponível. No Cardputer, abra o app Aurium Remote.",
    "ocupado": "Esse aparelho já está numa sessão.",
    "invalido": "ID inválido.",
    "voce_mesmo": "Esse é o ID deste PC.",
}


# --- Cardputers na mesma rede ---------------------------------------------------------------
PORTA_AVISO = 41930  # o Cardputer manda o ID por broadcast UDP com o app aberto (core/m5remote.cpp)


def ouvir_vizinhos(fila: queue.Queue) -> None:
    """Escuta os avisos dos Cardputers da mesma rede e manda ("vizinho", id, nome) à fila."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", PORTA_AVISO))
    except OSError:
        return  # a porta está ocupada (outro Aurium Remote aberto): fica sem a lista
    while True:
        try:
            dados, (ip, _) = s.recvfrom(512)
            d = json.loads(dados.decode("utf-8"))
        except (OSError, ValueError):
            continue
        ident, nome = str(d.get("id", "")), str(d.get("nome", ""))[:32]
        lan = d.get("lan") if isinstance(d.get("lan"), int) else 0
        if d.get("aurium_remote") == 1 and len(ident) == 9 and ident.isdigit():
            fila.put(("vizinho", ident, nome, ip, lan))


# --- Cardputer no cabo USB, parado no modo de gravar firmware -------------------------------
VID_ESPRESSIF = 0x303A


def _esptool(porta: str, depois: str) -> bool:
    """Fala com o carregador da ROM sem resetar antes. True = respondeu (modo de gravar)."""
    try:
        r = subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32s3", "--port", porta,
                            "--before", "no_reset", "--after", depois, "chip_id"],
                           capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _responde_shell(porta: str) -> bool | tuple | None:
    """O Aurium está rodando? (id, nome) se ele disse quem é, True se só respondeu, False se
    ficou mudo, None se a porta está ocupada."""
    import serial
    sp = serial.Serial()
    sp.port, sp.baudrate, sp.timeout = porta, 115200, 0.2
    sp.dtr = sp.rts = False  # não reseta o aparelho ao abrir
    try:
        sp.open()
    except (serial.SerialException, OSError):
        return None
    try:
        sp.reset_input_buffer()
        sp.write(b"\r\nremote quem\r\n")
        fim, lido = time.time() + 1.5, b""
        while time.time() < fim:
            lido += sp.read(256)
            for linha in lido.split(b"\n"):
                partes = linha.strip().decode("utf-8", "replace").split(" ", 2)
                if len(partes) >= 2 and partes[0] == "aurium-remote" and len(partes[1]) == 9 and partes[1].isdigit():
                    return partes[1], partes[2] if len(partes) > 2 else ""
        return True if lido else False
    finally:
        sp.close()


def vigiar_usb(fila: queue.Queue) -> None:
    """Olha as portas USB do PC. Um Cardputer que aparece e não responde ao shell, mas responde
    ao carregador da ROM, está parado no modo de gravar: manda ("modo_gravar", porta) à fila."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return  # sem o pyserial
    try:
        import esptool  # noqa: F401  (só confere se existe)
    except ImportError:
        return
    vistas: dict[str, float] = {}  # porta -> quando apareceu (0 = já conferida)
    while True:
        agora = time.time()
        portas = {p.device for p in list_ports.comports() if p.vid == VID_ESPRESSIF}
        for p in list(vistas):
            if p not in portas:
                del vistas[p]
                fila.put(("usb_saiu", p))
        for p in portas:
            vistas.setdefault(p, agora)
        for p, quando in list(vistas.items()):
            if not quando or agora - quando < 3:  # espera o boot terminar
                continue
            if p in USB_OCUPADAS:
                continue
            vistas[p] = 0
            r = _responde_shell(p)
            if isinstance(r, tuple):
                fila.put(("usb", p, r[0], r[1]))
            elif r is False and _esptool(p, "no_reset"):
                fila.put(("modo_gravar", p))
            elif r is False:
                # Não respondeu a nada: limpa a linha do shell (o esptool mandou bytes).
                try:
                    import serial
                    with serial.Serial(p, 115200, timeout=0.2) as sp:
                        sp.write(b"\r\n")
                except Exception:
                    pass
        time.sleep(2)


USB_OCUPADAS: set[str] = set()  # portas com uma sessão local aberta (o vigia não mexe)


# --- Sessão local (rede local ou cabo), só com a chave de um Cardputer que aceitou este PC -----
PORTA_LAN = 41931


def cobs_codificar(dados: bytes) -> bytes:
    saida, bloco = bytearray(), bytearray()
    for b in dados:
        if b == 0:
            saida.append(len(bloco) + 1); saida += bloco; bloco.clear()
        else:
            bloco.append(b)
            if len(bloco) == 254:
                saida.append(255); saida += bloco; bloco.clear()
    saida.append(len(bloco) + 1); saida += bloco
    return bytes(saida)


def cobs_decodificar(dados: bytes) -> bytes | None:
    saida, i, n = bytearray(), 0, len(dados)
    while i < n:
        code = dados[i]
        i += 1
        if code == 0 or i + code - 1 > n:
            return None
        saida += dados[i:i + code - 1]
        i += code - 1
        if code < 255 and i < n:
            saida.append(0)
    return bytes(saida)


def pacote(opcode: int, dados: bytes, fin: bool = True) -> bytes:
    corpo = bytes([opcode | (0x80 if fin else 0)]) + dados
    corpo += struct.pack("<I", zlib.crc32(corpo) & 0xFFFFFFFF)
    return b"\x00" + cobs_codificar(corpo) + b"\x00"


class SessaoLocal(threading.Thread):
    """Vê e controla um Cardputer autorizado pela rede local (TCP) ou pelo cabo (serial)."""
    VERSAO_MINIMA = 1  # do protocolo local, no "aurium" do Cardputer

    def __init__(self, fila: queue.Queue, cfg: dict, m5: str, chave: str | None, lan: tuple | None = None,
                 usb: str | None = None):
        super().__init__(daemon=True)
        # Sem chave só pelo cabo: o Cardputer pergunta no pop-up e, aceito, manda a chave ('P').
        self.fila, self.cfg, self.m5 = fila, cfg, m5
        self.chave = bytes.fromhex(chave) if chave else None
        self.lan, self.usb = lan, usb
        self.tela: np.ndarray | None = None
        self.nome = ""
        self.parar = False
        self.trava = threading.Lock()
        self.conn = None
        self.aberta = False
        self.pediu_x = 0.0

    @property
    def caminho(self) -> str:
        return "cabo USB" if self.usb else "rede local"

    # envio (de qualquer thread)
    def _escrever(self, b: bytes) -> None:
        with self.trava:
            if self.conn is None:
                return
            try:
                if self.usb:
                    self.conn.write(b)
                else:
                    self.conn.sendall(b)
            except Exception:
                self.parar = True

    def mandar_bytes(self, b: bytes) -> None:
        self._escrever(pacote(0x2, b))

    def mandar_json(self, d: dict) -> None:
        self._escrever(pacote(0x1, json.dumps(d).encode()))

    def fechar(self) -> None:
        if self.aberta:
            self.mandar_json({"t": "fim"})
        self.parar = True

    # o que muda no modo central (SessaoCentral)
    def _auth(self, nonce_a: str, nonce_p: str) -> dict:
        h = hmac.new(self.chave, ("pc" + nonce_a + nonce_p).encode(), hashlib.sha256).hexdigest() if self.chave else ""
        return {"t": "auth", "id": self.cfg["id"], "n": nonce_p, "h": h, "nome": os.environ.get("COMPUTERNAME", "PC")[:32]}

    def _binario(self, m: bytes) -> None:
        Rede.binario(self, m)  # mesma tela que pela internet

    def _texto(self, d: dict) -> None:
        pass

    def _volta(self) -> None:
        pass

    def _ler(self) -> bytes:
        if self.usb:
            # O que já chegou, sem esperar encher: as confirmações voltam na hora.
            return self.conn.read(max(1, min(4096, self.conn.in_waiting)))
        try:
            b = self.conn.recv(65536)
        except socket.timeout:
            return b""
        if not b:
            raise ConnectionError("o Cardputer fechou a conexão")
        return b

    def run(self) -> None:
        motivo = "encerrada"
        try:
            if self.usb:
                import serial
                sp = serial.Serial()
                sp.port, sp.baudrate, sp.timeout = self.usb, 115200, 0.05
                sp.dtr = sp.rts = False
                USB_OCUPADAS.add(self.usb)
                sp.open()
                self.conn = sp
                sp.write(b"\r\nremote usb\r\n")
            else:
                c = socket.create_connection(self.lan, timeout=4)
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                c.settimeout(0.05)
                self.conn = c
            motivo = self._laco()
        except Exception as e:
            motivo = str(e) or e.__class__.__name__
        finally:
            with self.trava:
                try:
                    if self.conn is not None:
                        self.conn.close()
                except Exception:
                    pass
                self.conn = None
            if self.usb:
                USB_OCUPADAS.discard(self.usb)
            self.fila.put(("local_fim", self, motivo))

    def _laco(self) -> str:
        buf = bytearray()
        msg, msg_op = bytearray(), 0
        nonce_p = secrets.token_hex(16)
        nonce_a = ""
        prazo = time.time() + 6
        visto = enviado = time.time()
        while not self.parar:
            agora = time.time()
            if not self.aberta and agora > prazo:
                return "o Cardputer não respondeu"
            if self.aberta and agora - visto > 8:
                return "o Cardputer parou de responder"
            if self.aberta and agora - enviado > 2:
                self._escrever(pacote(0x1, b"ping"))
                enviado = agora
            if self.aberta:
                self._volta()
            buf += self._ler()
            while b"\x00" in buf:
                cru, _, resto = bytes(buf).partition(b"\x00")
                buf = bytearray(resto)
                if not cru:
                    continue
                p = cobs_decodificar(cru)
                if p is None or len(p) < 5 or zlib.crc32(p[:-4]) & 0xFFFFFFFF != struct.unpack("<I", p[-4:])[0]:
                    # Pedaço perdido (na serial, um log do sistema no meio): pede a tela de novo.
                    if self.aberta and len(cru) > 40 and agora - self.pediu_x > 1:
                        self.pediu_x = agora
                        self.mandar_bytes(b"X")
                    continue
                visto = agora
                op, fin, dados = p[0] & 0x0F, bool(p[0] & 0x80), p[1:-4]
                if op in (1, 2):
                    msg, msg_op = bytearray(dados), op
                elif op == 0:
                    msg += dados
                else:
                    continue
                if not fin:
                    continue
                if msg_op == 2:
                    if self.aberta:
                        self._binario(bytes(msg))
                    continue
                if bytes(msg) in (b"ping", b"pong"):
                    continue
                try:
                    d = json.loads(bytes(msg))
                except ValueError:
                    continue
                t = d.get("t")
                if t == "aurium" and not self.aberta:
                    if d.get("id") != self.m5:
                        return "outro aparelho respondeu"
                    nonce_a = str(d.get("n", ""))
                    self.nome = str(d.get("nome", ""))[:32]
                    if d.get("v", 1) < self.VERSAO_MINIMA:
                        return "antigo"
                    self.mandar_json(self._auth(nonce_a, nonce_p))
                elif t == "esperando" and not self.aberta:
                    prazo = time.time() + 65  # a pessoa decide no pop-up do Cardputer
                    self.chave = None  # ele não reconheceu a chave: se aceitar, manda outra
                    self.fila.put(("local_esperando", self))
                elif t == "ok" and not self.aberta and nonce_a:
                    h = hmac.new(self.chave, ("m5" + nonce_p + nonce_a).encode(), hashlib.sha256).hexdigest() \
                        if self.chave else ""
                    if self.chave and not hmac.compare_digest(h, str(d.get("h", ""))):
                        return "o Cardputer não provou quem é"
                    self.aberta = True
                    self.fila.put(("local_aberta", self))
                elif t == "erro":
                    if d.get("motivo") == "recusado":
                        return "recusado no Cardputer"
                    if d.get("motivo") == "nao_autorizado":
                        self.fila.put(("desautorizado", self.m5))
                        return "este PC não está mais autorizado"
                    return str(d.get("motivo", "erro"))
                elif t == "fim":
                    self.aberta = False
                    return "encerrada no Cardputer"
                elif self.aberta:
                    self._texto(d)
        return "encerrada"


class SessaoCentral(SessaoLocal):
    """O modo central (firmware/src/core/central.h): lê as informações do Cardputer e, se houver
    um trabalho, manda um app ou o sistema. Não vê a tela. Abre, faz e fecha.

    À fila: ("central", self, evento, dados), com os eventos esperando (o pop-up do primeiro
    acesso), info, enviando (feito, total), confirme, instalando (feito, total), feito (versão),
    nao (motivo), log (as partes do registro, ou por que não veio) e fim (motivo)."""
    VERSAO_MINIMA = 2
    PEDACO = 512

    def __init__(self, fila: queue.Queue, cfg: dict, m5: str, chave: str | None, lan: tuple | None = None,
                 usb: str | None = None, trabalho: dict | None = None):
        super().__init__(fila, cfg, m5, chave, lan, usb)
        self.trabalho = trabalho  # {"tipo":"app","dados":..,"c":bool} ou {"tipo":"sistema","dados":..,"sig":..}
        # ou {"tipo":"log","tem":{parte: bytes já lidos}}
        self.log_partes: list | None = None
        self.log_novo: dict[int, tuple[int, bytearray]] = {}
        self.log_fila: list[tuple[int, int]] = []  # (parte, posição) que falta pedir
        self.log_t, self.log_vezes = 0.0, 0
        self.info: dict = {}
        self.apps: dict[str, dict] = {}
        self.pediu = False
        self.mandando = False
        self.recebido = self.mandado = 0
        self.t_ack = self.t_aviso = 0.0
        self.janela = self.PEDACO * (3 if usb else 12)

    def _dizer(self, evento: str, dados=None) -> None:
        self.fila.put(("central", self, evento, dados))

    def _auth(self, nonce_a: str, nonce_p: str) -> dict:
        d = super()._auth(nonce_a, nonce_p)
        d["modo"] = "central"
        if self.chave:
            d["h"] = hmac.new(self.chave, ("pc-central" + nonce_a + nonce_p).encode(), hashlib.sha256).hexdigest()
        return d

    def run(self) -> None:
        try:
            super().run()
        finally:
            self.trabalho = None  # solta o arquivo

    def _binario(self, m: bytes) -> None:
        if m[:1] == b"P" and len(m) >= 33:
            self.fila.put(("chave_de", self.m5, m[1:33].hex()))
        elif m[:1] == b"L" and len(m) >= 9:
            n, pos = struct.unpack("<II", m[1:9])
            if self.log_fila and self.log_fila[0] == (n, pos):
                if len(m) > 9:
                    self.log_novo[n][1].extend(m[9:])
                    self.log_fila[0] = (n, pos + len(m) - 9)
                if len(m) == 9 or self.log_fila[0][1] >= dict(self.log_partes)[n]:
                    self.log_fila.pop(0)
                self.log_vezes = 0
                self._pedir_log()
        elif m[:1] == b"a" and len(m) == 5:
            (r,) = struct.unpack("<I", m[1:])
            if r > self.recebido:
                self.recebido, self.t_ack = r, time.time()
                agora = time.time()
                if agora - self.t_aviso > 0.1 or r == len(self.trabalho["dados"]):
                    self.t_aviso = agora
                    self._dizer("enviando", (r, len(self.trabalho["dados"])))

    def _pedir_log(self) -> None:
        self.log_t = time.time()
        if self.log_partes is None:
            self.mandar_json({"t": "log"})
        elif self.log_fila:
            n, pos = self.log_fila[0]
            self.mandar_json({"t": "log", "n": n, "pos": pos})
        else:
            self._dizer("log", {"partes": self.log_partes, "novo": {n: (p, bytes(b)) for n, (p, b) in self.log_novo.items()}})
            self.fechar()

    def _lista_do_log(self, d: dict) -> None:
        if "impede" in d:
            self._dizer("log", {"impede": d["impede"]})
            self.fechar()
            return
        if self.log_partes is not None:
            return  # a resposta de um pedido repetido
        self.log_partes = [(int(n), int(tam)) for n, tam in d.get("partes", [])]
        tem = self.trabalho["tem"]
        # As partes só crescem. Uma menor do que a já lida é outro registro: lê tudo de novo.
        if any(tam < tem.get(n, 0) for n, tam in self.log_partes) or (self.log_partes and tem and self.log_partes[-1][0] < max(tem)):
            tem = {}
        for n, tam in self.log_partes:
            pos = tem.get(n, 0)
            self.log_novo[n] = (pos, bytearray())
            if pos < tam:
                self.log_fila.append((n, pos))
        self.log_vezes = 0
        self._pedir_log()

    def _texto(self, d: dict) -> None:
        t = d.get("t")
        if t == "log" and self.trabalho and self.trabalho["tipo"] == "log":
            self._lista_do_log(d)
        elif t == "info":
            self.info, self.apps = d, {}
        elif t == "app" and isinstance(d.get("id"), str):
            self.apps[d["id"]] = d
        elif t == "info_fim":
            self._dizer("info", (self.info, self.apps))
            if self.trabalho and not self.pediu:
                self.pediu = True
                w = self.trabalho
                if w["tipo"] == "log":
                    if self.info.get("log"):
                        self._pedir_log()
                    else:  # um Aurium OS que ainda não sabe mandar
                        self.fechar()
                elif w["tipo"] == "app":
                    self.mandar_json({"t": "app", "tam": len(w["dados"]), "c": bool(w.get("c"))})
                else:
                    self.mandar_json({"t": "sistema", "sig": w["sig"]})
            else:
                self.fechar()
        elif t == "pode":
            self.mandando, self.t_ack = True, time.time()
        elif t == "confirme":
            self.mandando = False
            self._dizer("confirme")
        elif t == "prog":
            self._dizer("instalando", (d.get("feito", 0), d.get("total", 1)))
        elif t == "feito":
            self.mandando = False
            self._dizer("feito", d.get("versao", ""))
            if self.trabalho and self.trabalho["tipo"] == "app":
                self.mandar_json({"t": "info"})  # a lista de apps e o espaço mudaram
            else:
                self.fechar()
        elif t == "nao":
            self.mandando = False
            self._dizer("nao", d.get("motivo", ""))
            self.fechar()

    def _volta(self) -> None:
        if not self.info and not self.pediu and not self.t_ack:
            self.t_ack = time.time()
            self.mandar_json({"t": "info"})
        if self.log_t and not self.parar and time.time() - self.log_t > 1.5:  # o pedido ou a resposta se perdeu
            self.log_vezes += 1
            if self.log_vezes > 5:
                self.log_t = 0.0
                self._dizer("log", {"impede": "tempo"})
                self.fechar()
            else:
                self._pedir_log()
        if not self.mandando:
            return
        dados = self.trabalho["dados"]
        if self.mandado > self.recebido and time.time() - self.t_ack > 1.5:
            self.mandado, self.t_ack = self.recebido, time.time()  # algo se perdeu: repete daí
        self.mandado = max(self.mandado, self.recebido)
        while self.mandado < len(dados) and self.mandado - self.recebido < self.janela:
            b = dados[self.mandado:self.mandado + self.PEDACO]
            self.mandar_bytes(b"D" + struct.pack("<I", self.mandado) + b)
            self.mandado += len(b)


def ligar_cardputer(porta: str) -> bool:
    """Tira o Cardputer do modo de gravar: reseta e o Aurium começa."""
    return _esptool(porta, "hard_reset")


PAGINAS = {"inicio": "Início", "loja": "Loja de apps", "sistema": "Atualização", "remoto": "Acesso remoto",
           "registros": "Registros"}


class Principal:
    def __init__(self, raiz: tk.Tk, url: str):
        self.raiz = raiz
        self.cfg = carregar_config()
        self.fila: queue.Queue = queue.Queue()
        self.rede = Rede(url, self.cfg, self.fila)
        self.visor: Visualizador | None = None
        self.sessao_com = ""
        self.compartilhando: Compartilhamento | None = None
        self.compartilhado: tk.Toplevel | None = None  # aviso "este PC está sendo controlado"
        self.vizinhos: dict[str, tuple[str, float, str, int]] = {}  # rede: id -> (nome, visto em, ip, porta)
        self.usb: dict[str, tuple[str, str]] = {}                   # cabo: porta -> (id, nome)
        self.local: SessaoLocal | None = None
        self.conectar_usb = ""  # porta: conectar assim que o Aurium subir
        self.perguntando = False

        raiz.title("Aurium Remote")
        raiz.configure(bg="#F4F4F4")
        esc = raiz.winfo_fpixels("1i") / 96
        larg, alt = round(960 * esc), round(620 * esc)
        raiz.geometry(f"{min(larg, raiz.winfo_screenwidth() - 40)}x{min(alt, raiz.winfo_screenheight() - 100)}")
        raiz.minsize(round(820 * esc), round(540 * esc))

        # Menu à esquerda, as páginas à direita e, embaixo, a faixa do que está acontecendo.
        lateral = tk.Frame(raiz, bg=inicio.LATERAL, width=round(190 * esc))
        lateral.pack(side="left", fill="y")
        lateral.pack_propagate(False)
        tk.Label(lateral, text="◆ Aurium", bg=inicio.LATERAL, fg=AZUL, font=("Segoe UI Semibold", 15), anchor="w").pack(
            fill="x", padx=round(18 * esc), pady=(round(20 * esc), round(16 * esc)))
        self.menu: dict[str, tk.Label] = {}
        for pag, nome in PAGINAS.items():
            l = tk.Label(lateral, text=nome, bg=inicio.LATERAL, fg="#333333", font=("Segoe UI", 11), anchor="w", cursor="hand2",
                         padx=round(18 * esc), pady=round(7 * esc))
            l.pack(fill="x")
            l.bind("<Button-1>", lambda e, p=pag: self.abrir_pagina(p))
            self.menu[pag] = l
        rodape = tk.Frame(lateral, bg=inicio.LATERAL)
        rodape.pack(side="bottom", fill="x", padx=round(16 * esc), pady=round(12 * esc))
        self.ponto = tk.Label(rodape, text="●", bg=inicio.LATERAL, fg="#B0B0B0", font=("Segoe UI", 9))
        self.ponto.pack(side="left")
        tk.Label(rodape, text="Servidor do acesso remoto", bg=inicio.LATERAL, fg="#888888", font=("Segoe UI", 8)).pack(side="left")

        direita = tk.Frame(raiz, bg="#FFFFFF")
        direita.pack(side="left", fill="both", expand=True)
        self.barra = tk.Frame(direita, bg="#EAF4F7")
        self.barra_texto = tk.Label(self.barra, bg="#EAF4F7", font=("Segoe UI", 10), anchor="w", justify="left", wraplength=round(560 * esc))
        self.barra_texto.pack(side="left", padx=round(20 * esc), pady=round(9 * esc))
        self.barra_botao = tk.Button(self.barra, relief="flat", bd=0, bg="#EAF4F7", fg=AZUL, font=("Segoe UI Semibold", 10), cursor="hand2")
        self.barra_trilho = tk.Frame(self.barra, bg="#CFE3EA", width=round(170 * esc), height=round(6 * esc))
        self.barra_carga = tk.Frame(self.barra_trilho, bg=AZUL)
        self.area = tk.Frame(direita, bg="#FFFFFF")
        self.area.pack(fill="both", expand=True)
        self.pagina = ""
        self.escolheu_pagina = False  # a pessoa já clicou no menu: não troca de página sozinho

        remoto = tk.Frame(self.area, bg="#F4F4F4")
        self.paginas = {"remoto": remoto}

        # Topo: caixa do ID remoto + Conectar
        topo = tk.Frame(remoto, bg="#FFFFFF", height=56)
        topo.pack(fill="x")
        self.caixa = tk.Entry(topo, font=("Segoe UI", 12), relief="solid", bd=1, fg="#333333",
                              highlightthickness=1, highlightcolor=AZUL, highlightbackground="#D0D0D0")
        self.caixa.pack(side="left", fill="x", expand=True, padx=(16, 10), pady=12, ipady=4)
        self.caixa.bind("<Return>", lambda e: self.conectar())
        self.botao = tk.Button(topo, text="Conectar  →", command=self.conectar, bg=AZUL, fg="white",
                               activebackground="#007090", activeforeground="white", relief="flat",
                               font=("Segoe UI Semibold", 11), padx=14, cursor="hand2")
        self.botao.pack(side="left", padx=(0, 16), pady=12)
        tk.Frame(remoto, bg="#E0E0E0", height=1).pack(fill="x")

        # Seu ID
        meio = tk.Frame(remoto, bg="#F4F4F4")
        meio.pack(fill="x", pady=(28, 8))
        tk.Label(meio, text="Seu ID", bg="#F4F4F4", fg="#555555", font=("Segoe UI", 15)).pack(side="left", padx=(40, 18))
        self.rotulo_id = tk.Label(meio, text=formatar_id(self.cfg["id"]), bg="#F4F4F4", fg=AZUL,
                                  font=("Segoe UI Semibold", 34))
        self.rotulo_id.pack(side="left")
        self.status = tk.Label(remoto, text="", bg="#F4F4F4", fg="#666666", font=("Segoe UI", 10), anchor="w")
        self.status.pack(fill="x", padx=42)

        # Na sua rede
        self.titulo_rede = tk.Label(remoto, text="Perto de você", bg="#F4F4F4", fg=AZUL, font=("Segoe UI Semibold", 12), anchor="w")
        self.rede_local = tk.Frame(remoto, bg="#F4F4F4")
        self.marca_rede = tk.Frame(remoto, bg="#F4F4F4")  # lugar da seção (aparece só com algum Cardputer)
        self.marca_rede.pack(fill="x")

        # Recentes
        tk.Label(remoto, text="Recentes", bg="#F4F4F4", fg=AZUL, font=("Segoe UI Semibold", 12), anchor="w").pack(fill="x", padx=40, pady=(26, 2))
        tk.Frame(remoto, bg="#D0D0D0", height=1).pack(fill="x", padx=40)
        self.recentes = tk.Frame(remoto, bg="#F4F4F4")
        self.recentes.pack(fill="both", expand=True, padx=40, pady=10)
        self.desenhar_recentes()

        self.central = inicio.Central(self, self.area, MOLDURA)
        self.paginas |= {"inicio": self.central.pag_inicio, "loja": self.central.pag_loja, "sistema": self.central.pag_sistema,
                         "registros": self.central.registros.quadro}
        self.central.redesenhar()
        self.abrir_pagina("remoto", False)

        self.rede.start()
        threading.Thread(target=ouvir_vizinhos, args=(self.fila,), daemon=True).start()
        threading.Thread(target=vigiar_usb, args=(self.fila,), daemon=True).start()
        raiz.after(15, self.consumir)
        raiz.after(3000, self.podar_vizinhos)

    # --- páginas ------------------------------------------------------------------------

    def abrir_pagina(self, pag: str, pessoa: bool = True) -> None:
        self.escolheu_pagina |= pessoa
        if pessoa and pag == "loja" and self.pagina == "loja":
            self.central.abrir_app("")  # de novo no menu: volta à lista
        if pag != self.pagina:
            for f in self.paginas.values():
                f.pack_forget()
            self.paginas[pag].pack(fill="both", expand=True)
            self.pagina = pag
            if pag == "registros":
                self.central.registros.abriu()
        self.atualizar_menu()

    def atualizar_menu(self) -> None:
        c = self.central
        novos = {"loja": c.atualizacoes() if c.info else 0, "sistema": int(c.sistema_disponivel())}
        # A guia Registros só existe com o modo desenvolvedor ligado no Cardputer.
        if c.registros.aparece():
            if not self.menu["registros"].winfo_manager():
                self.menu["registros"].pack(fill="x", after=self.menu["remoto"])
        else:
            self.menu["registros"].pack_forget()
            if self.pagina == "registros":
                self.abrir_pagina("inicio", False)
                return
        for pag, l in self.menu.items():
            aqui = pag == self.pagina
            l.config(text=PAGINAS[pag] + (f"   ({novos[pag]})" if novos.get(pag) else ""), bg="#FFFFFF" if aqui else inicio.LATERAL,
                     fg=AZUL if aqui else "#333333", font=("Segoe UI Semibold" if aqui else "Segoe UI", 11))

    def faixa(self, texto: str, parte: float | None, cancelar) -> None:
        """O andamento, embaixo da janela em qualquer página. parte = 0 a 1, ou None sem barra."""
        self.barra_texto.config(text=texto, fg="#222B30")
        self.barra_botao.pack_forget()
        self.barra_trilho.pack_forget()
        if cancelar:
            self.barra_botao.config(text="Cancelar", command=cancelar)
            self.barra_botao.pack(side="right", padx=16)
        if parte is not None:
            self.barra_trilho.pack(side="right", padx=16)
            self.barra_carga.place(relx=0, rely=0, relheight=1, relwidth=min(1.0, max(0.0, parte)))
        self._mostrar_faixa()

    def faixa_fim(self, texto: str, bom: bool) -> None:
        self.faixa(texto, None, None)
        self.barra_texto.config(fg="#2E7D32" if bom else "#B00020")
        self.barra_botao.config(text="Ok", command=self.barra.pack_forget)
        self.barra_botao.pack(side="right", padx=16)

    def _mostrar_faixa(self) -> None:
        if not self.barra.winfo_manager():
            self.barra.pack(side="bottom", fill="x", before=self.area)

    def nova_central(self, m5: str, chave, lan, usb, trabalho) -> "SessaoCentral":
        return SessaoCentral(self.fila, self.cfg, m5, chave, lan=lan, usb=usb, trabalho=trabalho)

    # --- acesso remoto --------------------------------------------------------------------

    def dizer(self, texto: str, cor: str = "#666666") -> None:
        self.status.config(text=texto, fg=cor)

    def desenhar_recentes(self) -> None:
        for w in self.recentes.winfo_children():
            w.destroy()
        if not self.cfg["recentes"]:
            tk.Label(self.recentes, text="Nenhuma conexão ainda. No Cardputer, abra o app Aurium Remote e digite o ID dele acima.",
                     bg="#F4F4F4", fg="#888888", font=("Segoe UI", 10)).pack(anchor="w")
            return
        for r in self.cfg["recentes"][:8]:
            cartao = tk.Frame(self.recentes, bg="#FFFFFF", highlightthickness=1, highlightbackground="#DDDDDD", cursor="hand2")
            cartao.pack(side="left", padx=(0, 10), ipadx=10, ipady=8, anchor="n")
            l1 = tk.Label(cartao, text=r.get("nome") or "Cardputer", bg="#FFFFFF", fg="#333333", font=("Segoe UI Semibold", 11))
            l2 = tk.Label(cartao, text=formatar_id(r["id"]), bg="#FFFFFF", fg=AZUL, font=("Segoe UI", 11))
            l1.pack(anchor="w", padx=10, pady=(8, 0))
            l2.pack(anchor="w", padx=10, pady=(0, 8))
            for w in (cartao, l1, l2):
                w.bind("<Button-1>", lambda e, i=r["id"]: self.conectar(i))

    # --- Cardputers na mesma rede -----------------------------------------------------------

    def perto(self) -> dict[str, dict]:
        """Os Cardputers na rede local e no cabo: id -> {nome, lan, usb}."""
        r: dict[str, dict] = {}
        for ident, (nome, _, ip, porta) in self.vizinhos.items():
            r[ident] = {"nome": nome, "lan": (ip, porta) if porta else None, "usb": None}
        for porta, (ident, nome) in self.usb.items():
            e = r.setdefault(ident, {"nome": nome, "lan": None, "usb": None})
            e["usb"] = porta
            e["nome"] = e["nome"] or nome
        return r

    def desenhar_vizinhos(self) -> None:
        self.central.perto_mudou()
        if self.central.atual and not self.escolheu_pagina and self.pagina == "remoto":
            self.abrir_pagina("inicio", False)  # um Cardputer por perto: começa por ele
        for w in self.rede_local.winfo_children():
            w.destroy()
        perto = self.perto()
        if not perto:
            self.titulo_rede.pack_forget()
            self.rede_local.pack_forget()
            return
        if not self.titulo_rede.winfo_ismapped():
            self.titulo_rede.pack(in_=self.marca_rede, fill="x", padx=40, pady=(18, 2))
            self.rede_local.pack(in_=self.marca_rede, fill="x", padx=40, pady=(4, 0))
            self.titulo_rede.lift()  # senão a moldura, criada depois, cobre os dois
            self.rede_local.lift()
        for ident, e in sorted(perto.items()):
            autorizado = ident in self.cfg["chaves"]
            onde = " · ".join(x for x in ("cabo USB" if e["usb"] else "", "Wi-Fi" if ident in self.vizinhos else "") if x)
            linha = tk.Frame(self.rede_local, bg="#FFFFFF", highlightthickness=1, highlightbackground="#DDDDDD")
            linha.pack(fill="x", pady=2)
            tk.Label(linha, text="●", bg="#FFFFFF", fg="#2E9E44", font=("Segoe UI", 10)).pack(side="left", padx=(10, 4), pady=6)
            tk.Label(linha, text=e["nome"] or "Cardputer", bg="#FFFFFF", fg="#333333", font=("Segoe UI Semibold", 11)).pack(side="left")
            tk.Label(linha, text=f"{formatar_id(ident)}   {onde}", bg="#FFFFFF", fg="#888888", font=("Segoe UI", 10)).pack(side="left", padx=10)
            direto = e["usb"] or (autorizado and e["lan"])
            tk.Button(linha, text="Conectar" if direto else "Pedir acesso", command=lambda i=ident: self.conectar(i),
                      bg=AZUL, fg="white", relief="flat", activebackground="#007090", activeforeground="white",
                      font=("Segoe UI Semibold", 9), padx=10, cursor="hand2").pack(side="right", padx=8, pady=4)
            if not direto:
                tk.Label(linha, text="na primeira vez o Cardputer aceita", bg="#FFFFFF", fg="#AAAAAA", font=("Segoe UI", 9)).pack(side="right")

    def vizinho(self, ident: str, nome: str, ip: str = "", porta: int = 0) -> None:
        if ident == self.cfg["id"]:
            return
        antes = self.vizinhos.get(ident)
        novo = antes is None or antes[0] != nome or antes[3] != porta
        self.vizinhos[ident] = (nome, time.time(), ip, porta)
        if novo:
            self.desenhar_vizinhos()

    def podar_vizinhos(self) -> None:
        agora = time.time()
        velhos = [i for i, (_, t, _, _) in self.vizinhos.items() if agora - t > 8]
        for i in velhos:
            del self.vizinhos[i]
        if velhos:
            self.desenhar_vizinhos()
        self.raiz.after(3000, self.podar_vizinhos)

    def modo_gravar(self, porta: str) -> None:
        if self.perguntando:
            return
        self.perguntando = True
        try:
            sim = messagebox.askyesno(
                "Aurium Remote",
                f"Há um Cardputer no cabo USB ({porta}) parado no modo de gravar firmware.\n\n"
                "Deseja ligar o M5 para começar a usar?", parent=self.raiz)
        finally:
            self.perguntando = False
        if not sim:
            return
        self.dizer(f"Ligando o Cardputer em {porta}…")

        self.conectar_usb = porta

        def ligar():
            ok = ligar_cardputer(porta)
            self.fila.put(("ligado_usb", porta, ok))
        threading.Thread(target=ligar, daemon=True).start()

    def lembrar(self, ident: str, nome: str) -> None:
        rec = [r for r in self.cfg["recentes"] if r["id"] != ident]
        rec.insert(0, {"id": ident, "nome": nome})
        self.cfg["recentes"] = rec[:8]
        salvar_config(self.cfg)
        self.desenhar_recentes()

    # --- ações --------------------------------------------------------------------------

    def conectar(self, ident: str | None = None) -> None:
        alvo = "".join(ch for ch in (ident or self.caixa.get()) if ch.isdigit())
        if len(alvo) != 9:
            self.dizer("Digite os 9 números do ID do Cardputer.", "#B00020")
            return
        if self.visor or self.local:
            self.dizer("Feche a sessão aberta antes de abrir outra.", "#B00020")
            return
        self.abrir_pagina("remoto")  # é onde aparece o que está acontecendo
        if self.central.trabalho:
            self.dizer("Espere a instalação terminar antes de conectar.", "#B00020")
            return
        if self.central.sessao:  # lendo o Cardputer: um instante
            self.raiz.after(300, self.conectar, alvo)
            return
        self.caixa.delete(0, "end")
        self.caixa.insert(0, formatar_id(alvo))
        # Já autorizado e perto (cabo ou rede local): entra direto, sem o servidor e sem o pop-up.
        e = self.perto().get(alvo)
        chave = self.cfg["chaves"].get(alvo)
        if e and (e["usb"] or (chave and e["lan"])):
            self.local = SessaoLocal(self.fila, self.cfg, alvo, chave, lan=None if e["usb"] else e["lan"], usb=e["usb"])
            self.dizer(f"Conectando pelo {self.local.caminho}…")
            self.local.start()
            return
        self.dizer(f"Entrando em {formatar_id(alvo)}…" if chave else f"Pedindo acesso a {formatar_id(alvo)}… aceite no Cardputer.")
        self.rede.mandar_json({"t": "pedir", "para": alvo})

    def abrir_sessao(self, d: dict) -> None:
        self.sessao_com = d.get("com", "")
        nome = d.get("nome") or "Cardputer"
        self.lembrar(self.sessao_com, nome)
        self.dizer(f"Em sessão com {nome} ({formatar_id(self.sessao_com)}).", "#2E7D32")
        self.visor = Visualizador(self.raiz, f"{nome} ({formatar_id(self.sessao_com)})",
                                  self.rede.mandar_bytes, self.fechar_sessao)

    def comecar_compartilhar(self, d: dict) -> None:
        nome = d.get("nome") or "Cardputer"
        self.compartilhando = d["_c"]
        self.dizer(f"Este PC está sendo controlado por {nome} ({formatar_id(d.get('com', ''))}).", "#B00020")
        w = self.compartilhado = tk.Toplevel(self.raiz)
        w.title("Aurium Remote")
        w.configure(bg="#B00020")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        tk.Label(w, text=f"● Controlado por {nome}", bg="#B00020", fg="white", font=("Segoe UI Semibold", 11)).pack(side="left", padx=12, pady=8)
        tk.Button(w, text="Encerrar", command=self.encerrar_compartilhar, bg="white", fg="#B00020", relief="flat",
                  font=("Segoe UI Semibold", 10), padx=10, cursor="hand2").pack(side="left", padx=(0, 10), pady=8)
        w.protocol("WM_DELETE_WINDOW", self.encerrar_compartilhar)
        w.update_idletasks()
        w.geometry(f"+{(w.winfo_screenwidth() - w.winfo_width()) // 2}+8")
        self.raiz.iconify()  # a janela sai da frente; o aviso vermelho continua na tela

    def encerrar_compartilhar(self) -> None:
        self.rede.mandar_json({"t": "fim"})
        self.parar_compartilhar()
        self.dizer("Sessão encerrada.")

    def parar_compartilhar(self) -> None:
        c = self.compartilhando
        if c is not None:
            self.compartilhando = None
            if self.rede.compartilhar is c:
                self.rede.compartilhar = None
            c.encerrar()
        if self.compartilhado is not None:
            self.compartilhado.destroy()
            self.compartilhado = None

    def fechar_local(self) -> None:
        if self.local:
            self.local.fechar()
        self.visor = None

    def fechar_sessao(self) -> None:
        self.rede.mandar_json({"t": "fim"})
        self.visor = None
        self.dizer("Sessão encerrada.")

    def consumir(self) -> None:
        ultimo = None
        try:
            while True:
                tipo, *resto = self.fila.get_nowait()
                if tipo == "quadro":
                    ultimo = resto[0]
                elif tipo == "rede":
                    self.ponto.config(fg="#B0B0B0")
                    self.dizer("Conectando ao servidor…" if resto[0] == "conectando" else f"Sem servidor ({resto[0]}). Tentando de novo…")
                    if self.visor:
                        self.visor.raiz.destroy()
                        self.visor = None
                    self.parar_compartilhar()
                elif tipo == "vizinho":  # pela after: a pergunta não segura a fila
                    self.raiz.after(0, self.vizinho, *resto)
                elif tipo == "usb":
                    self.usb[resto[0]] = (resto[1], resto[2])
                    self.desenhar_vizinhos()
                    if self.conectar_usb == resto[0]:  # acabou de ligar pelo "Deseja ligar o M5?"
                        self.conectar_usb = ""
                        self.raiz.deiconify()
                        self.central.escolher(resto[1])
                        self.abrir_pagina("inicio", False)
                elif tipo == "ui":  # de uma thread da central
                    resto[0]()
                elif tipo == "central":
                    self.central.evento(*resto)
                elif tipo == "chave_de":
                    self.cfg["chaves"][resto[0]] = resto[1]
                    salvar_config(self.cfg)
                    self.desenhar_vizinhos()
                elif tipo in ("local_aberta", "local_esperando") and isinstance(resto[0], SessaoCentral):
                    self.central.redesenhar() if tipo == "local_esperando" else None
                elif tipo == "local_fim" and isinstance(resto[0], SessaoCentral):
                    self.central.fim_sessao(*resto)
                elif tipo == "local_esperando":
                    self.dizer("Aceite o pedido no Cardputer (pop-up na tela dele).")
                elif tipo == "usb_saiu":
                    saiu = self.usb.pop(resto[0], None)
                    if saiu:
                        self.central.esquecer_leitura(saiu[0])
                        self.desenhar_vizinhos()
                elif tipo == "chave":
                    dono = self.local.m5 if self.local else self.sessao_com
                    if dono:
                        self.cfg["chaves"][dono] = resto[0]
                        salvar_config(self.cfg)
                        self.desenhar_vizinhos()
                elif tipo == "desautorizado":
                    if self.cfg["chaves"].pop(resto[0], None):
                        salvar_config(self.cfg)
                    self.raiz.after(0, self.dizer, "Este PC não está mais autorizado nesse Cardputer. Use Pedir acesso.", "#B00020")
                elif tipo == "local_aberta":
                    s = resto[0]
                    if s is self.local:
                        nome = s.nome or "Cardputer"
                        self.lembrar(s.m5, nome)
                        self.dizer(f"Em sessão com {nome} ({formatar_id(s.m5)}) pelo {s.caminho}.", "#2E7D32")
                        self.visor = Visualizador(self.raiz, f"{nome} ({formatar_id(s.m5)}) · {s.caminho}",
                                                  s.mandar_bytes, self.fechar_local)
                elif tipo == "local_fim":
                    s, motivo = resto
                    if s is self.local:
                        self.local = None
                        if self.visor:
                            self.visor.raiz.destroy()
                            self.visor = None
                        self.dizer(f"Sessão pelo {s.caminho} encerrada ({motivo}).")
                        self.desenhar_vizinhos()
                elif tipo == "modo_gravar":
                    self.raiz.after(0, self.modo_gravar, resto[0])
                elif tipo == "ligado_usb":
                    if resto[1]:
                        self.dizer(f"Cardputer ligado ({resto[0]}). O Aurium está começando.", "#2E7D32")
                    else:
                        self.dizer(f"Não consegui ligar o Cardputer em {resto[0]}. Desligue e ligue pela chave.", "#B00020")
                elif tipo == "esgotado":
                    if self.compartilhando is not None:
                        self.rede.mandar_json({"t": "fim"})
                        self.parar_compartilhar()
                        self.dizer("O Cardputer parou de responder por 1 minuto: sessão encerrada.")
                elif tipo == "msg":
                    self.mensagem(resto[0])
        except queue.Empty:
            pass
        if ultimo is not None and self.visor:
            self.visor.quadro(ultimo)
        self.raiz.after(15, self.consumir)

    def mensagem(self, d: dict) -> None:
        t = d.get("t")
        if t == "registrado":
            self.ponto.config(fg="#2E9E44")
            self.rotulo_id.config(text=formatar_id(d.get("id", self.cfg["id"])))
            self.dizer("Pronto. Conectado ao servidor.")
        elif t == "sessao":
            if d.get("papel") == "controla":
                self.abrir_sessao(d)
            else:
                self.comecar_compartilhar(d)
        elif t == "recusado":
            self.dizer(f"O aparelho {formatar_id(d.get('por', ''))} recusou o acesso. Se ninguém viu o pedido, abra o Aurium Remote nele.", "#B00020")
        elif t == "pedido":
            de, nome = d.get("de", ""), d.get("nome") or "Um aparelho"
            self.raiz.deiconify()
            self.raiz.lift()
            self.raiz.attributes("-topmost", True)
            sim = messagebox.askyesno(
                "Aurium Remote: pedido de acesso",
                f"{nome} (ID {formatar_id(de)}) quer ver a tela deste PC e controlar o mouse e o teclado.\n\n"
                "Aceite só se for você ou alguém de confiança. Aceitar?",
                icon="warning", default="no", parent=self.raiz)
            self.raiz.attributes("-topmost", False)
            self.rede.mandar_json({"t": "resposta", "de": de, "aceito": bool(sim)})
            self.dizer(f"Pedido de {nome} {'aceito' if sim else 'recusado'}.")
        elif t == "fim":
            self.parar_compartilhar()
            if self.visor:
                self.visor.raiz.destroy()
                self.visor = None
            self.dizer(f"Sessão encerrada ({d.get('motivo', '')}).")
        elif t == "erro":
            self.dizer(MOTIVOS.get(d.get("motivo", ""), f"Erro: {d.get('motivo')}"), "#B00020")


def main() -> int:
    ap = argparse.ArgumentParser(description="Aurium Remote: acesso ao Cardputer (Aurium OS) pela internet")
    ap.add_argument("--servidor", default=SERVIDOR, help="endereço do servidor (wss://.../ws)")
    a = ap.parse_args()
    if not MOLDURA.exists():
        print(f"falta a imagem {MOLDURA}", file=sys.stderr)
        return 1
    escala_padrao()  # liga o DPI-aware antes de criar a janela
    raiz = tk.Tk()
    Principal(raiz, a.servidor)
    raiz.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
