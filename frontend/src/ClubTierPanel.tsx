/* Meu clube → Como ganhar → Níveis VIP.

   O motor de nível existia sem tela: ninguém conseguia cadastrar faixa, então
   o recurso nunca rodava numa loja. Esta é a porta.

   A tela diz duas coisas que o lojista não adivinha sozinho: que o teto por
   venda continua valendo acima do nível, e que sem faixa de entrada em zero
   quem gasta pouco simplesmente fica sem nível. */
import {useCallback, useEffect, useState} from "react";
import {Plus, Trash2, TriangleAlert, X} from "lucide-react";
import {merchantApi, type ClubTier} from "./api";
import "./club-tiers.css";

const BASE_BPS = 10_000;
const brl = (cents: number) =>
  (cents / 100).toLocaleString("pt-BR", {style: "currency", currency: "BRL"});
const times = (bps: number) => (bps / BASE_BPS).toLocaleString("pt-BR", {maximumFractionDigits: 2}) + "x";

type Draft = {name: string; spend: string; bps: number};
const EMPTY: Draft = {name: "", spend: "", bps: 15_000};

const toCents = (value: string) => {
  const digits = value.replace(/\D/g, "");
  return digits ? Number(digits) : 0;
};

export default function ClubTierPanel({tenantId, canEdit}: {tenantId: string; canEdit: boolean}) {
  const [items, setItems] = useState<ClubTier[]>([]);
  const [maxTiers, setMaxTiers] = useState(6);
  const [hasEntry, setHasEntry] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);

  const absorb = useCallback((data: {items: ClubTier[]; max_tiers: number; has_entry_tier: boolean}) => {
    setItems(data.items);
    setMaxTiers(data.max_tiers);
    setHasEntry(data.has_entry_tier);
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
    const spend = toCents(draft.spend);
    if (!draft.name.trim()) {setError("Dê um nome ao nível."); return;}
    setBusy(true); setError(""); setMessage("");
    try {
      const data = await merchantApi.createClubTier(tenantId, {
        name: draft.name.trim(), minimum_spend_cents: spend, multiplier_bps: draft.bps,
      });
      absorb(data);
      setDraft(null);
      setMessage(`Nível ${data.tier.name} criado. Vale para as próximas vendas.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível criar o nível.");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (tier: ClubTier) => {
    setBusy(true); setError(""); setMessage("");
    try {
      absorb(await merchantApi.deleteClubTier(tenantId, tier.id));
      setMessage(`Nível ${tier.name} removido.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível remover o nível.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="vf-card" aria-labelledby="vf-tiers-title">
      <div className="vf-card-head">
        <div>
          <h2 id="vf-tiers-title" className="vf-h2">Níveis VIP</h2>
          <span className="vf-muted vf-small">
            Quem gasta mais ganha pontos a uma taxa maior. O gasto conta os últimos 365 dias.
          </span>
        </div>
        <span className={"vf-chip " + (items.length ? "is-ok" : "is-soft")}>
          {items.length ? `${items.length} de ${maxTiers}` : "Nenhum nível"}
        </span>
      </div>

      {error && <div className="vf-toast is-error" role="alert"><X size={18}/>{error}</div>}
      {message && <div className="vf-toast" role="status">{message}</div>}

      {loading ? <p className="vf-muted" role="status">Carregando os níveis…</p> : <>
        {items.length === 0 && (
          <p className="vf-muted ct-empty">
            Sem níveis, toda cliente pontua na mesma taxa. É um começo válido — crie
            níveis quando quiser premiar quem compra mais.
          </p>
        )}

        {items.length > 0 && !hasEntry && (
          <p className="ct-warn" role="status">
            <TriangleAlert size={15} aria-hidden="true"/>
            Nenhuma faixa começa em R$ 0, então quem gasta menos que {brl(items[0].minimum_spend_cents)}
            {" "}fica sem nível e pontua na taxa normal. Crie uma faixa de entrada se quiser todo mundo dentro.
          </p>
        )}

        {items.length > 0 && (
          <ul className="ct-list">
            {items.map(tier => (
              <li key={tier.id} className="ct-row">
                <div className="ct-row-main">
                  <strong>{tier.name}</strong>
                  <span className="vf-muted vf-small">
                    {tier.minimum_spend_cents === 0
                      ? "faixa de entrada"
                      : `a partir de ${brl(tier.minimum_spend_cents)} em 12 meses`}
                  </span>
                </div>
                <span className="ct-mult">{times(tier.multiplier_bps)}</span>
                {canEdit && (
                  <button type="button" className="vf-btn is-small vs-no" disabled={busy}
                    aria-label={`Remover o nível ${tier.name}`} onClick={() => void remove(tier)}>
                    <Trash2 size={15}/>
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}

        {canEdit && draft === null && items.length < maxTiers && (
          <button type="button" className="vf-btn is-small" onClick={() => {setDraft(EMPTY); setMessage("");}}>
            <Plus size={15}/> Novo nível
          </button>
        )}

        {canEdit && draft !== null && (
          <div className="ct-form">
            <label className="vf-field">
              <span>Nome do nível</span>
              <input value={draft.name} maxLength={40} placeholder="Ouro"
                onChange={e => setDraft({...draft, name: e.target.value})}/>
            </label>
            <label className="vf-field">
              <span>Gasto mínimo em 12 meses</span>
              <input inputMode="numeric" value={draft.spend ? brl(toCents(draft.spend)) : ""}
                placeholder="R$ 0,00"
                onChange={e => setDraft({...draft, spend: e.target.value})}/>
            </label>
            <div className="vf-field">
              <span>Quanto pontua</span>
              <div className="vf-pills" role="group" aria-label="Multiplicador do nível">
                {[10_000, 12_000, 15_000, 20_000, 30_000].map(bps => (
                  <button key={bps} type="button" aria-pressed={draft.bps === bps}
                    className={"vf-pill" + (draft.bps === bps ? " is-on" : "")}
                    onClick={() => setDraft({...draft, bps})}>{times(bps)}</button>
                ))}
              </div>
            </div>
            <div className="ct-actions">
              <button type="button" className="vf-btn is-small" disabled={busy}
                onClick={() => {setDraft(null); setError("");}}>Cancelar</button>
              <button type="button" className="vf-btn is-small is-primary" disabled={busy}
                onClick={() => void save()}>Criar nível</button>
            </div>
          </div>
        )}

        <p className="vf-muted vf-small ct-note">
          O nível aumenta a taxa, mas o teto por venda continua valendo: nenhum nível
          fura o orçamento da loja. Criar nível não emite saldo nenhum.
        </p>
      </>}
    </section>
  );
}
