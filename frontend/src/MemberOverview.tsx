import {Award, Check, Sparkles} from "lucide-react";
import type {MemberClubPrivate} from "./api";
import "./member-overview.css";

export function MemberVipCard({me}:{me:MemberClubPrivate}){
  const current=me.vip_level||null;
  const next=me.vip_next_level||null;
  const progress=me.vip_progress_percent;
  const hasProgress=current!==null&&typeof progress==="number"
    &&Number.isFinite(progress)&&progress>=0&&progress<=100;
  return <section className="mc-vip" aria-label="Meu nível VIP">
    <div className="mc-vip-intro">
      <span className="mc-vip-medal" aria-hidden="true"><Award size={23}/></span>
      <div><span className="mc-overview-kicker">MEU NÍVEL VIP</span>
        <h2>{current||"Níveis em preparação"}</h2>
      </div>
      <span className="mc-vip-tag">{current?"Seu nível":"Aguardando ativação"}</span>
    </div>
    <div className="mc-vip-progress" role={hasProgress?"progressbar":undefined}
      aria-label={hasProgress?"Progresso para o próximo nível VIP":undefined}
      aria-valuemin={hasProgress?0:undefined} aria-valuemax={hasProgress?100:undefined}
      aria-valuenow={hasProgress?progress:undefined}>
      <span style={{width:hasProgress?progress+"%":"0%"}}/>
    </div>
    <p>{current
      ?next?"Seu progresso até "+next+": "+(progress??"—")+"%.":"Você está no nível mais alto disponível."
      :"O nível aparecerá quando a loja ativar regras VIP verificadas. Não exibimos progresso fictício."}</p>
  </section>;
}

export function MemberMissions({me}:{me:MemberClubPrivate}){
  const missions=me.missions||[];
  return <section className="mc-missions" aria-label="Missões do clube">
    <div><span className="mc-overview-kicker"><Sparkles size={16}/> ENGAJAMENTO</span>
      <h2>Missões do clube</h2></div>
    {missions.length?<ul>{missions.map(mission=><li key={mission.id}>
      <Check size={15}/>{mission.title}
      <span>{mission.state==="eligible"?"Elegível, sem bônus liberado":"Em preparação"}</span>
    </li>)}</ul>:<p>Missões e bônus de aniversário aparecerão aqui após a ativação. Nenhum ponto extra foi concedido.</p>}
  </section>;
}
