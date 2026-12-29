import {useEffect,useState} from "react";
import {AlertTriangle,CheckCircle2,Users} from "lucide-react";
import {merchantApi,type SiteFunnel} from "./api";
import "./vf-ui.css";
import "./club-funnel.css";

/* A primeira coisa que o lojista lê em Meu clube.
   Antes disto a tela mostrava quatro ✓ verdes de integração e uma barra de
   orçamento quase vazia, sem nunca ligar as duas coisas. Dava para olhar
   "Pedidos do site chegando sozinhos ✓" e concluir que estava funcionando —
   e estar funcionando, e não estar produzindo nada.
   Fica ACIMA das abas de propósito: configuração sem resultado é otimizar o
   que já está certo. */
export default function ClubFunnelBanner({tenantId}:{tenantId:string}){
  const [data,setData]=useState<SiteFunnel|null>(null);

  useEffect(()=>{
    let alive=true;
    merchantApi.clubResults(tenantId,30)
      .then(r=>{if(alive)setData(r.funnel??null);})
      .catch(()=>{if(alive)setData(null);});   // o clube não para por causa do resumo
    return()=>{alive=false};
  },[tenantId]);

  if(!data) return null;
  // Sem pedido no período não há diagnóstico a dar, e inventar um seria pior.
  if(!data.orders_arrived && !data.sales_recorded) return null;

  const top=data.blocked[0];
  const good=data.missed===0&&data.credited>0;

  return (
    <section className={"vf-card cf"+(good?" is-ok":" is-gap")} aria-labelledby="cf-title">
      <div className="cf-ico" aria-hidden="true">
        {good?<CheckCircle2 size={22}/>:<AlertTriangle size={22}/>}
      </div>
      <div className="cf-body">
        <h2 id="cf-title" className="cf-head">{data.headline}</h2>
        {top && <p className="cf-do">{top.what_to_do}</p>}
        <dl className="cf-nums">
          <div><dt>Pedidos no site</dt><dd>{data.orders_arrived}</dd></div>
          <div><dt>Viraram crédito</dt><dd>{data.credited}</dd></div>
          <div className={data.missed?"is-gap":""}><dt>Passaram batido</dt><dd>{data.missed}</dd></div>
          <div><dt><Users size={12} aria-hidden="true"/> Membros</dt><dd>{data.members_active}</dd></div>
        </dl>
        <p className="vf-muted vf-small">Últimos {data.days} dias.</p>
      </div>
    </section>
  );
}
