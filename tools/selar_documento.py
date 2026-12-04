#!/usr/bin/env python3
"""Carimbo digital (selo de autenticidade) para documentos da Vale Engenharia.

Aplica em um PDF:
  * uma faixa vertical na margem esquerda de todas as páginas, com número do
    documento, código de verificação e endereço do validador;
  * um selo com QR code na última página (ou numa folha de autenticação extra,
    quando não houver espaço livre no fim do documento);
  * opcionalmente, uma assinatura digital ICP-Brasil (PAdES) com certificado
    A1 (.pfx/.p12), por exemplo o e-CNPJ da empresa.

Depois calcula o SHA-256 do arquivo final e registra o documento em
documentos/<CODIGO>.json (e documentos/sha256/<hash>.json), que a página
/verificar/ do site consulta. Qualquer alteração no PDF muda o SHA-256, e o
validador acusa que o arquivo não confere.

Uso:
  # selar (e registrar)
  python3 -I tools/selar_documento.py selar ENTRADA.pdf SAIDA.pdf \
      --numero VE-2026-001 --titulo "Proposta Comercial" \
      --responsavel "Loame Azevedo da Silva" [--cargo Diretor] [--data 2026-12-04] \
      [--assinatura-img assinatura.png]  # sem ela, linha em branco para assinar à mão \
      [--pfx ecnpj.pfx]   # senha em VALLE_PFX_SENHA (ou é pedida no terminal)
      [--icp-externa]     # vai ser assinado depois com A3 (token/cartão)

  # registrar o arquivo final depois de assinado fora (A3, Assinador SERPRO etc.)
  python3 -I tools/selar_documento.py registrar ASSINADO.pdf --codigo XXXX-XXXX-XXXX

  # cancelar ou marcar como substituído
  python3 -I tools/selar_documento.py status --codigo XXXX-XXXX-XXXX \
      --situacao substituido --motivo "Rev. 1" [--substituido-por YYYY-YYYY-YYYY]

Os registros ficam públicos no site: não ponha nome de cliente nem valores no
título. Requer: pip install pypdf reportlab qrcode pillow (e pyhanko para --pfx).
"""
import argparse, datetime, getpass, hashlib, io, json, os, secrets, sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "documentos"
SITE = "https://valeeng.com.br"
VALIDADOR = SITE + "/verificar/"
ALFABETO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sem 0/O, 1/I/L
EMITENTE = {"razao_social": "Valleteclab Empreendimentos Ltda",
            "nome_fantasia": "Vale Engenharia e Manutenção Industrial",
            "cnpj": "15.130.181/0001-48"}
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]
NAVY, OURO = (0x0B / 255, 0x1F / 255, 0x2A / 255), (0xF2 / 255, 0xC2 / 255, 0x00 / 255)
LOGO = Path(__file__).resolve().parent / "logo_valle.png"


# ---------------------------------------------------------------- utilidades
def norm_codigo(c: str) -> str:
    return "".join(ch for ch in c.upper() if ch.isalnum())


def fmt_codigo(c: str) -> str:
    c = norm_codigo(c)
    return f"{c[:4]}-{c[4:8]}-{c[8:]}"


