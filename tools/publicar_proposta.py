#!/usr/bin/env python3
"""Publica (cifra) uma proposta para o portal do cliente em /proposta/.

Uso:
  python3 -I tools/publicar_proposta.py PASTA_DA_PROPOSTA [--codigo XXXX-XXXX-XXXX] [--saida propostas]

A pasta precisa ter um proposta.json (veja tools/exemplo/proposta.json) e os
arquivos que ele cita (PDFs, painel .html etc.).

O script:
  1. gera (ou reaproveita) o código de acesso do cliente, 12 caracteres;
  2. deriva a chave com PBKDF2-SHA256 (600 mil iterações) a partir de número + código;
  3. cifra os dados e cada arquivo com AES-256-GCM;
  4. grava em propostas/<hash do número>.json e propostas/<hash>/<arquivo>.bin.

Nada sai em texto aberto: o repositório pode ser público. Quem não tem o código
não consegue nem saber o cliente ou o objeto da proposta.
Requer: pip install cryptography
"""
import argparse, base64, hashlib, json, os, secrets, shutil, sys
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

ALFABETO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sem 0/O, 1/I/L
ITERACOES = 600_000
TIPOS = {".pdf": "application/pdf", ".html": "text/html", ".png": "image/png",
         ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".xlsx":
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".zip": "application/zip"}


def normaliza_numero(n: str) -> str:
    return n.strip().upper().replace(" ", "")


def normaliza_codigo(c: str) -> str:
    return "".join(ch for ch in c.upper() if ch.isalnum())


def novo_codigo() -> str:
    c = "".join(secrets.choice(ALFABETO) for _ in range(12))
    return f"{c[:4]}-{c[4:8]}-{c[8:]}"


def id_publico(numero: str) -> str:
    return hashlib.sha256(("vale-proposta:" + numero).encode()).hexdigest()[:32]


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta")
    ap.add_argument("--codigo", help="reaproveita um código já enviado ao cliente")
    ap.add_argument("--saida", default=str(Path(__file__).resolve().parent.parent / "propostas"))
    a = ap.parse_args()

    pasta = Path(a.pasta)
    meta = json.loads((pasta / "proposta.json").read_text(encoding="utf-8"))
    numero = normaliza_numero(meta["numero"])
    codigo = a.codigo or novo_codigo()
    pid = id_publico(numero)

    salt = secrets.token_bytes(16)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERACOES)
    chave = kdf.derive((numero + ":" + normaliza_codigo(codigo)).encode())
    aes = AESGCM(chave)

    destino = Path(a.saida)
    pasta_bin = destino / pid
    if pasta_bin.exists():
        shutil.rmtree(pasta_bin)
    pasta_bin.mkdir(parents=True)

    for grupo in ("documentos", "entregaveis"):
        for item in meta.get(grupo, []):
            arq = pasta / item["arquivo"]
            dados = arq.read_bytes()
            nonce = secrets.token_bytes(12)
            nome_bin = secrets.token_hex(8) + ".bin"
            (pasta_bin / nome_bin).write_bytes(nonce + aes.encrypt(nonce, dados, None))
            item["bin"] = f"{pid}/{nome_bin}"
            item["tipo"] = TIPOS.get(arq.suffix.lower(), "application/octet-stream")
            item["nome_arquivo"] = arq.name
            item["tamanho"] = len(dados)
            del item["arquivo"]

    nonce = secrets.token_bytes(12)
    ct = aes.encrypt(nonce, json.dumps(meta, ensure_ascii=False).encode(), None)
    manifesto = {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITERACOES,
                 "salt": b64(salt), "nonce": b64(nonce), "dados": b64(ct)}
    (destino / f"{pid}.json").write_text(json.dumps(manifesto), encoding="utf-8")

    print(f"Proposta {numero} publicada em {destino}/{pid}.json")
    print(f"Código de acesso do cliente: {codigo}")
    print(f"Link: https://valeeng.com.br/proposta/?n={numero}")


if __name__ == "__main__":
    sys.exit(main())
