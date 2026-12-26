import {useEffect,useMemo,useState} from "react";
import {CheckCircle2,RefreshCw,ShieldAlert,Store,TriangleAlert} from "lucide-react";
import {ApiError,operatorApi} from "./api";
import type {OperatorOverview,OperatorPlans,OperatorStore,SubscriptionInput} from "./api";
import "./vf-ui.css";
import "./operator-panel.css";

/* Painel da equipe da plataforma. Não é o painel do lojista: aqui se vê TODAS
   as lojas, e por isso o Django exige superusuário em cada rota. A tela não
   decide permissão nenhuma; se a sessão não for de operador, a API devolve 403
   e é isso que aparece.

   A tela é uma fila de pendências, não um relatório: a loja que precisa de ação
   vem primeiro, e cada pendência diz o que fazer. Quem abre isto está
   procurando trabalho pendente, não admirando números. */

const LEVEL:Record<string,{chip:string;label:string}>={
  alto:{chip:"is-danger",label:"Precisa de ação"},
  medio:{chip:"is-gold",label:"Vale olhar"},
  baixo:{chip:"is-soft",label:"Informativo"},
};

function money(cents:number){
  return (cents/100).toLocaleString("pt-BR",{style:"currency",currency:"BRL"});
}

function when(iso:string|null){
  if(!iso) return "nunca";
  const days=Math.floor((Date.now()-new Date(iso).getTime())/86400000);
  if(days<=0) return "hoje";
  if(days===1) return "ontem";
  if(days<30) return `há ${days} dias`;
  return new Date(iso).toLocaleDateString("pt-BR");
}

function Pendencies({store}:{store:OperatorStore}){
  if(!store.attention.length) return (
    <p className="op-clear"><CheckCircle2 size={16} aria-hidden="true"/> Nada pendente nesta loja.</p>
  );
  return (
    <ul className="op-pend">
      {store.attention.map(item=>(
        <li key={item.code} className={"op-pend-item is-"+item.level}>
          <span className={"vf-chip "+LEVEL[item.level].chip}>{LEVEL[item.level].label}</span>
          <span>{item.text}</span>
        </li>
      ))}
    </ul>
  );
}

