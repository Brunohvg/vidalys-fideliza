/* VIDALYS FIDELIZA — Convite do clube na vitrine da loja.
 *
 * Servido por /static/clube-vitrine.js. O lojista cola duas linhas no tema e
 * nunca mais volta nele: o que aparece, quando e com que cara é configurado no
 * painel, em Meu clube → Vitrine.
 *
 * Nasce desligado. No celular o card vira folha no rodapé e nunca cobre a tela,
 * porque interstitial intrusivo é penalizado pelo Google no site inteiro da loja.
 * Não mostra saldo e não pede e-mail: na vitrine ninguém prova quem é.
 * Todo texto do lojista entra por textContent, nunca por innerHTML.
 * Se a API cair, nada aparece e a loja segue intacta.
 */
(function () {
  "use strict";
  var host = document.getElementById("vf-clube");
  if (!host) return;
  var API = (host.getAttribute("data-api") || "").replace(/\/+$/, "");
  var STORE = host.getAttribute("data-store") || "";
  if (!API || !STORE) return;

  var KEY = "vf_clube_fechado_" + STORE;
  var HEX = /^#[0-9a-fA-F]{6}$/;
  var small = function () { return window.matchMedia("(max-width: 640px)").matches; };

  function dismissedRecently(days) {
    if (!days) return false;
    try {
      var at = Number(window.localStorage.getItem(KEY) || 0);
      return at > 0 && (Date.now() - at) < days * 86400000;
    } catch (e) { return false; }           // navegador sem storage: mostra
  }
  function remember() {
    try { window.localStorage.setItem(KEY, String(Date.now())); } catch (e) {}
  }

  function money(cents) {
    return (cents / 100).toLocaleString("pt-BR", {currency: "BRL", style: "currency"});
  }
  function onCart() {
    return /(^|\/)(carrinho|cart|checkout)(\/|$|\?)/i.test(window.location.pathname);
  }

  function style(accent) {
    var css = document.createElement("style");
    // A cor é validada aqui também, e não só no servidor: se um dia alguém
    // servir um valor estranho, ele não vira CSS arbitrário nesta loja.
    var c = HEX.test(accent) ? accent : "#6A3DF0";
    css.textContent = [
      '#vf-clube *{box-sizing:border-box}',
      '.vf-k{position:fixed;z-index:2147483000;font:500 15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1F1340}',
      '.vf-k-bar{left:0;right:0;bottom:0;background:#fff;border-top:1px solid #E6DFF7;',
      'box-shadow:0 -6px 24px rgba(31,19,64,.10);padding:12px 16px;display:flex;',
      'flex-wrap:wrap;align-items:center;gap:8px 14px}',
      '.vf-k-card{right:20px;bottom:20px;width:360px;max-width:calc(100vw - 32px);background:#fff;',
      'border:1px solid #E6DFF7;border-radius:16px;box-shadow:0 18px 50px rgba(31,19,64,.18);padding:20px}',
      '@media(max-width:640px){.vf-k-card{left:0;right:0;bottom:0;width:auto;max-width:none;',
      'border-radius:16px 16px 0 0;border-left:0;border-right:0;border-bottom:0}}',
      '.vf-k h2{margin:0 0 4px;font-size:16px;font-weight:800;line-height:1.3}',
      '.vf-k p{margin:0;font-size:14.5px;color:#574B78}',
      '.vf-k-val{margin:10px 0 0;padding:10px 12px;border-radius:10px;background:' + c + '14;',
      'color:' + c + ';font-weight:800;font-size:15px}',
      '.vf-k a{display:inline-flex;align-items:center;justify-content:center;min-height:46px;',
      'padding:0 20px;border-radius:999px;background:' + c + ';color:#fff;text-decoration:none;',
      'font-weight:700;white-space:nowrap}',
      '.vf-k a:focus-visible,.vf-k button:focus-visible{outline:3px solid ' + c + '66;outline-offset:2px}',
      '.vf-k-bar a{margin-left:auto}',
      '.vf-k-card a{margin-top:14px;width:100%}',
      '.vf-k-x{position:absolute;top:8px;right:8px;width:40px;height:40px;border:0;background:none;',
      'color:#8B7FA8;font-size:22px;line-height:1;cursor:pointer;border-radius:50%}',
      '.vf-k-bar .vf-k-x{position:static;width:40px;height:40px;flex:none}',
      '.vf-k-card{position:fixed}',
      '@media(max-width:640px){.vf-k-bar a{margin-left:0;width:100%}}'
    ].join("");
    document.head.appendChild(css);
  }

  function texts(program, promo) {
    var head = promo.headline || ("Clube " + (program.store_name || ""));
    var body = promo.body;
    if (!body) {
      if (program.mode === "giftback" && program.giftback) {
        var pct = (program.giftback.percent_bps / 100).toLocaleString("pt-BR", {maximumFractionDigits: 2});
        body = "Ganhe " + pct + "% de volta em cada compra, até " +
               money(program.giftback.cap_cents) + ". É grátis para participar.";
      } else {
        body = "Junte pontos em cada compra e troque por desconto. É grátis para participar.";
      }
    }
    return {head: head, body: body, cta: promo.cta || "Quero participar"};
  }

  function render(program, promo) {
    var t = texts(program, promo);
    var card = promo.layout === "card";
    var box = document.createElement(card ? "section" : "div");
    box.className = "vf-k " + (card ? "vf-k-card" : "vf-k-bar");
    if (card) {
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-modal", "false");       // não prende o foco: não é bloqueio
      box.setAttribute("aria-label", t.head);
    }

    var text = document.createElement("div");
    var h = document.createElement("h2");
    h.textContent = t.head;                           // textContent, nunca innerHTML
    var p = document.createElement("p");
    p.textContent = t.body;
    text.appendChild(h);
    text.appendChild(p);
    box.appendChild(text);

    var link = document.createElement("a");
    link.href = API + program.club_url;
    link.textContent = t.cta;
    link.rel = "noopener";

    var close = document.createElement("button");
    close.type = "button";
    close.className = "vf-k-x";
    close.setAttribute("aria-label", "Fechar o convite do clube");
    close.textContent = "×";
    close.addEventListener("click", function () { remember(); box.remove(); });

    if (card) { box.appendChild(link); box.appendChild(close); }
    else { box.appendChild(link); box.appendChild(close); }

    document.addEventListener("keydown", function esc(e) {
      if (e.key === "Escape" && box.isConnected) { remember(); box.remove(); document.removeEventListener("keydown", esc); }
    });

    host.appendChild(box);

    // Valor deste carrinho: só no carrinho, só se o lojista quis, e só se a
    // conta vier do servidor. Promessa com número errado é pior que sem número.
    if (promo.show_cart_value && onCart()) addCartValue(box, text);
  }

  function cartTotalCents() {
    // Os temas da Nuvemshop expõem o total em lugares diferentes. Sem um número
    // em que dê para confiar, o bloco simplesmente não aparece.
    var el = document.querySelector("[data-store-total-price],[data-cart-total],.js-cart-total");
    if (!el) return null;
    var raw = el.getAttribute("data-store-total-price") || el.getAttribute("data-cart-total") || el.textContent || "";
    var digits = String(raw).replace(/[^\d,.-]/g, "").replace(/\.(?=\d{3}\b)/g, "").replace(",", ".");
    var value = Number(digits);
    if (!isFinite(value) || value <= 0) return null;
    var cents = Math.round(value * 100);
    return (cents > 0 && cents <= 100000000) ? cents : null;
  }

  function addCartValue(box, text) {
    var cents = cartTotalCents();
    if (cents === null) return;
    fetch(API + "/api/v1/public/storefront/" + encodeURIComponent(STORE) +
          "/earning/?amount_cents=" + cents, {method: "GET", credentials: "omit"})
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (e) {
        if (!e || e.earning_open !== true || !(e.earns > 0) || !box.isConnected) return;
        var line = document.createElement("p");
        line.className = "vf-k-val";
        line.textContent = e.unit === "cents"
          ? "Esta compra te daria " + money(e.earns) + " de volta"
          : "Esta compra te daria " + e.earns + " ponto(s)";
        text.appendChild(line);
      })
      .catch(function () {});
  }

  function start(program) {
    var promo = program && program.promo;
    if (!program || program.earning_open !== true) return;   // loja que não concede não promete
    if (!promo || promo.enabled !== true) return;            // nasce desligado
    if (dismissedRecently(promo.frequency_days)) return;
    if (promo.trigger === "cart" && !onCart()) return;

    style(promo.accent);
    var go = function () { render(program, promo); };
    if (promo.trigger === "delay") window.setTimeout(go, Math.min(promo.delay_seconds || 0, 60) * 1000);
    else go();
  }

  try {
    fetch(API + "/api/v1/public/storefront/" + encodeURIComponent(STORE) + "/",
          {method: "GET", credentials: "omit"})
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(start)
      .catch(function () {});
  } catch (e) {}
})();
