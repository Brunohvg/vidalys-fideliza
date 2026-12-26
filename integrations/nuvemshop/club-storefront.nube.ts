/** Vidalys Fideliza — o clube na vitrine da loja.
 *
 * NÃO FOI CONSTRUÍDO NEM EXECUTADO. Este arquivo é fonte para revisão: o
 * toolchain do NubeSDK não roda no ambiente onde ele foi escrito, então nada
 * aqui passou por build, por navegador ou por loja de verdade. Antes de instalar
 * em qualquer loja que não seja de demonstração, ver a seção "Antes de publicar"
 * no fim do arquivo. Ele depende de permissão de Scripts no Portal de Parceiros.
 *
 * O que ele faz: diz para quem está comprando quanto aquela compra devolve em
 * crédito. É a única informação que falta na jornada — a cliente só descobre o
 * clube depois, por e-mail, quando a decisão de compra já passou.
 *
 * O que ele NÃO faz, de propósito:
 *   - não mostra saldo de ninguém. A vitrine roda no domínio da loja e dali não
 *     dá para provar quem é a pessoa; e-mail digitado no checkout não prova
 *     nada. Saldo fica no portal da cliente, atrás da verificação do e-mail
 *     dela. Um endpoint público que trocasse e-mail por saldo seria um oráculo
 *     de enumeração;
 *   - não lê nem envia e-mail, telefone, documento ou identificador de pessoa;
 *   - não toca no DOM e não guarda nada no navegador;
 *   - não faz conta própria. Quanto rende quem responde é o servidor, pela mesma
 *     função que credita de verdade. Script que calcula sozinho um dia promete
 *     um valor e o crédito chega outro.
 */
import type { NubeSDK, NubeSDKState } from "@tiendanube/nube-sdk-types";
import { box, txt } from "@tiendanube/nube-sdk-ui";

/** Trocar pelo domínio da API no momento do build. */
const API = "https://SUA-API.example";

type Program = {
  store_name: string;
  store_slug: string;
  club_url: string;
  earning_open: boolean;
  mode: "giftback" | "points";
  giftback?: {
    percent_bps: number;
    cap_cents: number;
    spend_min_order_cents: number;
    validity_days: number;
    hold_days: number;
  };
};

type Earning = {
  amount_cents: number;
  earns: number;
  /** O crédito chegou no máximo que esta loja dá por compra.
   *  NÃO é o teto interno do piloto: esse não aparece para quem compra. */
  at_store_cap: boolean;
  unit: "cents" | "points";
  earning_open: boolean;
};

