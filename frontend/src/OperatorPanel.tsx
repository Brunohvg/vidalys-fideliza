import {useEffect,useMemo,useState} from "react";
import {CheckCircle2,CreditCard,Inbox,RefreshCw,ShieldAlert,Store,
        TriangleAlert} from "lucide-react";
import {ApiError,operatorApi} from "./api";
import type {Backoffice,OperatorOverview,OperatorPlan,OperatorPlans,OperatorStore,
              PlanInput,RegistrationAction,RegistrationRow,SubscriptionInput} from "./api";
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

/* O catálogo de planos.

   Separado da fila de lojas de propósito: mexer em plano é raro e vale para
   todo mundo, enquanto a fila é o trabalho do dia. Misturar os dois faria
   alguém mudar um preço achando que mexia numa loja só. */

function PlanCard({plan,canPublish,onDone}:{
  plan:OperatorPlan;canPublish:boolean;onDone:()=>void;
}){
  const [open,setOpen]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [warnings,setWarnings]=useState<string[]>([]);
  const [form,setForm]=useState<PlanInput>({});

  const save=async()=>{
    const changes:PlanInput={};
    if(form.name!==undefined&&form.name!=="") changes.name=form.name;
    if(form.price_cents!==undefined) changes.price_cents=form.price_cents;
    if(form.active!==undefined) changes.active=form.active;
    if(Object.keys(changes).length===0){ setError("Mude algum campo antes de salvar."); return; }
    setBusy(true);setError("");
    try{
      const saved=await operatorApi.updatePlan(plan.code,changes);
      setWarnings(saved.warnings);setOpen(false);setForm({});onDone();
    }catch(cause){ setError(cause instanceof ApiError?cause.message:"Não deu para salvar."); }
    finally{ setBusy(false); }
  };

  const publish=async()=>{
    setBusy(true);setError("");
    try{ await operatorApi.publishPlan(plan.code); setWarnings([]); onDone(); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não deu para publicar."); }
    finally{ setBusy(false); }
  };

  return (
    <article className="vf-card op-plan">
      <div className="op-plan-head">
        <div>
          <h3 className="vf-h3">{plan.name}</h3>
          <p className="op-slug">{plan.code} · {money(plan.price_cents)}/mês · {
            plan.max_participants?`até ${plan.max_participants} participantes`:"sem teto"
          }</p>
        </div>
        <div className="op-chips">
          {!plan.active && <span className="vf-chip is-soft">Desativado</span>}
          {plan.needs_republish
            ? <span className="vf-chip is-danger">Preço diferente lá</span>
            : plan.published
              ? <span className="vf-chip is-soft">No Mercado Pago</span>
              : <span className="vf-chip is-gold">Só Pix</span>}
        </div>
      </div>

      {plan.needs_republish && plan.published_price_cents!==null && (
        <p className="op-note op-plan-warn">
          <TriangleAlert size={14} aria-hidden="true"/> O Mercado Pago ainda cobra{" "}
          {money(plan.published_price_cents)}. Quem assinar agora paga o valor antigo
          até você republicar.
        </p>
      )}

      <p className="op-note">
        {plan.live_subscriptions===0
          ? "Nenhuma loja neste plano."
          : `${plan.live_subscriptions} loja(s) neste plano.`}
        {!plan.published&&" Enquanto não for publicado, quem escolher este plano paga por Pix conferido à mão."}
      </p>

      {warnings.length>0&&(
        <ul className="op-missing">{warnings.map(w=><li key={w}>{w}</li>)}</ul>
      )}

      <div className="op-actions">
        <button type="button" className="vf-btn is-small" onClick={()=>setOpen(v=>!v)}>
          {open?"Fechar":"Editar"}
        </button>
        {plan.active&&canPublish&&(plan.needs_republish||!plan.published)&&(
          <button type="button" className="vf-btn is-small is-primary"
                  onClick={()=>void publish()} disabled={busy}>
            {plan.published?"Republicar no Mercado Pago":"Publicar no Mercado Pago"}
          </button>
        )}
      </div>

      {open&&(
        <div className="op-confirm" role="group" aria-label={"Editar "+plan.name}>
          <p className="op-note">
            O código <strong>{plan.code}</strong> não muda: é por ele que as lojas
            apontam para este plano.
          </p>
          <label className="op-field">
            <span>Nome</span>
            <input className="vf-input" defaultValue={plan.name}
                   onChange={e=>setForm(f=>({...f,name:e.target.value}))}/>
          </label>
          <label className="op-field">
            <span>Preço por mês, em reais</span>
            <input className="vf-input" type="number" min="1" step="0.01"
                   defaultValue={(plan.price_cents/100).toFixed(2)}
                   onChange={e=>setForm(f=>({
                     ...f,price_cents:Math.round(Number(e.target.value)*100)}))}/>
          </label>
          <label className="op-field op-field-row">
            <input type="checkbox" defaultChecked={plan.active}
                   onChange={e=>setForm(f=>({...f,active:e.target.checked}))}/>
            <span>Plano ativo, aparece para as lojas escolherem</span>
          </label>
          <div className="op-confirm-row">
            <button type="button" className="vf-btn is-small is-primary"
                    onClick={()=>void save()} disabled={busy}>
              {busy?"Salvando…":"Salvar"}
            </button>
            <button type="button" className="vf-btn is-small" onClick={()=>setOpen(false)}>
              Cancelar
            </button>
          </div>
          {error&&<p className="op-error" role="alert">{error}</p>}
        </div>
      )}
      {!open&&error&&<p className="op-error" role="alert">{error}</p>}
    </article>
  );
}

function NewPlan({onDone}:{onDone:()=>void}){
  const [open,setOpen]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [code,setCode]=useState("");
  const [name,setName]=useState("");
  const [reais,setReais]=useState("");
  const [ceiling,setCeiling]=useState("");

  const create=async()=>{
    setBusy(true);setError("");
    try{
      await operatorApi.createPlan(code.trim().toLowerCase(),{
        name:name.trim(),
        price_cents:Math.round(Number(reais)*100),
        max_participants:ceiling.trim()===""?null:Number(ceiling),
      });
      setOpen(false);setCode("");setName("");setReais("");setCeiling("");onDone();
    }catch(cause){ setError(cause instanceof ApiError?cause.message:"Não deu para criar."); }
    finally{ setBusy(false); }
  };

  if(!open) return (
    <button type="button" className="vf-btn is-small" onClick={()=>setOpen(true)}>
      Criar plano
    </button>
  );

  return (
    <div className="vf-card op-confirm" role="group" aria-label="Criar plano">
      <p className="op-note">
        O código é definitivo: as lojas apontam para o plano por ele, e renomear
        depois órfanaria essas referências.
      </p>
      <label className="op-field">
        <span>Código, sem espaços</span>
        <input className="vf-input" value={code} placeholder="ex.: equipe"
               onChange={e=>setCode(e.target.value)}/>
      </label>
      <label className="op-field">
        <span>Nome que a loja vê</span>
        <input className="vf-input" value={name} placeholder="ex.: Equipe"
               onChange={e=>setName(e.target.value)}/>
      </label>
      <label className="op-field">
        <span>Preço por mês, em reais</span>
        <input className="vf-input" type="number" min="1" step="0.01" value={reais}
               onChange={e=>setReais(e.target.value)}/>
      </label>
      <label className="op-field">
        <span>Teto de participantes, vazio para sem teto</span>
        <input className="vf-input" type="number" min="1" value={ceiling}
               onChange={e=>setCeiling(e.target.value)}/>
      </label>
      <div className="op-confirm-row">
        <button type="button" className="vf-btn is-small is-primary"
                onClick={()=>void create()} disabled={busy||!code.trim()||!name.trim()||!reais}>
          {busy?"Criando…":"Criar plano"}
        </button>
        <button type="button" className="vf-btn is-small" onClick={()=>setOpen(false)}>
          Cancelar
        </button>
      </div>
      {error&&<p className="op-error" role="alert">{error}</p>}
    </div>
  );
}

/* A retaguarda: privacidade, cadastros, contas órfãs e divergências.

   Os e-mails já chegam mascarados do servidor. A tela nunca tem o endereço
   inteiro, então não há o que vazar aqui. */

const ACTION_LABEL:Record<RegistrationAction,string>={
  cancel_pending:"Cancelar cadastro",
  block_pending:"Bloquear esta caixa",
  unblock_pending:"Liberar para novo cadastro",
  block_confirmed:"Bloquear acesso",
  unblock_confirmed:"Restaurar acesso",
};

function waited(days:number|null){
  if(days===null) return "";
  if(days<=0) return "hoje";
  if(days===1) return "há 1 dia";
  return `há ${days} dias`;
}

function RegistrationRowCard({row,onDone}:{row:RegistrationRow;onDone:(b:Backoffice)=>void}){
  const [busy,setBusy]=useState<RegistrationAction|null>(null);
  const [error,setError]=useState("");

  const run=async(action:RegistrationAction)=>{
    setBusy(action);setError("");
    try{ onDone(await operatorApi.registrationAction(row.id,action)); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não deu para aplicar."); }
    finally{ setBusy(null); }
  };

  return (
    <article className="vf-card op-back-row">
      <div className="op-plan-head">
        <div>
          <h3 className="vf-h3">{row.store_name}</h3>
          <p className="op-slug">{row.email} · pedido {waited(row.days_waiting)}</p>
        </div>
        <span className={"vf-chip "+(LEVEL[row.level]?.chip??"is-soft")}>{row.state_label}</span>
      </div>
      <div className="op-actions">
        {row.actions.map(action=>(
          <button key={action} type="button" className="vf-btn is-small"
                  onClick={()=>void run(action)} disabled={busy!==null}>
            {busy===action?"Aplicando…":ACTION_LABEL[action]}
          </button>
        ))}
      </div>
      {error&&<p className="op-error" role="alert">{error}</p>}
    </article>
  );
}

function BackofficeView({data,onDone}:{data:Backoffice;onDone:(b:Backoffice)=>void}){
  const nada=data.totals.privacy===0&&data.totals.orphans===0
           &&data.totals.divergences===0&&data.totals.registrations===0;

  if(nada) return (
    <div className="vf-card op-empty">
      <CheckCircle2 size={28} aria-hidden="true"/>
      <h2>Nada na retaguarda</h2>
      <p>
        Nenhum pedido de privacidade aberto, nenhum cadastro parado e nenhuma
        instalação divergente neste momento.
      </p>
    </div>
  );

  return (
    <div className="op-list">
      {data.privacy.length>0&&(
        <section className="vf-card op-back" aria-label="Pedidos de privacidade">
          <h2 className="vf-h3">Privacidade · {data.privacy.length}</h2>
          <p className="op-note">
            Pedidos da Nuvemshop aguardando tratamento, do mais antigo para o mais novo.
          </p>
          <ul className="op-pend">
            {data.privacy.map(row=>(
              <li key={row.id}>
                <span className={"vf-chip "+(LEVEL[row.level]?.chip??"is-soft")}>
                  {waited(row.days_waiting)}
                </span>{" "}
                {row.topic_label} · {row.store_name??`loja ${row.store_id}`} · {row.state_label}
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.divergences.length>0&&(
        <section className="vf-card op-back" aria-label="Instalações divergentes">
          <h2 className="vf-h3">Instalação divergente · {data.divergences.length}</h2>
          <p className="op-note">
            <TriangleAlert size={14} aria-hidden="true"/> A loja instalada aponta para
            um identificador diferente do cadastrado. Não corrija direto no banco:
            confira qual dos dois está certo antes.
          </p>
          <ul className="op-pend">
            {data.divergences.map(row=>(
              <li key={row.store_slug}>
                <strong>{row.store_name}</strong> · instalação {row.installation_store_id} ·
                cadastro {row.tenant_store_id??"sem identificador"} ({row.platform})
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.orphans.length>0&&(
        <section className="vf-card op-back" aria-label="Contas sem loja">
          <h2 className="vf-h3">Confirmou e parou · {data.orphans.length}</h2>
          <p className="op-note">
            Confirmaram o e-mail e nunca chegaram a ter loja. Vale entender onde
            o cadastro travou.
          </p>
          <ul className="op-pend">
            {data.orphans.map(row=>(
              <li key={row.email}>
                <span className={"vf-chip "+(LEVEL[row.level]?.chip??"is-soft")}>
                  {waited(row.days_waiting)}
                </span>{" "}
                {row.email}{!row.active&&" · acesso bloqueado"}
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.registrations.length>0&&(
        <section aria-label="Cadastros de lojistas">
          <h2 className="vf-h3 op-back-title">Cadastros · {data.registrations.length}</h2>
          <p className="op-note">
            Excluir cadastro não fica aqui: é irreversível, e cancelar já invalida
            o link. Para excluir, use o Admin.
          </p>
          {data.registrations.map(row=>(
            <RegistrationRowCard key={row.id} row={row} onDone={onDone}/>
          ))}
        </section>
      )}

      <p className="op-note">
        E-mail nas últimas {data.email.window_hours}h: {data.email.total} enviado(s)
        {data.email.failed>0?`, ${data.email.failed} com falha`:", nenhuma falha"}.
      </p>
    </div>
  );
}

export default function OperatorPanel(){
  const [data,setData]=useState<OperatorOverview|null>(null);
  const [plans,setPlans]=useState<OperatorPlans|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const [denied,setDenied]=useState(false);
  const [onlyPending,setOnlyPending]=useState(true);
  const [tab,setTab]=useState<"lojas"|"planos"|"retaguarda">("lojas");
  const [back,setBack]=useState<Backoffice|null>(null);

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

  /* A retaguarda carrega por fora do Promise.all de propósito.

     Juntas, uma falha em qualquer consulta derrubaria as três, e o operador
     perderia a fila de lojas — o trabalho do dia — por causa de uma contagem
     de cadastros. Esta aqui pode falhar sozinha: a aba simplesmente não traz
     número, e o resto do painel continua de pé. */
  const loadBack=async()=>{
    try{ setBack(await operatorApi.backoffice()); }
    catch{ setBack(null); }
  };

  useEffect(()=>{void load();void loadBack();},[]);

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

      <div className="op-tabs" role="tablist" aria-label="Seções da operação">
        <button type="button" role="tab" className="vf-chip is-soft" aria-selected={tab==="lojas"}
                onClick={()=>setTab("lojas")}>
          <Store size={14} aria-hidden="true"/> Lojas
        </button>
        <button type="button" role="tab" className="vf-chip is-soft" aria-selected={tab==="planos"}
                onClick={()=>setTab("planos")}>
          <CreditCard size={14} aria-hidden="true"/> Planos
        </button>
        <button type="button" role="tab" className="vf-chip is-soft"
                aria-selected={tab==="retaguarda"} onClick={()=>setTab("retaguarda")}>
          <Inbox size={14} aria-hidden="true"/> Retaguarda
          {back&&back.totals.high>0&&<span className="op-badge">{back.totals.high}</span>}
        </button>
      </div>

      {tab==="retaguarda" && (back
        ? <BackofficeView data={back} onDone={setBack}/>
        : <div className="vf-card op-empty">
            <p>Não foi possível carregar a retaguarda agora. O resto do painel segue valendo.</p>
          </div>)}

      {tab==="planos" && plans && (
        <section className="op-list" aria-label="Catálogo de planos">
          {!plans.mercadopago_configured && (
            <p className="op-note">
              <TriangleAlert size={14} aria-hidden="true"/> Cobrança por cartão não está
              configurada neste ambiente, então não dá para publicar plano. As lojas
              assinam por Pix conferido à mão até as credenciais entrarem.
            </p>
          )}
          {plans.plans.map(plan=>(
            <PlanCard key={plan.code} plan={plan}
                      canPublish={plans.mercadopago_configured} onDone={()=>void load()}/>
          ))}
          <NewPlan onDone={()=>void load()}/>
        </section>
      )}

      {tab==="lojas" && data && (
        <div className="op-filter">
          <button type="button" className="vf-chip is-soft" aria-pressed={onlyPending}
                  onClick={()=>setOnlyPending(true)}>Só o que precisa de ação</button>
          <button type="button" className="vf-chip is-soft" aria-pressed={!onlyPending}
                  onClick={()=>setOnlyPending(false)}>Todas as lojas</button>
        </div>
      )}

      {loading && !data && <div className="vf-card op-empty"><p>Carregando as lojas…</p></div>}

      {tab==="lojas" && data && shown.length===0 && (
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

      {tab==="lojas" && (
        <div className="op-list">
          {shown.map(store=>(
            <StoreCard key={store.slug} store={store} plans={plans} onDone={()=>void load()}/>
          ))}
        </div>
      )}

      {tab==="lojas" && data && (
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
