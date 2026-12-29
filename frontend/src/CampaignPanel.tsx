/* Meu clube -> Campanhas.

   O motor de campanha existe desde o #55: escolhe o publico, congela o grupo
   de comparacao, e idempotente e respeita o orcamento do piloto. Nunca teve
   tela. Resultado pratico: campanha era um cartaz que nao pagava nada.

   A decisao central desta tela e separar DOIS BOTOES que antes eram um so na
   cabeca do lojista:

     Publicar  -> mostra a oferta no Meu Clube. Nao emite saldo.
     Creditar  -> paga o bonus. Mexe no ledger, e nao volta atras.

   Por isso creditar pede confirmacao dizendo quantas pessoas, quantos pontos
   e quanto custa, e o grupo de comparacao aparece sempre, com a razao de
   existir: sem ele nao da para dizer que a campanha funcionou. */
import {useCallback, useEffect, useState} from "react";
import {AlertTriangle, Check, Coins, Eye, Pencil, Plus, Users, X} from "lucide-react";
import {merchantApi, type CampaignGoal, type PointCampaignDraft,
  type PointCampaignDraftInput} from "./api";
import "./campaigns.css";

const POINT_CENTS = 1;
const brl = (cents: number) =>
  (cents / 100).toLocaleString("pt-BR", {style: "currency", currency: "BRL"});
const num = (value: number) => value.toLocaleString("pt-BR");
const day = (iso: string | null) =>
  iso ? new Date(iso + "T12:00:00").toLocaleDateString("pt-BR", {day: "2-digit", month: "2-digit"}) : "";

const GOALS: [CampaignGoal, string, string][] = [
  ["second_purchase", "Segunda compra", "Quem comprou uma vez só e não voltou."],
  ["reactivation", "Recuperar clientes", "Quem sumiu há bastante tempo."],
  ["recurrence", "Estimular recorrência", "Quem já compra, para comprar de novo antes."],
  ["near_reward", "Quase lá", "Quem está a poucos pontos de uma troca."],
  ["multiplier", "Pontos em dobro", "Todo mundo pontua mais num período curto."],
  ["birthday", "Aniversário", "Quem faz aniversário no período."],
];
const goalName = (goal: CampaignGoal) => GOALS.find(g => g[0] === goal)?.[1] ?? goal;

const STATUS: Record<PointCampaignDraft["status"], [string, string]> = {
  draft: ["Rascunho", "is-soft"],
  scheduled: ["Agendada", "is-gold"],
  live: ["No ar", "is-ok"],
  ended: ["Encerrada", "is-soft"],
};

type Draft = {
  id: string | null; goal: CampaignGoal; bonus_points: string; max_customers: string;
  holdout_percent: number; starts_on: string; ends_on: string; title: string; message: string;
  window_days: string; inactive_days: string; near_points: string; multiplier: string;
};

const today = () => new Date().toISOString().slice(0, 10);
const blank = (): Draft => ({
  id: null, goal: "second_purchase", bonus_points: "200", max_customers: "100",
  holdout_percent: 10, starts_on: today(), ends_on: "", title: "", message: "",
  window_days: "30", inactive_days: "60", near_points: "100", multiplier: "2",
});
const from = (c: PointCampaignDraft): Draft => ({
  id: c.id, goal: c.goal, bonus_points: String(c.bonus_points),
  max_customers: String(c.max_customers), holdout_percent: c.holdout_percent,
  starts_on: c.starts_on ?? "", ends_on: c.ends_on ?? "", title: c.title, message: c.message,
  window_days: String(c.window_days), inactive_days: String(c.inactive_days),
  near_points: String(c.near_points), multiplier: String(c.multiplier),
});

const payloadOf = (d: Draft): PointCampaignDraftInput => ({
  goal: d.goal,
  bonus_points: Math.max(1, Math.floor(Number(d.bonus_points) || 0)),
  max_customers: Math.max(1, Math.floor(Number(d.max_customers) || 0)),
  holdout_percent: d.holdout_percent,
  starts_on: d.starts_on || null,
  ends_on: d.ends_on || null,
  title: d.title, message: d.message,
  window_days: Math.floor(Number(d.window_days) || 30),
  inactive_days: Math.floor(Number(d.inactive_days) || 60),
  near_points: Math.floor(Number(d.near_points) || 100),
  multiplier: Math.floor(Number(d.multiplier) || 2),
});

