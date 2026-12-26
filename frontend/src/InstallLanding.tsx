import {useEffect,useState} from "react";
import {CheckCircle2,Store,TriangleAlert} from "lucide-react";
import MerchantAccess from "./MerchantAccess";
import {ApiError,merchantApi} from "./api";
import "./vf-ui.css";
import "./install-landing.css";

/* Fim da instalação pela loja de aplicativos da Nuvemshop.
   A loja chega aqui em rascunho e sem dono: o vínculo nasce de quem está
   autenticado agora, não do código que a Nuvemshop devolveu. Por isso o token
   sai da URL assim que é lido e só vale uma vez. */

type Outcome="known"|"failed"|"scopes";
const OUTCOME:Record<Outcome,{title:string;detail:string}>={
  known:{title:"Esta loja já tem responsável",
    detail:"A instalação foi atualizada. Entre com a sua conta para abrir o painel desta loja."},
  failed:{title:"A instalação não foi concluída",
    detail:"Algo deu errado no retorno da Nuvemshop. Volte à sua loja e instale o aplicativo de novo."},
  scopes:{title:"Permissões além do combinado",
    detail:"O aplicativo pediu permissões que o Fideliza não guarda. Fale com o suporte antes de tentar de novo."},
};

export default function InstallLanding(){
  // Lido uma vez: o primeiro efeito tira os dois da URL logo em seguida.
  const [token]=useState(()=>new URLSearchParams(window.location.search).get("reivindicacao")||"");
  const [outcome]=useState(()=>new URLSearchParams(window.location.search).get("resultado") as Outcome|null);
  const [account,setAccount]=useState<string|null>(null);
  const [loaded,setLoaded]=useState(false);
  const [storeName,setStoreName]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [authError,setAuthError]=useState("");

  useEffect(()=>{
    // O token é de uso único: não fica no histórico nem no Referer.
    if(token||outcome) window.history.replaceState(null,"","/instalar");
  },[token,outcome]);

  useEffect(()=>{
    let alive=true;
    merchantApi.getSession()
      .then(s=>{if(alive)setAccount(s.authenticated?s.user.display_name:null);})
      .catch(()=>{if(alive)setAccount(null);})
      .finally(()=>{if(alive)setLoaded(true);});
    return()=>{alive=false};
  },[]);

  const finish=async()=>{
    if(busy||!token)return;
    setBusy(true);setError("");
    try{
      await merchantApi.claimInstall(token,storeName.trim()||undefined);
      window.location.replace("/app/visao-geral");
    }catch(cause){
      setError(cause instanceof ApiError?cause.message:"Não foi possível terminar a instalação agora.");
    }finally{setBusy(false);}
  };

  const onLogin=async(email:string,password:string)=>{
    setBusy(true);setAuthError("");
    try{
      await merchantApi.login(email,password);
      const s=await merchantApi.getSession();
      setAccount(s.authenticated?s.user.display_name:null);
    }catch(cause){
      setAuthError(cause instanceof ApiError?cause.message:"Não foi possível entrar. Confira sua conexão.");
    }finally{setBusy(false);}
  };

  if(!token){
    const info=OUTCOME[outcome&&OUTCOME[outcome]?outcome:"failed"];
    return <main className="inst">
      <section className="vf-card inst-card" aria-labelledby="inst-title">
        <span className="inst-ico is-warn" aria-hidden="true"><TriangleAlert size={26}/></span>
        <h1 id="inst-title" className="vf-h1">{info.title}</h1>
        <p>{info.detail}</p>
        <a className="vf-btn is-primary" href="/entrar">Ir para o painel</a>
      </section>
    </main>;
  }

  if(!loaded) return <main className="inst"><p role="status" className="vf-muted">Conferindo a instalação…</p></main>;

  if(!account) return <>
    <section className="vf-card inst-banner" role="status">
      <span className="inst-ico" aria-hidden="true"><Store size={22}/></span>
      <div><strong>Sua loja foi conectada</strong>
        <span className="vf-muted vf-small">Entre ou crie sua conta para terminar a instalação. O clube ainda não concede nada.</span></div>
    </section>
    <MerchantAccess onLogin={onLogin} onVerified={async()=>{
        const s=await merchantApi.getSession();
        setAccount(s.authenticated?s.user.display_name:null);
      }}
      onSwitchAccount={async()=>{await merchantApi.logout();setAccount(null);}}
      onNavigate={()=>undefined} activeAccount={null} busy={busy} authError={authError}/>
  </>;

  return <main className="inst">
    <section className="vf-card inst-card" aria-labelledby="inst-title">
      <span className="inst-ico is-ok" aria-hidden="true"><CheckCircle2 size={26}/></span>
      <h1 id="inst-title" className="vf-h1">Terminar a instalação</h1>
      <p>Conectado como <strong>{account}</strong>. Dê um nome à loja e o clube fica sob a sua conta.</p>
      <label className="inst-field" htmlFor="inst-store">Nome da loja
        <input id="inst-store" value={storeName} maxLength={140} autoComplete="organization"
          placeholder="Como aparece para a sua cliente" onChange={e=>setStoreName(e.target.value)}/></label>
      {error&&<p className="vf-note is-warn" role="alert"><TriangleAlert size={16} aria-hidden="true"/> {error}</p>}
      <div className="inst-actions">
        <button type="button" className="vf-btn is-primary" disabled={busy} onClick={()=>void finish()}>
          {busy?"Terminando…":"Assumir esta loja"}</button>
        <button type="button" className="vf-btn" disabled={busy}
          onClick={()=>{void merchantApi.logout().then(()=>setAccount(null));}}>Usar outra conta</button>
      </div>
      <p className="vf-muted vf-small">Nada é concedido a clientes até você publicar o regulamento e ativar o clube.</p>
    </section>
  </main>;
}