const brl = (cents: number): string =>
  (cents / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

/** O total do carrinho em centavos, ou null quando não dá para confiar no número.
 *
 * ATENÇÃO: a documentação do NubeSDK tipa `cart.prices.total` como `number` e
 * NÃO diz a unidade. A leitura aqui assume reais (120.5 = R$ 120,50), por
 * coerência com a API REST da Nuvemshop, que devolve preço como decimal em
 * string, e com o `price` do item, documentado como string "para corresponder à
 * resposta da API". É uma INFERÊNCIA, não um fato verificado: confirmar na loja
 * de demonstração antes de publicar. Se estiver errado, o valor sai 100x maior.
 *
 * Por isso a guarda: diante de qualquer número que não pareça dinheiro, a
 * função devolve null e a vitrine não escreve nada. Silêncio é melhor do que um
 * número errado na tela de quem está decidindo a compra.
 */
function totalInCents(state: Readonly<NubeSDKState>): number | null {
  const total = state.cart?.prices?.total;
  if (typeof total !== "number" || !Number.isFinite(total) || total <= 0) return null;
  const cents = Math.round(total * 100);
  if (!Number.isSafeInteger(cents) || cents <= 0 || cents > 100_000_000) return null;
  return cents;
}

async function getJson<T>(url: string): Promise<T | null> {
  try {
    const response = await fetch(url, { method: "GET", credentials: "omit" });
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    // Vitrine da loja não quebra por causa do nosso clube.
    return null;
  }
}

export function App(nube: NubeSDK): void {
  const storeId = String(nube.getState().store?.id ?? "");
  if (!storeId) return;

  let program: Program | null = null;
  let loaded = false;
  // Uma resposta por total: carrinho mexe muito e cada mexida dispara evento.
  const seen = new Map<number, Earning>();
  let revision = 0;

  const rule = (): string | null => {
    if (!program?.earning_open || program.mode !== "giftback" || !program.giftback) return null;
    const { percent_bps, cap_cents } = program.giftback;
    const percent = (percent_bps / 100).toLocaleString("pt-BR", { maximumFractionDigits: 2 });
    return `Clube ${program.store_name}: ${percent}% de volta em crédito, até ${brl(cap_cents)} por compra.`;
  };

  /** Uma linha de texto com `key`, que `nube.render` exige em cada elemento.
   *
   * O cast existe porque a tipagem publicada de `box` não declara `key` nas
   * props, mas a documentação de slots exige a chave em todo elemento passado
   * em array. Está isolado aqui, em um lugar só, em vez de espalhado: se a
   * tipagem mudar, é esta função que muda. Confirmar no build. */
  const line = (text: string, key: string) => {
    const node = box({ children: [txt({ children: text })] });
    return { ...node, key } as typeof node;
  };

  async function ensureProgram(): Promise<void> {
    if (loaded) return;
    loaded = true;
    program = await getJson<Program>(`${API}/api/v1/public/storefront/${storeId}/`);
    paintRule();
  }

  function paintRule(): void {
    const text = rule();
    // Loja que não pode conceder crédito agora não promete nada: a vitrine fica
    // calada. Dizer "existe um clube, mas você não ganha nada" é pior que nada.
    if (!text) {
      nube.clearSlot("after_product_detail_price");
      return;
    }
    nube.render("after_product_detail_price", [line(text, "vf-rule")]);
  }

  async function paintCart(state: Readonly<NubeSDKState>): Promise<void> {
    await ensureProgram();
    if (!program?.earning_open) { nube.clearSlot("after_cart_summary"); return; }

    const cents = totalInCents(state);
    if (cents === null) { nube.clearSlot("after_cart_summary"); return; }

    const current = ++revision;
    const cached = seen.get(cents);
    const earning = cached ?? await getJson<Earning>(
      `${API}/api/v1/public/storefront/${storeId}/earning/?amount_cents=${cents}`);
    // Carrinho mudou de novo enquanto a resposta vinha: a resposta velha mente.
    if (current !== revision) return;
    if (!earning || !earning.earning_open || earning.earns <= 0) {
      nube.clearSlot("after_cart_summary");
      return;
    }
    if (!cached) seen.set(cents, earning);

    // "Aproximadamente" não é modéstia: o frete ainda pode mudar o total, e o
    // crédito é calculado sobre o total do pedido pago.
    const value = earning.unit === "cents"
      ? `aproximadamente ${brl(earning.earns)} de volta em crédito`
      : `aproximadamente ${earning.earns} ponto(s)`;
    const capped = earning.at_store_cap ? " — é o máximo desta loja por compra" : "";
    nube.render("after_cart_summary", [
      line(`Esta compra te dá ${value}${capped}.`, "vf-cart"),
    ]);
  }

  void ensureProgram();
  nube.on("cart:update", (state) => { void paintCart(state); });
  nube.on("checkout:ready", (state) => { void paintCart(state); });
}

/* Antes de publicar fora de uma loja de demonstração:
 *
 * 1. CONFIRMAR A UNIDADE de `cart.prices.total` na loja de demonstração. Ver a
 *    nota em `totalInCents`. Errar isso mostra um valor 100x maior.
 * 2. Trocar `API` pelo domínio real no build.
 * 3. Conferir os nomes dos slots contra a documentação vigente: eles mudam, e
 *    `before_add_to_cart_pdp` já virou apelido obsoleto de
 *    `before_product_detail_add_to_cart`.
 * 4. Verificar o CORS da API para o domínio da loja. As duas rotas respondem
 *    `Access-Control-Allow-Origin: *` SEM credencial, de propósito: não há nada
 *    pessoal nelas. Se um dia alguém puser saldo ali, isto tem que mudar junto.
 * 5. Medir o custo. São duas rotas públicas com limite por IP e por minuto; uma
 *    vitrine movimentada é muito IP diferente, não muita chamada por IP.
 * 6. Testar o caminho triste: API fora do ar, resposta 404, resposta lenta. A
 *    vitrine da loja não pode quebrar por causa do clube.
 */