export default function CampaignPanel({tenantId, canEdit}: {tenantId: string; canEdit: boolean}) {
  const [items, setItems] = useState<PointCampaignDraft[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  /** Confirmação de crédito: guarda a campanha que vai pagar. */
  const [paying, setPaying] = useState<PointCampaignDraft | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await merchantApi.listPointCampaignDrafts(tenantId);
      setItems(data.items);
      setError("");
    } catch {
      setError("Não foi possível carregar as campanhas.");
    } finally {
      setLoading(false);
    }
  }, [tenantId]);

  useEffect(() => {void load();}, [load]);

  const swap = (next: PointCampaignDraft) =>
    setItems(list => list.map(c => (c.id === next.id ? next : c)));

  const save = async () => {
    if (!draft) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const payload = payloadOf(draft);
      if (draft.id) {
        const {campaign} = await merchantApi.updatePointCampaignDraft(tenantId, draft.id, payload);
        swap(campaign);
        setMessage("Campanha salva. Nada foi publicado nem pago.");
      } else {
        const {campaign} = await merchantApi.savePointCampaignDraft(tenantId, payload);
        setItems(list => [campaign, ...list]);
        setMessage("Rascunho criado. Publique para mostrar no Meu Clube.");
      }
      setDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar a campanha.");
    } finally {
      setBusy(false);
    }
  };

  const publish = async (c: PointCampaignDraft, published: boolean) => {
    setBusy(true); setError(""); setMessage("");
    try {
      const {campaign} = await merchantApi.publishPointCampaign(tenantId, c.id, published);
      swap(campaign);
      setMessage(published
        ? "Oferta publicada no Meu Clube. Nenhum ponto foi creditado ainda."
        : "Oferta tirada do ar. Quem já recebeu bônus continua com os pontos.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível publicar.");
    } finally {
      setBusy(false);
    }
  };

  const credit = async (c: PointCampaignDraft) => {
    setBusy(true); setError(""); setMessage(""); setPaying(null);
    try {
      const out = await merchantApi.creditPointCampaign(tenantId, c.id);
      swap(out.campaign);
      const paid = `${num(out.granted)} ${out.granted === 1 ? "pessoa recebeu" : "pessoas receberam"}`
        + ` ${num(c.bonus_points)} pontos (${brl(out.points * POINT_CENTS)} no total).`;
      setMessage(out.skipped_budget
        ? `${paid} ${num(out.skipped_budget)} ficaram de fora: o orçamento do clube acabou.`
        : `${paid} O grupo de comparação não recebeu, de propósito.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível creditar o bônus.");
    } finally {
      setBusy(false);
    }
  };

  const open = (next: Draft) => {setDraft(next); setError(""); setMessage(""); setPaying(null);};

  return (
    <div className="vf-club-tab cp-wrap">
      <div className="vf-card-head">
        <span className="vf-muted">
          Campanha tem dois passos separados: <b>publicar</b> mostra a oferta no Meu Clube,
          <b> creditar</b> paga o bônus de verdade. O segundo mexe no saldo e não volta atrás.
        </span>
        {canEdit && draft === null &&
          <button type="button" className="vf-btn is-primary" onClick={() => open(blank())}>
            <Plus size={17}/> Nova campanha
          </button>}
      </div>

      {error && <div className="vf-toast is-error" role="alert"><X size={18}/>{error}</div>}
      {message && <div className="vf-toast" role="status"><Check size={18}/>{message}</div>}

      {canEdit && draft !== null && (
        <form className="vf-card is-focus" onSubmit={e => {e.preventDefault(); void save();}}
          aria-labelledby="cp-form-title">
          <div className="vf-card-head">
            <h2 id="cp-form-title" className="vf-h2">
              {draft.id ? "Editar campanha" : "Nova campanha"}
            </h2>
          </div>

          <h3 className="vf-h3">Qual o objetivo?</h3>
          <div className="cp-goals" role="group" aria-label="Objetivo da campanha">
            {GOALS.map(([key, label, hint]) => (
              <button key={key} type="button" aria-pressed={draft.goal === key}
                className={"cp-goal" + (draft.goal === key ? " is-on" : "")}
                onClick={() => setDraft({...draft, goal: key})}>
                <strong>{label}</strong><small>{hint}</small>
              </button>
            ))}
          </div>

          <div className="vf-grid3">
            <label className="vf-field is-compact">Pontos de bônus
              <input inputMode="numeric" value={draft.bonus_points}
                onChange={e => setDraft({...draft, bonus_points: e.target.value})}/>
              <small>{brl(Math.max(0, Math.floor(Number(draft.bonus_points) || 0)) * POINT_CENTS)} por pessoa.</small>
            </label>
            <label className="vf-field is-compact">Limite de pessoas
              <input inputMode="numeric" value={draft.max_customers}
                onChange={e => setDraft({...draft, max_customers: e.target.value})}/>
              <small>Teto do gasto, não previsão.</small>
            </label>
            <div className="vf-field is-compact">
              <span>Grupo de comparação</span>
              <div className="vf-pills" role="group" aria-label="Tamanho do grupo de comparação">
                {[0, 10, 20].map(pct => (
                  <button key={pct} type="button" aria-pressed={draft.holdout_percent === pct}
                    className={"vf-pill" + (draft.holdout_percent === pct ? " is-on" : "")}
                    onClick={() => setDraft({...draft, holdout_percent: pct})}>{pct}%</button>
                ))}
              </div>
              <small>
                {draft.holdout_percent === 0
                  ? "Sem grupo de comparação, não dá para dizer se a campanha funcionou."
                  : "Essa fatia não recebe o bônus. É com ela que o resultado é medido."}
              </small>
            </div>
          </div>

          <div className="vf-grid2">
            <label className="vf-field is-compact">Começa em
              <input type="date" value={draft.starts_on}
                onChange={e => setDraft({...draft, starts_on: e.target.value})}/>
            </label>
            <label className="vf-field is-compact">Termina em
              <input type="date" value={draft.ends_on}
                onChange={e => setDraft({...draft, ends_on: e.target.value})}/>
              <small>No máximo 92 dias de campanha.</small>
            </label>
          </div>

          <details className="vf-sale-more">
            <summary>Texto e ajuste fino do público</summary>
            <div className="vf-grid2">
              <label className="vf-field is-compact">Título no Meu Clube
                <input maxLength={80} value={draft.title} placeholder="Deixe vazio para o texto automático"
                  onChange={e => setDraft({...draft, title: e.target.value})}/></label>
              <label className="vf-field is-compact">Mensagem
                <input maxLength={180} value={draft.message} placeholder="Deixe vazio para o texto automático"
                  onChange={e => setDraft({...draft, message: e.target.value})}/></label>
              {draft.goal === "reactivation" &&
                <label className="vf-field is-compact">Sumida há quantos dias
                  <input inputMode="numeric" value={draft.inactive_days}
                    onChange={e => setDraft({...draft, inactive_days: e.target.value})}/>
                  <small>De 15 a 730 dias.</small></label>}
              {draft.goal === "near_reward" &&
                <label className="vf-field is-compact">A quantos pontos da troca
                  <input inputMode="numeric" value={draft.near_points}
                    onChange={e => setDraft({...draft, near_points: e.target.value})}/></label>}
              {draft.goal === "multiplier" &&
                <label className="vf-field is-compact">Multiplicador
                  <input inputMode="numeric" value={draft.multiplier}
                    onChange={e => setDraft({...draft, multiplier: e.target.value})}/>
                  <small>De 2 a 5.</small></label>}
              {(draft.goal === "second_purchase" || draft.goal === "recurrence") &&
                <label className="vf-field is-compact">Janela de análise (dias)
                  <input inputMode="numeric" value={draft.window_days}
                    onChange={e => setDraft({...draft, window_days: e.target.value})}/>
                  <small>De 1 a 365 dias.</small></label>}
            </div>
          </details>

          <div className="cp-actions">
            <button type="button" className="vf-btn" disabled={busy}
              onClick={() => {setDraft(null); setError("");}}>Cancelar</button>
            <button type="submit" className="vf-btn is-primary" disabled={busy}>
              {busy ? "Salvando…" : "Salvar campanha"}
            </button>
          </div>
          <p className="vf-muted vf-small">
            Salvar não publica nem paga. Os dois são botões próprios na lista.
          </p>
        </form>
      )}

      {loading ? <p className="vf-muted" role="status">Carregando as campanhas…</p>
        : items.length === 0 ? (
          <p className="vf-muted cp-empty">
            Nenhuma campanha ainda. Uma campanha escolhe um grupo de clientes, separa
            uma fatia para comparação e dá um bônus de pontos ao resto — dentro do mesmo
            orçamento do clube.
          </p>
        ) : (
          <ul className="cp-list">
            {items.map(c => {
              const [label, tone] = STATUS[c.status];
              const left = Math.max(0, c.audience.reached - c.points_credited);
              const canPay = canEdit && c.status === "live" && left > 0;
              return (
                <li key={c.id} className="vf-card cp-item">
                  <div className="vf-card-head">
                    <div>
                      <h3 className="vf-h3">{c.display_title}</h3>
                      <span className="vf-muted vf-small">
                        {goalName(c.goal)}
                        {c.starts_on && ` · ${day(c.starts_on)}`}
                        {c.ends_on && ` até ${day(c.ends_on)}`}
                      </span>
                    </div>
                    <span className={"vf-chip " + tone}>{label}</span>
                  </div>

                  <p className="cp-message">{c.display_message}</p>

                  <div className="cp-figures">
                    <span><Users size={15}/><b>{num(c.audience.reached)}</b> recebem o bônus</span>
                    <span><Eye size={15}/><b>{num(c.audience.comparison)}</b> de comparação (não recebem)</span>
                    <span><Coins size={15}/>até <b>{brl(c.audience.max_cost_cents)}</b> de custo</span>
                  </div>

                  <p className={"cp-paid" + (c.points_credited ? " is-done" : "")}>
                    {c.points_credited
                      ? `${num(c.points_credited)} já ${c.points_credited === 1 ? "recebeu" : "receberam"} o bônus${left ? ` · faltam ${num(left)}` : " · ninguém pendente"}`
                      : "Ninguém recebeu bônus ainda."}
                  </p>

                  {canEdit && (
                    <div className="cp-actions">
                      {c.status !== "ended" &&
                        <button type="button" className="vf-btn" disabled={busy}
                          onClick={() => open(from(c))}><Pencil size={15}/> Editar</button>}
                      <button type="button" className="vf-btn" disabled={busy}
                        onClick={() => void publish(c, !c.published)}>
                        {c.published ? "Tirar do ar" : "Publicar oferta"}
                      </button>
                      <button type="button" className="vf-btn is-primary" disabled={busy || !canPay}
                        onClick={() => setPaying(c)}>
                        <Coins size={15}/> Creditar bônus
                      </button>
                    </div>
                  )}

                  {canEdit && !canPay && c.status !== "ended" && (
                    <p className="vf-muted vf-small">
                      {c.status !== "live"
                        ? "Só campanha no ar pode pagar. Publique e espere a data de início."
                        : c.audience.reached === 0
                          ? "Ninguém se encaixa nesse público agora. Nada a pagar — e isso pode mudar conforme as clientes compram."
                          : "Todo mundo do público já recebeu."}
                    </p>
                  )}

                  {paying?.id === c.id && (
                    <div className="cp-confirm" role="alertdialog" aria-labelledby={"cp-cf-" + c.id}>
                      <p id={"cp-cf-" + c.id}>
                        <AlertTriangle size={16} aria-hidden="true"/>
                        <span>
                          Vou creditar <b>{num(c.bonus_points)} pontos</b> para até{" "}
                          <b>{num(left)}</b> {left === 1 ? "pessoa" : "pessoas"} —{" "}
                          até <b>{brl(left * c.bonus_points * POINT_CENTS)}</b> de custo.
                          O saldo entra na carteira de cada uma e <b>não dá para desfazer</b>.
                          As {num(c.audience.comparison)} do grupo de comparação não recebem.
                        </span>
                      </p>
                      <div className="cp-actions">
                        <button type="button" className="vf-btn" disabled={busy}
                          onClick={() => setPaying(null)}>Cancelar</button>
                        <button type="button" className="vf-btn is-primary" disabled={busy}
                          onClick={() => void credit(c)}>
                          {busy ? "Creditando…" : "Confirmar e creditar"}
                        </button>
                      </div>
                    </div>
                  )}

                  {c.result && (
                    <p className="vf-muted vf-small cp-result">
                      Resultado até agora: {num(c.result.reached_returned)} de {num(c.result.reached)} que
                      receberam voltaram a comprar, contra {num(c.result.comparison_returned)} de{" "}
                      {num(c.result.comparison)} na comparação.
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
    </div>
  );
}