def novo_codigo() -> str:
    while True:
        c = "".join(secrets.choice(ALFABETO) for _ in range(12))
        if not (PASTA / f"{c}.json").exists():
            return c


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def data_extenso(d: datetime.date) -> str:
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def fontes():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    base = Path("/usr/share/fonts/truetype/liberation")
    try:
        pdfmetrics.registerFont(TTFont("Arial", str(base / "LiberationSans-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("Arial-B", str(base / "LiberationSans-Bold.ttf")))
        return "Arial", "Arial-B"
    except Exception:
        return "Helvetica", "Helvetica-Bold"


def qr_imagem(url: str):
    import qrcode
    from reportlab.lib.utils import ImageReader
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=1)
    q.add_data(url)
    q.make(fit=True)
    buf = io.BytesIO()
    q.make_image(fill_color="#0B1F2A", back_color="white").save(buf, "PNG")
    buf.seek(0)
    return ImageReader(buf)


def espaco_livre_no_fim(pdf: Path, pagina: int, altura_pt: float, rodape_pt: float = 70) -> float | None:
    """Devolve a coordenada y (pt, origem embaixo) onde termina o conteúdo da
    página, olhando a imagem renderizada; None se não der para medir."""
    try:
        import subprocess, tempfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(["pdftoppm", "-r", "72", "-gray", "-f", str(pagina), "-l", str(pagina),
                            "-png", str(pdf), f"{t}/p"], check=True, capture_output=True)
            img = Image.open(next(Path(t).glob("p*.png"))).convert("L")
        w, h = img.size
        px = img.load()
        escala = altura_pt / h
        limite = int(h - rodape_pt / escala)       # ignora o rodapé do timbrado
        x0, x1 = int(w * 0.12), int(w * 0.92)      # ignora a margem (faixa vertical)
        for y in range(limite, 0, -1):
            if any(px[x, y] < 200 for x in range(x0, x1, 2)):
                return altura_pt - y * escala
        return altura_pt
    except Exception:
        return None


# ---------------------------------------------------------------- carimbo
ALT_SELO = 150


def desenhar_selo(c, x, y, larg, reg, qr, F, FB, icp, assinatura_img=None):
    """Carimbo com espaço de assinatura + QR de verificação (canto inferior esquerdo em x, y)."""
    alt = ALT_SELO
    c.saveState()
    c.setFillColorRGB(1, 1, 1)
    c.setStrokeColorRGB(*NAVY)
    c.setLineWidth(1.2)
    c.roundRect(x, y, larg, alt, 6, stroke=1, fill=1)
    # cabeçalho
    c.setFillColorRGB(*NAVY)
    c.roundRect(x, y + alt - 20, larg, 20, 6, stroke=0, fill=1)
    c.rect(x, y + alt - 20, larg, 8, stroke=0, fill=1)
    c.setFillColorRGB(*OURO)
    c.rect(x, y + alt - 22, larg, 2, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont(FB, 8.5)
    c.drawString(x + 10, y + alt - 14, "CARIMBO E ASSINATURA" + (" · ICP-BRASIL" if icp else ""))
    c.setFont(F, 8)
    c.drawRightString(x + larg - 10, y + alt - 14, f"{reg['numero']} · {reg['titulo']}"[:70])
    # coluna da verificação (direita)
    q = 78
    col = 112
    cx = x + larg - col
    c.setStrokeColorRGB(0.85, 0.87, 0.9)
    c.setLineWidth(0.8)
    c.line(cx, y + 8, cx, y + alt - 30)
    c.drawImage(qr, cx + (col - q) / 2, y + alt - 28 - q, q, q)
    c.setFillColorRGB(0.36, 0.40, 0.46)
    c.setFont(F, 6.5)
    c.drawCentredString(cx + col / 2, y + 30, "CÓDIGO DE VERIFICAÇÃO")
    c.setFillColorRGB(*NAVY)
    c.setFont(FB, 10.5)
    c.drawCentredString(cx + col / 2, y + 19, fmt_codigo(reg["codigo"]))
    c.setFont(F, 6.5)
    c.setFillColorRGB(0.2, 0.2, 0.2)
    c.drawCentredString(cx + col / 2, y + 9, VALIDADOR.replace("https://", "").rstrip("/"))
    # coluna da assinatura (esquerda)
    meio = x + (larg - col) / 2
    linha_y = y + 62
    if assinatura_img:
        c.drawImage(str(assinatura_img), meio - 90, linha_y + 2, 180, 46,
                    preserveAspectRatio=True, mask="auto", anchor="s")
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(0.7)
    c.line(meio - 120, linha_y, meio + 120, linha_y)
    c.setFillColorRGB(0, 0, 0)
    c.setFont(FB, 9.5)
    c.drawCentredString(meio, linha_y - 12, reg["responsavel"])
    yy = linha_y - 23
    c.setFont(F, 8)
    sub = " · ".join(v for v in (reg.get("cargo"), reg.get("registro")) if v)
    if sub:
        c.drawCentredString(meio, yy, sub)
        yy -= 10
    c.drawCentredString(meio, yy, f"{EMITENTE['razao_social']} · CNPJ {EMITENTE['cnpj']}")
    yy -= 10
    c.setFillColorRGB(0.36, 0.40, 0.46)
    c.setFont(F, 7.5)
    c.drawCentredString(meio, yy, f"Luís Eduardo Magalhães-BA, {data_extenso(datetime.date.fromisoformat(reg['emitido_em']))}")
    c.restoreState()
    return alt


def faixa_margem(c, altura_pag, reg, F, pagina, total):
    c.saveState()
    c.setFillColorRGB(0.35, 0.38, 0.42)
    c.setFont(F, 6.5)
    c.translate(22, 70)
    c.rotate(90)
    txt = (f"Documento {reg['numero']} emitido digitalmente por {EMITENTE['razao_social']} "
           f"(CNPJ {EMITENTE['cnpj']}) · Código de verificação {fmt_codigo(reg['codigo'])} · "
           f"Confira a autenticidade em {VALIDADOR.replace('https://', '')} · Pág. {pagina}/{total}")
    c.drawString(0, 0, txt)
    c.restoreState()


def folha_autenticacao(c, larg, alt, reg, qr, F, FB, icp, assinatura_img=None):
    """Página extra quando a última não tem espaço para o selo."""
    if LOGO.exists():
        c.drawImage(str(LOGO), 85, alt - 70, width=100, height=34, preserveAspectRatio=True, mask="auto", anchor="sw")
    c.setFillColorRGB(*NAVY)
    c.setFont(FB, 14)
    c.drawCentredString(larg / 2, alt - 130, "FOLHA DE AUTENTICAÇÃO DIGITAL")
    c.setFont(F, 11)
    c.drawCentredString(larg / 2, alt - 148, f"{reg['numero']} · {reg['titulo']}")
    desenhar_selo(c, 85, alt - 330, larg - 85 - 57, reg, qr, F, FB, icp, assinatura_img)
    c.setFillColorRGB(0, 0, 0)
    c.setFont(F, 10)
    texto = c.beginText(85, alt - 360)
    texto.setLeading(15)
    for l in instrucoes(icp):
        texto.textLine(l)
    c.drawText(texto)
    c.setFont(F, 7.5)
    c.drawCentredString(larg / 2, 40, f"{EMITENTE['razao_social']} · CNPJ {EMITENTE['cnpj']} · valeeng.com.br · WhatsApp (77) 99875-5764")
    c.drawCentredString(larg / 2, 30, "Rua Cleriston Andrade, 1189, Sala 210, Centro, Luís Eduardo Magalhães/BA, 47850-000")


def instrucoes(icp):
    l = ["Como conferir este documento:",
         "1. Aponte a câmera para o QR code ou acesse valeeng.com.br/verificar e digite o código.",
         "2. Envie o PDF na mesma página: o site calcula a impressão digital (SHA-256) do arquivo",
         "    no seu navegador, sem enviá-lo a ninguém, e compara com o registro da Vale.",
         "3. Se qualquer letra, número ou página tiver sido alterada, o validador mostra que não confere."]
    if icp:
        l.append("4. A assinatura ICP-Brasil pode ser validada também em validar.iti.gov.br.")
    return l


def carimbar(entrada: Path, saida: Path, reg: dict, icp: bool, assinatura_img=None) -> None:
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas
    F, FB = fontes()
    leitor = PdfReader(str(entrada))
    total = len(leitor.pages)
    qr = qr_imagem(f"{VALIDADOR}?c={reg['codigo']}")
    escritor = PdfWriter(clone_from=leitor)
    alt_selo = ALT_SELO
    ult = leitor.pages[-1]
    L, A = float(ult.mediabox.width), float(ult.mediabox.height)
    fim = espaco_livre_no_fim(entrada, total, A)
    cabe = fim is not None and fim - 24 - alt_selo >= 64
    pagina_extra = not cabe
    total_final = total + (1 if pagina_extra else 0)
    for i, pag in enumerate(escritor.pages, start=1):
        l, a = float(pag.mediabox.width), float(pag.mediabox.height)
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(l, a))
        faixa_margem(c, a, reg, F, i, total_final)
        if i == total and cabe:
            desenhar_selo(c, 85, max(64, fim - 24 - alt_selo), l - 85 - 57, reg, qr, F, FB, icp, assinatura_img)
        c.save()
        buf.seek(0)
        pag.merge_page(PdfReader(buf).pages[0])
    if pagina_extra:
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(L, A))
        folha_autenticacao(c, L, A, reg, qr, F, FB, icp, assinatura_img)
        faixa_margem(c, A, reg, F, total_final, total_final)
        c.save()
        buf.seek(0)
        escritor.add_page(PdfReader(buf).pages[0])
    escritor.add_metadata({"/Title": f"{reg['numero']} - {reg['titulo']}",
                           "/Author": EMITENTE["razao_social"],
                           "/Subject": f"Código de verificação {fmt_codigo(reg['codigo'])} - {VALIDADOR}"})
    with open(saida, "wb") as f:
        escritor.write(f)
    reg["paginas"] = total_final


def assinar_icp(arquivo: Path, pfx: Path, senha: bytes, reg: dict) -> dict:
    """Assinatura PAdES com certificado A1 (ICP-Brasil)."""
    from pyhanko.sign import signers, fields
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    signer = signers.SimpleSigner.load_pkcs12(str(pfx), passphrase=senha)
    if signer is None:
        sys.exit("Não consegui abrir o certificado (senha errada ou arquivo inválido).")
    meta = signers.PdfSignatureMetadata(
        field_name="AssinaturaValle", reason=f"Emissão do documento {reg['numero']}",
        location="Luís Eduardo Magalhães-BA", subfilter=fields.SigSeedSubFilter.PADES,
        md_algorithm="sha256")
    tmp = arquivo.with_suffix(".assinando.pdf")
    with open(arquivo, "rb") as fin, open(tmp, "wb") as fout:
        signers.sign_pdf(IncrementalPdfFileWriter(fin), meta, signer=signer, output=fout)
    tmp.replace(arquivo)
    cert = signer.signing_cert
    return {"tipo": "ICP-Brasil (PAdES)", "titular": cert.subject.human_friendly,
            "emissor": cert.issuer.human_friendly,
            "valido_ate": cert["tbs_certificate"]["validity"]["not_after"].native.date().isoformat()}


# ---------------------------------------------------------------- registro
def salvar(reg: dict) -> None:
    (PASTA / "sha256").mkdir(parents=True, exist_ok=True)
    (PASTA / f"{reg['codigo']}.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n")
    for h in reg["sha256"]:
        (PASTA / "sha256" / f"{h}.json").write_text(json.dumps({"codigo": reg["codigo"]}) + "\n")


def carregar(codigo: str) -> dict:
    p = PASTA / f"{norm_codigo(codigo)}.json"
    if not p.exists():
        sys.exit(f"Código {codigo} não encontrado em {PASTA}.")
    return json.loads(p.read_text())


def cmd_selar(a):
    entrada, saida = Path(a.entrada), Path(a.saida)
    reg = {"versao": 1, "codigo": novo_codigo(), "numero": a.numero.strip().upper(),
           "titulo": a.titulo.strip(), "responsavel": a.responsavel.strip(),
           "cargo": (a.cargo or "").strip() or None, "registro": (a.registro or "").strip() or None,
           "emitente": EMITENTE, "emitido_em": a.data or datetime.date.today().isoformat(),
           "situacao": "valido", "assinatura": None, "sha256": []}
    icp = bool(a.pfx) or a.icp_externa
    carimbar(entrada, saida, reg, icp, a.assinatura_img)
    if a.pfx:
        senha = os.environ.get("VALLE_PFX_SENHA") or getpass.getpass("Senha do certificado: ")
        reg["assinatura"] = assinar_icp(saida, Path(a.pfx), senha.encode(), reg)
    elif a.icp_externa:
        reg["assinatura"] = {"tipo": "ICP-Brasil (pendente)"}
    reg["sha256"] = [sha256(saida)]
    salvar(reg)
    print(f"Selado: {saida}\nCódigo: {fmt_codigo(reg['codigo'])}\nSHA-256: {reg['sha256'][0]}\n"
          f"Link: {VALIDADOR}?c={reg['codigo']}")
    if a.icp_externa:
        print("Assine o PDF com o token/cartão e rode depois:\n"
              f"  python3 -I tools/selar_documento.py registrar ASSINADO.pdf --codigo {fmt_codigo(reg['codigo'])}")


def cmd_registrar(a):
    reg = carregar(a.codigo)
    h = sha256(Path(a.arquivo))
    if a.substituir_hash:
        for antigo in reg["sha256"]:
            (PASTA / "sha256" / f"{antigo}.json").unlink(missing_ok=True)
        reg["sha256"] = []
    if h not in reg["sha256"]:
        reg["sha256"].append(h)
    if reg.get("assinatura", {}) and reg["assinatura"].get("tipo") == "ICP-Brasil (pendente)":
        reg["assinatura"] = {"tipo": "ICP-Brasil (assinado externamente)"}
    salvar(reg)
    print(f"Registrado {a.arquivo} no código {fmt_codigo(reg['codigo'])}\nSHA-256: {h}")


def cmd_status(a):
    reg = carregar(a.codigo)
    reg["situacao"] = a.situacao
    reg["motivo"] = a.motivo or None
    reg["substituido_por"] = norm_codigo(a.substituido_por) if a.substituido_por else None
    reg["situacao_em"] = datetime.date.today().isoformat()
    salvar(reg)
    print(f"{fmt_codigo(reg['codigo'])}: {a.situacao}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selar")
    s.add_argument("entrada"); s.add_argument("saida")
    s.add_argument("--numero", required=True); s.add_argument("--titulo", required=True)
    s.add_argument("--responsavel", required=True); s.add_argument("--data")
    s.add_argument("--cargo", help='ex.: "Diretor"'); s.add_argument("--registro", help='ex.: "CREA-BA 1021058599"')
    s.add_argument("--assinatura-img", help="PNG da assinatura (fundo transparente ou branco); sem ela o carimbo sai com a linha em branco para assinar à mão")
    s.add_argument("--pfx"); s.add_argument("--icp-externa", action="store_true")
    s.set_defaults(f=cmd_selar)
    r = sub.add_parser("registrar")
    r.add_argument("arquivo"); r.add_argument("--codigo", required=True)
    r.add_argument("--substituir-hash", action="store_true",
                   help="apaga os hashes anteriores (ex.: versão só selada antes da assinatura A3)")
    r.set_defaults(f=cmd_registrar)
    t = sub.add_parser("status")
    t.add_argument("--codigo", required=True)
    t.add_argument("--situacao", required=True, choices=["valido", "substituido", "cancelado"])
    t.add_argument("--motivo"); t.add_argument("--substituido-por")
    t.set_defaults(f=cmd_status)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
