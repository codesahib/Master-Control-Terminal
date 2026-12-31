import { AccountTransactionModal } from "./components/AccountTransactionModal";
import { AddMoneyModal } from "./components/AddMoneyModal";
import { ContributionModal } from "./components/ContributionModal";
import { ConfirmDialog, Dialog } from "./components/Dialog";
import { GicMaturityModal } from "./components/GicMaturityModal";
import { ManualValuationModal } from "./components/ManualValuationModal";
import { ACCOUNT_NAMES, NewItem, Shell } from "./components/Shell";
import { accountTransactionOptions } from "./components/transactionFormConfig";
import { AppProvider, useApp } from "./context";
import { useRecordActions } from "./lib/records";
import { Account } from "./pages/Account";
import { Activity } from "./pages/Activity";
import { Data } from "./pages/Data";
import { Holdings } from "./pages/Holdings";
import { More } from "./pages/More";
import { Overview } from "./pages/Overview";
import { Room } from "./pages/Room";
import { useRoute, useScrollToTop } from "./router";

function accountFromRoute(parts: string[]) {
  const name = parts[0] === "accounts" ? parts[1]?.toUpperCase() : undefined;
  return name && ACCOUNT_NAMES.includes(name) ? name : undefined;
}

function ConfirmHost() {
  const { confirm, closeConfirm } = useApp();
  return confirm ? <ConfirmDialog {...confirm} onClose={closeConfirm} /> : null;
}

function ModalHost() {
  const { modal, closeModal, openModal, refresh, notify, platforms } = useApp();
  const { parts } = useRoute();
  const actions = useRecordActions();
  const pageAccount = accountFromRoute(parts); // a new entry on an account page starts with that account
  const saved = (message: string) => () => {
    refresh();
    notify(message);
  };
  if (!modal) return null;

  switch (modal.kind) {
    case "contribution":
      return (
        <ContributionModal
          onClose={closeModal}
          onSaved={saved("Contribution saved.")}
          onDelete={modal.contribution ? () => actions.remove(modal.contribution!) : undefined}
          defaultAccount={modal.account ?? pageAccount}
          contribution={modal.contribution}
          platforms={platforms}
        />
      );
    case "transaction":
      return (
        <AccountTransactionModal
          onClose={closeModal}
          onSaved={saved("Transaction saved.")}
          onDelete={modal.transaction ? () => actions.remove(modal.transaction!) : undefined}
          defaultAccount={modal.account ?? pageAccount}
          defaultTransactionType={modal.type}
          transaction={modal.transaction}
          platforms={platforms}
        />
      );
    case "valuation":
      return <ManualValuationModal row={modal.row} onClose={closeModal} onSaved={saved("Value saved.")} />;
    case "gic":
      return <GicMaturityModal row={modal.row} onClose={closeModal} onSaved={saved("GIC updated.")} />;
    case "deposit":
      return <AddMoneyModal row={modal.row} onClose={closeModal} onSaved={saved("Money added.")} />;
    case "new":
      return (
        <Dialog title="Add" size="sm" onClose={closeModal}>
          <div className="sheet-menu" role="menu" aria-label="Create">
            <NewItem icon="contribution" title="Contribution" sub="Money into RRSP, TFSA or FHSA" onClick={() => openModal({ kind: "contribution" })} />
            {accountTransactionOptions.map((option) => (
              <NewItem key={option.value} icon={option.value} title={option.label} sub={option.hint} onClick={() => openModal({ kind: "transaction", type: option.value })} />
            ))}
          </div>
        </Dialog>
      );
  }
}

function Routes() {
  const { path, parts } = useRoute();
  useScrollToTop(path);
  const account = accountFromRoute(parts);
  if (account) return <Shell title={account}><Account key={account} name={account} /></Shell>;
  switch (path) {
    case "/holdings":
      return <Shell title="Holdings"><Holdings /></Shell>;
    case "/activity":
      return <Shell title="Activity"><Activity /></Shell>;
    case "/room":
      return <Shell title="Contribution room" yearFilter={false}><Room /></Shell>;
    case "/data":
      return <Shell title="Import and export" yearFilter={false}><Data /></Shell>;
    case "/more":
      return <Shell title="More"><More /></Shell>;
    default:
      return <Shell title="Overview"><Overview /></Shell>;
  }
}

export default function App() {
  return (
    <AppProvider>
      <Routes />
      <ModalHost />
      <ConfirmHost />
    </AppProvider>
  );
}
