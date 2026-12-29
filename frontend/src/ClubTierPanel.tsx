/* Meu clube -> Como ganhar -> Níveis VIP.

   O motor de nível existia sem tela: ninguém conseguia cadastrar nível, então
   o recurso nunca rodava numa loja. Esta é a porta.

   Duas coisas que o lojista não adivinha sozinho e a tela diz:
   - o teto por venda continua valendo acima do nível;
   - sem nível de entrada em zero, quem gasta pouco fica fora.

   E uma que ele precisa ver ANTES de escolher: quanto cada multiplicador
   devolve numa compra de R$ 100, na regra que ele mesmo salvou. Escolher "2x"
   no escuro é como se erra uma tela destas.

   Vocabulário: aqui é NÍVEL. "Faixa" já é a faixa de troca, em "Como usar". */
import {useCallback, useEffect, useState} from "react";
import {Check, Pencil, Plus, Trash2, TriangleAlert, X} from "lucide-react";
import {merchantApi, type ClubTier} from "./api";
import "./club-tiers.css";

const BASE_BPS = 10_000;
const POINT_CENTS = 1;
const STEPS = [10_000, 12_000, 15_000, 20_000, 30_000];

const brl = (cents: number) =>
  (cents / 100).toLocaleString("pt-BR", {style: "currency", currency: "BRL"});
const num = (value: number) => value.toLocaleString("pt-BR");
const times = (bps: number) =>
  (bps / BASE_BPS).toLocaleString("pt-BR", {maximumFractionDigits: 2}) + "x";
const toCents = (typed: string) => {
  const digits = typed.replace(/\D/g, "").slice(0, 10);
  return digits ? Number(digits) : 0;
};

type Draft = {id: string | null; name: string; spend: string; bps: number};
const blank = (): Draft => ({id: null, name: "", spend: "", bps: 15_000});
const editingDraft = (tier: ClubTier): Draft => ({
  id: tier.id, name: tier.name,
  spend: String(tier.minimum_spend_cents), bps: tier.multiplier_bps,
});

type Props = {
  tenantId: string;
  canEdit: boolean;
  /** Pontos de uma compra de R$ 100 na regra salva. 0 quando ainda não há regra. */
  basePointsPer100: number;
};

