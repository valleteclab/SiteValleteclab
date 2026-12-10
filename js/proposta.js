/* Portal de propostas: decifra no navegador a proposta publicada por
   tools/publicar_proposta.py (PBKDF2-SHA256 + AES-256-GCM). */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const WHATS = "5577998755764";
  let chave = null, dados = null;

  const normNumero = (n) => n.trim().toUpperCase().replace(/\s+/g, "");
  const normCodigo = (c) => c.toUpperCase().replace(/[^A-Z0-9]/g, "");
  const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const enc = new TextEncoder();

  async function idPublico(numero) {
    const h = await crypto.subtle.digest("SHA-256", enc.encode("vale-proposta:" + numero));
    return Array.from(new Uint8Array(h)).map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 32);
  }

  async function derivar(numero, codigo, salt, iter) {
    const base = await crypto.subtle.importKey("raw", enc.encode(numero + ":" + codigo), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter },
      base, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
  }

  const dataBR = (s) => {
    if (!s) return "";
    const [a, m, d] = s.split("-");
    return d ? `${d}/${m}/${a}` : s;
  };
  const tamanho = (b) => b > 1048576 ? (b / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.round(b / 1024) + " KB";

  function el(tag, attrs, ...filhos) {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    });
    filhos.flat().forEach((f) => f != null && e.append(f));
    return e;
  }

  async function baixarArquivo(item) {
    const r = await fetch("/propostas/" + item.bin, { cache: "no-store" });
    if (!r.ok) throw new Error("arquivo indisponível");
    const buf = new Uint8Array(await r.arrayBuffer());
    const claro = await crypto.subtle.decrypt({ name: "AES-GCM", iv: buf.slice(0, 12) }, chave, buf.slice(12));
    return new Blob([claro], { type: item.tipo });
  }

  async function abrir(item, modo, botao) {
    const txt = botao.textContent;
    botao.disabled = true; botao.textContent = "Abrindo…";
    try {
      const blob = await baixarArquivo(item);
      if (item.tipo === "text/html") {
        $("viewer-titulo").textContent = item.titulo;
        $("viewer-frame").srcdoc = await blob.text();
        $("viewer").hidden = false;
        document.body.style.overflow = "hidden";
      } else {
        const url = URL.createObjectURL(blob);
        if (modo === "baixar") {
          el("a", { href: url, download: item.nome_arquivo }).click();
        } else {
          window.open(url, "_blank", "noopener");
        }
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      }
    } catch (e) {
      alertaErro("Não foi possível abrir o arquivo. Tente de novo ou fale conosco.");
    } finally {
      botao.disabled = false; botao.textContent = txt;
    }
  }

  function alertaErro(msg) { const e = $("erro"); e.textContent = msg; e.hidden = false; }

  function linhaArquivo(item, entregavel) {
    const acoes = [];
    if (item.tipo === "text/html") {
      acoes.push(el("button", { class: "pp-btn", type: "button", onclick: (ev) => abrir(item, "ver", ev.currentTarget) }, "Abrir painel"));
    } else {
      acoes.push(el("button", { class: "pp-btn", type: "button", onclick: (ev) => abrir(item, "ver", ev.currentTarget) }, "Ver"));
      acoes.push(el("button", { class: "pp-btn pp-btn--ghost", type: "button", onclick: (ev) => abrir(item, "baixar", ev.currentTarget) }, "Baixar"));
    }
    return el("li", { class: entregavel ? "pp-doc pp-doc--ent" : "pp-doc" },
      el("div", { class: "pp-doc__ico" }, item.tipo === "text/html" ? "📊" : "📄"),
      el("div", { class: "pp-doc__txt" },
        el("b", null, item.titulo, item.exemplo ? el("span", { class: "pp-pill" }, "exemplo") : null),
        el("small", null, item.descricao || (item.nome_arquivo + " · " + tamanho(item.tamanho)))),
      el("div", { class: "pp-doc__acoes" }, acoes));
  }

  function mostrar(p) {
    $("p-numero").textContent = "Proposta " + p.numero + (p.revisao ? " · " + p.revisao : "");
    $("p-objeto").textContent = p.objeto;
    $("p-cliente").textContent = [p.cliente, p.local].filter(Boolean).join(" · ");
    $("p-status").textContent = p.status || "Enviada";
    if (p.resumo) { $("p-resumo").textContent = p.resumo; $("c-resumo").hidden = false; }

    const dl = $("p-dados"); dl.replaceChildren();
    [["Cliente", p.cliente], ["Contato", p.contato], ["Emitida em", dataBR(p.emitida)],
     ["Válida até", dataBR(p.validade)], ["Valor", p.valor], ["Prazo", p.prazo]]
      .filter(([, v]) => v).forEach(([k, v]) => dl.append(el("dt", null, k), el("dd", null, v)));

    $("p-docs").replaceChildren(...(p.documentos || []).map((d) => linhaArquivo(d, false)));
    if ((p.entregaveis || []).length) {
      $("p-entregaveis").replaceChildren(...p.entregaveis.map((d) => linhaArquivo(d, true)));
      $("c-entregaveis").hidden = false;
    }
    if ((p.etapas || []).length) {
      $("p-etapas").replaceChildren(...p.etapas.map((e) =>
        el("li", { class: e.feito ? "ok" : "" }, el("b", null, e.nome), e.data ? el("small", null, dataBR(e.data)) : null)));
      $("c-etapas").hidden = false;
    }
    const r = p.responsavel || {};
    $("p-resp").textContent = r.nome ? "Responsável: " + r.nome : "Dúvidas sobre esta proposta?";
    $("p-whats").href = "https://wa.me/" + (r.whatsapp || WHATS) + "?text=" +
      encodeURIComponent("Olá! Tenho uma dúvida sobre a proposta " + p.numero + ".");

    $("acesso").hidden = true; $("proposta").hidden = false;
    document.title = "Proposta " + p.numero + " | Vale Engenharia";
    window.scrollTo(0, 0);
  }

  $("form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    $("erro").hidden = true;
    const numero = normNumero($("numero").value), codigo = normCodigo($("codigo").value);
    const btn = $("entrar"); btn.disabled = true; btn.textContent = "Verificando…";
    try {
      const r = await fetch("/propostas/" + (await idPublico(numero)) + ".json", { cache: "no-store" });
      if (!r.ok) throw new Error("nao-encontrada");
      const m = await r.json();
      chave = await derivar(numero, codigo, b64(m.salt), m.iter);
      const claro = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64(m.nonce) }, chave, b64(m.dados));
      dados = JSON.parse(new TextDecoder().decode(claro));
      mostrar(dados);
    } catch (e) {
      chave = null;
      alertaErro("Número ou código não conferem. Confira os dados enviados junto com a proposta.");
    } finally {
      btn.disabled = false; btn.textContent = "Abrir proposta";
    }
  });

  $("sair").addEventListener("click", () => {
    chave = null; dados = null;
    $("codigo").value = ""; $("proposta").hidden = true; $("acesso").hidden = false;
    document.title = "Consultar proposta | Vale Engenharia";
  });
  $("viewer-fechar").addEventListener("click", () => {
    $("viewer").hidden = true; $("viewer-frame").srcdoc = ""; document.body.style.overflow = "";
  });

  /* Painéis interativos guardam o que o cliente digita (comentários, parecer)
     neste navegador. O painel roda isolado e pede/entrega os dados por mensagem. */
  const CHAVE_PAINEL = (k) => "vale-painel:" + (dados ? dados.numero : "") + ":" + String(k).slice(0, 80);
  window.addEventListener("message", (ev) => {
    const frame = $("viewer-frame");
    if (!frame || ev.source !== frame.contentWindow || !dados) return;
    const m = ev.data || {};
    try {
      if (m.t === "vale:salvar" && typeof m.k === "string") {
        localStorage.setItem(CHAVE_PAINEL(m.k), JSON.stringify(m.v));
      } else if (m.t === "vale:pedir" && typeof m.k === "string") {
        const v = JSON.parse(localStorage.getItem(CHAVE_PAINEL(m.k)) || "null");
        if (v) frame.contentWindow.postMessage({ t: "vale:estado", k: m.k, v }, "*");
      }
    } catch (e) { /* navegador sem armazenamento: o painel segue funcionando sem guardar */ }
  });

  const q = new URLSearchParams(location.search).get("n");
  if (q) { $("numero").value = normNumero(q); $("codigo").focus(); }
})();