function OperationAction({store,onDone}:{store:OperatorStore;onDone:()=>void}){
  const [asking,setAsking]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const target=store.club.commercial?"test":"commercial";
  const missing=store.club.commercial_readiness;

  const run=async()=>{
    setBusy(true);setError("");
    try{ await operatorApi.setOperation(store.slug,target); setAsking(false); onDone(); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não foi possível mudar o modo agora."); }
    finally{ setBusy(false); }
  };

  if(!store.club.configured) return (
    <p className="op-note">A loja ainda não ligou o clube. O modo comercial só existe depois disso.</p>
  );

  return (
    <div className="op-action">
      {!asking && (
        <button type="button" className="vf-btn is-small" onClick={()=>{setAsking(true);setError("");}}>
          {target==="commercial"?"Liberar modo comercial":"Devolver para teste"}
        </button>
      )}
      {asking && (
        <div className="op-confirm" role="group"
             aria-label={target==="commercial"?"Confirmar liberação do modo comercial":"Confirmar volta para teste"}>
          {target==="commercial"?(
            <>
              <p className="op-note">
                Comercial sobe o teto por venda de R$ 50 para R$ 200 e o orçamento da loja de
                R$ 2.000 para R$ 10.000. Confira antes.
              </p>
              {missing.length>0 && (
                <ul className="op-missing">
                  {missing.map(text=><li key={text}>{text}</li>)}
                </ul>
              )}
            </>
          ):(
            <p className="op-note">
              Voltar para teste reaplica os tetos baixos na hora. Saldo de cliente não é tocado.
            </p>
          )}
          <div className="op-confirm-row">
            <button type="button" className="vf-btn is-small is-primary" disabled={busy} onClick={run}>
              {busy?"Aplicando…":target==="commercial"?"Confirmar comercial":"Confirmar teste"}
            </button>
            <button type="button" className="vf-btn is-small" disabled={busy} onClick={()=>setAsking(false)}>
              Cancelar
            </button>
          </div>
          {error && <p className="op-error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}

function SubscriptionAction({store,plans,onDone}:{
  store:OperatorStore;plans:OperatorPlans|null;onDone:()=>void;
}){
  const [open,setOpen]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [form,setForm]=useState<SubscriptionInput>({});

  const save=async()=>{
    const changes:SubscriptionInput={};
    for(const [key,value] of Object.entries(form)){
      if(value!==""&&value!==undefined&&value!==null) (changes as Record<string,unknown>)[key]=value;
    }
    if(!Object.keys(changes).length){ setError("Escolha o que mudar antes de salvar."); return; }
    setBusy(true);setError("");
    try{ await operatorApi.setSubscription(store.slug,changes); setOpen(false); setForm({}); onDone(); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não foi possível salvar a assinatura agora."); }
    finally{ setBusy(false); }
  };

  return (
    <div className="op-action">
      {!open && (
        <button type="button" className="vf-btn is-small" onClick={()=>{setOpen(true);setError("");}}>
          {store.subscription.plan?"Mudar assinatura":"Registrar assinatura"}
        </button>
      )}
      {open && (
        <div className="op-confirm" role="group" aria-label={"Assinatura de "+store.name}>
          <p className="op-note">
            Mexer aqui muda só a permissão de conceder crédito novo. Resgate, estorno e extrato
            das clientes seguem funcionando em qualquer situação.
          </p>
          <label className="op-field">
            <span>Plano</span>
            <select value={form.plan_code??""} disabled={busy}
                    onChange={e=>setForm({...form,plan_code:e.target.value})}>
              <option value="">Manter o atual</option>
              {(plans?.plans??[]).filter(p=>p.active).map(p=>(
                <option key={p.code} value={p.code}>{p.name} · {money(p.price_cents)}</option>
              ))}
            </select>
          </label>
          <label className="op-field">
            <span>Situação</span>
            <select value={form.state??""} disabled={busy}
                    onChange={e=>setForm({...form,state:e.target.value})}>
              <option value="">Manter a atual</option>
              {(plans?.states??[]).map(s=><option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </label>
          <label className="op-field">
            <span>Pago até</span>
            <input type="date" value={form.paid_until??""} disabled={busy}
                   onChange={e=>setForm({...form,paid_until:e.target.value})}/>
          </label>
          <label className="op-field">
            <span>Observação (por exemplo: Pix conferido em 26/12)</span>
            <input type="text" maxLength={200} value={form.note??""} disabled={busy}
                   onChange={e=>setForm({...form,note:e.target.value})}/>
          </label>
          <div className="op-confirm-row">
            <button type="button" className="vf-btn is-small is-primary" disabled={busy} onClick={save}>
              {busy?"Salvando…":"Salvar assinatura"}
            </button>
            <button type="button" className="vf-btn is-small" disabled={busy}
                    onClick={()=>{setOpen(false);setForm({});}}>Cancelar</button>
          </div>
          {error && <p className="op-error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}

function StoreCard({store,plans,onDone}:{
  store:OperatorStore;plans:OperatorPlans|null;onDone:()=>void;
}){
  const sub=store.subscription;
  return (
    <article className="vf-card op-store">
      <header className="vf-card-head">
        <div>
          <h2>{store.name}</h2>
          <p className="op-slug">{store.slug} · {store.platform} · {store.status_label}</p>
        </div>
        <div className="op-chips">
          <span className={"vf-chip "+(store.club.commercial?"is-ok":"is-soft")}>
            {store.club.configured?(store.club.commercial?"Comercial":"Teste"):"Sem clube"}
          </span>
          <span className={"vf-chip "+(sub.grants_allowed?"is-ok":"is-danger")}>
            {sub.state_label??(sub.plan?"Sem situação":"Sem assinatura")}
          </span>
        </div>
      </header>

      <Pendencies store={store}/>

      <dl className="op-facts">
        <div><dt>Participantes</dt><dd>{store.participants.active}</dd></div>
        <div><dt>Conferência</dt><dd>{store.reviews.pending}</dd></div>
        <div><dt>Vendas</dt><dd>{store.sales.total}</dd></div>
        <div><dt>Último pedido</dt><dd>{when(store.sales.last_at)}</dd></div>
        <div><dt>Último aviso</dt><dd>{when(store.integration.last_event_at)}</dd></div>
        <div><dt>Plano</dt><dd>{sub.plan?sub.plan.name:"—"}</dd></div>
      </dl>

      <div className="op-actions">
        <OperationAction store={store} onDone={onDone}/>
        <SubscriptionAction store={store} plans={plans} onDone={onDone}/>
      </div>
    </article>
  );
}

export default function OperatorPanel(){
  const [data,setData]=useState<OperatorOverview|null>(null);
  const [plans,setPlans]=useState<OperatorPlans|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const [denied,setDenied]=useState(false);
  const [onlyPending,setOnlyPending]=useState(true);

  const load=async()=>{
    setLoading(true);setError("");
    try{
      const [overview,planList]=await Promise.all([operatorApi.stores(),operatorApi.plans()]);
      setData(overview);setPlans(planList);setDenied(false);
    }catch(cause){
      if(cause instanceof ApiError&&(cause.status===401||cause.status===403)) setDenied(true);
      else setError(cause instanceof ApiError?cause.message:"Não foi possível carregar o painel agora.");
    }finally{ setLoading(false); }
  };

  useEffect(()=>{void load();},[]);

  const shown=useMemo(()=>{
    const stores=data?.stores??[];
    return onlyPending?stores.filter(s=>s.attention.length>0):stores;
  },[data,onlyPending]);

  if(denied) return (
    <main className="vf-screen op">
      <div className="vf-card op-empty">
        <ShieldAlert size={28} aria-hidden="true"/>
        <h1 className="vf-h1">Área da equipe Vidalys</h1>
        <p>Esta página é da equipe da plataforma. Se você é lojista, o seu painel fica em /app.</p>
        <a className="vf-btn is-primary" href="/app/visao-geral">Ir para o painel da loja</a>
      </div>
    </main>
  );

  return (
    <main className="vf-screen op">
      <header className="op-head">
        <div>
          <h1 className="vf-h1">Operação</h1>
          <p>
            {data
              ? `${data.totals.stores} loja(s) · ${data.totals.needs_attention} com pendência · ${data.totals.high} precisando de ação`
              : "Carregando as lojas…"}
          </p>
        </div>
        <button type="button" className="vf-btn is-small" onClick={()=>void load()} disabled={loading}>
          <RefreshCw size={16} aria-hidden="true"/> {loading?"Atualizando…":"Atualizar"}
        </button>
      </header>

      {error && <p className="op-error" role="alert">{error}</p>}

      {data && (
        <div className="op-filter">
          <button type="button" className="vf-chip is-soft" aria-pressed={onlyPending}
                  onClick={()=>setOnlyPending(true)}>Só o que precisa de ação</button>
          <button type="button" className="vf-chip is-soft" aria-pressed={!onlyPending}
                  onClick={()=>setOnlyPending(false)}>Todas as lojas</button>
        </div>
      )}

      {loading && !data && <div className="vf-card op-empty"><p>Carregando as lojas…</p></div>}

      {data && shown.length===0 && (
        <div className="vf-card op-empty">
          <CheckCircle2 size={28} aria-hidden="true"/>
          <h2>{onlyPending?"Nenhuma loja com pendência":"Nenhuma loja cadastrada"}</h2>
          <p>
            {onlyPending
              ? "Todas as lojas estão em dia neste momento."
              : "Assim que a primeira loja instalar o aplicativo, ela aparece aqui."}
          </p>
          {onlyPending && data.totals.stores>0 && (
            <button type="button" className="vf-btn is-small" onClick={()=>setOnlyPending(false)}>
              Ver todas as lojas
            </button>
          )}
        </div>
      )}

      <div className="op-list">
        {shown.map(store=>(
          <StoreCard key={store.slug} store={store} plans={plans} onDone={()=>void load()}/>
        ))}
      </div>

      {data && (
        <footer className="op-foot">
          <p>
            <Store size={14} aria-hidden="true"/> {data.totals.commercial} em comercial ·{" "}
            {data.totals.granting} concedendo crédito · {data.totals.participants_active} participantes ativos
          </p>
          <p className="op-note">
            <TriangleAlert size={14} aria-hidden="true"/> Loja com assinatura em atraso para de
            conceder crédito novo. Resgate, estorno, vencimento e extrato das clientes continuam
            funcionando: o que já foi ganho segue o seu curso.
          </p>
        </footer>
      )}
    </main>
  );
}
