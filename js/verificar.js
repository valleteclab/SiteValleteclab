/* Validador de documentos da Vale Engenharia.
   Consulta /documentos/<CODIGO>.json, gerado por tools/selar_documento.py, e
   compara o SHA-256 do PDF, calculado no próprio navegador. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let atual = null; // registro carregado

  const norm = (c) => (c || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  const fmt = (c) => `${c.slice(0, 4)}-${c.slice(4, 8)}-${c.slice(8)}`;
  const dataBR = (s) => { if (!s) return ""; const [a, m, d] = s.split("-"); return `${d}/${m}/${a}`; };
  const hex = (buf) => Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");

  async function buscar(caminho) {
    const r = await fetch(caminho, { cache: "no-store" });
    if (r.status === 404) return null;
    if (!r.ok) throw new Error("http " + r.status);
    return r.json();
  }
  const porCodigo = (c) => buscar(`/documentos/${c}.json`);
  const porHash = async (h) => {
    const p = await buscar(`/documentos/sha256/${h}.json`);
    return p ? porCodigo(p.codigo) : null;
  };

  function banner(tipo, titulo, texto) {
    const ico = { ok: "✅", alerta: "⚠️", erro: "⛔" }[tipo];
    $("banner").className = "vf-banner vf-" + tipo;
    $("b-ico").textContent = ico;
    $("b-titulo").textContent = titulo;
    $("b-texto").textContent = texto;
    $("resultado").hidden = false;
  }

  function mostrarDados(reg, hashConferido) {
    const dl = $("dados");
    dl.textContent = "";
    const linhas = [
      ["Documento", `${reg.numero} · ${reg.titulo}`],
      ["Código", fmt(reg.codigo)],
      ["Emitente", `${reg.emitente.razao_social}`],
      ["CNPJ", reg.emitente.cnpj],
      ["Responsável", reg.responsavel],
      ["Emitido em", dataBR(reg.emitido_em) + " · Luís Eduardo Magalhães-BA"],
      ["Páginas", String(reg.paginas || "")],
      ["Situação", { valido: "Válido", substituido: "Substituído", cancelado: "Cancelado" }[reg.situacao] || reg.situacao],
    ];
    if (reg.assinatura) {
      const a = reg.assinatura;
      linhas.push(["Assinatura", a.tipo + (a.titular ? ` · ${a.titular}` : "")]);
    } else {
      linhas.push(["Assinatura", "Selo digital Vale (sem certificado ICP-Brasil)"]);
    }
    if (reg.motivo) linhas.push(["Motivo", reg.motivo]);
    if (hashConferido) linhas.push(["SHA-256", hashConferido]);
    for (const [k, v] of linhas) {
      if (!v) continue;
      const dt = document.createElement("dt"); dt.textContent = k;
      const dd = document.createElement("dd"); dd.textContent = v;
      if (k === "SHA-256") dd.className = "vf-hash";
      dl.append(dt, dd);
    }
    if (reg.substituido_por) {
      const dt = document.createElement("dt"); dt.textContent = "Versão vigente";
      const dd = document.createElement("dd");
      const a = document.createElement("a");
      a.href = `?c=${reg.substituido_por}`; a.textContent = fmt(reg.substituido_por);
      dd.append(a); dl.append(dt, dd);
    }
    $("c-dados").hidden = false;
    $("conferir").hidden = !!hashConferido;
  }

  function avisoSituacao(reg) {
    if (reg.situacao === "cancelado") return ["erro", "Documento cancelado", "Este documento foi emitido pela Vale Engenharia, mas foi cancelado e não tem mais validade."];
    if (reg.situacao === "substituido") return ["alerta", "Documento substituído", "Este documento foi emitido pela Vale Engenharia, mas existe uma versão mais nova. Confira a versão vigente abaixo."];
    return null;
  }

  async function verificarCodigo(codigo) {
    const c = norm(codigo);
    if (c.length !== 12) { banner("erro", "Código inválido", "O código tem 12 letras e números, no formato XXXX-XXXX-XXXX."); $("c-dados").hidden = true; return; }
    try {
      const reg = await porCodigo(c);
      if (!reg) { atual = null; $("c-dados").hidden = true; banner("erro", "Código não encontrado", "Não há documento da Vale Engenharia com este código. Confira se digitou corretamente."); return; }
      atual = reg;
      const s = avisoSituacao(reg);
      if (s) banner(...s);
      else banner("ok", "Documento registrado pela Vale Engenharia", "O código é válido. Envie o PDF que você recebeu para confirmar que o arquivo não foi alterado.");
      mostrarDados(reg, null);
      history.replaceState(null, "", "?c=" + c);
    } catch (e) {
      banner("erro", "Não foi possível consultar agora", "Verifique sua conexão e tente de novo.");
    }
  }

  async function verificarArquivo(arquivo) {
    if (!arquivo) return;
    banner("alerta", "Conferindo o arquivo…", arquivo.name);
    try {
      const h = hex(await crypto.subtle.digest("SHA-256", await arquivo.arrayBuffer()));
      let reg = atual && atual.sha256.includes(h) ? atual : await porHash(h);
      if (reg) {
        atual = reg;
        $("codigo").value = fmt(reg.codigo);
        history.replaceState(null, "", "?c=" + reg.codigo);
        const s = avisoSituacao(reg);
        if (s) banner(s[0], s[1] + " · arquivo original", s[2]);
        else banner("ok", "Documento autêntico e íntegro", `O arquivo "${arquivo.name}" é idêntico ao emitido pela Vale Engenharia. Nenhuma alteração foi feita.`);
        mostrarDados(reg, h);
        return;
      }
      if (atual) {
        banner("erro", "O arquivo NÃO confere com o original", `O código ${fmt(atual.codigo)} existe, mas o arquivo "${arquivo.name}" é diferente do emitido. Ele pode ter sido alterado, editado ou impresso e escaneado. Peça uma cópia original à Vale Engenharia.`);
        mostrarDados(atual, null);
        $("conferir").hidden = true;
      } else {
        $("c-dados").hidden = true;
        banner("erro", "Arquivo não encontrado nos registros", `Não encontramos "${arquivo.name}" entre os documentos emitidos. Se ele tiver o selo da Vale, digite o código do selo: se o código existir, o arquivo foi alterado depois da emissão.`);
      }
    } catch (e) {
      banner("erro", "Não foi possível conferir o arquivo", "Tente de novo ou use outro navegador.");
    }
  }

  $("form").addEventListener("submit", (e) => { e.preventDefault(); verificarCodigo($("codigo").value); });
  $("arquivo").addEventListener("change", (e) => { verificarArquivo(e.target.files[0]); e.target.value = ""; });
  $("btn-pdf").addEventListener("click", () => $("arquivo").click());
  const drop = $("drop");
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("sobre"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("sobre"); }));
  drop.addEventListener("drop", (e) => verificarArquivo(e.dataTransfer.files[0]));

  const q = new URLSearchParams(location.search).get("c");
  if (q) { $("codigo").value = fmt(norm(q)); verificarCodigo(q); }
})();