export default function ClubTierPanel({tenantId, canEdit, basePointsPer100}: Props) {
  const [items, setItems] = useState<ClubTier[]>([]);
  const [maxTiers, setMaxTiers] = useState(6);
  const [hasEntry, setHasEntry] = useState(true);
  const [outside, setOutside] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  /* Remover nível apagava no clique. Recriar é fácil, mas um toque errado
     some com a configuração e com a contagem de quem estava nele. */
  const [removing, setRemoving] = useState<ClubTier | null>(null);

  /* Quanto uma compra de R$ 100 devolve neste nível: a única pergunta que o
     lojista de fato faz ao escolher um multiplicador. */
  const yieldOf = (bps: number) => {
    const points = Math.floor(basePointsPer100 * bps / BASE_BPS);
    return {points, cost: points * POINT_CENTS};
  };

  const absorb = useCallback(
    (data: {items: ClubTier[]; max_tiers: number; has_entry_tier: boolean;
            members_without_tier: number}) => {
      setItems(data.items);
      setMaxTiers(data.max_tiers);
      setHasEntry(data.has_entry_tier);
      setOutside(data.members_without_tier);
    }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      absorb(await merchantApi.listClubTiers(tenantId));
      setError("");
    } catch {
      setError("Não foi possível carregar os níveis.");
    } finally {
      setLoading(false);
    }
  }, [tenantId, absorb]);

  useEffect(() => {void load();}, [load]);

  const save = async () => {
    if (!draft) return;
    const name = draft.name.trim();
    if (!name) {setError("Dê um nome ao nível."); return;}
    const payload = {
      name, minimum_spend_cents: toCents(draft.spend), multiplier_bps: draft.bps,
    };
    setBusy(true); setError(""); setMessage("");
    try {
      const data = draft.id
        ? await merchantApi.updateClubTier(tenantId, draft.id, payload)
        : await merchantApi.createClubTier(tenantId, payload);
      absorb(data);
      setDraft(null);
      setMessage(`Nível ${data.tier.name} ${draft.id ? "atualizado" : "criado"}.`
        + " Vale para as próximas vendas.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar o nível.");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (tier: ClubTier) => {
    setBusy(true); setError(""); setMessage("");
    try {
      absorb(await merchantApi.deleteClubTier(tenantId, tier.id));
      if (draft?.id === tier.id) setDraft(null);
      setRemoving(null);
      setMessage(`Nível ${tier.name} removido.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível remover o nível.");
    } finally {
      setBusy(false);
    }
  };

  const open = (next: Draft) => {setDraft(next); setError(""); setMessage("");};

  return (
    <section className="vf-card ct-panel" aria-labelledby="vf-tiers-title">
      <div className="vf-card-head">
        <div>
          <h2 id="vf-tiers-title" className="vf-h2">Níveis VIP</h2>
          <span className="vf-muted vf-small">
            Quem gasta mais pontua a uma taxa maior. O gasto conta os últimos 365 dias.
          </span>
        </div>
        <span className={"vf-chip " + (items.length ? "is-ok" : "is-soft")}>
          {items.length ? `${items.length} de ${maxTiers}` : "Nenhum nível"}
        </span>
      </div>

      {error && <div className="vf-toast is-error" role="alert"><X size={18}/>{error}</div>}
      {message && <div className="vf-toast" role="status"><Check size={18}/>{message}</div>}

      {loading ? <p className="vf-muted" role="status">Carregando os níveis…</p> : <>
        {items.length === 0 && (
          <p className="vf-muted ct-empty">
            Sem níveis, toda cliente pontua na mesma taxa. É um começo válido —
            crie níveis quando quiser premiar quem compra mais.
          </p>
        )}

        {items.length > 0 && !hasEntry && (
          <p className="ct-warn" role="status">
            <TriangleAlert size={15} aria-hidden="true"/>
            <span>
              {outside === 0
                ? <>Nenhum nível começa em R$ 0, então quem gastar menos que{" "}
                    {brl(items[0].minimum_spend_cents)} fica sem nível e pontua na
                    taxa normal.</>
                : <><b>{num(outside)} {outside === 1 ? "cliente está" : "clientes estão"} sem
                    nível</b> porque {outside === 1 ? "gastou" : "gastaram"} menos que{" "}
                    {brl(items[0].minimum_spend_cents)} em 12 meses. {outside === 1
                      ? "Ela pontua" : "Elas pontuam"} na taxa normal.</>}
              {" "}Crie um nível de entrada se quiser todo mundo dentro.
            </span>
          </p>
        )}

        {items.length > 0 && (
          <ul className="ct-list">
            {items.map(tier => {
              const gain = yieldOf(tier.multiplier_bps);
              return (
                <li key={tier.id}
                  className={"ct-row" + (draft?.id === tier.id ? " is-editing" : "")}>
                  <div className="ct-row-main">
                    <strong>{tier.name}</strong>
                    <span className="vf-muted vf-small">
                      {tier.minimum_spend_cents === 0
                        ? "nível de entrada · todo mundo começa aqui"
                        : `a partir de ${brl(tier.minimum_spend_cents)} em 12 meses`}
                      {" · "}
                      {tier.members === 0 ? "ninguém aqui hoje"
                        : tier.members === 1 ? "1 cliente aqui hoje"
                        : `${num(tier.members)} clientes aqui hoje`}
                    </span>
                  </div>
                  {basePointsPer100 > 0 && (
                    <span className="ct-yield">
                      R$ 100 → {gain.points.toLocaleString("pt-BR")} pts
                      <small>{brl(gain.cost)} de custo</small>
                    </span>
                  )}
                  <span className="ct-mult">{times(tier.multiplier_bps)}</span>
                  {removing?.id === tier.id && (
                    <p className="ct-confirm" role="alertdialog" aria-label={`Remover o nível ${tier.name}`}>
                      <span>
                        Remover <b>{tier.name}</b>?{" "}
                        {tier.members === 0
                          ? "Ninguém está neste nível agora."
                          : `${num(tier.members)} ${tier.members === 1 ? "cliente volta" : "clientes voltam"} para a taxa do nível abaixo.`}
                        {" "}Saldo já emitido não muda.
                      </span>
                      <span className="ct-confirm-acts">
                        <button type="button" className="vf-btn is-small" disabled={busy}
                          onClick={() => setRemoving(null)}>Cancelar</button>
                        <button type="button" className="vf-btn is-small vs-no" disabled={busy}
                          onClick={() => void remove(tier)}>Remover</button>
                      </span>
                    </p>
                  )}
                  {canEdit && (
                    <span className="ct-row-acts">
                      <button type="button" className="vf-btn is-small" disabled={busy}
                        aria-label={`Editar o nível ${tier.name}`}
                        onClick={() => open(editingDraft(tier))}><Pencil size={15}/></button>
                      <button type="button" className="vf-btn is-small vs-no" disabled={busy}
                        aria-label={`Remover o nível ${tier.name}`}
                        onClick={() => {setRemoving(tier); setDraft(null); setError("");}}>
                        <Trash2 size={15}/></button>
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {canEdit && draft === null && items.length < maxTiers && (
          <button type="button" className="vf-btn is-small" onClick={() => open(blank())}>
            <Plus size={15}/> Novo nível
          </button>
        )}

        {canEdit && draft !== null && (
          <div className="ct-form">
            <h3 className="vf-h3">{draft.id ? "Editar nível" : "Novo nível"}</h3>
            <div className="vf-grid2">
              <label className="vf-field is-compact">
                <span>Nome do nível</span>
                <input value={draft.name} maxLength={40} placeholder="Ouro"
                  onChange={e => setDraft({...draft, name: e.target.value})}/>
              </label>
              <label className="vf-field is-compact">
                <span>Gasto mínimo em 12 meses</span>
                <input inputMode="numeric"
                  value={draft.spend ? brl(toCents(draft.spend)) : ""}
                  placeholder="R$ 0,00"
                  onChange={e => setDraft({...draft, spend: e.target.value})}/>
                <small>Deixe em R$ 0,00 para ser o nível de entrada.</small>
              </label>
            </div>
            <div className="vf-field">
              <span>Quanto pontua</span>
              <div className="vf-pills" role="group" aria-label="Multiplicador do nível">
                {STEPS.map(bps => (
                  <button key={bps} type="button" aria-pressed={draft.bps === bps}
                    className={"vf-pill" + (draft.bps === bps ? " is-on" : "")}
                    onClick={() => setDraft({...draft, bps})}>{times(bps)}</button>
                ))}
              </div>
            </div>
            {basePointsPer100 > 0 && (
              <p className="ct-preview">
                Neste nível, uma compra de <b>R$ 100,00</b> devolve{" "}
                <b>{yieldOf(draft.bps).points.toLocaleString("pt-BR")} pontos</b> —{" "}
                {brl(yieldOf(draft.bps).cost)} de custo para a loja, contra{" "}
                {brl(yieldOf(BASE_BPS).cost)} na taxa normal. O teto por venda,
                se houver, continua valendo.
              </p>
            )}
            <div className="ct-actions">
              <button type="button" className="vf-btn is-small" disabled={busy}
                onClick={() => {setDraft(null); setError("");}}>Cancelar</button>
              <button type="button" className="vf-btn is-small is-primary" disabled={busy}
                onClick={() => void save()}>
                {busy ? "Salvando…" : draft.id ? "Salvar nível" : "Criar nível"}
              </button>
            </div>
          </div>
        )}

        <p className="vf-muted vf-small ct-note">
          {basePointsPer100 > 0
            ? "O nível multiplica a taxa, mas o teto por venda continua valendo: nenhum nível fura o orçamento da loja. Criar nível não emite saldo."
            : "Salve antes quanto devolver ao cliente, logo acima — é sobre essa taxa que o nível multiplica. Criar nível não emite saldo."}
        </p>
      </>}
    </section>
  );
}
