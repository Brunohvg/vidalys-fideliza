import {useEffect,useState} from "react";
import {AlertTriangle,Check,Trash2,UserPlus} from "lucide-react";
import {ApiError,merchantApi,type TeamMember,type TeamRole,type TeamView} from "./api";
import "./vf-ui.css";
import "./team-board.css";

/* Configurações → Equipe. Quem tem acesso a esta loja, e com que papel.

   Os papéis existem no sistema desde o começo e nunca tiveram tela: o dono
   criava a loja e ficava sozinho nela. Isso aparece no dia em que o balcão liga
   e um vendedor precisa lançar venda, ou em que alguém sai da empresa.

   A tela diz em voz alta que aqui NÃO sai convite por e-mail: a pessoa precisa
   ter conta antes. Fingir que manda convite deixaria alguém esperando um e-mail
   que nunca chega. */

const ROLES:[TeamRole,string,string][]=[
  ["owner","Dono","Faz tudo, inclusive mexer na equipe e na assinatura."],
  ["admin","Administrador","Faz tudo no clube e na equipe. Não é dono."],
  ["analyst","Analista","Só consulta. Não altera regra, venda nem equipe."],
];

export default function TeamBoard({tenantId,userEmail}:{tenantId:string;userEmail:string}){
  const [data,setData]=useState<TeamView|null>(null);
  const [email,setEmail]=useState("");
  const [role,setRole]=useState<TeamRole>("analyst");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [done,setDone]=useState("");
  const [confirm,setConfirm]=useState<TeamMember|null>(null);

  const load=async()=>{
    try{ setData(await merchantApi.team(tenantId)); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não foi possível carregar a equipe."); }
  };
  useEffect(()=>{void load();},[tenantId]);

  const act=async(run:()=>Promise<unknown>,message:string)=>{
    setBusy(true);setError("");setDone("");
    try{ await run(); setDone(message); await load(); }
    catch(cause){ setError(cause instanceof ApiError?cause.message:"Não foi possível concluir agora."); }
    finally{ setBusy(false); }
  };

  const add=()=>{
    const clean=email.trim();
    if(!clean){setError("Informe o e-mail de quem vai ter acesso.");return;}
    void act(async()=>{await merchantApi.addTeamMember(tenantId,clean,role);setEmail("");},
             "Acesso liberado.");
  };

  if(!data) return <section className="tb"><p className="vf-muted">{error||"Carregando a equipe…"}</p></section>;

  return (
    <section className="tb" aria-labelledby="tb-title">
      <div className="vf-card-head">
        <div>
          <h2 id="tb-title" className="vf-h2">Equipe</h2>
          <span className="vf-muted vf-small">Quem entra no painel desta loja e o que cada um pode fazer.</span>
        </div>
        <span className="vf-chip is-soft">{data.members.length} pessoa(s)</span>
      </div>

      {error && <p className="tb-error" role="alert">{error}</p>}
      {done && <p className="tb-done" role="status"><Check size={16} aria-hidden="true"/> {done}</p>}

      <ul className="tb-list">
        {data.members.map(member=>{
          const isMe=member.id===data.my_membership_id;
          return (
            <li key={member.id} className="tb-item">
              <div className="tb-who">
                <strong>{member.name}{isMe&&<span className="vf-chip is-soft">você</span>}</strong>
                <span className="vf-muted vf-small">{member.email}</span>
              </div>
              {data.can_manage&&!isMe ? (
                <>
                  <label className="tb-role">
                    <span className="vf-sr-only">Papel de {member.name}</span>
                    <select value={member.role} disabled={busy}
                            onChange={e=>void act(
                              ()=>merchantApi.changeTeamRole(tenantId,member.id,e.target.value as TeamRole),
                              "Papel atualizado.")}>
                      {ROLES.map(([value,label])=><option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  <button type="button" className="vf-btn is-small is-danger" disabled={busy}
                          onClick={()=>setConfirm(member)}>
                    <Trash2 size={15} aria-hidden="true"/> Tirar acesso
                  </button>
                </>
              ) : (
                <span className="vf-chip is-soft">{member.role_label}</span>
              )}
            </li>
          );
        })}
      </ul>

      {confirm && (
        <div className="tb-confirm" role="alertdialog" aria-label={"Tirar o acesso de "+confirm.name}>
          <p><strong>Tirar o acesso de {confirm.name}?</strong> Ela deixa de entrar no painel
            desta loja agora. A conta dela continua existindo, e as vendas que ela registrou ficam.</p>
          <div className="tb-confirm-row">
            <button type="button" className="vf-btn is-small is-danger" disabled={busy}
                    onClick={()=>{const m=confirm;setConfirm(null);
                      void act(()=>merchantApi.removeTeamMember(tenantId,m.id),"Acesso removido.");}}>
              Confirmar
            </button>
            <button type="button" className="vf-btn is-small" disabled={busy}
                    onClick={()=>setConfirm(null)}>Cancelar</button>
          </div>
        </div>
      )}

      {data.can_manage && (
        <div className="tb-add">
          <h3 className="vf-h3">Dar acesso a alguém</h3>
          {!data.invites_by_email && (
            <p className="tb-note">
              <AlertTriangle size={15} aria-hidden="true"/>
              Daqui não sai convite por e-mail. A pessoa precisa <strong>já ter uma conta</strong> —
              peça para ela se cadastrar e depois adicione o e-mail dela aqui.
            </p>
          )}
          <div className="tb-add-row">
            <label className="tb-grow">
              <span className="vf-sr-only">E-mail de quem terá acesso</span>
              <input type="email" value={email} placeholder="email@daloja.com.br" disabled={busy}
                     onChange={e=>setEmail(e.target.value)}/>
            </label>
            <label>
              <span className="vf-sr-only">Papel</span>
              <select value={role} disabled={busy}
                      onChange={e=>setRole(e.target.value as TeamRole)}>
                {ROLES.map(([value,label])=><option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <button type="button" className="vf-btn is-small is-primary" disabled={busy} onClick={add}>
              <UserPlus size={15} aria-hidden="true"/> Dar acesso
            </button>
          </div>
          <ul className="tb-roles">
            {ROLES.map(([value,label,hint])=>(
              <li key={value}><strong>{label}:</strong> {hint}</li>
            ))}
          </ul>
        </div>
      )}

      {!data.can_manage && (
        <p className="vf-muted vf-small">
          Você entra como {ROLES.find(r=>r[0]===data.my_role)?.[1]} ({userEmail}). Só o dono ou um
          administrador muda a equipe.
        </p>
      )}
    </section>
  );
}
