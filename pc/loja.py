"""Aurium Store e versões do Aurium OS, do lado do PC (sem janela).

O catálogo, os pacotes e o sistema são assinados (Ed25519). O PC confere tudo antes de mostrar
ou mandar, e o Cardputer confere de novo antes de instalar: um arquivo trocado no caminho não
passa por nenhum dos dois. Formato: docs/FORMATO.md do repositório AuriumStore.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

BASE = "https://raw.githubusercontent.com/roothubsoftwares/AuriumStore/main"
CATALOGO = BASE + "/catalogo/catalogo.json"
MIDIA = BASE + "/catalogo/midia/"
# A versão publicada do sistema: só a assinatura (que diz a versão, o tamanho e o SHA-256). O
# arquivo fica nos Releases.
SISTEMA_SIG = BASE + "/sistema/aurium.bin.sig"
SISTEMA_BIN = "https://github.com/roothubsoftwares/AuriumStore/releases/download/sistema-{v}/aurium.bin"

CACHE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurium Remote" / "loja"

# As mesmas de core/chaves_publicas.h. [Só existe a de teste por enquanto.]
CHAVES = {"3827cf750089a8320465322821764f920639bd569b6df2ce3046d855a620c8fa": "teste"}

MAX_CATALOGO, MAX_MIDIA, MAX_PACOTE, MAX_SISTEMA = 256 * 1024, 512 * 1024, 8 * 1024 * 1024, 4718592
RE_MIDIA = re.compile(r"([0-9a-f]{64})\.(bin|jpg)")
RE_VERSAO = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")


class Erro(Exception):
    """Mensagem pronta para a pessoa ler."""


def versao(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".")) if RE_VERSAO.fullmatch(v or "") else (0, 0, 0)


def baixar(url: str, maximo: int, progresso=None) -> bytes:
    if not url.startswith("https://"):
        raise Erro("Endereço sem HTTPS.")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AuriumRemote"}), timeout=20) as r:
            if not r.geturl().startswith("https://"):
                raise Erro("Endereço sem HTTPS.")
            total = int(r.headers.get("Content-Length") or 0)
            dados = bytearray()
            while True:
                b = r.read(32768)
                if not b:
                    break
                dados += b
                if len(dados) > maximo:
                    raise Erro("O arquivo é maior que o permitido.")
                if progresso and total:
                    progresso(len(dados), total)
            return bytes(dados)
    except urllib.error.HTTPError as e:
        raise Erro("não encontrado" if e.code == 404 else f"O servidor respondeu {e.code}.") from e
    except (OSError, ValueError) as e:
        raise Erro("Sem conexão com a internet.") from e


def conferir_sig(sig: bytes, tipo: str) -> dict:
    """Confere as duas linhas de um .sig e devolve o manifesto, com 'chave' = nome da chave."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as e:
        raise Erro("Falta um componente: pip install cryptography") from e
    try:
        linha, hexa = sig.replace(b"\r", b"").rstrip(b"\n").split(b"\n")
        assinatura = bytes.fromhex(hexa.decode("ascii"))
    except ValueError as e:
        raise Erro("Assinatura em formato inválido.") from e
    for publica, nome in CHAVES.items():
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(publica)).verify(assinatura, linha)
        except InvalidSignature:
            continue
        m = json.loads(linha)
        if m.get("formato") != 1 or m.get("tipo") != tipo:
            raise Erro("A assinatura é de outro tipo de arquivo.")
        m["chave"] = nome
        return m
    raise Erro("A assinatura não vale: o arquivo não é do Aurium.")


def conferir_dados(dados: bytes, m: dict) -> None:
    if len(dados) != m.get("tamanho") or hashlib.sha256(dados).hexdigest() != m.get("sha256"):
        raise Erro("O arquivo foi alterado ou veio incompleto.")


# --- catálogo ---------------------------------------------------------------------------------

def _guardar(nome: str, dados: bytes) -> None:
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = CACHE / (nome + ".parte")
        tmp.write_bytes(dados)
        tmp.replace(CACHE / nome)
    except OSError:
        pass  # sem cache: baixa de novo da próxima vez


def _abrir_catalogo(dados: bytes, sig: bytes) -> dict:
    m = conferir_sig(sig, "catalogo")
    conferir_dados(dados, m)
    c = json.loads(dados)
    if str(c.get("serie")) != m.get("versao"):
        raise Erro("O catálogo não confere com a assinatura.")
    return c


