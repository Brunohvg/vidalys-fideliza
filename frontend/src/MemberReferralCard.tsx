/* Meu Clube -> Início -> convite.

   Cartão, não aba. Convidar é ação ocasional, não destino: uma sexta aba no
   rodapé de 390px aperta as outras cinco que a cliente usa toda semana.

   A tela toda gira em volta de uma frase pronta para colar no WhatsApp,
   porque é ali que a indicação acontece de verdade. O código grande existe
   para o caso do balcão, quando ela dita para a amiga - por isso o alfabeto
   não tem O/0 nem I/1.

   O que ela precisa saber antes de convidar, e está escrito: a amiga só
   ganha depois da primeira compra, e o valor mínimo dessa compra. */
import {useState, type FormEvent} from "react";
import {Check, Copy, Gift, Share2} from "lucide-react";
import {publicEnrollmentApi, type MemberReferral} from "./api";
import "./referral.css";

const brl = (cents: number) =>
  (cents / 100).toLocaleString("pt-BR", {style: "currency", currency: "BRL"});
const num = (value: number) => value.toLocaleString("pt-BR");

type Props = {slug: string; storeName: string; data: MemberReferral; onUsed: () => void};

export default function MemberReferralCard({slug, storeName, data, onUsed}: Props) {
  const [copied, setCopied] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  if (!data.available) return null;

  const link = `${window.location.origin}/clube/${encodeURIComponent(slug)}`;
  const invitation =
    `Participo do clube da ${storeName} e quero te convidar. `
    + `Use meu código ${data.code} ao entrar e, na sua primeira compra acima de `
    + `${brl(data.minimum_purchase_cents)}, você ganha ${num(data.friend_points)} pontos. `
    + link;

  const share = async () => {
    /* O compartilhamento do próprio aparelho abre o WhatsApp da pessoa, que é
       onde isso acontece. Sem ele, copiar é o mesmo resultado em dois toques. */
    try {
      if (navigator.share) {
        await navigator.share({text: invitation});
        return;
      }
    } catch {
      return;                       // a pessoa fechou a folha de compartilhar
    }
    void copy();
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(invitation);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2500);
    } catch {
      setError("Não consegui copiar aqui. Selecione o código e copie à mão.");
    }
  };

  const use = async (event: FormEvent) => {
    event.preventDefault();
    const typed = code.trim().toUpperCase();
    if (typed.length < 4) {setError("Digite o código que a sua amiga te passou."); return;}
    setBusy(true); setError("");
    try {
      const answer = await publicEnrollmentApi.clubUseReferral(slug, typed);
      setDone(`Convite guardado. Na sua primeira compra acima de `
        + `${brl(answer.minimum_purchase_cents)} você ganha ${num(answer.friend_points)} pontos.`);
      setCode("");
      onUsed();
    } catch {
      /* A resposta do servidor é a mesma para código inexistente e para
         código que não serve, de propósito: um motivo específico deixaria
         adivinhar códigos de verdade. */
      setError("Não conseguimos usar esse convite. Confira o código com a sua amiga.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="clb-card clb-stack" aria-labelledby="mc-ref-title">
      <div>
        <h2 id="mc-ref-title" className="mc-ref-head"><Gift size={18} aria-hidden="true"/> Convide uma amiga</h2>
        <p className="clb-hint is-left">
          Ela ganha <b>{num(data.friend_points)} pontos</b> na primeira compra acima de{" "}
          <b>{brl(data.minimum_purchase_cents)}</b>. Você ganha <b>{num(data.referrer_points)} pontos</b> junto.
        </p>
      </div>

      <p className="mc-ref-code" aria-label={`Seu código de convite: ${data.code.split("").join(" ")}`}>
        {data.code}
      </p>

      <div className="mc-ref-actions">
        <button type="button" className="clb-btn is-primary" onClick={() => void share()}>
          <Share2 size={17} aria-hidden="true"/> Convidar pelo WhatsApp
        </button>
        <button type="button" className="clb-btn" onClick={() => void copy()}>
          {copied ? <><Check size={17} aria-hidden="true"/> Copiado</>
                  : <><Copy size={17} aria-hidden="true"/> Copiar convite</>}
        </button>
      </div>

      {data.invited > 0 && (
        <ul className="mc-ref-stats">
          <li><strong>{num(data.invited)}</strong>
            <span>{data.invited === 1 ? "amiga convidada" : "amigas convidadas"}</span></li>
          <li><strong>{num(data.settled)}</strong>
            <span>{data.settled === 1 ? "já comprou" : "já compraram"}</span></li>
          <li><strong>{num(data.points_earned)}</strong>
            <span>pontos que você ganhou assim</span></li>
        </ul>
      )}

      {data.can_use_a_code && !done && (
        <form className="mc-ref-use" onSubmit={e => void use(e)}>
          <label className="clb-field">Alguém te convidou?
            <input value={code} maxLength={16} placeholder="Código da sua amiga"
              autoComplete="off" onChange={e => setCode(e.target.value)}/>
          </label>
          <button type="submit" className="clb-btn" disabled={busy}>
            {busy ? "Guardando…" : "Usar o convite"}
          </button>
          <span className="clb-hint is-left">
            Dá para usar até a sua primeira compra. Depois dela, não vale mais.
          </span>
        </form>
      )}

      {done && <p className="clb-note is-ok" role="status"><Check size={16} aria-hidden="true"/>{done}</p>}
      {error && <p className="clb-note is-error" role="alert">{error}</p>}
    </section>
  );
}
