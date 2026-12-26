import {useEffect,useState} from "react";
import {AlertTriangle,Check,CircleDollarSign} from "lucide-react";
import {ApiError,merchantApi,type BillingPlan,type BillingView} from "./api";
import "./vf-ui.css";
import "./billing-plans.css";

/* Assinatura do lojista.
   A tela diz em voz alta que a cobrança ainda é Pix conferido à mão. Enquanto
   não existe adaptador de cobrança, uma tela com botão "assinar agora" que não
   cobra nada seria uma vitrine mentirosa — e o lojista descobriria no dia em
   que o acesso não fosse suspenso, ou pior, no dia em que fosse.

   Escolher plano aqui NÃO desbloqueia nada: o backend recusa mexer no estado da
   assinatura. Loja em atraso que troca de plano continua em atraso. */

const money=(cents:number)=>(cents/100).toLocaleString("pt-BR",{style:"currency",currency:"BRL"});

function cap(plan:BillingPlan){
  return plan.max_participants===null
    ? "Participantes ilimitados"
    : `Até ${plan.max_participants.toLocaleString("pt-BR")} participantes ativos`;
}

export default function BillingPlans({tenantId,canEdit}:{tenantId:string;canEdit:boolean}){
  const [data,setData]=useState<BillingView|null>(null);
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState("");
  const [error,setError]=useState("");
  const [done,setDone]=useState("");

  const load=async()=>{
    setLoading(true);setError("");
    try{ setData(await merchantApi.billingPlans(tenantId)); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não foi possível carregar os planos agora."); }
    finally{ setLoading(false); }
  };
  useEffect(()=>{void load();},[tenantId]);

  const choose=async(plan:BillingPlan)=>{
    setBusy(plan.code);setError("");setDone("");
    try{
      await merchantApi.chooseBillingPlan(tenantId,plan.code);
      setDone(`Plano ${plan.name} registrado. Vamos te enviar o Pix para confirmar.`);
      await load();
    }catch(cause){
      setError(cause instanceof ApiError?cause.message:"Não foi possível registrar o plano agora.");
    }finally{ setBusy(""); }
  };

  const sub=data?.subscription;
  const current=sub?.plan?.code??null;

  return (
    <section className="vf-screen bp" aria-labelledby="bp-title">
      <div className="vf-head">
        <div>
          <span className="vf-eyebrow">Assinatura</span>
          <h1 id="bp-title" className="vf-h1">Seu plano</h1>
        </div>
      </div>

      {error && <p className="bp-error" role="alert">{error}</p>}
      {done && <p className="bp-done" role="status"><Check size={16} aria-hidden="true"/> {done}</p>}

      {data && !data.payment.automatic && (
        <p className="bp-note">
          <CircleDollarSign size={16} aria-hidden="true"/>
          A cobrança ainda é feita por <strong>Pix conferido à mão</strong>. Escolher um plano aqui
          registra a sua intenção e começa o período de teste — não gera cobrança automática.
        </p>
      )}

      {sub?.plan && (
        <div className={"vf-card bp-now"+(sub.grants_allowed?"":" is-late")}>
          <div>
            <h2>{sub.plan.name}</h2>
            <p className="vf-muted vf-small">
              {sub.state_label}
              {sub.trial_ends_at && ` · teste até ${new Date(sub.trial_ends_at).toLocaleDateString("pt-BR")}`}
              {sub.period_end && ` · pago até ${new Date(sub.period_end).toLocaleDateString("pt-BR")}`}
            </p>
          </div>
          <span className={"vf-chip "+(sub.grants_allowed?"is-ok":"is-danger")}>
            {sub.grants_allowed?"Concedendo crédito":"Crédito novo pausado"}
          </span>
        </div>
      )}

      {sub && !sub.grants_allowed && (sub.blockers?.length??0)>0 && (
        <p className="bp-warn" role="alert">
          <AlertTriangle size={16} aria-hidden="true"/> {sub.blockers[0]}{" "}
          Resgate, estorno e extrato das suas clientes seguem funcionando: o que elas já ganharam
          vai até o fim.
        </p>
      )}

      {data?.over_plan_limit && (
        <p className="bp-note">
          <AlertTriangle size={16} aria-hidden="true"/>
          Você tem {data.over_plan_limit.active} participantes ativos, {data.over_plan_limit.over} acima
          do teto deste plano. <strong>Nada foi bloqueado</strong> — é só uma conversa de upgrade.
        </p>
      )}

      {loading && !data && <div className="vf-card"><p className="vf-muted">Carregando os planos…</p></div>}

      <div className="bp-grid">
        {(data?.plans??[]).map(plan=>{
          const isCurrent=plan.code===current;
          return (
            <article key={plan.code} className={"vf-card bp-plan"+(isCurrent?" is-on":"")}>
              <header>
                <h3>{plan.name}</h3>
                {isCurrent && <span className="vf-chip is-ok">Seu plano</span>}
              </header>
              <p className="bp-price"><strong>{money(plan.price_cents)}</strong> <span>/mês</span></p>
              <p className="bp-cap">{cap(plan)}</p>
              <ul className="bp-feats">
                <li><Check size={14} aria-hidden="true"/> Clube no site e no balcão</li>
                <li><Check size={14} aria-hidden="true"/> Extrato e portal da cliente</li>
                <li><Check size={14} aria-hidden="true"/> Teto por venda e orçamento sob seu controle</li>
              </ul>
              <button type="button" className={"vf-btn"+(isCurrent?"":" is-primary")}
                      disabled={!canEdit||isCurrent||busy===plan.code}
                      onClick={()=>void choose(plan)}>
                {isCurrent?"Plano atual":busy===plan.code?"Registrando…":"Escolher este plano"}
              </button>
            </article>
          );
        })}
      </div>

      {data && !sub?.plan && (
        <p className="vf-muted vf-small">
          Primeiro plano escolhido começa com {data.trial_days} dias de teste, sem cartão.
        </p>
      )}
      {!canEdit && <p className="vf-muted vf-small">Só o dono ou um administrador muda o plano.</p>}
    </section>
  );
}
