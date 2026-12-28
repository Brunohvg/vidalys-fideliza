import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import Portal from "./Portal";
import MerchantLinkLanding from "./MerchantLinkLanding";
import InstallLanding from "./InstallLanding";
import OperatorPanel from "./OperatorPanel";
import PublicEnrollment from "./PublicEnrollment";
import MemberClub from "./MemberClub";
import EmailAction from "./EmailAction";
import WithdrawalRequest from "./WithdrawalRequest";
import MarketingSite from "./MarketingSite";
import {entryRoute, legacyJoinRedirect, shortcutRedirect} from "./routes";
import "./brand-tokens.css";
import "./styles.css";
import "./portal.css";
import "./fideliza-theme.css";
import "./experience.css";
import "./demo-theme.css";
import "./brand-experience.css";
import "./merchant-shell.css";
import "./merchant-pages.css";
import "./member-experience.css";
import "./merchant-access.css";
import "./enrollment-experience.css";
import "./demo-experience.css";

const moved = legacyJoinRedirect(window.location.pathname)
  ?? shortcutRedirect(window.location.pathname);
if (moved) window.location.replace(moved);
const entry = entryRoute(window.location.pathname);
const content = moved ? null : (() => {
  switch (entry) {
    case "email-action": return <EmailAction />;
    case "withdrawal": return <WithdrawalRequest />;
    case "enrollment": return <PublicEnrollment />;
    case "demo": return <App />;
    case "marketing": return <MarketingSite />;
    case "member": return <MemberClub />;
    case "install": return <InstallLanding />;
    case "operator": return <OperatorPanel />;
    case "merchant-auth": return <MerchantLinkLanding />;
    case "merchant": return <Portal />;
    default: return <main className="route-not-found">
      <h1>Página não encontrada</h1>
      <p>
        Esse endereço não existe. Se você veio pelo link do clube de uma loja,
        peça o link de novo a ela — o endereço do clube inclui o nome da loja.
      </p>
      <nav className="route-not-found-links">
        <a className="rnf-go is-primary" href="/">Conhecer o Fideliza</a>
        <a className="rnf-go" href="/entrar">Entrar como lojista</a>
      </nav>
    </main>;
  }
})();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>{content}</React.StrictMode>
);
