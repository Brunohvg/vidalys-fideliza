/* Meu clube -> Quem participa -> Indicação.

   Uma tela de liga/desliga com três números. O que ela precisa deixar óbvio,
   porque é o que o lojista pergunta antes de ligar:

   - quando sai o dinheiro (na primeira compra da amiga, não no cadastro);
   - quanto custa cada indicação fechada, em reais;
   - que ligar não emite saldo nenhum.

   Tudo o resto é o motor, e o motor não aparece aqui. */
import {useCallback, useEffect, useState} from "react";
import {Check, Users, X} from "lucide-react";
import {merchantApi, type ReferralProgram} from "./api";
import "./referral.css";

const POINT_CENTS = 1;
const brl = (cents: number) =>
  (cents / 100).toLocaleString("pt-BR", {style: "currency", currency: "BRL"});
const num = (value: number) => value.toLocaleString("pt-BR");
const toCents = (typed: string) => {
  const digits = typed.replace(/\D/g, "").slice(0, 10);
  return digits ? Number(digits) : 0;
};
const toPoints = (typed: string) => {
  const digits = typed.replace(/\D/g, "").slice(0, 6);
  return digits ? Number(digits) : 0;
};

export default function ReferralPanel({tenantId, canEdit}: {tenantId: string; canEdit: boolean}) {
  const [data, setData] = useState<ReferralProgram | null>(null);
  const [referrer, setReferrer] = useState("200");
  const [friend, setFriend] = useState("200");
  const [minimum, setMinimum] = useState("5000");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const absorb = useCallback((next: ReferralProgram) => {
    setData(next);
    setReferrer(String(next.referrer_points));
    setFriend(String(next.friend_points));
    setMinimum(String(next.minimum_purchase_cents));
  }, []);

  const load = useCallback(async () => {
    try {
      absorb(await merchantApi.getReferralProgram(tenantId));
      setError("");
    } catch {
      setError("Não foi possível carregar a indicação.");
    }
  }, [tenantId, absorb]);

  useEffect(() => {void load();}, [load]);

  const save = async (active: boolean) => {
    setBusy(true); setError(""); setMessage("");
    try {
      const next = await merchantApi.saveReferralProgram(tenantId, {
        active,
        referrer_points: toPoints(referrer),
        friend_points: toPoints(friend),
        minimum_purchase_cents: toCents(minimum),
      });
      absorb(next);
      setMessage(active
        ? "Indicação ligada. Ninguém recebe nada até a primeira compra de quem foi convidada."
        : "Indicação desligada. As indicações já pagas continuam valendo.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar.");
    } finally {
      setBusy(false);
    }
  };

  if (data === null) {
    return <section className="vf-card">
      {error
        ? <div className="vf-toast is-error" role="alert"><X size={18}/>{error}</div>
        : <p className="vf-muted" role="status">Carregando a indicação…</p>}
    </section>;
  }

  const pair = toPoints(referrer) + toPoints(friend);

  return (
    <section className="vf-card" aria-labelledby="vf-ref-title">
      <div className="vf-card-head">
        <div>
          <h2 id="vf-ref-title" className="vf-h2">Indicação</h2>
          <span className="vf-muted vf-small">
            A cliente convida uma amiga. Quando a amiga faz a primeira compra, as duas ganham.
          </span>
        </div>
        <span className={"vf-chip " + (data.active ? "is-ok" : "is-soft")}>
          {data.active ? "Ligada" : "Desligada"}
        </span>
      </div>

      {error && <div className="vf-toast is-error" role="alert"><X size={18}/>{error}</div>}
      {message && <div className="vf-toast" role="status"><Check size={18}/>{message}</div>}

      {(data.settled > 0 || data.waiting > 0) && (
        <p className="rf-counts">
          <Users size={15} aria-hidden="true"/>
          <span>
            <b>{num(data.settled)}</b> {data.settled === 1 ? "indicação fechou" : "indicações fecharam"}
            {data.waiting > 0 && <> · <b>{num(data.waiting)}</b> {data.waiting === 1
              ? "esperando a primeira compra" : "esperando a primeira compra"}</>}
          </span>
        </p>
      )}

      <div className="vf-grid3">
        <label className="vf-field is-compact">Pontos para quem indica
          <input inputMode="numeric" value={referrer} disabled={!canEdit}
            onChange={e => setReferrer(e.target.value)}/>
          <small>{brl(toPoints(referrer) * POINT_CENTS)}</small>
        </label>
        <label className="vf-field is-compact">Pontos para quem vem
          <input inputMode="numeric" value={friend} disabled={!canEdit}
            onChange={e => setFriend(e.target.value)}/>
          <small>{brl(toPoints(friend) * POINT_CENTS)}</small>
        </label>
        <label className="vf-field is-compact">Compra mínima que fecha
          <input inputMode="numeric" value={minimum ? brl(toCents(minimum)) : ""}
            disabled={!canEdit} onChange={e => setMinimum(e.target.value)}/>
          <small>Abaixo disso, não conta.</small>
        </label>
      </div>

      <p className="rf-cost">
        Cada indicação que fechar custa <b>{brl(pair * POINT_CENTS)}</b> à loja — os dois lados
        somados — e sai do mesmo orçamento do clube. Ninguém recebe nada no cadastro:
        o bônus só entra quando a convidada compra pelo menos {brl(toCents(minimum))}.
      </p>

      {canEdit && (
        <div className="rf-actions">
          {data.active && (
            <button type="button" className="vf-btn" disabled={busy}
              onClick={() => void save(false)}>Desligar</button>
          )}
          <button type="button" className="vf-btn is-primary" disabled={busy || pair <= 0}
            onClick={() => void save(true)}>
            {busy ? "Salvando…" : data.active ? "Salvar mudanças" : "Ligar indicação"}
          </button>
        </div>
      )}

      {canEdit && pair <= 0 && (
        <p className="vf-muted vf-small">
          Dê pontos a pelo menos um dos dois lados — senão o convite não oferece nada.
        </p>
      )}
    </section>
  );
}