def catalogo() -> tuple[dict, bool]:
    """(catálogo, veio da internet). Sem internet, o último guardado."""
    guardado = None
    try:
        guardado = _abrir_catalogo((CACHE / "catalogo.json").read_bytes(), (CACHE / "catalogo.json.sig").read_bytes())
    except (OSError, ValueError, Erro):
        pass
    try:
        dados, sig = baixar(CATALOGO, MAX_CATALOGO), baixar(CATALOGO + ".sig", 1024)
        novo = _abrir_catalogo(dados, sig)
        if guardado and novo["serie"] < guardado["serie"]:
            raise Erro("O servidor mandou um catálogo mais antigo que o já visto.")
        _guardar("catalogo.json", dados)
        _guardar("catalogo.json.sig", sig)
        return novo, True
    except (Erro, ValueError) as e:
        if guardado:
            return guardado, False
        raise e if isinstance(e, Erro) else Erro("O catálogo está danificado.")


def midia(nome: str) -> bytes:
    """Um ícone ou print. O nome é o SHA-256 do conteúdo."""
    achou = RE_MIDIA.fullmatch(nome)
    if not achou:
        raise Erro("Imagem com nome inválido.")
    try:
        dados = (CACHE / nome).read_bytes()
        if hashlib.sha256(dados).hexdigest() == achou[1]:
            return dados
    except OSError:
        pass
    dados = baixar(MIDIA + nome, MAX_MIDIA)
    if hashlib.sha256(dados).hexdigest() != achou[1]:
        raise Erro("Imagem alterada.")
    _guardar(nome, dados)
    return dados


def icone(nome: str) -> Image.Image:
    """O 36.bin do pacote: w, h, 0, 0 e, por pixel, RGB565 (big-endian) e o alfa."""
    b = midia(nome)
    w, h = b[0], b[1]
    if len(b) != 4 + w * h * 3 or not w or not h:
        raise Erro("Ícone inválido.")
    im = Image.new("RGBA", (w, h))
    px = []
    for i in range(4, len(b), 3):
        v = b[i] << 8 | b[i + 1]
        px.append(((v >> 11) * 255 // 31, (v >> 5 & 63) * 255 // 63, (v & 31) * 255 // 31, b[i + 2]))
    im.putdata(px)
    return im


def imagem(nome: str) -> Image.Image:
    im = Image.open(io.BytesIO(midia(nome)), formats=["JPEG"])
    if im.width > 1000 or im.height > 1000:
        raise Erro("Imagem grande demais.")
    return im.convert("RGB")


def pacote_app(app: dict, progresso=None) -> bytes:
    dados = baixar(app["url"], min(MAX_PACOTE, app["tamanho"]), progresso)
    conferir_dados(dados, app)
    return dados


# --- sistema ----------------------------------------------------------------------------------

def sistema_publicado() -> dict | None:
    """O manifesto da versão publicada (com 'sig'), ou None se ainda não há nenhuma."""
    try:
        sig = baixar(SISTEMA_SIG, 1024)
    except Erro as e:
        if str(e) == "não encontrado":
            return None
        raise
    return _manifesto_sistema(sig)


def _manifesto_sistema(sig: bytes) -> dict:
    m = conferir_sig(sig, "sistema")
    if not RE_VERSAO.fullmatch(str(m.get("versao"))) or not 0 < m["tamanho"] <= MAX_SISTEMA:
        raise Erro("O pacote do sistema não é válido.")
    m["sig"] = sig.replace(b"\r", b"").decode("ascii")
    return m


def baixar_sistema(m: dict, progresso=None) -> bytes:
    dados = baixar(SISTEMA_BIN.format(v=m["versao"]), m["tamanho"], progresso)
    conferir_dados(dados, m)
    return dados


def sistema_de_arquivo(caminho: str) -> tuple[dict, bytes]:
    """Um aurium.bin deste PC, com o aurium.bin.sig ao lado."""
    p = Path(caminho)
    try:
        sig = Path(str(p) + ".sig").read_bytes()
    except OSError as e:
        raise Erro(f"Falta o arquivo {p.name}.sig ao lado dele: só dá para instalar um sistema assinado.") from e
    m = _manifesto_sistema(sig[:2048])
    if p.stat().st_size != m["tamanho"]:
        raise Erro("O arquivo não é o que foi assinado.")
    dados = p.read_bytes()
    conferir_dados(dados, m)
    return m, dados
